from __future__ import annotations
from dataclasses import asdict
from typing import TypedDict
from math import ceil
from collections import defaultdict
import numpy as np
from scipy.optimize import milp, Bounds, LinearConstraint
from scipy.sparse import coo_matrix
from .domain import MedicineSpec, SupplierSpec, FacilitySpec, RouteSpec, TransferAction, ProcurementOrder, Plan
from .models import Shipment, Arrival, DailyDemand, SafetyStock
from .fefo import simulate_fefo
from .forecasting import forecast_demand


def scenario_specs(s):
    medicines=tuple(MedicineSpec(m, unit_cost=10.0+(i%5)*3, shelf_life_days=180,
                                  cold_chain_required=(i%7==0), pack_size=5 if i%3==0 else 1,
                                  min_shelf_life_on_receipt=7, clinical_penalty_per_unit=150.0)
                    for i,m in enumerate(s.medicines))
    facilities=tuple(FacilitySpec(x.facility_id,x.cold_chain_capable,x.storage_capacity) for x in s.facility_data)
    routes=tuple(RouteSpec(x.source_facility_id,x.destination_facility_id,x.transit_days,
                           float(x.transport_cost_per_unit),x.vehicle_capacity,x.cold_chain_available,2.0) for x in s.routes)
    suppliers=tuple(SupplierSpec(x.supplier_id,tuple(x.medicine_ids),x.lead_time_days,float(x.unit_cost),
                                 x.minimum_order_quantity,5 if x.supplier_id.endswith('02') else 1,
                                 x.daily_capacity,x.cold_chain_capable) for x in s.suppliers)
    return medicines,facilities,routes,suppliers


def _history_map(s):
    out=defaultdict(list)
    for d in s.history: out[(d.facility_id,d.medicine_id)].append((d.day,d.quantity))
    return {k:[q for _,q in sorted(v)] for k,v in out.items()}


def build_forecasts(s):
    hist=_history_map(s); out={}
    for f in s.facilities:
        for m in s.medicines:
            out[(f,m)]=forecast_demand(hist.get((f,m),[0]),horizon=s.horizon_days,
                                       weekday_offset=s.weekday_offset)
    return out


def _usable_committed_arrivals(s, facility, medicine):
    return sum(a.quantity for a in s.arrivals if a.facility_id==facility and a.medicine_id==medicine
               and a.arrival_day<s.horizon_days and a.arrival_day<a.expiry_day)


def _initial_usable(s, facility, medicine, day=0):
    return sum(b.quantity for b in s.batches if b.facility_id==facility and b.medicine_id==medicine and b.expiry_day>day)


def _stress_lot_caps(s, forecasts, *, paths=200, seed=42, stress_demands=None):
    """Conservative lot caps from P90 stress FEFO replay and daily safety-stock slack."""
    stress=stress_demands if stress_demands is not None else build_stress_demands(s,forecasts,paths=paths,seed=seed)
    replay=simulate_fefo(s.batches,stress,horizon_days=s.horizon_days,arrivals=s.arrivals,
                         safety_stocks=s.safety_stocks,record_ledger=True)
    leftover={(x.facility_id,x.medicine_id,x.batch_id):x.quantity for x in replay.unresolved_batches}
    safety={(x.facility_id,x.medicine_id):x.quantity for x in s.safety_stocks}
    by_pair=defaultdict(list)
    for key,qty in leftover.items():
        if qty>0:
            f,m,bid=key
            expiry=next((b.expiry_day for b in s.batches if b.facility_id==f and b.medicine_id==m and b.batch_id==bid),-1)
            by_pair[(f,m)].append((expiry,bid,qty))
    pair_slack={}
    for row in replay.daily:
        key=(row.facility_id,row.medicine_id)
        slack=max(0,row.on_hand-row.safety_stock)
        pair_slack[key]=min(pair_slack.get(key,10**18),slack)
    caps={}
    for pair,lots in by_pair.items():
        available=min(sum(x[2] for x in lots),pair_slack.get(pair,0))
        # Keep the latest-expiring lots as the donor reserve; release earlier lots first.
        for expiry,bid,qty in sorted(lots,key=lambda x:(x[0],x[1])):
            take=min(qty,available)
            caps[(pair[0],pair[1],bid)]=take
            available-=take
    return caps


