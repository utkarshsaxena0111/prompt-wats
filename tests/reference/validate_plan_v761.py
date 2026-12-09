# FROZEN COPY of the submitted v7.6.1 validate_plan(), kept ONLY as an equivalence oracle for tests. Do not edit.
from __future__ import annotations
from typing import Iterable
from medsupply.domain import Plan, ValidationIssue, FacilitySpec, RouteSpec, MedicineSpec, SupplierSpec


def validate_plan(plan: Plan, *, batches, facilities: Iterable[FacilitySpec], routes: Iterable[RouteSpec], medicines: Iterable[MedicineSpec], suppliers: Iterable[SupplierSpec], horizon_days: int, budget: float=float('inf')) -> tuple[ValidationIssue, ...]:
    fs={x.facility_id:x for x in facilities}; rs={(x.source_facility_id,x.destination_facility_id):x for x in routes}; ms={x.medicine_id:x for x in medicines}; ss={x.supplier_id:x for x in suppliers}
    batch_list=list(batches)
    stock={(b.facility_id,b.medicine_id,b.batch_id):b.quantity for b in batch_list}; out={}; route_day={}; supplier_day={}; spend=0.0; issues=[]
    transfer_ids=[t.shipment_id for t in plan.transfers]; order_ids=[o.order_id for o in plan.orders]
    if len(transfer_ids)!=len(set(transfer_ids)): issues.append(ValidationIssue('duplicate_transfer_id','shipment IDs must be unique'))
    if len(order_ids)!=len(set(order_ids)): issues.append(ValidationIssue('duplicate_order_id','order IDs must be unique'))
    for t in plan.transfers:
        r=rs.get((t.source_facility_id,t.destination_facility_id)); m=ms.get(t.medicine_id)
        if r is None: issues.append(ValidationIssue('unknown_route',t.shipment_id)); continue
        if m is None or t.source_facility_id not in fs or t.destination_facility_id not in fs: issues.append(ValidationIssue('unknown_entity',t.shipment_id)); continue
        if t.quantity <= 0 or t.dispatch_day < 0 or t.dispatch_day >= horizon_days or t.transit_days != r.transit_days: issues.append(ValidationIssue('invalid_transfer',t.shipment_id)); continue
        if t.expiry_day != next((b.expiry_day for b in batch_list if b.batch_id==t.batch_id and b.medicine_id==t.medicine_id and b.facility_id==t.source_facility_id),-1): issues.append(ValidationIssue('unknown_lot',t.shipment_id)); continue
        if t.dispatch_day+r.transit_days+ m.min_shelf_life_on_receipt > t.expiry_day: issues.append(ValidationIssue('insufficient_remaining_life',t.shipment_id))
        if m.cold_chain_required and (not r.cold_chain_available or not fs[t.destination_facility_id].cold_chain_capable or not fs[t.source_facility_id].cold_chain_capable): issues.append(ValidationIssue('cold_chain',t.shipment_id))
        key=(t.source_facility_id,t.medicine_id,t.batch_id); out[key]=out.get(key,0)+t.quantity
        rd=(t.source_facility_id,t.destination_facility_id,t.dispatch_day); route_day[rd]=route_day.get(rd,0)+t.quantity
    for key,q in out.items():
        if q>stock.get(key,0): issues.append(ValidationIssue('over_dispatch',str(key)))
    for (a,b,d),q in route_day.items():
        if q>rs[(a,b)].max_daily_units: issues.append(ValidationIssue('route_capacity',f'{a}->{b} day {d}'))
    for o in plan.orders:
        s=ss.get(o.supplier_id); m=ms.get(o.medicine_id)
        if s is None or m is None or o.facility_id not in fs: issues.append(ValidationIssue('unknown_order_entity',o.order_id)); continue
        if o.quantity<=0 or o.order_day<0 or o.order_day>=horizon_days or o.arrival_day!=o.order_day+s.lead_time_days: issues.append(ValidationIssue('invalid_order',o.order_id)); continue
        if o.medicine_id not in s.medicine_ids: issues.append(ValidationIssue('supplier_assortment',o.order_id))
        if o.quantity < s.minimum_order_quantity or o.quantity%s.pack_size: issues.append(ValidationIssue('supplier_moq_pack',o.order_id))
        if o.arrival_day+m.min_shelf_life_on_receipt>o.expiry_day: issues.append(ValidationIssue('order_shelf_life',o.order_id))
        if m.cold_chain_required and (not s.cold_chain_capable or not fs[o.facility_id].cold_chain_capable): issues.append(ValidationIssue('order_cold_chain',o.order_id))
        if abs(o.unit_cost-s.unit_cost)>1e-9: issues.append(ValidationIssue('supplier_price',o.order_id))
        sd=(o.supplier_id,o.order_day); supplier_day[sd]=supplier_day.get(sd,0)+o.quantity; spend+=o.quantity*o.unit_cost
    for (sid,day),q in supplier_day.items():
        if q>ss[sid].daily_capacity: issues.append(ValidationIssue('supplier_capacity',f'{sid}/{day}'))
    if spend>budget: issues.append(ValidationIssue('budget',f'{spend:.2f}>{budget:.2f}'))
    return tuple(issues)
