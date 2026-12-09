"""Static plan validation; FEFO remains the execution authority."""
from __future__ import annotations
from typing import Iterable, Mapping
from .models import Batch
from .domain import (Plan, FacilitySpec, RouteSpec, MedicineSpec, SupplierSpec, ValidationIssue, LotKey, Pair, _identifier, _integer, _money)

def _transfer_issues(plan: Plan, facilities: Mapping[str, FacilitySpec],
                     routes: Mapping[Pair, RouteSpec], medicines: Mapping[str, MedicineSpec],
                     stock: Mapping[LotKey, int], expiries: Mapping[LotKey, int],
                     horizon: int) -> list[ValidationIssue]:
    issues: list[ValidationIssue] = []
    dispatched: dict[LotKey, int] = {}
    route_day: dict[tuple[str, str, int], int] = {}
    for t in plan.transfers:
        if not all(_identifier(value) for value in (t.shipment_id, t.batch_id, t.medicine_id,
                                                     t.source_facility_id, t.destination_facility_id)):
            issues.append(ValidationIssue('invalid_transfer_identifier', 'transfer identifiers must be non-empty strings'))
            continue
        route = routes.get((t.source_facility_id, t.destination_facility_id))
        medicine = medicines.get(t.medicine_id)
        if route is None:
            issues.append(ValidationIssue('unknown_route', t.shipment_id))
            continue
        if medicine is None or t.source_facility_id not in facilities or t.destination_facility_id not in facilities:
            issues.append(ValidationIssue('unknown_entity', t.shipment_id))
            continue
        if (not all(_integer(x) for x in (t.quantity, t.dispatch_day, t.transit_days))
                or t.quantity <= 0 or not 0 <= t.dispatch_day < horizon
                or t.transit_days != route.transit_days):
            issues.append(ValidationIssue('invalid_transfer', t.shipment_id))
            continue
        key = (t.source_facility_id, t.medicine_id, t.batch_id)
        if key not in expiries or not _integer(t.expiry_day) or t.expiry_day != expiries[key]:
            issues.append(ValidationIssue('unknown_lot', t.shipment_id))
            continue
        if t.dispatch_day + route.transit_days + medicine.min_shelf_life_on_receipt > t.expiry_day:
            issues.append(ValidationIssue('insufficient_remaining_life', t.shipment_id))
        if medicine.cold_chain_required and (not route.cold_chain_available
                                              or not facilities[t.destination_facility_id].cold_chain_capable
                                              or not facilities[t.source_facility_id].cold_chain_capable):
            issues.append(ValidationIssue('cold_chain', t.shipment_id))
        dispatched[key] = dispatched.get(key, 0) + t.quantity
        rd = (t.source_facility_id, t.destination_facility_id, t.dispatch_day)
        route_day[rd] = route_day.get(rd, 0) + t.quantity
    for key, quantity in dispatched.items():
        if quantity > stock.get(key, 0):
            issues.append(ValidationIssue('over_dispatch', str(key)))
    for (source, destination, day), quantity in route_day.items():
        if quantity > routes[(source, destination)].max_daily_units:
            issues.append(ValidationIssue('route_capacity', f'{source}->{destination} day {day}'))
    return issues