def plan_greedy(s, forecasts=None, *, budget=float('inf'), banned_arcs=frozenset(), stress_demands=None) -> Plan:
    forecasts=forecasts or build_forecasts(s); medicines,facilities,routes,suppliers=scenario_specs(s)
    msp={m.medicine_id:m for m in medicines}; fsp={f.facility_id:f for f in facilities}
    route_map={(r.source_facility_id,r.destination_facility_id):r for r in routes}
    stocks={(f,m):_initial_usable(s,f,m) for f in s.facilities for m in s.medicines}
    safety={(x.facility_id,x.medicine_id):x.quantity for x in s.safety_stocks}
    demand_need={k:sum(int(ceil(x)) for x in forecasts[k].values) for k in forecasts}
    # Protect donor stock by expected demand through the longest outbound transit plus safety stock.
    lot_caps=_stress_lot_caps(s,forecasts,paths=200,seed=s.seed,stress_demands=stress_demands)
    donors={k:sum(q for (f,m,_),q in lot_caps.items() if (f,m)==k) for k in stocks}
    deficits={k:max(0,demand_need[k]+safety.get(k,0)-stocks[k]-_usable_committed_arrivals(s,k[0],k[1])) for k in stocks}
    transfers=[]; seq=0; route_used=defaultdict(int)
    lot_remaining={(b.facility_id,b.medicine_id,b.batch_id):lot_caps.get((b.facility_id,b.medicine_id,b.batch_id),0) for b in s.batches}
    for (dest,med),gap in sorted(deficits.items(),key=lambda x:-x[1]):
        if gap<=0: continue
        candidates=[]
        for (src,mid),surplus in donors.items():
            if mid!=med or src==dest or surplus<=0: continue
            r=route_map.get((src,dest)); spec=msp[med]
            if not r or (spec.cold_chain_required and (not r.cold_chain_available or not fsp[dest].cold_chain_capable or not fsp[src].cold_chain_capable)): continue
            batch_list=[b for b in s.batches if b.facility_id==src and b.medicine_id==med and b.quantity>0 and b.expiry_day>r.transit_days+spec.min_shelf_life_on_receipt and (src,dest,med,b.batch_id) not in banned_arcs and (src,dest,med) not in banned_arcs]
            if batch_list: candidates.append((r.transport_cost_per_unit+r.fixed_dispatch_cost/max(1,min(gap,r.max_daily_units)),src,r,batch_list))
        for _,src,r,lot_list in sorted(candidates,key=lambda x:x[0]):
            if gap<=0: break
            for b in sorted(lot_list,key=lambda b:(b.expiry_day,b.batch_id)):
                take=min(gap,donors[(src,med)],r.max_daily_units-route_used[(src,dest,0)],lot_remaining[(src,med,b.batch_id)])
                if take<=0: continue
                seq+=1; transfers.append(TransferAction(f'TRF-{seq:05d}',b.batch_id,med,src,dest,take,0,r.transit_days,b.expiry_day))
                donors[(src,med)]-=take; lot_remaining[(src,med,b.batch_id)]-=take; stocks[(src,med)]-=take; stocks[(dest,med)]+=take
                route_used[(src,dest,0)]+=take; gap-=take
                if gap<=0: break
    # Procurement fills remaining projected gaps using earliest eligible supplier.
    orders=[]; order_seq=0; spend=0.0; supplier_used=defaultdict(int)
    for (f,med),need in sorted(deficits.items(),key=lambda x:-x[1]):
        remaining=max(0,need-sum(t.quantity for t in transfers if t.destination_facility_id==f and t.medicine_id==med))
        if remaining<=0: continue
        spec=msp[med]
        for sup in sorted((x for x in suppliers if med in x.medicine_ids and x.lead_time_days<s.horizon_days and (not spec.cold_chain_required or (x.cold_chain_capable and fsp[f].cold_chain_capable))),key=lambda x:(x.unit_cost,x.lead_time_days,x.supplier_id)):
            qty=max(sup.minimum_order_quantity,ceil(remaining/sup.pack_size)*sup.pack_size)
            qty=ceil(qty/sup.pack_size)*sup.pack_size
            if supplier_used[(sup.supplier_id,0)]+qty>sup.daily_capacity or spend+qty*sup.unit_cost>budget: continue
            arrival=sup.lead_time_days; expiry=arrival+spec.shelf_life_days
            if expiry-arrival<=spec.min_shelf_life_on_receipt: continue
            order_seq+=1; orders.append(ProcurementOrder(f'PO-{order_seq:05d}',sup.supplier_id,f,med,qty,0,arrival,expiry,sup.unit_cost))
            spend+=qty*sup.unit_cost; supplier_used[(sup.supplier_id,0)]+=qty; remaining=max(0,remaining-qty); break
    return Plan(tuple(transfers),tuple(orders),'greedy',None,())


