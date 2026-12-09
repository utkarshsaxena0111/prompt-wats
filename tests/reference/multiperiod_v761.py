# FROZEN COPY of the submitted v7.6.1 plan_multiperiod(), kept ONLY as an equivalence oracle for tests.
# Do not edit. Imports were made absolute; the body is byte-identical to the baseline otherwise.
"""Sparse day-indexed inventory-flow MILP.

The model keeps lot identity and expiry in its state variables. FEFO replay remains
 the execution authority. Binary precedence constraints enforce daily FEFO consumption
 among all lots simultaneously available at a facility for the same medicine.
"""
from __future__ import annotations
from collections import defaultdict
from math import ceil
import numpy as np
from scipy.optimize import milp, Bounds, LinearConstraint
from scipy.sparse import coo_matrix
from medsupply.domain import Plan, TransferAction, ProcurementOrder
from medsupply.planning import scenario_specs


def plan_multiperiod(s, forecasts, *, budget=float('inf'), time_limit=5.0, banned_arcs=frozenset(), stress_demands=None):
    H=s.horizon_days
    meds, facilities, routes, suppliers=scenario_specs(s)
    med={x.medicine_id:x for x in meds}; fac={x.facility_id:x for x in facilities}
    route={(x.source_facility_id,x.destination_facility_id):x for x in routes}
    safety={(x.facility_id,x.medicine_id):x.quantity for x in s.safety_stocks}
    # Each lot has a globally unique (medicine, lot-id); locations are facility-local.
    lots=[]
    for b in s.batches:
        lots.append(dict(id=b.batch_id, med=b.medicine_id, origin=b.facility_id,
                         qty=b.quantity, max_qty=b.quantity, arrival=0, expiry=b.expiry_day, kind='initial'))
    for a in s.arrivals:
        lots.append(dict(id=a.arrival_id, med=a.medicine_id, origin=a.facility_id,
                         qty=a.quantity, max_qty=a.quantity, arrival=a.arrival_day, expiry=a.expiry_day, kind='committed'))
    # Decision variables: inventory, consumption, transfer dispatch, procurement packs,
    # order activation, unmet demand, and safety-stock shortfall.
    names=[]; lb=[]; ub=[]; integ=[]; cost=[]
    def var(name, lo=0, hi=np.inf, integer=True, obj=0.0):
        i=len(names); names.append(name); lb.append(lo); ub.append(hi); integ.append(1 if integer else 0); cost.append(float(obj)); return i
    inv={}; cons={}; unmet={}; short={}; xfer={}; orderp={}; ordery={}; route_open={}
    # A forecast-only no-action replay identifies the dates at which replenishment
    # could help. This keeps the daily model sparse without consulting realized demand.
    from medsupply.fefo import simulate_fefo
    from medsupply.models import DailyDemand
    forecast_rows=[DailyDemand(f,m,t,max(0,int(ceil(forecasts[(f,m)].values[t]))))
                   for f in s.facilities for m in s.medicines for t in range(H)]
    forecast_baseline=simulate_fefo(s.batches,forecast_rows,horizon_days=H,arrivals=s.arrivals,
                                    safety_stocks=s.safety_stocks,record_ledger=False)
    possible_need=defaultdict(set)
    for row in forecast_baseline.daily:
        if row.unmet>0 or row.safety_stock_shortfall>0:
            possible_need[(row.facility_id,row.medicine_id)].add(row.day)
    # Procurement options are day-indexed. Orders arriving outside horizon are omitted.
    po_opts=[]
    decision_days=range(H)
    for f in s.facilities:
        for m in s.medicines:
            for sup in suppliers:
                if m not in sup.medicine_ids: continue
                if med[m].cold_chain_required and (not sup.cold_chain_capable or not fac[f].cold_chain_capable): continue
                for day in decision_days:
                    arrival=day+sup.lead_time_days
                    if arrival>=H or med[m].shelf_life_days<=med[m].min_shelf_life_on_receipt: continue
                    # Only create an order variable when the forecast-only replay
                    # predicts a shortage or safety-stock breach on/after arrival.
                    if not any(arrival <= need_day for need_day in possible_need[(f,m)]):
                        continue
                    minp=ceil(sup.minimum_order_quantity/sup.pack_size)
                    maxp=sup.daily_capacity//sup.pack_size
                    if maxp>=minp: po_opts.append((f,m,sup,day,arrival,minp,maxp))
    # Transfer options: dispatch from original batches only; no transshipment.
    xopts=[]
    for b in s.batches:
        if b.quantity<=0: continue
        for r in routes:
            if r.source_facility_id!=b.facility_id: continue
            if ((r.source_facility_id,r.destination_facility_id,b.medicine_id) in banned_arcs
                or (r.source_facility_id,r.destination_facility_id,b.medicine_id,b.batch_id) in banned_arcs): continue
            if med[b.medicine_id].cold_chain_required and (not r.cold_chain_available or not fac[r.destination_facility_id].cold_chain_capable or not fac[r.source_facility_id].cold_chain_capable): continue
            for day in decision_days:
                arr=day+r.transit_days
                if arr>=H or b.expiry_day-arr<med[b.medicine_id].min_shelf_life_on_receipt: continue
                xopts.append((b,r,day,arr))
    # Inventory and consumption states by facility/lot/day. Initial batches can move
    # to a destination; committed and purchased lots remain at their receiving site.
    lot_locs={}
    for lot in lots:
        locs={lot['origin']}
        if lot['kind']=='initial':
            locs.update(r.destination_facility_id for b,r,day,arr in xopts if b.batch_id==lot['id'])
        lot_locs[lot['id']]=sorted(locs)
        for f in lot_locs[lot['id']]:
            start_day=0 if f==lot['origin'] else min(arr for b,r,day,arr in xopts if b.batch_id==lot['id'] and r.destination_facility_id==f)
            for t in range(start_day,min(H,lot['expiry'])):
                inv[(lot['id'],f,t)]=var(('I',lot['id'],f,t),hi=lot['max_qty'],obj=0.0001)
                cons[(lot['id'],f,t)]=var(('C',lot['id'],f,t),hi=lot['max_qty'],obj=0.00001*(1+lot['expiry']))
    # New procurement cohorts have their own lot state.
    for j,(f,m,sup,day,arr,minp,maxp) in enumerate(po_opts):
        lid=f'__POLOT_{j}'
        lot={'id':lid,'med':m,'origin':f,'qty':0,'max_qty':maxp*sup.pack_size,'arrival':arr,'expiry':arr+med[m].shelf_life_days,'kind':'purchase','option':j}
        lots.append(lot); lot_locs[lid]=[f]
        for t in range(arr,min(H,lot['expiry'])):
            inv[(lid,f,t)]=var(('I',lid,f,t),hi=lot['max_qty'],obj=0.0001)
            cons[(lid,f,t)]=var(('C',lid,f,t),hi=lot['max_qty'],obj=0.00001*(1+lot['expiry']))
        p=var(('P',j),hi=maxp,obj=sup.unit_cost*sup.pack_size)
        y=var(('Y',j),hi=1,obj=1.0)
        orderp[j]=p; ordery[j]=y
    # Demand slack and safety stock shortfall by pair/day.
    for f in s.facilities:
        for m in s.medicines:
            for t in range(H):
                d=max(0,int(ceil(forecasts[(f,m)].values[t])))
                unmet[(f,m,t)]=var(('U',f,m,t),hi=d,obj=med[m].clinical_penalty_per_unit or 150.0)
                short[(f,m,t)]=var(('S',f,m,t),hi=safety.get((f,m),0),obj=5.0)
    # Transfer variables.
    for j,(b,r,day,arr) in enumerate(xopts):
        xfer[j]=var(('X',j),hi=min(b.quantity,r.max_daily_units),obj=r.transport_cost_per_unit+0.01*r.transit_days)
    for src,dst in sorted(route):
        route_spec=route[(src,dst)]
        for day in decision_days:
            if any(rr.source_facility_id==src and rr.destination_facility_id==dst and dd==day for _,rr,dd,_ in xopts):
                route_open[(src,dst,day)]=var(('ROUTE',src,dst,day),hi=1,obj=route_spec.fixed_dispatch_cost)
    if not names: return Plan(status='multiperiod_optimal')
    rows=[]; cols=[]; vals=[]; lows=[]; highs=[]
    def add(coef, lo=-np.inf, hi=np.inf):
        row=len(lows)
        for j,v in coef.items():
            if v: rows.append(row); cols.append(j); vals.append(float(v))
        lows.append(lo); highs.append(hi)
    # Supplier pack activation and shared daily supplier capacity.
    for j,(f,m,sup,day,arr,minp,maxp) in enumerate(po_opts):
        add({orderp[j]:1,ordery[j]:-maxp},hi=0)
        add({orderp[j]:-1,ordery[j]:minp},hi=0)
    for sup in suppliers:
        for day in range(H):
            c={orderp[j]:sup.pack_size for j,op in enumerate(po_opts) if op[2].supplier_id==sup.supplier_id and op[3]==day}
            if c: add(c,hi=sup.daily_capacity)
    # One hard total procurement budget.
    if np.isfinite(budget):
        add({orderp[j]:op[2].pack_size*op[2].unit_cost for j,op in enumerate(po_opts)},hi=budget)
    # Lot flow conservation. At the source, dispatch is before demand; receipts are
    # available on arrival day. Inventory is end-of-day and forced to zero on expiry.
    lot_by_id={x['id']:x for x in lots}
    for lot in lots:
        lid=lot['id']; m=lot['med']; expiry=lot['expiry']
        for f in lot_locs[lid]:
            for t in range(H):
                idx=inv.get((lid,f,t))
                if idx is None: continue
                cidx=cons[(lid,f,t)]
                coef={idx:1,cidx:1}
                prev=inv.get((lid,f,t-1))
                if prev is not None: coef[prev]=-1
                # Exogenous initial/committed quantity enters on its arrival day.
                rhs=0
                if f==lot['origin'] and t==lot['arrival']:
                    if lot['kind'] in ('initial','committed'): rhs=lot['qty']
                    elif lot['kind']=='purchase':
                        j=lot['option']; coef[orderp[j]]=-po_opts[j][2].pack_size
                # Transfers leave source on dispatch day and arrive at destination.
                for j,(b,r,dispatch,arrival) in enumerate(xopts):
                    if b.batch_id!=lid: continue
                    if f==r.source_facility_id and t==dispatch: coef[xfer[j]]=coef.get(xfer[j],0)+1
                    if f==r.destination_facility_id and t==arrival: coef[xfer[j]]=coef.get(xfer[j],0)-1
                add(coef,lo=rhs,hi=rhs)
    # Demand satisfaction each day.
    for f in s.facilities:
        for m in s.medicines:
            for t in range(H):
                c={unmet[(f,m,t)]:1}
                for lot in lots:
                    if lot['med']==m:
                        ci=cons.get((lot['id'],f,t))
                        if ci is not None: c[ci]=1
                d=max(0,int(ceil(forecasts[(f,m)].values[t])))
                add(c,lo=d,hi=d)
    # Exact daily FEFO precedence: consumption from a later-expiring lot is
    # possible only when every earlier-expiring lot at that site has zero
    # end-of-day inventory (after today's dispatches and consumption).
    for f in s.facilities:
        for m in s.medicines:
            for t in range(H):
                active=[]
                for lot in lots:
                    if lot['med'] != m:
                        continue
                    ii=inv.get((lot['id'],f,t)); ci=cons.get((lot['id'],f,t))
                    if ii is not None and ci is not None:
                        active.append((lot,ii,ci))
                active.sort(key=lambda z:(z[0]['expiry'],z[0]['id']))
                earlier_inventory={}; earlier_capacity=0
                for lot,ii,ci in active:
                    if earlier_inventory:
                        z=var(('FEFO',f,m,t,lot['id']),hi=1,obj=0.0)
                        add({ci:1,z:-lot['max_qty']},hi=0)
                        row=dict(earlier_inventory); row[z]=earlier_capacity
                        add(row,hi=earlier_capacity)
                    earlier_inventory[ii]=1
                    earlier_capacity+=lot['max_qty']
    # Dynamic donor protection: at every prefix, cumulative dispatch cannot exceed
    # the donor's historical-only stress-path supply not consumed by its no-action
    # replay, net of the safety-stock reserve. This is time-indexed (unlike a static
    # leftover cap) and permits stock that would otherwise expire unused to move.
    from medsupply.planning import build_stress_demands
    from medsupply.fefo import simulate_fefo
    stress=stress_demands if stress_demands is not None else build_stress_demands(s,forecasts,paths=200,seed=s.seed)
    baseline=simulate_fefo(s.batches,stress,horizon_days=H,arrivals=s.arrivals,
                           safety_stocks=s.safety_stocks,record_ledger=True)
    ledger=defaultdict(dict)
    for row in baseline.batch_daily:
        ledger[(row.facility_id,row.medicine_id,row.batch_id)][row.day]=row
    # Allocate each donor's safety-stock reserve to its latest-expiring lots.
    # This prevents the optimizer from consuming the reserve by dispatching the
    # final surviving lot after earlier lots have expired.
    reserve_by_lot={}
    by_donor=defaultdict(list)
    for b in s.batches: by_donor[(b.facility_id,b.medicine_id)].append(b)
    for pair,batches_for_pair in by_donor.items():
        remaining=safety.get(pair,0)
        for b in sorted(batches_for_pair,key=lambda z:(z.expiry_day,z.batch_id),reverse=True):
            reserve=min(b.quantity,remaining); reserve_by_lot[(b.facility_id,b.medicine_id,b.batch_id)]=reserve
            remaining-=reserve
    # Per-lot dynamic releasable caps preserve future stress-path consumption and
    # the allocated safety reserve, while allowing otherwise-expiring stock to move.
    for b in s.batches:
        lot_rows=ledger.get((b.facility_id,b.medicine_id,b.batch_id),{})
        reserve=reserve_by_lot.get((b.facility_id,b.medicine_id,b.batch_id),0)
        for t in range(H):
            today=lot_rows.get(t)
            prefix_cap=0
            if today is not None:
                current=today.opening_quantity+today.arrival_quantity-today.expired_quantity
                future_use=sum(r.consumed_quantity for day,r in lot_rows.items() if day>=t)
                prefix_cap=max(0,current-future_use-reserve)
            out={xfer[j]:1 for j,(bb,r,day,arr) in enumerate(xopts)
                 if bb.batch_id==b.batch_id and bb.facility_id==b.facility_id
                 and bb.medicine_id==b.medicine_id and day<=t}
            if out: add(out,hi=prefix_cap)
    # Aggregate prefix cap additionally protects the donor safety-stock reserve.
    for f in s.facilities:
        for m in s.medicines:
            source_lots=[b for b in s.batches if b.facility_id==f and b.medicine_id==m]
            if not source_lots: continue
            ss=safety.get((f,m),0)
            for t in range(H):
                releasable=0
                for b in source_lots:
                    lot_rows=ledger.get((f,m,b.batch_id),{})
                    today=lot_rows.get(t)
                    if today is None: continue
                    current=today.opening_quantity+today.arrival_quantity-today.expired_quantity
                    future_use=sum(r.consumed_quantity for day,r in lot_rows.items() if day>=t)
                    releasable+=max(0,current-future_use)
                prefix_cap=max(0,releasable-ss)
                out={xfer[j]:1 for j,(b,r,day,arr) in enumerate(xopts)
                     if b.facility_id==f and b.medicine_id==m and day<=t}
                if out: add(out,hi=prefix_cap)
    # Dispatch only from a lot physically present at source, plus route/day capacity.
    for b in s.batches:
        for day in range(H):
            c={xfer[j]:1 for j,(bb,r,dd,aa) in enumerate(xopts) if bb.batch_id==b.batch_id and dd<=day}
            if c: add(c,hi=b.quantity)
    for (src,dst,day),z in route_open.items():
        r=route[(src,dst)]
        c={xfer[j]:1 for j,(b,rr,dd,aa) in enumerate(xopts) if rr.source_facility_id==src and rr.destination_facility_id==dst and dd==day}
        c[z]=-r.max_daily_units
        add(c,hi=0)
    # Storage at the physical peak event (after receipts/dispatch, before demand).
    for f in s.facilities:
        capacity=fac[f].storage_capacity
        for t in range(H):
            c={}
            for lot in lots:
                ii=inv.get((lot['id'],f,t))
                ci=cons.get((lot['id'],f,t))
                if ii is not None: c[ii]=1
                if ci is not None: c[ci]=1
            # I + consumption equals stock at the declared peak event: after
            # expiry, receipts and dispatches, but before today's demand.
            if c: add(c,hi=capacity)
    # Daily safety stock shortfall from end-of-day inventory.
    for f in s.facilities:
        for m in s.medicines:
            target=safety.get((f,m),0)
            if not target: continue
            for t in range(H):
                c={short[(f,m,t)]:1}
                for lot in lots:
                    if lot['med']==m:
                        ii=inv.get((lot['id'],f,t))
                        if ii is not None: c[ii]=c.get(ii,0)+1
                add(c,lo=target)
    A=coo_matrix((vals,(rows,cols)),shape=(len(lows),len(names))).tocsr()
    try:
        res=milp(np.asarray(cost),integrality=np.asarray(integ),bounds=Bounds(np.asarray(lb),np.asarray(ub)),
                 constraints=LinearConstraint(A,np.asarray(lows),np.asarray(highs)),
                 options={'time_limit':max(.1,float(time_limit))})
    except Exception as exc:
        return Plan(status='multiperiod_solver_error',warnings=(f'{type(exc).__name__}: {exc}',))
    if res.x is None:
        return Plan(status='multiperiod_no_incumbent',warnings=(f'No feasible incumbent (solver status {res.status})',))
    transfers=[]; orders=[]; seq=0
    for j,(b,r,day,arr) in enumerate(xopts):
        q=int(round(res.x[xfer[j]]))
        if q>0:
            seq+=1; transfers.append(TransferAction(f'MP-TR-{seq:05d}',b.batch_id,b.medicine_id,r.source_facility_id,r.destination_facility_id,q,day,r.transit_days,b.expiry_day))
    for j,(f,m,sup,day,arr,minp,maxp) in enumerate(po_opts):
        packs=int(round(res.x[orderp[j]]))
        if packs>0 and res.x[ordery[j]]>.5:
            q=packs*sup.pack_size; seq+=1
            expiry=arr+med[m].shelf_life_days
            orders.append(ProcurementOrder(f'MP-PO-{seq:05d}',sup.supplier_id,f,m,q,day,arr,expiry,sup.unit_cost))
    status='multiperiod_optimal' if res.success else 'multiperiod_incumbent'
    warning=() if res.success else ('Feasible incumbent returned before optimality; FEFO replay and donor certification required',)
    return Plan(tuple(transfers),tuple(orders),status,float(res.fun) if res.fun is not None else None,warning)
