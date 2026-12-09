from __future__ import annotations

from collections import defaultdict
from dataclasses import asdict, dataclass
from typing import Iterable

from .models import Arrival, Batch, DailyDemand, SafetyStock, Shipment


@dataclass(frozen=True, slots=True)
class BatchDayResult:
    day: int
    facility_id: str
    medicine_id: str
    batch_id: str
    opening_quantity: int
    arrival_quantity: int
    shipment_out_quantity: int
    shipment_in_quantity: int
    expired_quantity: int
    consumed_quantity: int
    closing_quantity: int

    @property
    def accounted_quantity(self) -> int:
        return self.expired_quantity + self.consumed_quantity + self.closing_quantity + self.shipment_out_quantity


@dataclass(frozen=True, slots=True)
class DayResult:
    day: int
    facility_id: str
    medicine_id: str
    demand: int
    served: int
    unmet: int
    on_hand: int
    safety_stock: int
    safety_stock_shortfall: int


@dataclass(frozen=True, slots=True)
class UnresolvedBatch:
    facility_id: str
    medicine_id: str
    batch_id: str
    quantity: int
    expiry_day: int


@dataclass(frozen=True, slots=True)
class SimulationResult:
    daily: tuple[DayResult, ...]
    batch_daily: tuple[BatchDayResult, ...]
    unresolved_batches: tuple[UnresolvedBatch, ...]
    pipeline_beyond_horizon: tuple[Arrival, ...]
    shipments_in_transit_at_horizon: tuple[Shipment, ...]
    shipments_not_dispatched_by_horizon: tuple[Shipment, ...]
    expired_units: int = 0

    @property
    def total_demand(self) -> int: return sum(row.demand for row in self.daily)
    @property
    def total_served(self) -> int: return sum(row.served for row in self.daily)
    @property
    def total_unmet(self) -> int: return sum(row.unmet for row in self.daily)
    @property
    def total_expired(self) -> int: return self.expired_units
    @property
    def quantity_in_transit_at_horizon(self) -> int:
        return sum(sh.quantity for sh in self.shipments_in_transit_at_horizon)
    @property
    def total_safety_stock_shortfall_unit_days(self) -> int:
        return sum(row.safety_stock_shortfall for row in self.daily)
    @property
    def daily_records(self) -> list[dict[str, int | str]]:
        return [asdict(row) for row in self.daily]


