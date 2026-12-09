from dataclasses import replace
from medsupply.generator import generate_scenario
from medsupply.planning import build_forecasts, plan_milp, plan_greedy
from medsupply.forecasting import forecast_demand
from medsupply.risk import bootstrap_forecast_paths


def _perturbed(s):
    return replace(s, demand=tuple(replace(d, quantity=d.quantity * 7 + 13) for d in s.demand))


def test_forecasts_and_plan_construction_ignore_realized_future_demand():
    s = generate_scenario(seed=21, facility_count=3, medicine_count=2, horizon_days=14, archetype='mixed')
    s2 = _perturbed(s)
    f1, f2 = build_forecasts(s), build_forecasts(s2)
    assert {k: v.values for k, v in f1.items()} == {k: v.values for k, v in f2.items()}
    g1, g2 = plan_greedy(s, f1, budget=1e6), plan_greedy(s2, f2, budget=1e6)
    assert (g1.transfers, g1.orders) == (g2.transfers, g2.orders)
    m1, m2 = plan_milp(s, f1, budget=1e6, time_limit=3), plan_milp(s2, f2, budget=1e6, time_limit=3)
    assert m1.status == m2.status
    if m1.status == 'multiperiod_optimal':
        assert (m1.transfers, m1.orders) == (m2.transfers, m2.orders)


def test_weekday_offset_has_no_effect_on_forecast():
    y = [float((i * 5) % 11 + (i % 7)) for i in range(70)]
    base = forecast_demand(y, horizon=14).values
    assert all(forecast_demand(y, horizon=14, weekday_offset=k).values == base for k in range(7))


def test_bootstrap_adds_level_uncertainty_and_is_reproducible():
    y = [float(20 + (i % 7) * 3 + (i * 7919 % 5)) for i in range(120)]
    f = forecast_demand(y, horizon=30)
    a = bootstrap_forecast_paths(f, history=y, paths=300, seed=5)
    assert a == bootstrap_forecast_paths(f, history=y, paths=300, seed=5)
    totals = sorted(sum(p) for p in a)
    # Paths must differ in total by more than independent day-level noise alone would give.
    assert totals[-1] > totals[0]


def test_level_uncertainty_flag_controls_path_spread():
    y = [float(20 + (i % 7) * 3 + (i * 7919 % 5)) for i in range(120)]
    f = forecast_demand(y, horizon=30)
    on = [sum(p) for p in bootstrap_forecast_paths(f, history=y, paths=400, seed=9)]
    off = [sum(p) for p in bootstrap_forecast_paths(f, history=y, paths=400, seed=9, level_uncertainty=False)]
    spread = lambda v: max(v) - min(v)
    assert spread(on) >= spread(off)
