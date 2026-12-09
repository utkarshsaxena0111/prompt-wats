"""validation.validate_plan must return identical issues (code, message, ORDER) to the frozen v7.6.1 function."""
from __future__ import annotations

import random
from dataclasses import replace

from medsupply.domain import Plan
from medsupply.generator import generate_scenario
from medsupply.planning import build_forecasts, build_stress_demands, plan_greedy, scenario_specs
from medsupply.validation import validate_plan
from reference.validate_plan_v761 import validate_plan as validate_plan_v761


def _mutate(plan, horizon, rnd):
    transfers, orders = list(plan.transfers), list(plan.orders)
    for _ in range(rnd.randint(1, 4)):
        kind = rnd.choice(['tq', 'td', 'tx', 'tr', 'tm', 'tl', 'oq', 'od', 'op', 'oa', 'ox', 'dup'])
        if kind.startswith('t') and transfers:
            i = rnd.randrange(len(transfers)); t = transfers[i]
            transfers[i] = {'tq': lambda: replace(t, quantity=rnd.choice([0, -3, 10**6, t.quantity * 3])),
                            'td': lambda: replace(t, dispatch_day=rnd.choice([-1, 99, horizon - 1])),
                            'tx': lambda: replace(t, destination_facility_id='ZZ'),
                            'tr': lambda: replace(t, transit_days=t.transit_days + 1),
                            'tm': lambda: replace(t, medicine_id='nope'),
                            'tl': lambda: replace(t, expiry_day=t.expiry_day + 1)}[kind]()
        elif kind.startswith('o') and orders:
            i = rnd.randrange(len(orders)); o = orders[i]
            orders[i] = {'oq': lambda: replace(o, quantity=rnd.choice([0, 1, o.quantity + 1, 10**9])),
                         'od': lambda: replace(o, order_day=rnd.choice([-1, horizon])),
                         'op': lambda: replace(o, unit_cost=o.unit_cost * 1.5),
                         'oa': lambda: replace(o, arrival_day=o.arrival_day + 1),
                         'ox': lambda: replace(o, supplier_id='SX')}[kind]()
        elif kind == 'dup':
            if transfers: transfers.append(transfers[0])
            elif orders: orders.append(orders[0])
    return Plan(tuple(transfers), tuple(orders))


def test_issue_lists_identical_on_mutated_plans():
    compared = non_empty = 0
    for seed in (7, 11, 31, 40, 52, 63, 33, 34, 35, 36, 37, 38):
        s = generate_scenario(seed=seed, facility_count=4, medicine_count=3, horizon_days=14,
                              archetype=['mixed', 'near-expiry', 'all-short', 'late-po'][seed % 4])
        forecasts = build_forecasts(s)
        base = plan_greedy(s, forecasts, budget=1e6, stress_demands=build_stress_demands(s, forecasts, paths=30, seed=seed))
        meds, fs, routes, sups = scenario_specs(s)
        kw = dict(batches=s.batches, facilities=fs, routes=routes, medicines=meds, suppliers=sups, horizon_days=s.horizon_days)
        rnd = random.Random(seed)
        for plan in [base] + [_mutate(base, s.horizon_days, rnd) for _ in range(8)]:
            for budget in (float('inf'), 1000.0, 0.0):
                a = [(x.code, x.message) for x in validate_plan_v761(plan, budget=budget, **kw)]
                b = [(x.code, x.message) for x in validate_plan(plan, budget=budget, **kw)]
                assert a == b
                compared += 1; non_empty += bool(a)
    assert compared >= 300 and non_empty > 50  # the mutations must actually exercise the checks


def test_domain_reexport_is_the_same_function():
    from medsupply import domain
    assert domain.validate_plan is validate_plan
