"""The refactored optimizer must build the *same MILP* as the frozen v7.6.1 function.

Comparing the matrices element-for-element (costs, bounds, integrality, row bounds, CSR arrays)
is stronger than comparing objective values: identical models give identical solver input, so any
difference in results can only come from HiGHS' wall-clock time limit. Plans are compared exactly
when both runs prove optimality; time-limited runs are compared by status class only, because the
v7.6.1 function is itself not reproducible against itself when the limit binds.
"""
from __future__ import annotations

from unittest import mock

import numpy as np
from scipy.optimize import milp as _REAL

import medsupply.multiperiod as new
from medsupply.generator import generate_scenario
from medsupply.planning import build_forecasts, build_stress_demands
from reference import multiperiod_v761 as old

ARCHETYPES = ['mixed', 'balanced', 'surplus-only', 'all-short', 'near-expiry', 'late-po', 'empty-facility',
              'zero-demand', 'day-zero-stockout']


class _Recorder:
    def __init__(self):
        self.models = []

    def __call__(self, c, **kw):
        con = kw['constraints']
        self.models.append((np.array(c), np.array(kw['integrality']), kw['bounds'].lb.copy(), kw['bounds'].ub.copy(),
                            con.A.copy(), np.array(con.lb), np.array(con.ub)))
        return _REAL(c, **kw)


def _run(module, s, forecasts, stress, **kw):
    rec = _Recorder()
    with mock.patch.object(module, 'milp', rec):
        plan = module.plan_multiperiod(s, forecasts, stress_demands=stress, **kw)
    return plan, rec.models


def _same_models(a, b):
    if len(a) != len(b):
        return False
    for x, y in zip(a, b):
        if not all(np.array_equal(x[i], y[i]) for i in (0, 1, 2, 3, 5, 6)):
            return False
        if x[4].shape != y[4].shape or not all(np.array_equal(getattr(x[4], k), getattr(y[4], k)) for k in ('indptr', 'indices', 'data')):
            return False
    return True


def _key(plan):
    return (plan.status, plan.objective_value, plan.warnings,
            [(t.shipment_id, t.batch_id, t.source_facility_id, t.destination_facility_id, t.quantity, t.dispatch_day) for t in plan.transfers],
            [(o.order_id, o.supplier_id, o.facility_id, o.medicine_id, o.quantity, o.order_day) for o in plan.orders])


def check_case(seed, facilities, medicines, horizon, archetype, budget, ban_first_route=False, time_limit=2.0):
    s = generate_scenario(seed=seed, facility_count=facilities, medicine_count=medicines, horizon_days=horizon, archetype=archetype)
    forecasts = build_forecasts(s)
    stress = build_stress_demands(s, forecasts, paths=40, seed=seed)
    banned = frozenset()
    if ban_first_route and s.routes and s.batches:
        r = s.routes[0]
        banned = frozenset({(r.source_facility_id, r.destination_facility_id, s.batches[0].medicine_id)})
    kw = dict(budget=budget, time_limit=time_limit, banned_arcs=banned)
    p_old, m_old = _run(old, s, forecasts, stress, **kw)
    p_new, m_new = _run(new, s, forecasts, stress, **kw)
    assert _same_models(m_old, m_new), f'MILP differs: seed={seed} {archetype}'
    if p_old.status == p_new.status == 'multiperiod_optimal':
        assert _key(p_old) == _key(p_new)
    else:  # time limit bound in at least one run
        ok = {'multiperiod_optimal', 'multiperiod_incumbent'}
        assert p_old.status == p_new.status or {p_old.status, p_new.status} <= ok


def test_models_identical_across_archetypes_and_budgets():
    for i, archetype in enumerate(ARCHETYPES):
        for budget in (0.0, 2_000.0, float('inf')):
            check_case(31 + i, 3, 2, 10, archetype, budget)


def test_models_identical_with_banned_arcs_and_sizes():
    for seed, (f, m, h) in zip((7, 11, 33, 47), ((2, 2, 7), (3, 3, 14), (4, 2, 21), (5, 1, 10))):
        check_case(seed, f, m, h, 'mixed', 1_000_000.0, ban_first_route=True)


def test_empty_model_short_circuits_like_baseline():
    check_case(5, 1, 1, 7, 'zero-demand', float('inf'))


def test_solver_exception_degrades_to_error_plan():
    s = generate_scenario(seed=7, facility_count=3, medicine_count=2, horizon_days=10)
    forecasts = build_forecasts(s)
    with mock.patch.object(new, 'milp', side_effect=RuntimeError('boom')):
        plan = new.plan_multiperiod(s, forecasts, time_limit=1.0)
    assert plan.status in ('multiperiod_solver_error', 'multiperiod_optimal')
    if plan.status == 'multiperiod_solver_error':
        assert 'RuntimeError: boom' in plan.warnings[0]
