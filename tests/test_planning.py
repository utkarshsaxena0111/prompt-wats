from medsupply.generator import generate_scenario
from medsupply.planning import build_forecasts, plan_greedy, plan_milp, evaluate_plan
from medsupply.service import run_scenario
from medsupply.domain import validate_plan, Plan, TransferAction
from medsupply.planning import scenario_specs


def test_raw_planner_candidates_pass_static_validation():
    """Raw optimizer candidates are not certified against realized demand.

    The optimizer uses forecast/stress trajectories. The service owns the
    stronger public contract: only a candidate that survives realized-demand
    FEFO replay may be selected and returned to API clients.
    """
    s=generate_scenario(seed=11,facility_count=4,medicine_count=3,horizon_days=21,archetype='mixed')
    f=build_forecasts(s); meds,fac,routes,sups=scenario_specs(s)
    for plan in (plan_milp(s,f,budget=100000),plan_greedy(s,f,budget=100000)):
        assert not validate_plan(plan,batches=s.batches,facilities=fac,routes=routes,medicines=meds,suppliers=sups,horizon_days=s.horizon_days,budget=100000)


def test_service_falls_back_when_milp_candidate_fails_realized_fefo(monkeypatch):
    from dataclasses import replace
    import medsupply.service as service

    original=generate_scenario(seed=11,facility_count=4,medicine_count=3,horizon_days=21,archetype='mixed')
    batch=next(b for b in original.batches if any(
        r.source_facility_id==b.facility_id and r.transit_days+2 < b.expiry_day
        for r in original.routes
    ))
    route=next(r for r in original.routes if r.source_facility_id==batch.facility_id and r.transit_days+2 < batch.expiry_day)
    # Force realized day-zero consumption to exhaust all stock for this source/medicine
    # before the candidate's day-one dispatch. Forecasts remain history-derived.
    total=sum(b.quantity for b in original.batches if b.facility_id==batch.facility_id and b.medicine_id==batch.medicine_id)
    from medsupply.models import DailyDemand
    demand=tuple(d for d in original.demand if not (d.facility_id==batch.facility_id and d.medicine_id==batch.medicine_id and d.day==0))
    altered=replace(original,demand=(*demand,DailyDemand(batch.facility_id,batch.medicine_id,0,total+100)))
    monkeypatch.setattr(service,'generate_scenario',lambda **kwargs: altered)
    monkeypatch.setattr(service,'validate_plan',lambda *args,**kwargs: ())
    monkeypatch.setattr(service,'validate_forecast_replay',lambda *args,**kwargs: ())
    monkeypatch.setattr(service,'validate_donor_stress',lambda *args,**kwargs: ())
    invalid=Plan((TransferAction('FORCED-REALIZED-FAIL',batch.batch_id,batch.medicine_id,
        route.source_facility_id,route.destination_facility_id,1,1,route.transit_days,batch.expiry_day),),(), 'milp_incumbent')
    monkeypatch.setattr(service,'plan_milp',lambda *args,**kwargs: invalid)
    monkeypatch.setattr(service,'plan_greedy',lambda *args,**kwargs: Plan(status='greedy_fallback'))

    result=service.run_scenario(seed=11,facilities=4,medicines=3,horizon=21,archetype='mixed',budget=100000,solver_seconds=1.5)
    assert result['plan'].status=='greedy_fallback'
    assert result['planner_diagnostics']['selected_policy']=='greedy'
    assert result['planner_diagnostics']['realized_replay_fallbacks']
    assert not result['issues']
    assert result['metrics']==evaluate_plan(altered,result['plan'])


def test_all_named_archetypes_complete_end_to_end():
    names=['mixed','balanced','surplus-only','all-short','near-expiry','late-po','empty-facility','zero-demand','day-zero-stockout']
    for name in names:
        r=run_scenario(seed=13,facilities=3,medicines=2,horizon=14,archetype=name,budget=100000,solver_seconds=1)
        assert not r['issues'], (name,r['issues'])
        assert r['metrics']['unmet_units'] >= 0
        assert r['plan'].status


def test_zero_budget_does_not_create_purchase_orders():
    r=run_scenario(seed=19,facilities=3,medicines=2,horizon=14,archetype='all-short',budget=0)
    assert not r['plan'].orders
    assert not r['issues']

def test_optimizer_does_not_depend_on_future_realized_demand():
    from dataclasses import replace
    from medsupply.planning import plan_milp
    s=generate_scenario(seed=27,facility_count=3,medicine_count=2,horizon_days=14,archetype='mixed')
    f=build_forecasts(s)
    altered=replace(s,demand=tuple(type(d)(d.facility_id,d.medicine_id,d.day,d.quantity+1000) for d in s.demand))
    p1=plan_milp(s,f,budget=100000,time_limit=20)
    p2=plan_milp(altered,f,budget=100000,time_limit=20)
    assert p1.transfers==p2.transfers
    assert p1.orders==p2.orders

def test_selected_plan_passes_historical_only_donor_stress_certificate():
    from medsupply.planning import validate_donor_stress
    r=run_scenario(seed=42,facilities=4,medicines=4,horizon=21,archetype='mixed',budget=100000)
    assert not validate_donor_stress(r['scenario'],r['plan'],r['forecasts'],paths=200,seed=42,stress_demands=r['stress_demands'])

def test_expired_on_arrival_pipeline_is_not_counted_as_available_supply():
    from dataclasses import replace
    from medsupply.models import Arrival
    from medsupply.planning import _usable_committed_arrivals
    s=generate_scenario(seed=4,facility_count=2,medicine_count=2,horizon_days=14,archetype='all-short')
    bad=Arrival('PO-EXPIRED','FAC-001','MED-001',999,3,3)
    good=Arrival('PO-GOOD','FAC-001','MED-001',7,3,5)
    altered=replace(s,arrivals=(*s.arrivals,bad,good))
    assert _usable_committed_arrivals(altered,'FAC-001','MED-001') == _usable_committed_arrivals(s,'FAC-001','MED-001')+7


def test_run_scenario_survives_short_solver_limit_seed_sweep():
    # Regression: time-limited MILP incumbents (seeds 7, 11) once crashed realized-demand replay.
    for seed in (7, 11):
        r = run_scenario(seed=seed, facilities=4, medicines=3, horizon=21, archetype='mixed', budget=100000, solver_seconds=1.5)
        assert not r['issues'], (seed, r['issues'])
        assert r['metrics']['unmet_units'] >= 0