def simulate_fefo(
    batches: Iterable[Batch], demand: Iterable[DailyDemand], *, horizon_days: int,
    arrivals: Iterable[Arrival] = (), safety_stocks: Iterable[SafetyStock] = (),
    shipments: Iterable[Shipment] = (), record_ledger: bool = True,
    storage_capacity_by_facility: dict[str, int] | None = None,
) -> SimulationResult:
    """Replay lost-sales inventory with FEFO.

    Day order: committed arrivals, expiry, transfer dispatch, demand consumption.
    A batch with expiry_day=e is usable on days <e. Transfer transit must leave at
    least one usable destination day. Transfers retain the origin batch ID.
    """
    if isinstance(horizon_days, bool) or not isinstance(horizon_days, int) or horizon_days < 0:
        raise ValueError("horizon_days must be a non-negative integer")
    batch_list, arrival_list = list(batches), list(arrivals)
    demand_list, safety_list, shipment_list = list(demand), list(safety_stocks), list(shipments)
    # A manufacturer lot ID is globally unique within a medicine. Transfers may
    # create multiple facility-local copies over time, but unrelated source lots
    # cannot silently merge merely because their labels happen to match.
    lot_expiries: dict[tuple[str, str], int] = {}
    for b in batch_list:
        key = (b.medicine_id, b.batch_id)
        if key in lot_expiries:
            raise ValueError(f"batch identity {key} is reused; provide globally unique lot IDs")
        lot_expiries[key] = b.expiry_day
    akeys = [a.arrival_id for a in arrival_list]
    if len(akeys) != len(set(akeys)):
        raise ValueError("arrival_id values must be unique")
    all_batch_ids = {b.batch_id for b in batch_list}
    if all_batch_ids & set(akeys):
        raise ValueError("batch_id and arrival_id values must not overlap")
    for a in arrival_list:
        key = (a.medicine_id, a.arrival_id)
        if key in lot_expiries:
            raise ValueError(f"arrival ID collides with batch identity: {key}")
        lot_expiries[key] = a.expiry_day
    skeys = [s.shipment_id for s in shipment_list]
    if len(skeys) != len(set(skeys)):
        raise ValueError("shipment_id values must be unique")

    demand_by: dict[tuple[str, str, int], int] = defaultdict(int)
    seen_demand: set[tuple[str, str, int]] = set()
    for row in demand_list:
        demand_key = (row.facility_id, row.medicine_id, row.day)
        if demand_key in seen_demand:
            raise ValueError(f"duplicate daily demand row: {demand_key}")
        seen_demand.add(demand_key)
        if row.day >= horizon_days:
            raise ValueError(f"demand day {row.day} outside simulation horizon")
        demand_by[demand_key] = row.quantity
    safety_by = {(s.facility_id, s.medicine_id): s.quantity for s in safety_list}
    if len(safety_by) != len(safety_list):
        raise ValueError("duplicate safety-stock entry for facility/medicine")

    # State key is (facility, medicine, origin batch ID); transfer preserves identity.
    # Pair-local indexes avoid rescanning every batch for every facility/medicine/day.
    state: dict[tuple[str, str, str], int] = {}
    expiry: dict[tuple[str, str, str], int] = {}
    state_by_pair: dict[tuple[str, str], set[tuple[str, str, str]]] = defaultdict(set)
    keys: set[tuple[str, str]] = set()
    for b in batch_list:
        k = (b.facility_id, b.medicine_id, b.batch_id)
        state[k], expiry[k] = b.quantity, b.expiry_day
        state_by_pair[(b.facility_id, b.medicine_id)].add(k)
        keys.add((b.facility_id, b.medicine_id))
    for a in arrival_list:
        keys.add((a.facility_id, a.medicine_id))
    for d in demand_list: keys.add((d.facility_id, d.medicine_id))
    keys.update(safety_by)
    for sh in shipment_list:
        keys.add((sh.source_facility_id, sh.medicine_id)); keys.add((sh.destination_facility_id, sh.medicine_id))
        known_expiry = lot_expiries.get((sh.medicine_id, sh.batch_id))
        if known_expiry is not None and known_expiry != sh.expiry_day:
            raise ValueError(f"shipment {sh.shipment_id} expiry conflicts with lot identity")

    arrivals_by_day: dict[int, list[Arrival]] = defaultdict(list)
    for a in arrival_list:
        if a.arrival_day < horizon_days: arrivals_by_day[a.arrival_day].append(a)
    dispatch_by_day: dict[int, list[Shipment]] = defaultdict(list)
    receive_by_day: dict[int, list[Shipment]] = defaultdict(list)
    for sh in shipment_list:
        if sh.dispatch_day < horizon_days: dispatch_by_day[sh.dispatch_day].append(sh)
        if sh.arrival_day < horizon_days: receive_by_day[sh.arrival_day].append(sh)

    daily_out: list[DayResult] = []
    batch_out: list[BatchDayResult] = []
    unresolved: list[UnresolvedBatch] = []
    expired_total = 0
    for day in range(horizon_days):
        # Snapshot opening quantities and event counters for today's batch ledger.
        opening = dict(state) if record_ledger else {}
        arr_qty: dict[tuple[str, str, str], int] = defaultdict(int)
        out_qty: dict[tuple[str, str, str], int] = defaultdict(int)
        in_qty: dict[tuple[str, str, str], int] = defaultdict(int)
        expired_qty: dict[tuple[str, str, str], int] = defaultdict(int)
        consumed_qty: dict[tuple[str, str, str], int] = defaultdict(int)

        for a in arrivals_by_day.get(day, []):
            k = (a.facility_id, a.medicine_id, a.arrival_id)
            if k in state: raise ValueError(f"arrival ID collision: {a.arrival_id}")
            state[k], expiry[k] = a.quantity, a.expiry_day
            state_by_pair[(a.facility_id, a.medicine_id)].add(k)
            arr_qty[k] += a.quantity

        # Expiry happens at the start of day, before dispatch and demand.
        for pair_keys in state_by_pair.values():
            for k in tuple(pair_keys):
                if expiry[k] <= day:
                    expired_qty[k] += state[k]; expired_total += state[k]; state[k] = 0

        for sh in dispatch_by_day.get(day, []):
            src = (sh.source_facility_id, sh.medicine_id, sh.batch_id)
            if src not in state or expiry.get(src) != sh.expiry_day:
                raise ValueError(f"shipment {sh.shipment_id} references unavailable batch")
            if state[src] < sh.quantity:
                raise ValueError(f"shipment {sh.shipment_id} exceeds source batch stock")
            state[src] -= sh.quantity; out_qty[src] += sh.quantity

        for sh in receive_by_day.get(day, []):
            dst = (sh.destination_facility_id, sh.medicine_id, sh.batch_id)
            if dst in state and expiry[dst] != sh.expiry_day:
                raise ValueError("transferred batch identity has conflicting expiry")
            state[dst] = state.get(dst, 0) + sh.quantity
            expiry[dst] = sh.expiry_day
            state_by_pair[(sh.destination_facility_id, sh.medicine_id)].add(dst)
            in_qty[dst] += sh.quantity

        # Storage is checked at the declared peak-inventory event: after expiry,
        # committed receipts and transfer receipts, but before consumption.
        if storage_capacity_by_facility is not None:
            for facility, capacity in storage_capacity_by_facility.items():
                occupied = sum(q for (f, _m, _bid), q in state.items() if f == facility)
                if occupied > capacity:
                    raise ValueError(
                        f"storage_capacity_exceeded:{facility}:day={day}:"
                        f"occupied={occupied}:capacity={capacity}"
                    )

        for facility, medicine in sorted(keys):
            req = demand_by.get((facility, medicine, day), 0)
            remaining = req
            pair = (facility, medicine)
            candidates = sorted(state_by_pair.get(pair, ()), key=lambda item: (expiry[item], item[2]))
            for k in candidates:
                if remaining <= 0: break
                used = min(state[k], remaining)
                state[k] -= used; remaining -= used; consumed_qty[k] += used
            on_hand = sum(state[k] for k in state_by_pair.get(pair, ()))
            ss = safety_by.get((facility, medicine), 0)
            daily_out.append(DayResult(day, facility, medicine, req, req-remaining, remaining, on_hand, ss, max(0, ss-on_hand)))

        # Ledger includes any batch with a start, arrival, transfer, expiry or consumption event.
        touched = (set(opening) | set(arr_qty) | set(out_qty) | set(in_qty) | set(expired_qty) | set(consumed_qty)) if record_ledger else ()
        for k in sorted(touched):
            if k[0:2] not in keys: continue
            row = BatchDayResult(day, k[0], k[1], k[2], opening.get(k, 0), arr_qty[k], out_qty[k], in_qty[k], expired_qty[k], consumed_qty[k], state.get(k, 0))
            # Destination receipts are external to this facility's ledger; source outflow is accounted here.
            if row.opening_quantity + row.arrival_quantity + row.shipment_in_quantity != row.expired_quantity + row.consumed_quantity + row.closing_quantity + row.shipment_out_quantity:
                raise AssertionError(f"batch conservation failed for {k} on day {day}")
            batch_out.append(row)

    for k, qty in state.items():
        if qty > 0 and expiry[k] >= horizon_days:
            unresolved.append(UnresolvedBatch(k[0], k[1], k[2], qty, expiry[k]))
    pipeline = tuple(a for a in arrival_list if a.arrival_day >= horizon_days)
    in_transit = tuple(sh for sh in shipment_list if sh.dispatch_day < horizon_days <= sh.arrival_day)
    not_dispatched = tuple(sh for sh in shipment_list if sh.dispatch_day >= horizon_days)
    return SimulationResult(tuple(daily_out), tuple(batch_out),
                            tuple(sorted(unresolved, key=lambda x: (x.facility_id, x.medicine_id, x.expiry_day, x.batch_id))),
                            pipeline, in_transit, not_dispatched, expired_total)


