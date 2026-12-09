from medsupply.generator import SyntheticScenario, Facility, Supplier
from medsupply.models import DailyDemand
from medsupply.forecasting import DemandProfile, ForecastResult
from medsupply.planning import plan_milp, validate_forecast_replay, build_forecasts
from medsupply.generator import generate_scenario


def test_multiperiod_optimizer_schedules_later_dispatches_and_orders():
    s = generate_scenario(seed=13, facility_count=3, medicine_count=2,
                          horizon_days=14, archetype='mixed')
    forecasts = build_forecasts(s)
    plan = plan_milp(s, forecasts, budget=100000, time_limit=3)
    assert plan.status.startswith('multiperiod_')
    assert any(x.dispatch_day > 0 for x in plan.transfers)
    assert any(x.order_day > 0 for x in plan.orders)
    assert not validate_forecast_replay(s, plan, forecasts)


def test_tiny_procurement_schedule_matches_exhaustive_day_oracle():
    # One medicine, one site, one supplier, one five-unit demand event.
    s = SyntheticScenario(
        facilities=('A',), medicines=('M',), batches=(), arrivals=(),
        history=(DailyDemand('A', 'M', 0, 0),), demand=(), safety_stocks=(),
        facility_data=(Facility('A', True, 100),), routes=(),
        suppliers=(Supplier('SUP-02', ('M',), 1, 1, 5, 5, True),),
        horizon_days=4, history_days=1, seed=1, archetype='oracle',
        origin_day=0, weekday_offset=0,
    )
    profile = DemandProfile(1.0, 0.0, 1.0, 5.0, 'smooth')
    forecasts = {('A', 'M'): ForecastResult('oracle', profile, (0.0, 0.0, 5.0, 0.0), (), ())}
    plan = plan_milp(s, forecasts, budget=100, time_limit=2)
    assert plan.status == 'multiperiod_optimal'
    assert len(plan.orders) == 1
    assert plan.orders[0].quantity == 5
    # Enumerating the only useful order days: day 0 incurs one extra day of
    # holding, day 1 arrives exactly for demand, and day 2 arrives too late.
    oracle = min([(5.0005, 0), (5.0, 1), (755.0, 2)], key=lambda x: x[0])
    assert plan.orders[0].order_day == oracle[1]
    assert plan.orders[0].arrival_day == 2


def test_daily_procurement_can_be_scheduled_after_day_seven():
    # A single shortage on day 10 should permit a day-9 order arriving on day 10.
    s = SyntheticScenario(
        facilities=('A',), medicines=('M',), batches=(), arrivals=(),
        history=(DailyDemand('A', 'M', 0, 0),), demand=(), safety_stocks=(),
        facility_data=(Facility('A', True, 100),), routes=(),
        suppliers=(Supplier('SUP-01', ('M',), 1, 1, 5, 50, True),),
        horizon_days=14, history_days=1, seed=7, archetype='oracle',
        origin_day=0, weekday_offset=0,
    )
    values = tuple(5.0 if day == 10 else 0.0 for day in range(14))
    profile = DemandProfile(1.0, 0.0, 1.0, 5.0, 'smooth')
    forecasts = {('A', 'M'): ForecastResult('oracle', profile, values, (), ())}
    plan = plan_milp(s, forecasts, budget=100, time_limit=5)
    assert plan.status == 'multiperiod_optimal'
    assert len(plan.orders) == 1
    assert plan.orders[0].order_day == 9
    assert plan.orders[0].arrival_day == 10
    assert not validate_forecast_replay(s, plan, forecasts)
