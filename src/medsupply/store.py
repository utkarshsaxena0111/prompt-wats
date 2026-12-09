"""Bounded process-local scenario snapshots with generation-safe atomic commits.

The store owns its payloads. Reads and writes copy at the boundary, and the
expensive copy runs outside the lock. Stored payloads are never mutated in
place. A read lease carries the generation independently of the public revision.
"""
from __future__ import annotations

from collections import OrderedDict
from copy import deepcopy
from dataclasses import dataclass
from threading import Lock
from typing import Any, Generic, Literal, TypeVar

Payload = TypeVar('Payload', bound=dict)
CommitResult = Literal['ok', 'missing', 'conflict']


@dataclass(frozen=True, slots=True)
class Snapshot(Generic[Payload]):
    generation: int
    revision: int
    value: Payload


class ScenarioStore(Generic[Payload]):
    """FIFO bounded storage (the original eviction policy), isolated read leases.

    Revisions advance only on successful commits. Each insertion or commit gets
    a fresh generation, so eviction/reinsertion cannot revive an old lease.
    Callers own returned values and may modify them without affecting the store.
    """

    def __init__(self, limit: int = 25) -> None:
        if not isinstance(limit, int) or isinstance(limit, bool) or limit < 1:
            raise ValueError('scenario cache limit must be positive')
        self._limit = limit
        self._items: OrderedDict[str, Snapshot[Payload]] = OrderedDict()
        self._generation = 0
        self._lock = Lock()

    def _next_generation(self) -> int:
        # Caller holds the lock; generations are never reused, even after clear.
        self._generation += 1
        return self._generation

    def put(self, key: str, value: Payload) -> None:
        owned = deepcopy(value)
        owned['_revision'] = 0
        with self._lock:
            self._items[key] = Snapshot(self._next_generation(), 0, owned)
            self._items.move_to_end(key)
            while len(self._items) > self._limit:
                self._items.popitem(last=False)

    def read(self, key: str) -> Snapshot[Payload] | None:
        with self._lock:
            entry = self._items.get(key)
        if entry is None:
            return None
        # Ownership prevents any writer from mutating this captured entry.
        return Snapshot(entry.generation, entry.revision, deepcopy(entry.value))

    def read_values(self, key: str, *paths: tuple[str, ...]) -> tuple[Any, ...] | None:
        """Read selected values from one generation without copying unrelated data.

        Paths are internal, fixed application field names, never user input.
        No callback sees owned state. Only isolated values are returned.
        """
        with self._lock:
            entry = self._items.get(key)
        if entry is None:
            return None
        values = []
        for path in paths:
            value = entry.value
            for field in path:
                value = value[field] if isinstance(value, dict) else getattr(value, field)
            values.append(value)
        return deepcopy(tuple(values))

    def commit(self, key: str, expected: Snapshot[Payload], value: Payload) -> CommitResult:
        # Check twice so stale operations need not copy a large scenario; the
        # second check is authoritative and covers concurrent eviction/updates.
        with self._lock:
            current = self._items.get(key)
            if current is None:
                return 'missing'
            if (current.generation, current.revision) != (expected.generation, expected.revision):
                return 'conflict'
        owned = deepcopy(value)
        owned['_revision'] = expected.revision + 1
        with self._lock:
            current = self._items.get(key)
            if current is None:
                return 'missing'
            if (current.generation, current.revision) != (expected.generation, expected.revision):
                return 'conflict'
            self._items[key] = Snapshot(self._next_generation(), expected.revision + 1, owned)
            return 'ok'

    def clear(self) -> None:
        with self._lock:
            self._items.clear()

    def __getitem__(self, key: str) -> Payload:
        entry = self.read(key)
        if entry is None:
            raise KeyError(key)
        return entry.value

    def __contains__(self, key: object) -> bool:
        with self._lock:
            return key in self._items

    def __len__(self) -> int:
        with self._lock:
            return len(self._items)