def plan_milp_static(s, forecasts=None, *, budget=float('inf'), time_limit:float=3.0, banned_arcs=frozenset(), stress_demands=None) -> Plan:
    """Unified integer allocation MILP for day-zero redistribution and procurement.

    Inventory is represented by eligible expiry cohorts (one variable per source lot
    and route). Demand deficits are balanced by transfers, supplier pack quantities,
    or explicit unmet-demand slack. Donor reserves are conservative: safety stock plus
    the first seven forecast days. Exact lot-level execution is always FEFO-replayed.
    """
    forecasts=forecasts or build_forecasts(s); meds,facilities,routes,suppliers=scenario_specs(s)
    msp={m.medicine_id:m for m in meds}; fsp={f.facility_id:f for f in facilities}
    stock={(f,m):_initial_usable(s,f,m) for f in s.facilities for m in s.medicines}
    ss={(x.facility_id,x.medicine_id):x.quantity for x in s.safety_stocks}
    need={k:max(0,sum(ceil(x) for x in forecasts[k].values)+ss.get(k,0)-stock[k]-_usable_committed_arrivals(s,k[0],k[1])) for k in stock}
    lot_caps=_stress_lot_caps(s,forecasts,paths=200,seed=s.seed,stress_demands=stress_demands)
    donor={k:sum(q for (f,m,_),q in lot_caps.items() if (f,m)==k) for k in stock}
    arcs=[]
    for r in routes:
        for med in s.medicines:
            spec=msp[med]
            if (r.source_facility_id,r.destination_facility_id,med) in banned_arcs: continue
            if spec.cold_chain_required and (not r.cold_chain_available or not fsp[r.source_facility_id].cold_chain_capable or not fsp[r.destination_facility_id].cold_chain_capable): continue
            for b in s.batches:
                if b.facility_id!=r.source_facility_id or b.medicine_id!=med or b.quantity<=0: continue
                if b.expiry_day < r.transit_days+spec.min_shelf_life_on_receipt or (r.source_facility_id,r.destination_facility_id,med,b.batch_id) in banned_arcs: continue
                cap=min(lot_caps.get((b.facility_id,b.medicine_id,b.batch_id),0),donor[(r.source_facility_id,med)],r.max_daily_units,need[(r.destination_facility_id,med)])
                if cap>0: arcs.append((r,b,med,int(cap)))
    # Procurement variables are pack counts, with a binary activation variable for MOQ.
    order_vars=[]
    for (f,med),gap in need.items():
        if gap<=0: continue
        spec=msp[med]
        for sup in suppliers:
            if med not in sup.medicine_ids or sup.lead_time_days>=s.horizon_days: continue
            if spec.cold_chain_required and (not sup.cold_chain_capable or not fsp[f].cold_chain_capable): continue
            # Permit MOQ/pack oversupply; the balance model explicitly carries
            # excess inventory instead of making feasible supplier orders impossible.
            max_packs=ceil(sup.daily_capacity/sup.pack_size)
            min_packs=ceil(sup.minimum_order_quantity/sup.pack_size)
            if max_packs>=min_packs:
                order_vars.append((f,med,sup,min_packs,max_packs))
    # Variable layout: transfer units, supplier pack counts, supplier activation,
    # route activation, and unmet units.
    n_a=len(arcs); n_o=len(order_vars); n_y=n_o
    route_keys=sorted({(a[0].source_facility_id,a[0].destination_facility_id) for a in arcs})
    route_by_key={(r.source_facility_id,r.destination_facility_id):r for r in routes}
    n_r=len(route_keys); n_u=len(need)
    idx_p=n_a; idx_y=n_a+n_o; idx_r=idx_y+n_y; idx_u=idx_r+n_r; idx_v=idx_u+n_u; n=idx_v+n_u
    if n==0: return Plan(status='milp_optimal')
    c=np.zeros(n); lb=np.zeros(n); ub=np.full(n,np.inf); integrality=np.ones(n,dtype=int)
    for i,(r,b,med,cap) in enumerate(arcs):
        c[i]=float(r.transport_cost_per_unit)+0.02*r.transit_days+0.0001*b.expiry_day; ub[i]=cap
    order_index={}; key_list=list(need)
    for j,(f,med,sup,minp,maxp) in enumerate(order_vars):
        pidx=idx_p+j; yidx=idx_y+j; order_index[(f,med,sup.supplier_id)]=(pidx,yidx)
        c[pidx]=sup.unit_cost*sup.pack_size; ub[pidx]=maxp
        c[yidx]=2.0; ub[yidx]=1; integrality[yidx]=1
    for j,key in enumerate(route_keys):
        ridx=idx_r+j; route=route_by_key[key]; c[ridx]=route.fixed_dispatch_cost; ub[ridx]=1; integrality[ridx]=1
    for k,key in enumerate(key_list):
        uidx=idx_u+k; c[uidx]=msp[key[1]].clinical_penalty_per_unit or 150.0; ub[uidx]=need[key]
        vidx=idx_v+k; c[vidx]=0.5; ub[vidx]=sum(x.daily_capacity for x in suppliers if key[1] in x.medicine_ids)+sum(r.max_daily_units for r in routes)
    # Sparse constraint assembly avoids allocating a dense rows-by-variables matrix.
    row_indices=[]; col_indices=[]; data=[]; lows=[]; highs=[]
    def add(coeff,lo=-np.inf,hi=np.inf):
        ridx=len(lows)
        for j,v in coeff.items():
            if v:
                row_indices.append(ridx); col_indices.append(j); data.append(float(v))
        lows.append(lo); highs.append(hi)
    # Donor availability and route capacity.
    for key,cap in donor.items():
        coeff={i:1 for i,a in enumerate(arcs) if (a[0].source_facility_id,a[2])==key}
        if coeff: add(coeff,hi=cap)
    for j,key in enumerate(route_keys):
        route=route_by_key[key]
        coeff={i:1 for i,a in enumerate(arcs) if (a[0].source_facility_id,a[0].destination_facility_id)==key}
        coeff[idx_r+j]=-route.max_daily_units
        add(coeff,hi=0)
    for b in s.batches:
        coeff={i:1 for i,a in enumerate(arcs) if a[1].batch_id==b.batch_id and a[1].medicine_id==b.medicine_id and a[1].facility_id==b.facility_id}
        if coeff: add(coeff,hi=lot_caps.get((b.facility_id,b.medicine_id,b.batch_id),0))
    # Recipient balance: supply + unmet - excess = projected gap. Explicit excess
    # allows pack-size and MOQ orders larger than the immediate aggregate gap.
    for k,key in enumerate(key_list):
        coeff={i:1 for i,a in enumerate(arcs) if (a[0].destination_facility_id,a[2])==key}
        for j,(f,med,sup,minp,maxp) in enumerate(order_vars):
            if (f,med)==key: coeff[idx_p+j]=sup.pack_size
        coeff[idx_u+k]=1
        coeff[idx_v+k]=-1
        add(coeff,lo=need[key],hi=need[key])
    # MOQ activation and supplier daily capacity.
    for j,(f,med,sup,minp,maxp) in enumerate(order_vars):
        add({idx_p+j:1,idx_y+j:-maxp},hi=0)
        add({idx_p+j:-1,idx_y+j:minp},hi=0)
    for sid in {x.supplier_id for x in suppliers}:
        sup=next(x for x in suppliers if x.supplier_id==sid)
        coeff={idx_p+j:sup.pack_size for j,(_,_,s2,_,_) in enumerate(order_vars) if s2.supplier_id==sid}
        if coeff: add(coeff,hi=sup.daily_capacity)
    # Procurement budget is a hard constraint, not an objective penalty.
    if np.isfinite(budget):
        coeff={idx_p+j:sup.pack_size*sup.unit_cost for j,(_,_,sup,_,_) in enumerate(order_vars)}
        if coeff: add(coeff,hi=budget)
    A=coo_matrix((data,(row_indices,col_indices)),shape=(len(lows),n)).tocsr()
    try:
        res=milp(c,integrality=integrality,bounds=Bounds(lb,ub),constraints=LinearConstraint(A,np.array(lows),np.array(highs)),options={'time_limit':max(.05,float(time_limit))})
    except Exception as exc:
        fallback=plan_greedy(s,forecasts,budget=budget,banned_arcs=banned_arcs)
        return Plan(fallback.transfers,fallback.orders,'greedy_solver_error',fallback.objective_value,
                    (f'MILP solver exception: {type(exc).__name__}; validated heuristic fallback required',))
    if res.x is None:
        fallback=plan_greedy(s,forecasts,budget=budget,banned_arcs=banned_arcs)
        return Plan(fallback.transfers,fallback.orders,'greedy_no_incumbent',fallback.objective_value,
                    (f'MILP returned no feasible incumbent (status={getattr(res,"status", "unknown")}); heuristic fallback requires replay validation',))
    actions=[]; orders=[]; seq=0
    for i,x in enumerate(res.x[:n_a]):
        q=int(round(x))
        if q<=0: continue
        r,b,med,_=arcs[i]; seq+=1
        actions.append(TransferAction(f'MILP-TR-{seq:05d}',b.batch_id,med,r.source_facility_id,r.destination_facility_id,q,0,r.transit_days,b.expiry_day))
    for j,(f,med,sup,minp,maxp) in enumerate(order_vars):
        packs=int(round(res.x[idx_p+j])); active=int(round(res.x[idx_y+j]))
        if not active or packs<=0: continue
        q=packs*sup.pack_size; spec=msp[med]; seq+=1
        orders.append(ProcurementOrder(f'MILP-PO-{seq:05d}',sup.supplier_id,f,med,q,0,sup.lead_time_days,sup.lead_time_days+spec.shelf_life_days,sup.unit_cost))
    status='milp_optimal' if res.success else 'milp_incumbent'
    warnings=() if res.success else ('solver stopped with a feasible incumbent; replay and validation required',)
    return Plan(tuple(actions),tuple(orders),status,float(res.fun) if res.fun is not None else None,warnings)

