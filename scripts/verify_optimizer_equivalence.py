"""Compare the submitted archive and Astra at the actual SciPy MILP boundary.

Usage: PYTHONPATH=src python scripts/verify_optimizer_equivalence.py --archive ../prompt-wats-main.zip --output reports/astra/optimizer.json
No network, no replacement of either source tree. Nonzero exit on failed check.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib
import importlib.util
import json
import sys
import tempfile
import time
import zipfile
from dataclasses import asdict, replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
from scipy.optimize import milp

EXPECTED = 'd245893cbd6708e16a778478abea118e1b0264bf1fb8d399641a0ea24b0c8920'
ARCHETYPES = ('mixed', 'balanced', 'surplus-only', 'all-short', 'near-expiry', 'late-po', 'empty-facility', 'zero-demand', 'day-zero-stockout')


def load_package(name, directory):
    spec = importlib.util.spec_from_file_location(name, directory / '__init__.py', submodule_search_locations=[str(directory)])
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return SimpleNamespace(**{m: importlib.import_module(f'{name}.{m}') for m in ('generator', 'planning', 'multiperiod', 'domain', 'service', 'fefo')})


def prepare(pkg, case):
    s = pkg.generator.generate_scenario(seed=case['seed'], facility_count=case['facilities'], medicine_count=case['medicines'], horizon_days=case['horizon'], archetype=case['archetype'])
    if case.get('closed'):
        s = replace(s, routes=())
    if case.get('no_inventory'):
        s = replace(s, batches=(), arrivals=())
    if case.get('zero_capacity'):
        s = replace(s, routes=tuple(replace(r, vehicle_capacity=0) for r in s.routes))
    if case.get('delayed'):
        s = replace(s, suppliers=tuple(replace(x, lead_time_days=100) for x in s.suppliers))
    if case.get('spike'):
        s = replace(s, demand=tuple(replace(d, quantity=d.quantity*4+17) for d in s.demand))
    fc = pkg.planning.build_forecasts(s)
    stress = pkg.planning.build_stress_demands(s, fc, paths=200, seed=s.seed)
    banned = frozenset()
    if case.get('banned') and s.routes and s.batches:
        r = s.routes[0]
        banned = frozenset((r.source_facility_id, r.destination_facility_id, m) for m in s.medicines)
    return s, fc, stress, banned


def capture(pkg, s, fc, stress, banned, case, mode):
    calls = []
    results = []
    def solver(c, *, integrality, bounds, constraints, options):
        matrix = constraints.A.tocsr()
        calls.append((c.copy(), integrality.copy(), np.asarray(bounds.lb).copy(), np.asarray(bounds.ub).copy(), matrix, np.asarray(constraints.lb).copy(), np.asarray(constraints.ub).copy(), dict(options)))
        if mode == 'error':
            raise RuntimeError('forced solver failure')
        if mode == 'matrix':
            result = SimpleNamespace(x=None, status=1)
        else:
            result = milp(c, integrality=integrality, bounds=bounds, constraints=constraints, options=options)
        results.append(result)
        return result
    started = time.perf_counter()
    with patch.object(pkg.multiperiod, 'milp', solver):
        plan = pkg.multiperiod.plan_multiperiod(s, fc, budget=case['budget'], time_limit=case.get('time_limit', 5), stress_demands=stress, banned_arcs=banned)
    elapsed = time.perf_counter() - started
    assert len(calls) == 1, f'Expected one MILP invocation, got {len(calls)}'
    return calls[0], plan, results[0] if results else None, elapsed


def compare_matrices(a, b):
    names = ('objective', 'integrality', 'lower_variable_bounds', 'upper_variable_bounds', 'matrix', 'lower_constraint_bounds', 'upper_constraint_bounds', 'solver_options')
    for i, name in enumerate(names):
        if i == 4:
            assert a[i].shape == b[i].shape, name
            for field in ('indptr', 'indices', 'data'):
                assert np.array_equal(getattr(a[i], field), getattr(b[i], field)), f'{name}.{field}'
        elif i == 7:
            assert a[i] == b[i], name
        else:
            assert np.array_equal(a[i], b[i]), name


def check_raw_solution(model, result):
    if result is None or result.x is None:
        return None
    c, integrality, lo, hi, A, cl, cu, _ = model
    x = result.x
    row = A @ x
    tol = 1e-5
    assert np.all(x >= lo-tol) and np.all(x <= hi+tol), 'variable bounds'
    assert np.all(np.abs(x[integrality != 0] - np.rint(x[integrality != 0])) <= tol), 'integrality'
    assert np.all(row >= cl-tol) and np.all(row <= cu+tol), 'constraint bounds'
    assert np.isclose(c@x, result.fun, rtol=1e-8, atol=tol), 'objective'
    return float(result.fun)


def replay(pkg, s, fc, plan, stress, budget):
    if plan.status in ('multiperiod_solver_error', 'multiperiod_no_incumbent'):
        return {'status': plan.status}
    meds, fs, routes, sups = pkg.planning.scenario_specs(s)
    issues = pkg.domain.validate_plan(plan, batches=s.batches, facilities=fs, routes=routes, medicines=meds, suppliers=sups, horizon_days=s.horizon_days, budget=budget)
    out = {'static_issues': [asdict(x) for x in issues], 'forecast_issues': pkg.planning.validate_forecast_replay(s, plan, fc), 'donor_issues': pkg.planning.validate_donor_stress(s, plan, fc, stress_demands=stress)}
    try:
        shipments, orders = pkg.planning.plan_to_replay(plan)
        sim = pkg.fefo.simulate_fefo(s.batches, s.demand, horizon_days=s.horizon_days, arrivals=(*s.arrivals,*orders), safety_stocks=s.safety_stocks, shipments=shipments, record_ledger=True, storage_capacity_by_facility={x.facility_id:x.storage_capacity for x in s.facility_data})
        out['realized'] = asdict(sim)
        out['metrics'] = pkg.planning.evaluate_plan(s, plan)
    except (ValueError, AssertionError) as exc:
        out['realized_error'] = f'{type(exc).__name__}: {exc}'
    return out


def cases():
    seeds = [7, 11, *range(31, 73), *range(100, 120)]
    for i, seed in enumerate(seeds):
        yield dict(seed=seed, facilities=1+i%3, medicines=1+i%2, horizon=(7, 10, 14, 21)[i%4], archetype=ARCHETYPES[i%len(ARCHETYPES)], budget=0 if i%5==0 else 100000, closed=i%11==0, no_inventory=i%13==0, zero_capacity=i%17==0, delayed=i%19==0, banned=i%7==0, spike=i%9==0)


def run_case(old, new, case, mode):
    os, of, ost, ob = prepare(old, case)
    ns, nf, nst, nb = prepare(new, case)
    assert asdict(os) == asdict(ns), 'scenario generation changed'
    assert {k:asdict(v) for k,v in of.items()} == {k:asdict(v) for k,v in nf.items()}, 'forecast changed'
    assert [asdict(x) for x in ost] == [asdict(x) for x in nst], 'stress demand changed'
    a, ap, ar, at = capture(old, os, of, ost, ob, case, mode)
    b, bp, br, bt = capture(new, ns, nf, nst, nb, case, mode)
    compare_matrices(a, b)
    result = {'case':case, 'mode':mode, 'matrix_equal':True, 'variables':len(a[0]), 'rows':a[4].shape[0], 'nnz':a[4].nnz, 'baseline_seconds':at, 'astra_seconds':bt, 'baseline_status':ap.status, 'astra_status':bp.status}
    if mode == 'solve':
        result['baseline_objective'] = check_raw_solution(a, ar)
        result['astra_objective'] = check_raw_solution(b, br)
        result['solver_status_equal'] = ar.status == br.status
        result['plan_equal'] = asdict(ap) == asdict(bp)
        result['solver_vector_equal'] = (ar.x is None and br.x is None) or (ar.x is not None and br.x is not None and np.array_equal(ar.x, br.x))
        result['replay_equal'] = replay(old, os, of, ap, ost, case['budget']) == replay(new, ns, nf, bp, nst, case['budget'])
        # Independently exercise selection including greedy and no-action fallback.
        old_c = (('multiperiod_milp', ap), ('greedy', old.planning.plan_greedy(os, of, budget=case['budget'], banned_arcs=ob, stress_demands=ost)), ('no_action', old.domain.Plan()))
        new_c = (('multiperiod_milp', bp), ('greedy', new.planning.plan_greedy(ns, nf, budget=case['budget'], banned_arcs=nb, stress_demands=nst)), ('no_action', new.domain.Plan()))
        def normalized(x):
            return (x[0], asdict(x[1]) if x[1] else None, x[2], x[3])
        result['selection_equal'] = normalized(old.service.select_replayable_plan(os, old_c, of, case['budget'], ost)) == normalized(new.service.select_replayable_plan(ns, new_c, nf, case['budget'], nst))
        if ar.status == br.status == 0:
            assert all(result[k] for k in ('plan_equal','solver_vector_equal','replay_equal','selection_equal')), 'optimal solution mismatch'
        elif not all(result[k] for k in ('plan_equal','solver_vector_equal','replay_equal','selection_equal','solver_status_equal')):
            result['limitation'] = 'Time-limited or nonoptimal solver outputs may differ; matrix equality alone does not establish identical decisions.'
    else:
        assert asdict(ap) == asdict(bp), 'forced-failure handling differs'
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--archive', required=True, type=Path)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--matrix-count', type=int, default=64)
    parser.add_argument('--solve-count', type=int, default=12)
    args = parser.parse_args()
    assert hashlib.sha256(args.archive.read_bytes()).hexdigest() == EXPECTED, 'incorrect baseline archive'
    report = {'archive_sha256':EXPECTED, 'cases':[], 'errors':[]}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    def save():
        args.output.write_text(json.dumps(report, indent=2, default=str)+'\n')
    with tempfile.TemporaryDirectory() as tmp:
        with zipfile.ZipFile(args.archive) as z:
            z.extractall(tmp)
        old = load_package('astra_reference', Path(tmp)/'prompt-wats-main/src/medsupply')
        new = load_package('astra_candidate', Path(__file__).resolve().parents[1]/'src/medsupply')
        work = [(c, 'matrix') for c in list(cases())[:args.matrix_count]]
        work += [(dict(seed=seed, facilities=1+i%2, medicines=1+i%2, horizon=(7,10,14)[i%3], archetype=ARCHETYPES[i%len(ARCHETYPES)], budget=0 if i%4==0 else 100000, closed=i%5==0, delayed=i%7==0, no_inventory=i%6==0, banned=i%3==0, time_limit=.001 if i==11 else 5), 'solve') for i,seed in enumerate([7,11,*range(31,61)][:args.solve_count])]
        work += [(dict(seed=7,facilities=2,medicines=2,horizon=7,archetype='all-short',budget=0), 'error')]
        for i, (case, mode) in enumerate(work):
            try:
                result = run_case(old, new, case, mode)
                report['cases'].append(result)
                print(f'{i+1}/{len(work)} {mode} seed={case["seed"]}: matrix equal', flush=True)
            except Exception as exc:
                report['errors'].append({'case':case,'mode':mode,'error':f'{type(exc).__name__}: {exc}'})
                print(f'{i+1}/{len(work)} FAIL {mode}: {exc}', flush=True)
            save()
    return bool(report['errors'])


if __name__ == '__main__':
    raise SystemExit(main())
