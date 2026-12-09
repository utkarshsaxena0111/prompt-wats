"""Repeated isolated-process baseline/candidate measurements. No network or new dependencies.

Model construction excludes HiGHS solve; solve_total includes both. Each worker
uses identical fixed-seed inputs, three construction/solve/full-plan repetitions,
five FEFO/forecast samples and twenty cache samples. API uses actual ASGI requests.
Whole-process peak RSS is Linux KiB, not an incremental allocation measure.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib
import json
import os
import statistics
import subprocess
import sys
import tempfile
import time
import zipfile
from dataclasses import asdict
from pathlib import Path

from verify_optimizer_equivalence import EXPECTED, load_package, prepare, capture


def measure(fn, repeat):
    values = []
    result = None
    for _ in range(repeat):
        start = time.perf_counter()
        result = fn()
        values.append(time.perf_counter() - start)
    return values, result


def worker(root: Path, version: str, size: str, rep: int):
    from fastapi.testclient import TestClient
    try:
        import resource
    except ImportError:
        resource = None
    pkg = load_package('benchmed', root/'src/medsupply')
    f,m,h = (2,2,14) if size=='small' else (5,3,28)
    case = dict(seed=42,facilities=f,medicines=m,horizon=h,archetype='mixed',budget=100000,time_limit=.05)
    s, fc, stress, banned = prepare(pkg,case)
    row = {'version':version,'size':size,'rep':rep,'configuration':case}
    row['construction_seconds'] = [capture(pkg,s,fc,stress,banned,case,'matrix')[3] for _ in range(3)]
    solves = [capture(pkg,s,fc,stress,banned,case,'solve') for _ in range(3)]
    row['solve_total_seconds'] = [x[3] for x in solves]
    row['solver_status'] = [x[2].status for x in solves]
    row['solve_objective'] = [x[1].objective_value for x in solves]
    row['forecast_seconds'], _ = measure(lambda: pkg.planning.build_forecasts(s),5)
    row['fefo_seconds'], _ = measure(lambda: pkg.fefo.simulate_fefo(s.batches,s.demand,
        horizon_days=h,arrivals=s.arrivals,safety_stocks=s.safety_stocks,record_ledger=True),5)
    row['full_plan_seconds'], analysis = measure(lambda: pkg.service.run_scenario(seed=42,facilities=f,
        medicines=m,horizon=h,archetype='mixed',budget=100000,solver_seconds=.05),3)
    row['full_plan_policy'] = analysis['planner_diagnostics']['selected_policy']
    row['full_plan_metrics'] = analysis['metrics']
    api = importlib.import_module('benchmed.api')
    payload = {**analysis,'_revision':0,'_banned_arcs':frozenset()}
    if version=='baseline':
        def put(): api._CACHE['benchmark'] = payload
        def read(): return api._CACHE['benchmark']
    else:
        def put(): api._CACHE.put('benchmark',payload)
        def read(): return api._CACHE['benchmark']
    row['store_put_seconds'], _ = measure(put,20)
    row['store_read_seconds'], _ = measure(read,20)
    os.environ['MEDSUPPLY_RATE_LIMIT']='100000'
    with TestClient(api.app) as client:
        # Full create request on small workload only; large default can run 8s
        # and is represented above by the explicit same-limit full-plan test.
        if size=='small':
            def create():
                response=client.post('/api/scenarios',json={'seed':42,'facilities':f,'medicines':m,'horizon':h,'budget':100000,'archetype':'mixed'})
                response.raise_for_status()
                return response.json()
            row['api_create_seconds'], data=measure(create,2)
            sid=data['scenario_id']
        else:
            sid='benchmark'
        def detail():
            response=client.get(f'/api/scenarios/{sid}/detail')
            response.raise_for_status()
            return response.json()
        def assistant():
            response=client.post(f'/api/scenarios/{sid}/assistant',json={'question':'Where are the biggest shortages?'})
            response.raise_for_status()
            return response.json()
        row['api_detail_seconds'], detail_data=measure(detail,5)
        row['api_assistant_seconds'], _=measure(assistant,5)
        row['api_detail_inventory_records']=len(detail_data['inventory'])
    row['peak_rss_kib']=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss if resource else None
    return row


def main() -> int:
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--archive',type=Path)
    p.add_argument('--output',type=Path)
    p.add_argument('--process-repetitions',type=int,default=3)
    p.add_argument('--worker-root',type=Path)
    p.add_argument('--version',choices=('baseline','candidate'))
    p.add_argument('--size',choices=('small','large'))
    p.add_argument('--rep',type=int,default=0)
    args=p.parse_args()
    if args.worker_root:
        print(json.dumps(worker(args.worker_root,args.version,args.size,args.rep),default=str))
        return 0
    assert args.archive and args.output and hashlib.sha256(args.archive.read_bytes()).hexdigest()==EXPECTED
    candidate=Path(__file__).resolve().parents[1]
    rows=[]; errors=[]
    with tempfile.TemporaryDirectory() as tmp:
        with zipfile.ZipFile(args.archive) as z: z.extractall(tmp)
        roots={'baseline':Path(tmp)/'prompt-wats-main','candidate':candidate}
        for rep in range(args.process_repetitions):
            for size in ('small','large'):
                versions=('baseline','candidate') if rep%2==0 else ('candidate','baseline')
                for version in versions:
                    result=subprocess.run([sys.executable,__file__,'--worker-root',str(roots[version]),'--version',version,'--size',size,'--rep',str(rep)],capture_output=True,text=True,env={**os.environ,'PYTHONDONTWRITEBYTECODE':'1','OPENBLAS_NUM_THREADS':'1','OMP_NUM_THREADS':'1'},timeout=120)
                    if result.returncode:
                        errors.append({'version':version,'size':size,'rep':rep,'exit':result.returncode,'stderr':result.stderr[-4000:]})
                    else:
                        rows.append(json.loads(result.stdout))
                    args.output.write_text(json.dumps({'rows':rows,'errors':errors},indent=2)+'\n')
                    print(version,size,rep,'exit',result.returncode,flush=True)
    return int(bool(errors))


if __name__=='__main__':
    raise SystemExit(main())
