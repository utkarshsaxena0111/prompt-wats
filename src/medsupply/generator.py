from __future__ import annotations

import random
from dataclasses import dataclass

from .models import Arrival, Batch, DailyDemand, SafetyStock


@dataclass(frozen=True, slots=True)
class Facility:
    facility_id: str
    cold_chain_capable: bool
    storage_capacity: int


@dataclass(frozen=True, slots=True)
class Route:
    source_facility_id: str
    destination_facility_id: str
    transit_days: int
    transport_cost_per_unit: int
    vehicle_capacity: int
    cold_chain_available: bool


@dataclass(frozen=True, slots=True)
class Supplier:
    supplier_id: str
    medicine_ids: tuple[str, ...]
    lead_time_days: int
    unit_cost: int
    minimum_order_quantity: int
    daily_capacity: int
    cold_chain_capable: bool


@dataclass(frozen=True, slots=True)
class SyntheticScenario:
    facilities: tuple[str, ...]
    medicines: tuple[str, ...]
    batches: tuple[Batch, ...]
    arrivals: tuple[Arrival, ...]
    history: tuple[DailyDemand, ...]
    demand: tuple[DailyDemand, ...]
    safety_stocks: tuple[SafetyStock, ...]
    facility_data: tuple[Facility, ...]
    routes: tuple[Route, ...]
    suppliers: tuple[Supplier, ...]
    horizon_days: int
    history_days: int
    seed: int
    archetype: str
    origin_day: int
    weekday_offset: int