def plan_milp(s, forecasts=None, *, budget=float('inf'), time_limit:float=1.5, banned_arcs=frozenset(), stress_demands=None) -> Plan:
    """Day-indexed sparse MILP; static allocator remains available as a benchmark."""
    forecasts = forecasts or build_forecasts(s)
    from .multiperiod import plan_multiperiod
    return plan_multiperiod(s, forecasts, budget=budget, time_limit=time_limit, banned_arcs=banned_arcs, stress_demands=stress_demands)


def plan_to_replay(plan:Plan):
    shipments=tuple(Shipment(t.shipment_id,t.batch_id,t.medicine_id,t.source_facility_id,t.destination_facility_id,t.quantity,t.dispatch_day,t.transit_days,t.expiry_day) for t in plan.transfers)
    arrivals=tuple(Arrival(o.order_id,o.facility_id,o.medicine_id,o.quantity,o.arrival_day,o.expiry_day) for o in plan.orders)
    return shipments,arrivals


class PairMetrics(TypedDict):
    unmet_units: int
    safety_shortfall_unit_days: int


class ReplayMetrics(TypedDict):
    unmet_units: int
    expired_units: int
    safety_shortfall_unit_days: int
    served_units: int
    demand_units: int
    quantity_in_transit_at_horizon: int
    unresolved_batches: int
    pair_metrics: dict[str, PairMetrics]


