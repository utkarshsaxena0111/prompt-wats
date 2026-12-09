"""Reproducible policy benchmark; future realizations are used only for scoring."""
from __future__ import annotations
import argparse,csv
from pathlib import Path
from medsupply.generator import generate_scenario
from medsupply.planning import build_forecasts,plan_greedy,plan_milp,plan_milp_static,evaluate_plan,scenario_specs,validate_donor_stress,validate_forecast_replay,build_stress_demands
from medsupply.domain import validate_plan, Plan

ARCHETYPES=['mixed','balanced','surplus-only','all-short','near-expiry','late-po','empty-facility','zero-demand','day-zero-stockout']

def main():
    ap=argparse.ArgumentParser();ap.add_argument('--seeds',type=int,default=5);ap.add_argument('--facilities',type=int,default=4);ap.add_argument('--medicines',type=int,default=4);ap.add_argument('--horizon',type=int,default=21);ap.add_argument('--out',default='benchmark-results.csv');args=ap.parse_args()
    rows=[]
    for seed in range(args.seeds):
        for arch in ARCHETYPES:
            s=generate_scenario(seed=seed,facility_count=args.facilities,medicine_count=args.medicines,horizon_days=args.horizon,archetype=arch)
            forecasts=build_forecasts(s);stress=build_stress_demands(s,forecasts,paths=200,seed=seed);meds,fs,routes,sups=scenario_specs(s)
            no_action=Plan()
            greedy=plan_greedy(s,forecasts,budget=1_000_000,stress_demands=stress)
            static=plan_milp_static(s,forecasts,budget=1_000_000,time_limit=1.5,stress_demands=stress)
            milp=plan_milp(s,forecasts,budget=1_000_000,time_limit=1.5,stress_demands=stress)
            candidates={'no_action':no_action,'greedy':greedy,'static_milp':static,'multiperiod_milp':milp}
            row={'seed':seed,'archetype':arch}
            for name,plan in candidates.items():
                issues=validate_plan(plan,batches=s.batches,facilities=fs,routes=routes,medicines=meds,suppliers=sups,horizon_days=s.horizon_days,budget=1_000_000)
                replay_ok=not validate_forecast_replay(s,plan,forecasts) if not issues else False
                stress_ok=not validate_donor_stress(s,plan,forecasts,paths=200,seed=seed,stress_demands=stress) if not issues and replay_ok else False
                valid=not issues and replay_ok and stress_ok
                row[f'{name}_status']=plan.status;row[f'{name}_valid']=int(valid)
                row[f'{name}_transfers']=len(plan.transfers);row[f'{name}_orders']=len(plan.orders)
                if valid:
                    metrics=evaluate_plan(s,plan)
                    for k,v in metrics.items():
                        if isinstance(v,(int,float)):row[f'{name}_{k}']=v
                else:
                    row[f'{name}_unmet_units']='';row[f'{name}_expired_units']='';row[f'{name}_safety_shortfall_unit_days']=''
            # Selection follows production logic: first valid MILP, then valid greedy, else no action.
            chosen=('multiperiod_milp' if row['multiperiod_milp_valid'] else
                    'static_milp' if row['static_milp_valid'] else
                    'greedy' if row['greedy_valid'] else 'no_action')
            row['selected_policy']=chosen
            for k in ('unmet_units','expired_units','safety_shortfall_unit_days'):
                row[f'selected_{k}']=row.get(f'{chosen}_{k}',0)
            row['candidate_validation_failures']=int(not row['multiperiod_milp_valid'])+int(not row['static_milp_valid'])+int(not row['greedy_valid'])
            row['selected_plan_valid']=int(row['no_action_valid'] if chosen=='no_action' else row[f'{chosen}_valid'])
            rows.append(row)
    path=Path(args.out);path.parent.mkdir(parents=True,exist_ok=True)
    with path.open('w',newline='') as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)
    print(f'Wrote {len(rows)} scenarios to {path}')
if __name__=='__main__':main()
