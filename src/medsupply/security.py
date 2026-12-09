"""Bounded per-process sliding-window throttling for connection peer IPs."""
from __future__ import annotations

from collections import deque
from ipaddress import IPv6Address, ip_address
from math import isfinite
from threading import Lock


def normalize_peer(value: str | None) -> str | None:
    """Canonical IPv4/IPv6; reject zones, ports, lists and malformed addresses."""
    if not isinstance(value, str) or len(value) > 45 or '%' in value:
        return None
    try:
        address = ip_address(value)
    except ValueError:
        return None
    if isinstance(address, IPv6Address) and address.ipv4_mapped is not None:
        address = address.ipv4_mapped
    return str(address)


class SlidingWindowLimiter:
    """Keep active exact quotas; offer a small shared overflow window.

    Exact histories are never evicted while active. Once overflow is used, all
    untracked identities share its quota until its history expires, even if an
    exact slot opens. This prevents overflow-to-exact quota reset. Overflow is
    deliberately conservative: a flood can exhaust it, and unrelated new
    clients can be throttled. No IP limiter guarantees availability under an
    arbitrary distributed flood. Both exact and overflow timestamps are bounded.
    """

    def __init__(self, *, window: float = 60.0, max_clients: int = 4096,
                 max_events: int = 250_000, overflow_limit: int = 8) -> None:
        if (not isfinite(window) or window <= 0 or max_clients < 1 or max_events < 1
                or overflow_limit < 0 or not all(isinstance(x, int) and not isinstance(x, bool)
                    for x in (max_clients, max_events, overflow_limit))):
            raise ValueError('invalid rate-limiter limits')
        self._window = window
        self._max_clients = max_clients
        # Reserve only a small fraction of the total timestamp capacity.
        self._overflow_capacity = min(overflow_limit, max_events // 8)
        self._exact_capacity = max_events - self._overflow_capacity
        self._hits: dict[str, deque[float]] = {}
        self._overflow: deque[float] = deque()
        self._events = 0
        self._next_sweep = float('-inf')
        self._last_time = float('-inf')
        self._lock = Lock()

    def _expire(self, timestamps: deque[float], now: float) -> None:
        while timestamps and now - timestamps[0] >= self._window:
            timestamps.popleft()
            self._events -= 1

    def _sweep(self, now: float) -> None:
        # Bound full-table sweeps under a rotating-identity attack.
        if now < self._next_sweep:
            return
        self._next_sweep = now + min(1.0, self._window)
        for client, timestamps in list(self._hits.items()):
            self._expire(timestamps, now)
            if not timestamps:
                del self._hits[client]

    def _allow_overflow(self, now: float, limit: int) -> bool:
        if len(self._overflow) >= min(self._overflow_capacity, limit):
            return False
        self._overflow.append(now)
        return True

    def allow(self, client: str, now: float, limit: int) -> bool:
        client_key = normalize_peer(client)
        if client_key is None or not isfinite(now) or limit < 1:
            return False
        with self._lock:
            # Calls can arrive at the lock in a different order from clock reads.
            now = max(now, self._last_time)
            self._last_time = now
            while self._overflow and now - self._overflow[0] >= self._window:
                self._overflow.popleft()
            timestamps = self._hits.get(client_key)
            if timestamps is not None:
                self._expire(timestamps, now)
                if len(timestamps) >= limit:
                    return False
            if (timestamps is None and len(self._hits) >= self._max_clients) or self._events >= self._exact_capacity:
                self._sweep(now)
                timestamps = self._hits.get(client_key)
            if timestamps is None:
                if self._overflow or len(self._hits) >= self._max_clients or self._events >= self._exact_capacity:
                    return self._allow_overflow(now, limit)
                timestamps = self._hits[client_key] = deque()
            if self._events >= self._exact_capacity or len(timestamps) >= limit:
                return False
            timestamps.append(now)
            self._events += 1
            return True

    def clear(self) -> None:
        with self._lock:
            self._hits.clear()
            self._overflow.clear()
            self._events = 0
            self._next_sweep = self._last_time = float('-inf')

    def counts(self) -> tuple[int, int]:
        """Retained exact identities and total timestamps, including overflow."""
        with self._lock:
            return len(self._hits), self._events + len(self._overflow)