def evaluate_plan(s,plan:Plan):
    sh,po=plan_to_replay(plan)
    result=simulate_fefo(s.batches,s.demand,horizon_days=s.horizon_days,arrivals=(*s.arrivals,*po),safety_stocks=s.safety_stocks,shipments=sh,record_ledger=False,storage_capacity_by_facility={x.facility_id:x.storage_capacity for x in s.facility_data})
    return {'unmet_units':result.total_unmet,'expired_units':result.total_expired,
            'safety_shortfall_unit_days':result.total_safety_stock_shortfall_unit_days,
            'served_units':result.total_served,'demand_units':result.total_demand,
            'quantity_in_transit_at_horizon':result.quantity_in_transit_at_horizon,
            'unresolved_batches':len(result.unresolved_batches),
            'pair_metrics':{f'{f}|{m}':{'unmet_units':sum(x.unmet for x in result.daily if x.facility_id==f and x.medicine_id==m),'safety_shortfall_unit_days':sum(x.safety_stock_shortfall for x in result.daily if x.facility_id==f and x.medicine_id==m)} for f,m in sorted({(x.facility_id,x.medicine_id) for x in result.daily})}}


def build_stress_demands(s, forecasts, *, paths:int=200, seed:int=42):
    """Build deterministic pointwise P90 stress demand using historical-only bootstrap paths."""
    from .risk import bootstrap_forecast_paths
    out=[]
    for (facility,medicine),forecast in forecasts.items():
        hist=[d.quantity for d in s.history if d.facility_id==facility and d.medicine_id==medicine]
        samples=bootstrap_forecast_paths(forecast,history=hist or [0],paths=paths,seed=seed+sum(map(ord,facility+medicine)),level_uncertainty=False)
        q90=np.quantile(np.asarray(samples,dtype=float),0.90,axis=0)
        for day,mean_forecast in enumerate(forecast.values):
            qty=max(int(ceil(mean_forecast)),int(ceil(q90[day])))
            out.append(DailyDemand(facility,medicine,day,qty))
    return tuple(out)