@dataclass(frozen=True, slots=True)
class BatchWasteProjection:
    facility_id: str
    medicine_id: str
    batch_id: str
    expiry_day: int
    expired_quantity: int


def project_expiry_waste(
    batches: Iterable[Batch], future_demand: Iterable[DailyDemand], *,
    arrivals: Iterable[Arrival] = (), safety_stocks: Iterable[SafetyStock] = (),
    shipments: Iterable[Shipment] = (), pad: str | None = None,
) -> tuple[BatchWasteProjection, ...]:
    """Project per-lot expiry waste through each lot's expiry.

    By default every relevant facility/medicine pair must have an explicit demand
    row for every day before that pair's final expiry. ``pad='zero'`` explicitly
    declares that omitted future days have zero demand. Extra demand rows are ignored.
    Lots arriving on/after expiry are reported as expired-on-arrival even if their
    arrival date lies beyond the replay horizon.
    """
    batch_list, arrival_list = list(batches), list(arrivals)
    demand_list, shipment_list = list(future_demand), list(shipments)
    if pad not in (None, "zero"):
        raise ValueError("pad must be None or 'zero'")
    if not batch_list and not arrival_list and not shipment_list:
        return ()

    pair_last: dict[tuple[str, str], int] = {}
    expiry_by_key: dict[tuple[str, str, str], int] = {}
    for b in batch_list:
        if b.quantity:
            pair=(b.facility_id,b.medicine_id); pair_last[pair]=max(pair_last.get(pair,0),b.expiry_day)
        expiry_by_key[(b.facility_id,b.medicine_id,b.batch_id)]=b.expiry_day
    for a in arrival_list:
        if a.quantity and a.arrival_day < a.expiry_day:
            pair=(a.facility_id,a.medicine_id); pair_last[pair]=max(pair_last.get(pair,0),a.expiry_day)
        expiry_by_key[(a.facility_id,a.medicine_id,a.arrival_id)]=a.expiry_day
    for sh in shipment_list:
        if sh.quantity:
            for facility in (sh.source_facility_id,sh.destination_facility_id):
                pair=(facility,sh.medicine_id); pair_last[pair]=max(pair_last.get(pair,0),sh.expiry_day)
        expiry_by_key[(sh.destination_facility_id,sh.medicine_id,sh.batch_id)]=sh.expiry_day

    coverage: dict[tuple[str,str],set[int]]=defaultdict(set)
    demand_by: dict[tuple[str,str,int],int]={}
    for row in demand_list:
        demand_by[(row.facility_id,row.medicine_id,row.day)]=row.quantity
        coverage[(row.facility_id,row.medicine_id)].add(row.day)
    if pad is None:
        for pair,last in sorted(pair_last.items()):
            missing=next((d for d in range(last) if d not in coverage.get(pair,set())),None)
            if missing is not None:
                raise ValueError(f"future_demand does not cover replay day {missing} for {pair}; pass pad='zero' only when zero demand is intended")

    horizon=max(pair_last.values(),default=0)+1
    padded=list(demand_list)
    if pad == "zero":
        for (facility,medicine),last in pair_last.items():
            have=coverage.get((facility,medicine),set())
            padded.extend(DailyDemand(facility,medicine,d,0) for d in range(last) if d not in have)
    # Include only events that can occur within the replay. Expired-late arrivals are
    # accounted separately below rather than silently disappearing beyond horizon.
    replay_arrivals=[a for a in arrival_list if a.arrival_day < horizon]
    replay_shipments=[sh for sh in shipment_list if sh.dispatch_day < horizon]
    result=simulate_fefo(
        batch_list,(d for d in padded if d.day<horizon),horizon_days=horizon,
        arrivals=replay_arrivals,safety_stocks=safety_stocks,shipments=replay_shipments,
        record_ledger=True,
    )
    expired_by_key: dict[tuple[str,str,str],int]=defaultdict(int)
    for row in result.batch_daily:
        expired_by_key[(row.facility_id,row.medicine_id,row.batch_id)]+=row.expired_quantity
    # Any committed lot that arrives on or after its expiry is unusable in full.
    for a in arrival_list:
        # Arrivals inside the replay have already been counted by FEFO. Only
        # out-of-horizon expired-on-arrival lots need a separate projection row.
        if a.arrival_day >= horizon and a.arrival_day >= a.expiry_day:
            expired_by_key[(a.facility_id,a.medicine_id,a.arrival_id)] += a.quantity
    return tuple(
        BatchWasteProjection(f,m,bid,expiry_by_key[(f,m,bid)],qty)
        for (f,m,bid),qty in sorted(expired_by_key.items()) if qty>0
    )