def _order_issues(plan: Plan, facilities: Mapping[str, FacilitySpec],
                  medicines: Mapping[str, MedicineSpec], suppliers: Mapping[str, SupplierSpec],
                  horizon: int, budget: float) -> list[ValidationIssue]:
    issues: list[ValidationIssue] = []
    supplier_day: dict[tuple[str, int], int] = {}
    spend = 0.0
    for order in plan.orders:
        if not all(_identifier(value) for value in (order.order_id, order.supplier_id,
                                                     order.facility_id, order.medicine_id)):
            issues.append(ValidationIssue('invalid_order_identifier', 'order identifiers must be non-empty strings'))
            continue
        supplier = suppliers.get(order.supplier_id)
        medicine = medicines.get(order.medicine_id)
        if supplier is None or medicine is None or order.facility_id not in facilities:
            issues.append(ValidationIssue('unknown_order_entity', order.order_id))
            continue
        if (not all(_integer(x) for x in (order.quantity, order.order_day, order.arrival_day, order.expiry_day))
                or order.quantity <= 0 or not 0 <= order.order_day < horizon
                or order.arrival_day != order.order_day + supplier.lead_time_days):
            issues.append(ValidationIssue('invalid_order', order.order_id))
            continue
        if order.medicine_id not in supplier.medicine_ids:
            issues.append(ValidationIssue('supplier_assortment', order.order_id))
        if order.quantity < supplier.minimum_order_quantity or order.quantity % supplier.pack_size:
            issues.append(ValidationIssue('supplier_moq_pack', order.order_id))
        if order.arrival_day + medicine.min_shelf_life_on_receipt > order.expiry_day:
            issues.append(ValidationIssue('order_shelf_life', order.order_id))
        if medicine.cold_chain_required and (not supplier.cold_chain_capable or not facilities[order.facility_id].cold_chain_capable):
            issues.append(ValidationIssue('order_cold_chain', order.order_id))
        finite_price = _money(order.unit_cost)
        if not finite_price or abs(order.unit_cost - supplier.unit_cost) > 1e-9:
            issues.append(ValidationIssue('supplier_price', order.order_id))
        sd = (order.supplier_id, order.order_day)
        supplier_day[sd] = supplier_day.get(sd, 0) + order.quantity
        # Invalid nonfinite prices must not poison the aggregate budget comparison.
        if finite_price:
            spend += order.quantity * order.unit_cost
    for (sid, day), quantity in supplier_day.items():
        if quantity > suppliers[sid].daily_capacity:
            issues.append(ValidationIssue('supplier_capacity', f'{sid}/{day}'))
    if spend > budget:
        issues.append(ValidationIssue('budget', f'{spend:.2f}>{budget:.2f}'))
    return issues


def validate_plan(plan: Plan, *, batches: Iterable[Batch], facilities: Iterable[FacilitySpec],
                  routes: Iterable[RouteSpec], medicines: Iterable[MedicineSpec],
                  suppliers: Iterable[SupplierSpec], horizon_days: int,
                  budget: float = float('inf')) -> tuple[ValidationIssue, ...]:
    """Check static IDs, eligibility, inventory, capacity, MOQ, pack and budget."""
    fs = {x.facility_id: x for x in facilities}
    rs = {(x.source_facility_id, x.destination_facility_id): x for x in routes}
    ms = {x.medicine_id: x for x in medicines}
    ss = {x.supplier_id: x for x in suppliers}
    stock: dict[LotKey, int] = {}
    expiries: dict[LotKey, int] = {}
    for batch in batches:
        key = (batch.facility_id, batch.medicine_id, batch.batch_id)
        stock[key] = batch.quantity
        # Preserve the original first-match expiry lookup; FEFO rejects duplicate
        # source lots separately, so duplicates cannot produce an executable plan.
        expiries.setdefault(key, batch.expiry_day)
    issues = []
    if not _integer(horizon_days) or horizon_days < 0:
        issues.append(ValidationIssue('invalid_horizon', 'horizon must be a non-negative integer'))
        return tuple(issues)
    # Infinity is a documented internal unbounded-budget sentinel; public API
    # budgets must be finite. Reject all other malformed budget values.
    if budget != float('inf') and not _money(budget):
        issues.append(ValidationIssue('invalid_budget', 'budget must be non-negative or positive infinity'))
        return tuple(issues)
    transfer_ids = [t.shipment_id for t in plan.transfers if _identifier(t.shipment_id)]
    order_ids = [o.order_id for o in plan.orders if _identifier(o.order_id)]
    if len(transfer_ids) != len(set(transfer_ids)):
        issues.append(ValidationIssue('duplicate_transfer_id', 'shipment IDs must be unique'))
    if len(order_ids) != len(set(order_ids)):
        issues.append(ValidationIssue('duplicate_order_id', 'order IDs must be unique'))
    issues.extend(_transfer_issues(plan, fs, rs, ms, stock, expiries, horizon_days))
    issues.extend(_order_issues(plan, fs, ms, ss, horizon_days, budget))
    return tuple(issues)