def generate_scenario(*, seed: int = 42, facility_count: int = 5, medicine_count: int = 8,
                      horizon_days: int = 30, history_days: int = 90,
                      archetype: str = "mixed") -> SyntheticScenario:
    """Generate reproducible multi-site demand, stock and network constraints.

    Future demand is generated independently from the historical stream. Inventory
    sizing uses the realized future path only to construct labeled test archetypes;
    forecasting code must never receive that future path as an input.
    """
    if min(facility_count, medicine_count, horizon_days, history_days) < 1:
        raise ValueError("facility_count, medicine_count, horizon_days and history_days must be positive")
    allowed={"mixed","balanced","surplus-only","all-short","near-expiry","late-po","empty-facility","zero-demand","day-zero-stockout"}
    if archetype not in allowed: raise ValueError(f"unknown archetype: {archetype}")
    facilities=tuple(f"FAC-{i+1:03d}" for i in range(facility_count))
    medicines=tuple(f"MED-{i+1:03d}" for i in range(medicine_count))
    facility_data=tuple(Facility(f,i%3!=0,5000+1000*i) for i,f in enumerate(facilities))
    routes=tuple(Route(facilities[i],facilities[j],1+(i+j)%4,2+(i*3+j)%7,
                       50+25*((i+j)%4),(i+j)%3!=0)
                 for i in range(facility_count) for j in range(facility_count) if i!=j)
    suppliers=tuple(Supplier(f"SUP-{k+1:02d}",medicines,3+2*k,4+k,10+5*k,
                             100+50*k,k%2==0) for k in range(3))
    batches=[]; arrivals=[]; history=[]; future=[]; safety=[]
    names=("balanced","surplus-only","all-short","near-expiry","late-po","empty-facility","zero-demand","day-zero-stockout")
    for fi,facility in enumerate(facilities):
        for mi,medicine in enumerate(medicines):
            rng_stock=random.Random(f"{seed}:stock:{fi}:{mi}")
            rng_demand=random.Random(f"{seed}:demand:{fi}:{mi}")
            rng_po_day=random.Random(f"{seed}:po-day:{fi}:{mi}")
            rng_po_qty=random.Random(f"{seed}:po-qty:{fi}:{mi}")
            rng_profile=random.Random(f"{seed}:profile:{fi}:{mi}")
            rng_shock=random.Random(f"{seed}:shock:{fi}:{mi}")
            base=rng_stock.randint(3,14); pattern=rng_profile.randrange(4)
            pair_arch=names[(fi*medicine_count+mi)%len(names)] if archetype=="mixed" else archetype

            def sample(day:int)->int:
                if pair_arch=="zero-demand": return 0
                if pattern==0: return max(0,round(base*rng_demand.uniform(.85,1.15)))
                if pattern==1:
                    factor=(1.35,1.15,1,.95,1,.7,.55)[day%7]
                    return max(0,round(base*factor*rng_demand.uniform(.8,1.2)))
                if pattern==2: return rng_demand.randint(max(1,base),base*3) if rng_demand.random()<.35 else 0
                return max(0,round(base*(1+.012*day)*rng_demand.uniform(.8,1.2)))

            all_demand=[sample(d) for d in range(history_days+horizon_days)]
            if pattern==3:
                # Independent shock days per pair and per window; no synchronized grid.
                hist_days=sorted(rng_shock.sample(range(history_days),k=min(4,history_days)))
                fut_days=sorted(rng_shock.sample(range(history_days,history_days+30),k=2))
                for d in hist_days+fut_days:
                    if d < len(all_demand): all_demand[d]=max(0,round(all_demand[d]*2))
            if pair_arch=="day-zero-stockout": all_demand[history_days]=max(base*3,1)
            if pair_arch=="all-short": all_demand=[max(base*2,1) for _ in all_demand]
            hist=all_demand[:history_days]; fut=all_demand[history_days:]
            history.extend(DailyDemand(facility,medicine,d,q) for d,q in enumerate(hist))
            future.extend(DailyDemand(facility,medicine,d,q) for d,q in enumerate(fut))

            realized=sum(fut)
            # Balanced pairs deliberately straddle demand, so the network has both
            # potential donors and recipients; the total ratio remains near 1.
            ratio=rng_stock.choice((.98,1.06,1.14,1.22))
            total=max(0,round(realized*ratio))
            if pair_arch=="surplus-only": total=max(1,round(realized*3.0),base*horizon_days*2)
            elif pair_arch in {"all-short","day-zero-stockout"}: total=0
            elif pair_arch=="empty-facility" and fi==0: total=0
            elif pair_arch=="near-expiry": total=max(1,round(realized*1.1))
            elif pair_arch=="zero-demand": total=max(1,base*horizon_days*2)
            safety.append(SafetyStock(facility,medicine,max(1,base*3)))
            lot_count=3 if pair_arch in {"surplus-only","near-expiry"} else rng_stock.randint(2,4)
            remaining=total
            for lot in range(lot_count):
                qty=remaining if lot==lot_count-1 else remaining//(lot_count-lot)
                remaining-=qty
                if pair_arch=="near-expiry": expiry=rng_stock.choice([2,4,6,9])
                elif pair_arch in {"balanced","surplus-only","zero-demand"}: expiry=horizon_days+30+lot*3
                elif pair_arch=="all-short": expiry=rng_stock.choice([20,35,60])
                else: expiry=rng_stock.choice([7,14,21,35,60])+lot*3
                batches.append(Batch(f"B-{fi:03d}-{mi:03d}-{lot:02d}",facility,medicine,qty,expiry))

            if pair_arch=="late-po": arrival_day=horizon_days+10
            elif pair_arch=="near-expiry": arrival_day=min(2,horizon_days-1)
            else: arrival_day=rng_po_day.randint(0,max(0,min(18,horizon_days+4)))
            if (fi+mi)%3==0 or pair_arch in {"late-po","near-expiry"}:
                life=2 if pair_arch=="near-expiry" else rng_po_qty.choice([45,90,180])
                arrivals.append(Arrival(f"PO-{fi:03d}-{mi:03d}",facility,medicine,
                                        max(1,base*rng_po_qty.randint(5,12)),arrival_day,arrival_day+life))
    return SyntheticScenario(facilities,medicines,tuple(batches),tuple(arrivals),tuple(history),tuple(future),
                             tuple(safety),facility_data,routes,suppliers,horizon_days,history_days,
                             seed,archetype,history_days,history_days%7)