def validate_forecast_replay(s, plan:Plan, forecasts):
    """Check physical dispatch/storage feasibility against the planning trajectory."""
    from .fefo import simulate_fefo
    from .models import DailyDemand
    demand=tuple(DailyDemand(f,m,t,max(0,int(ceil(v))))
                 for (f,m),fc in forecasts.items() for t,v in enumerate(fc.values))
    shipments,orders=plan_to_replay(plan)
    try:
        simulate_fefo(s.batches,demand,horizon_days=s.horizon_days,
                      arrivals=(*s.arrivals,*orders),safety_stocks=s.safety_stocks,
                      shipments=shipments,record_ledger=False,
                      storage_capacity_by_facility={x.facility_id:x.storage_capacity for x in s.facility_data})
    except (ValueError,AssertionError) as exc:
        return (f'forecast FEFO replay rejected plan: {type(exc).__name__}: {exc}',)
    return ()


def validate_donor_stress(s, plan:Plan, forecasts, *, paths:int=200, seed:int=42, stress_demands=None):
    """Certify donors against one historical-only pointwise-P90 stress trajectory.

    Candidate replay is performed once per donor facility. In-plan inbound
    shipments and procurement are excluded from each donor's replay. Cumulative
    unmet demand and cumulative safety-stock shortfall are checked separately
    at every daily prefix.
    """
    from .models import Shipment
    if not plan.transfers:
        return ()
    stress=stress_demands if stress_demands is not None else build_stress_demands(s,forecasts,paths=paths,seed=seed)
    baseline=simulate_fefo(s.batches,stress,horizon_days=s.horizon_days,arrivals=s.arrivals,
                           safety_stocks=s.safety_stocks,record_ledger=False)
    base_by={(x.day,x.facility_id,x.medicine_id):x for x in baseline.daily}
    outbound_by_facility=defaultdict(list)
    for t in plan.transfers:
        outbound_by_facility[t.source_facility_id].append(
            Shipment(t.shipment_id,t.batch_id,t.medicine_id,t.source_facility_id,
                     t.destination_facility_id,t.quantity,t.dispatch_day,t.transit_days,t.expiry_day))
    failures=[]
    for facility,shipments in sorted(outbound_by_facility.items()):
        batches=[b for b in s.batches if b.facility_id==facility]
        arrivals=[a for a in s.arrivals if a.facility_id==facility]
        demand=[d for d in stress if d.facility_id==facility]
        safety=[x for x in s.safety_stocks if x.facility_id==facility]
        try:
            candidate=simulate_fefo(batches,demand,horizon_days=s.horizon_days,
                                    arrivals=arrivals,safety_stocks=safety,
                                    shipments=shipments,record_ledger=False)
        except (ValueError, AssertionError) as exc:
            failures.append(f'{facility}: stress replay rejects planned dispatch ({type(exc).__name__})')
            continue
        cand_by={(x.day,x.facility_id,x.medicine_id):x for x in candidate.daily}
        medicines=sorted({t.medicine_id for t in plan.transfers if t.source_facility_id==facility})
        for medicine in medicines:
            base_unmet=base_short=plan_unmet=plan_short=0
            for day in range(s.horizon_days):
                b=base_by[(day,facility,medicine)]; c=cand_by[(day,facility,medicine)]
                base_unmet+=b.unmet; plan_unmet+=c.unmet
                base_short+=b.safety_stock_shortfall; plan_short+=c.safety_stock_shortfall
                if plan_unmet>base_unmet or plan_short>base_short:
                    failures.append(f'{facility}/{medicine}: stress donor protection fails by day {day}')
                    break
    return tuple(failures)
