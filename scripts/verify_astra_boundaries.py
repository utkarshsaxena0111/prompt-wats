"""Reproduce the intentional lot-identity fix and compare independent full replays."""
import argparse
import hashlib
import importlib
import json
import tempfile
import zipfile
from dataclasses import replace
from pathlib import Path
from verify_optimizer_equivalence import EXPECTED, load_package, cases, prepare


def collision(pkg):
    name = pkg.generator.__package__
    m = importlib.import_module(name + '.models')
    f = importlib.import_module(name + '.forecasting')
    s = pkg.generator.SyntheticScenario(('A',), ('M1', 'M2'),
        (m.Batch('shared', 'A', 'M1', 2, 10), m.Batch('shared', 'A', 'M2', 7, 10)),
        (), (), (m.DailyDemand('A', 'M1', 0, 2), m.DailyDemand('A', 'M2', 0, 7)), (),
        (pkg.generator.Facility('A', True, 100),), (), (), 2, 1, 1, 'oracle', 0, 0)
    fc = {('A', k): f.ForecastResult('oracle', f.DemandProfile(1, 0, 1, q, 'smooth'), (float(q), 0.), (), ()) for k,q in [('M1',2),('M2',7)]}
    plan = pkg.planning.plan_milp(s, fc, budget=0, time_limit=2)
    return {'status': plan.status, 'objective': plan.objective_value}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--archive',type=Path,required=True); p.add_argument('--output',type=Path,required=True)
    p.add_argument('--count',type=int,default=64)
    a=p.parse_args(); assert hashlib.sha256(a.archive.read_bytes()).hexdigest()==EXPECTED
    report={'collision':{},'cases':[],'errors':[]}
    with tempfile.TemporaryDirectory() as t:
        with zipfile.ZipFile(a.archive) as z: z.extractall(t)
        old=load_package('boundary_old',Path(t)/'prompt-wats-main/src/medsupply')
        new=load_package('boundary_new',Path(__file__).resolve().parents[1]/'src/medsupply')
        report['collision']={'baseline':collision(old),'astra':collision(new)}
        assert report['collision']['astra']['status']=='multiperiod_optimal'
        print('Collision:',report['collision'],flush=True)
        for i,c in enumerate(list(cases())[:a.count]):
            try:
                s,fc,stress,banned=prepare(new,c)
                candidates=new.service.plan_candidates(s,fc,c['budget'],stress,banned_arcs=banned,time_limit=.001 if i%3==0 else .08)
                policy,plan,metrics,attempts=new.service.select_replayable_plan(s,candidates,fc,c['budget'],stress)
                assert plan is not None and metrics is not None
                assert metrics==new.planning.evaluate_plan(s,plan)
                assert metrics['served_units']+metrics['unmet_units']==metrics['demand_units']
                specs=new.planning.scenario_specs(s); meds,facilities,routes,suppliers=specs
                assert not new.domain.validate_plan(plan,batches=s.batches,facilities=facilities,routes=routes,medicines=meds,suppliers=suppliers,horizon_days=s.horizon_days,budget=c['budget'])
                assert not new.planning.validate_forecast_replay(s,plan,fc)
                assert not new.planning.validate_donor_stress(s,plan,fc,stress_demands=stress)
                shipments,orders=new.planning.plan_to_replay(plan)
                sim=new.fefo.simulate_fefo(s.batches,s.demand,horizon_days=s.horizon_days,arrivals=(*s.arrivals,*orders),safety_stocks=s.safety_stocks,shipments=shipments,record_ledger=True,storage_capacity_by_facility={x.facility_id:x.storage_capacity for x in s.facility_data})
                inbound=sum(x.quantity for x in s.batches)+sum(x.quantity for x in (*s.arrivals,*orders) if x.arrival_day<s.horizon_days)
                accounted=sim.total_served+sim.total_expired+sum(x.quantity for x in sim.unresolved_batches)+sim.quantity_in_transit_at_horizon
                assert inbound==accounted,(inbound,accounted)
                report['cases'].append({'seed':c['seed'],'policy':policy,'milp_status':candidates[0][1].status,'solver_seconds':.001 if i%3==0 else .08,'conservation':True,'attempts':attempts})
                print(c['seed'],policy,'PASS',flush=True)
            except Exception as e:
                report['errors'].append({'case':c,'error':repr(e)}); print(c['seed'],'FAIL',repr(e),flush=True)
    a.output.write_text(json.dumps(report,indent=2)+'\n')
    return bool(report['errors'])
if __name__=='__main__': raise SystemExit(main())
