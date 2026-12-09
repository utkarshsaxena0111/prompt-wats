"""Sparse day-indexed inventory-flow MILP.

The constraint functions build the submitted formulation in its original row and
column order. Model assembly, decision decoding and independent FEFO replay are
separate concerns. Only original lots can be transferred (no transshipment).
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from math import ceil
from typing import Mapping, NamedTuple, Sequence

import numpy as np
from scipy.optimize import Bounds, LinearConstraint, milp
from scipy.sparse import coo_matrix

from .domain import (
    FacilitySpec,
    MedicineSpec,
    Plan,
    ProcurementOrder,
    RouteSpec,
    SupplierSpec,
    TransferAction,
)
from .fefo import simulate_fefo
from .forecasting import ForecastResult
from .generator import SyntheticScenario
from .models import Batch, DailyDemand
from .planning import scenario_specs

Pair = tuple[str, str]
PairDay = tuple[str, str, int]
# FEFO permits the same batch label for different medicines. A kind discriminator
# also prevents a real lot from colliding with an internal purchase-cohort label.
LotKey = tuple[str, str, str]  # kind, medicine, label
LotDay = tuple[LotKey, str, int]
Forecasts = Mapping[Pair, ForecastResult]


class _PurchaseOption(NamedTuple):
    facility: str
    medicine: str
    supplier: SupplierSpec
    day: int
    arrival: int
    min_packs: int
    max_packs: int


class _TransferOption(NamedTuple):
    batch: Batch
    route: RouteSpec
    day: int
    arrival: int


def _batch_key(batch: Batch) -> LotKey:
    return ('initial', batch.medicine_id, batch.batch_id)


@dataclass(frozen=True, slots=True)
class _Lot:
    key: LotKey
    origin: str
    quantity: int
    max_quantity: int
    arrival: int
    expiry: int
    purchase_option: int | None = None

    @property
    def kind(self) -> str:
        return self.key[0]

    @property
    def medicine(self) -> str:
        return self.key[1]

    @property
    def label(self) -> str:
        return self.key[2]


@dataclass(slots=True)
class _SparseModel:
    """Append-only rows and columns; no optimization policy or hidden globals."""

    names: list[tuple] = field(default_factory=list)
    lower: list[float] = field(default_factory=list)
    upper: list[float] = field(default_factory=list)
    integrality: list[int] = field(default_factory=list)
    costs: list[float] = field(default_factory=list)
    rows: list[int] = field(default_factory=list)
    columns: list[int] = field(default_factory=list)
    values: list[float] = field(default_factory=list)
    row_lower: list[float] = field(default_factory=list)
    row_upper: list[float] = field(default_factory=list)

    def variable(self, name: tuple, *, lo: float = 0, hi: float = np.inf,
                 integer: bool = True, obj: float = 0.0) -> int:
        index = len(self.names)
        self.names.append(name)
        self.lower.append(lo)
        self.upper.append(hi)
        self.integrality.append(int(integer))
        self.costs.append(float(obj))
        return index

    def constraint(self, coefficients: Mapping[int, float], *,
                   lo: float = -np.inf, hi: float = np.inf) -> None:
        row = len(self.row_lower)
        for column, value in coefficients.items():
            if value:
                self.rows.append(row)
                self.columns.append(column)
                self.values.append(float(value))
        self.row_lower.append(lo)
        self.row_upper.append(hi)

    def solve(self, time_limit: float):
        matrix = coo_matrix(
            (self.values, (self.rows, self.columns)),
            shape=(len(self.row_lower), len(self.names)),
        ).tocsr()
        return milp(
            np.asarray(self.costs),
            integrality=np.asarray(self.integrality),
            bounds=Bounds(np.asarray(self.lower), np.asarray(self.upper)),
            constraints=LinearConstraint(
                matrix, np.asarray(self.row_lower), np.asarray(self.row_upper),
            ),
            options={'time_limit': max(.1, float(time_limit))},
        )


@dataclass(slots=True)
class _Indices:
    inventory: dict[LotDay, int] = field(default_factory=dict)
    consumption: dict[LotDay, int] = field(default_factory=dict)
    unmet: dict[PairDay, int] = field(default_factory=dict)
    shortfall: dict[PairDay, int] = field(default_factory=dict)
    transfer: dict[int, int] = field(default_factory=dict)
    order_packs: dict[int, int] = field(default_factory=dict)
    order_active: dict[int, int] = field(default_factory=dict)
    route_active: dict[PairDay, int] = field(default_factory=dict)


@dataclass(slots=True)
class _TransferIndex:
    """Ordered option indexes to avoid rescanning all transfer options per row."""

    by_lot: dict[LotKey, list[tuple[int, _TransferOption]]] = field(default_factory=lambda: defaultdict(list))
    by_pair: dict[Pair, list[tuple[int, _TransferOption]]] = field(default_factory=lambda: defaultdict(list))
    by_route_day: dict[PairDay, list[tuple[int, _TransferOption]]] = field(default_factory=lambda: defaultdict(list))

    @classmethod
    def build(cls, options: Sequence[_TransferOption]) -> _TransferIndex:
        result = cls()
        for j, option in enumerate(options):
            b, r, day, _ = option
            entry = (j, option)
            result.by_lot[_batch_key(b)].append(entry)
            result.by_pair[(b.facility_id, b.medicine_id)].append(entry)
            result.by_route_day[(r.source_facility_id, r.destination_facility_id, day)].append(entry)
        return result


def _initial_lots(s: SyntheticScenario) -> list[_Lot]:
    lots = [_Lot(_batch_key(b), b.facility_id, b.quantity, b.quantity, 0, b.expiry_day)
            for b in s.batches]
    lots.extend(_Lot(('committed', a.medicine_id, a.arrival_id), a.facility_id,
                     a.quantity, a.quantity, a.arrival_day, a.expiry_day)
                for a in s.arrivals)
    return lots


def _purchase_options(s: SyntheticScenario, forecasts: Forecasts,
                      suppliers: Sequence[SupplierSpec], medicines: Mapping[str, MedicineSpec],
                      facilities: Mapping[str, FacilitySpec]) -> list[_PurchaseOption]:
    # Forecast-only replay prunes orders that cannot help any forecast shortage.
    H = s.horizon_days
    forecast_rows = [DailyDemand(f, m, t, max(0, int(ceil(forecasts[(f, m)].values[t]))))
                     for f in s.facilities for m in s.medicines for t in range(H)]
    baseline = simulate_fefo(s.batches, forecast_rows, horizon_days=H, arrivals=s.arrivals,
                             safety_stocks=s.safety_stocks, record_ledger=False)
    last_need: dict[Pair, int] = {}
    for row in baseline.daily:
        if row.unmet > 0 or row.safety_stock_shortfall > 0:
            pair = (row.facility_id, row.medicine_id)
            last_need[pair] = max(last_need.get(pair, -1), row.day)
    options = []
    for f in s.facilities:
        for m in s.medicines:
            med = medicines[m]
            for sup in suppliers:
                if m not in sup.medicine_ids:
                    continue
                if med.cold_chain_required and (not sup.cold_chain_capable or not facilities[f].cold_chain_capable):
                    continue
                for day in range(H):
                    arrival = day + sup.lead_time_days
                    if arrival >= H or med.shelf_life_days <= med.min_shelf_life_on_receipt:
                        continue
                    if arrival > last_need.get((f, m), -1):
                        continue
                    min_packs = ceil(sup.minimum_order_quantity / sup.pack_size)
                    max_packs = sup.daily_capacity // sup.pack_size
                    if max_packs >= min_packs:
                        options.append(_PurchaseOption(f, m, sup, day, arrival, min_packs, max_packs))
    return options


def _transfer_options(s: SyntheticScenario, routes: Sequence[RouteSpec],
                      medicines: Mapping[str, MedicineSpec], facilities: Mapping[str, FacilitySpec],
                      banned_arcs: frozenset) -> list[_TransferOption]:
    options = []
    for b in s.batches:
        if b.quantity <= 0:
            continue
        med = medicines[b.medicine_id]
        for r in routes:
            if r.source_facility_id != b.facility_id:
                continue
            arc = (r.source_facility_id, r.destination_facility_id, b.medicine_id)
            if arc in banned_arcs or (*arc, b.batch_id) in banned_arcs:
                continue
            if med.cold_chain_required and (not r.cold_chain_available
                                            or not facilities[r.destination_facility_id].cold_chain_capable
                                            or not facilities[r.source_facility_id].cold_chain_capable):
                continue
            for day in range(s.horizon_days):
                arrival = day + r.transit_days
                if arrival >= s.horizon_days or b.expiry_day - arrival < med.min_shelf_life_on_receipt:
                    continue
                options.append(_TransferOption(b, r, day, arrival))
    return options


def _add_lot_states(model: _SparseModel, ix: _Indices, lot: _Lot, facility: str,
                    start: int, horizon: int) -> None:
    for day in range(start, min(horizon, lot.expiry)):
        key = (lot.key, facility, day)
        ix.inventory[key] = model.variable(('I', *key), hi=lot.max_quantity, obj=0.0001)
        ix.consumption[key] = model.variable(('C', *key), hi=lot.max_quantity,
                                             obj=0.00001 * (1 + lot.expiry))


def _build_variables(model: _SparseModel, ix: _Indices, s: SyntheticScenario,
                     forecasts: Forecasts, medicines: Mapping[str, MedicineSpec],
                     route_map: Mapping[Pair, RouteSpec], safety: Mapping[Pair, int],
                     purchases: Sequence[_PurchaseOption], transfers: Sequence[_TransferOption],
                     transfer_index: _TransferIndex) -> tuple[list[_Lot], dict[LotKey, list[str]]]:
    H = s.horizon_days
    lots = _initial_lots(s)
    lot_locations: dict[LotKey, list[str]] = {}
    for lot in lots:
        starts = {lot.origin: 0}
        if lot.kind == 'initial':
            for _, option in transfer_index.by_lot.get(lot.key, ()):
                destination = option.route.destination_facility_id
                starts[destination] = min(starts.get(destination, H), option.arrival)
        lot_locations[lot.key] = sorted(starts)
        for f in lot_locations[lot.key]:
            _add_lot_states(model, ix, lot, f, starts[f], H)
    # Each purchase cohort is an independent lot. State variables precede its
    # pack-count and activation variables, preserving submitted column order.
    for j, (f, m, sup, day, arrival, min_packs, max_packs) in enumerate(purchases):
        lot = _Lot(('purchase', m, f'__POLOT_{j}'), f, 0, max_packs * sup.pack_size,
                   arrival, arrival + medicines[m].shelf_life_days, j)
        lots.append(lot)
        lot_locations[lot.key] = [f]
        _add_lot_states(model, ix, lot, f, arrival, H)
        ix.order_packs[j] = model.variable(('P', j), hi=max_packs, obj=sup.unit_cost * sup.pack_size)
        ix.order_active[j] = model.variable(('Y', j), hi=1, obj=1.0)
    for f in s.facilities:
        for m in s.medicines:
            for day in range(H):
                key = (f, m, day)
                demand = max(0, int(ceil(forecasts[(f, m)].values[day])))
                ix.unmet[key] = model.variable(('U', *key), hi=demand,
                                                obj=medicines[m].clinical_penalty_per_unit or 150.0)
                ix.shortfall[key] = model.variable(('S', *key), hi=safety.get((f, m), 0), obj=5.0)
    for j, (b, r, day, arrival) in enumerate(transfers):
        ix.transfer[j] = model.variable(('X', j), hi=min(b.quantity, r.max_daily_units),
                                         obj=r.transport_cost_per_unit + 0.01 * r.transit_days)
    for src, dst in sorted(route_map):
        for day in range(H):
            key = (src, dst, day)
            if key in transfer_index.by_route_day:
                ix.route_active[key] = model.variable(('ROUTE', *key), hi=1,
                                                        obj=route_map[(src, dst)].fixed_dispatch_cost)
    return lots, lot_locations


def _procurement_constraints(model: _SparseModel, ix: _Indices,
                             purchases: Sequence[_PurchaseOption], suppliers: Sequence[SupplierSpec],
                             horizon: int, budget: float) -> None:
    for j, option in enumerate(purchases):
        p, y = ix.order_packs[j], ix.order_active[j]
        model.constraint({p: 1, y: -option.max_packs}, hi=0)
        model.constraint({p: -1, y: option.min_packs}, hi=0)
    daily: dict[tuple[str, int], dict[int, float]] = defaultdict(dict)
    for j, option in enumerate(purchases):
        daily[(option.supplier.supplier_id, option.day)][ix.order_packs[j]] = option.supplier.pack_size
    for supplier in suppliers:
        for day in range(horizon):
            coefficients = daily.get((supplier.supplier_id, day))
            if coefficients:
                model.constraint(coefficients, hi=supplier.daily_capacity)
    if np.isfinite(budget):
        model.constraint({ix.order_packs[j]: o.supplier.pack_size * o.supplier.unit_cost
                          for j, o in enumerate(purchases)}, hi=budget)


def _flow_constraints(model: _SparseModel, ix: _Indices, lots: Sequence[_Lot],
                      lot_locations: Mapping[LotKey, list[str]], horizon: int,
                      purchases: Sequence[_PurchaseOption], transfers: _TransferIndex) -> None:
    """Lot balance after receipts, dispatch and consumption at every site/day."""
    for lot in lots:
        for f in lot_locations[lot.key]:
            for day in range(horizon):
                key = (lot.key, f, day)
                inventory = ix.inventory.get(key)
                if inventory is None:
                    continue
                coefficients = {inventory: 1, ix.consumption[key]: 1}
                previous = ix.inventory.get((lot.key, f, day - 1))
                if previous is not None:
                    coefficients[previous] = -1
                rhs = 0
                if f == lot.origin and day == lot.arrival:
                    if lot.kind in ('initial', 'committed'):
                        rhs = lot.quantity
                    elif lot.purchase_option is not None:
                        j = lot.purchase_option
                        coefficients[ix.order_packs[j]] = -purchases[j].supplier.pack_size
                for j, (_, route, dispatch, arrival) in transfers.by_lot.get(lot.key, ()):
                    if f == route.source_facility_id and day == dispatch:
                        column = ix.transfer[j]
                        coefficients[column] = coefficients.get(column, 0) + 1
                    if f == route.destination_facility_id and day == arrival:
                        column = ix.transfer[j]
                        coefficients[column] = coefficients.get(column, 0) - 1
                model.constraint(coefficients, lo=rhs, hi=rhs)


def _lots_by_medicine(lots: Sequence[_Lot]) -> dict[str, list[_Lot]]:
    grouped: dict[str, list[_Lot]] = defaultdict(list)
    for lot in lots:
        grouped[lot.medicine].append(lot)
    return grouped


def _demand_constraints(model: _SparseModel, ix: _Indices, s: SyntheticScenario,
                        lots_by_medicine: Mapping[str, list[_Lot]], forecasts: Forecasts) -> None:
    for f in s.facilities:
        for m in s.medicines:
            for day in range(s.horizon_days):
                coefficients = {ix.unmet[(f, m, day)]: 1}
                for lot in lots_by_medicine.get(m, ()):
                    consumption = ix.consumption.get((lot.key, f, day))
                    if consumption is not None:
                        coefficients[consumption] = 1
                demand = max(0, int(ceil(forecasts[(f, m)].values[day])))
                model.constraint(coefficients, lo=demand, hi=demand)


def _fefo_constraints(model: _SparseModel, ix: _Indices, s: SyntheticScenario,
                      lots_by_medicine: Mapping[str, list[_Lot]]) -> None:
    """A later lot can be consumed only when earlier lots have no closing stock."""
    for f in s.facilities:
        for m in s.medicines:
            for day in range(s.horizon_days):
                active = []
                for lot in lots_by_medicine.get(m, ()):
                    key = (lot.key, f, day)
                    inventory, consumption = ix.inventory.get(key), ix.consumption.get(key)
                    if inventory is not None and consumption is not None:
                        active.append((lot, inventory, consumption))
                active.sort(key=lambda item: (item[0].expiry, item[0].label))
                earlier_inventory: dict[int, float] = {}
                earlier_capacity = 0
                for lot, inventory, consumption in active:
                    if earlier_inventory:
                        z = model.variable(('FEFO', f, m, day, lot.key), hi=1, obj=0.0)
                        model.constraint({consumption: 1, z: -lot.max_quantity}, hi=0)
                        row = dict(earlier_inventory)
                        row[z] = earlier_capacity
                        model.constraint(row, hi=earlier_capacity)
                    earlier_inventory[inventory] = 1
                    earlier_capacity += lot.max_quantity


def _releasable_supply(s: SyntheticScenario, stress: Sequence[DailyDemand]) -> dict[LotKey, list[int]]:
    """Stress-replay stock net of all remaining consumption, before safety reserve."""
    baseline = simulate_fefo(s.batches, stress, horizon_days=s.horizon_days, arrivals=s.arrivals,
                             safety_stocks=s.safety_stocks, record_ledger=True)
    ledger = defaultdict(dict)
    for row in baseline.batch_daily:
        ledger[(row.facility_id, row.medicine_id, row.batch_id)][row.day] = row
    available = {}
    for b in s.batches:
        rows = ledger.get((b.facility_id, b.medicine_id, b.batch_id), {})
        future_use = 0
        caps = [0] * s.horizon_days
        for day in reversed(range(s.horizon_days)):
            row = rows.get(day)
            if row is not None:
                future_use += row.consumed_quantity
                current = row.opening_quantity + row.arrival_quantity - row.expired_quantity
                caps[day] = max(0, current - future_use)
        available[_batch_key(b)] = caps
    return available


def _donor_constraints(model: _SparseModel, ix: _Indices, s: SyntheticScenario,
                       forecasts: Forecasts, stress_demands: Sequence[DailyDemand] | None,
                       safety: Mapping[Pair, int], transfers: _TransferIndex) -> None:
    """Preserve each original stress-path prefix and latest-expiring safety reserve."""
    from .planning import build_stress_demands

    H = s.horizon_days
    stress = stress_demands if stress_demands is not None else build_stress_demands(s, forecasts, paths=200, seed=s.seed)
    available = _releasable_supply(s, stress)
    by_donor: dict[Pair, list[Batch]] = defaultdict(list)
    for b in s.batches:
        by_donor[(b.facility_id, b.medicine_id)].append(b)
    reserve = {}
    for pair, batches in by_donor.items():
        remaining = safety.get(pair, 0)
        for b in sorted(batches, key=lambda item: (item.expiry_day, item.batch_id), reverse=True):
            quantity = min(b.quantity, remaining)
            reserve[_batch_key(b)] = quantity
            remaining -= quantity
    for b in s.batches:
        key = _batch_key(b)
        options = transfers.by_lot.get(key, ())
        for day in range(H):
            cap = max(0, available[key][day] - reserve.get(key, 0))
            coefficients = {ix.transfer[j]: 1 for j, o in options if o.day <= day}
            if coefficients:
                model.constraint(coefficients, hi=cap)
    for f in s.facilities:
        for m in s.medicines:
            pair = (f, m)
            source_lots = by_donor.get(pair, ())
            if not source_lots:
                continue
            options = transfers.by_pair.get(pair, ())
            for day in range(H):
                releasable = sum(available[_batch_key(b)][day] for b in source_lots)
                cap = max(0, releasable - safety.get(pair, 0))
                coefficients = {ix.transfer[j]: 1 for j, o in options if o.day <= day}
                if coefficients:
                    model.constraint(coefficients, hi=cap)


def _dispatch_constraints(model: _SparseModel, ix: _Indices, s: SyntheticScenario,
                          transfers: _TransferIndex, route_map: Mapping[Pair, RouteSpec]) -> None:
    for b in s.batches:
        for day in range(s.horizon_days):
            coefficients = {ix.transfer[j]: 1 for j, o in transfers.by_lot.get(_batch_key(b), ()) if o.day <= day}
            if coefficients:
                model.constraint(coefficients, hi=b.quantity)
    for key, activation in ix.route_active.items():
        src, dst, _ = key
        coefficients = {ix.transfer[j]: 1 for j, _ in transfers.by_route_day[key]}
        coefficients[activation] = -route_map[(src, dst)].max_daily_units
        model.constraint(coefficients, hi=0)


def _storage_constraints(model: _SparseModel, ix: _Indices, s: SyntheticScenario,
                         facilities: Mapping[str, FacilitySpec], lots: Sequence[_Lot]) -> None:
    # I + C is peak stock after receipts/dispatch, before consumption.
    for f in s.facilities:
        for day in range(s.horizon_days):
            coefficients = {}
            for lot in lots:
                key = (lot.key, f, day)
                inventory, consumption = ix.inventory.get(key), ix.consumption.get(key)
                if inventory is not None:
                    coefficients[inventory] = 1
                if consumption is not None:
                    coefficients[consumption] = 1
            if coefficients:
                model.constraint(coefficients, hi=facilities[f].storage_capacity)


def _safety_constraints(model: _SparseModel, ix: _Indices, s: SyntheticScenario,
                        safety: Mapping[Pair, int], lots_by_medicine: Mapping[str, list[_Lot]]) -> None:
    for f in s.facilities:
        for m in s.medicines:
            target = safety.get((f, m), 0)
            if not target:
                continue
            for day in range(s.horizon_days):
                coefficients = {ix.shortfall[(f, m, day)]: 1}
                for lot in lots_by_medicine.get(m, ()):
                    inventory = ix.inventory.get((lot.key, f, day))
                    if inventory is not None:
                        coefficients[inventory] = coefficients.get(inventory, 0) + 1
                model.constraint(coefficients, lo=target)


def _decode_solution(result, ix: _Indices, transfers: Sequence[_TransferOption],
                     purchases: Sequence[_PurchaseOption], medicines: Mapping[str, MedicineSpec]) -> Plan:
    if result.x is None:
        return Plan(status='multiperiod_no_incumbent', warnings=(f'No feasible incumbent (solver status {result.status})',))
    actions = []
    orders = []
    sequence = 0
    for j, (b, r, day, arrival) in enumerate(transfers):
        quantity = int(round(result.x[ix.transfer[j]]))
        if quantity > 0:
            sequence += 1
            actions.append(TransferAction(f'MP-TR-{sequence:05d}', b.batch_id, b.medicine_id,
                                          r.source_facility_id, r.destination_facility_id, quantity,
                                          day, r.transit_days, b.expiry_day))
    for j, (f, m, supplier, day, arrival, min_packs, max_packs) in enumerate(purchases):
        packs = int(round(result.x[ix.order_packs[j]]))
        if packs > 0 and result.x[ix.order_active[j]] > .5:
            sequence += 1
            orders.append(ProcurementOrder(f'MP-PO-{sequence:05d}', supplier.supplier_id, f, m,
                                           packs * supplier.pack_size, day, arrival,
                                           arrival + medicines[m].shelf_life_days, supplier.unit_cost))
    status = 'multiperiod_optimal' if result.success else 'multiperiod_incumbent'
    warnings = () if result.success else ('Feasible incumbent returned before optimality; FEFO replay and donor certification required',)
    return Plan(tuple(actions), tuple(orders), status, float(result.fun) if result.fun is not None else None, warnings)


def plan_multiperiod(s: SyntheticScenario, forecasts: Forecasts, *, budget: float = float('inf'),
                     time_limit: float = 5.0, banned_arcs: frozenset = frozenset(),
                     stress_demands: Sequence[DailyDemand] | None = None) -> Plan:
    """Build and solve the sparse model; the service independently certifies plans."""
    meds, facilities, routes, suppliers = scenario_specs(s)
    med = {x.medicine_id: x for x in meds}
    fac = {x.facility_id: x for x in facilities}
    route_map = {(x.source_facility_id, x.destination_facility_id): x for x in routes}
    safety = {(x.facility_id, x.medicine_id): x.quantity for x in s.safety_stocks}
    purchases = _purchase_options(s, forecasts, suppliers, med, fac)
    transfers = _transfer_options(s, routes, med, fac, banned_arcs)
    transfer_index = _TransferIndex.build(transfers)
    model, ix = _SparseModel(), _Indices()
    lots, locations = _build_variables(model, ix, s, forecasts, med, route_map, safety,
                                       purchases, transfers, transfer_index)
    if not model.names:
        return Plan(status='multiperiod_optimal')
    grouped = _lots_by_medicine(lots)
    _procurement_constraints(model, ix, purchases, suppliers, s.horizon_days, budget)
    _flow_constraints(model, ix, lots, locations, s.horizon_days, purchases, transfer_index)
    _demand_constraints(model, ix, s, grouped, forecasts)
    _fefo_constraints(model, ix, s, grouped)
    _donor_constraints(model, ix, s, forecasts, stress_demands, safety, transfer_index)
    _dispatch_constraints(model, ix, s, transfer_index, route_map)
    _storage_constraints(model, ix, s, fac, lots)
    _safety_constraints(model, ix, s, safety, grouped)
    try:
        result = model.solve(time_limit)
    except Exception as exc:
        # A solver error is an explicit unusable candidate, never a successful plan.
        return Plan(status='multiperiod_solver_error', warnings=(f'{type(exc).__name__}: {exc}',))
    return _decode_solution(result, ix, transfers, purchases, med)
