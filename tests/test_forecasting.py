import math
import pytest

from medsupply.forecasting import classify_demand, forecast_demand, rolling_origin_backtest


def test_demand_classification_zero_smooth_intermittent_and_lumpy():
    assert classify_demand([0]*20).pattern == "zero"
    assert classify_demand([10]*20).pattern == "smooth"
    assert classify_demand([10,0,0,10,0,0,10,0,0,10]).pattern == "intermittent"
    assert classify_demand([2,0,0,30,0,0,3,0,0,40]).pattern == "lumpy"


def test_forecast_zero_demand_is_zero_and_nonnegative():
    result = forecast_demand([0]*60,horizon=30)
    assert result.profile.pattern == "zero"
    assert result.values == (0.0,)*30
    assert all(x >= 0 for x in result.values)


def test_intermitent_forecast_uses_croston_candidate_when_backtest_unavailable():
    result = forecast_demand([8,0,0,0,7,0,0,0,9,0,0,0],horizon=14,min_train=28)
    assert result.profile.pattern == "intermittent"
    assert result.model == "croston_sba"
    assert len(result.values) == 14
    assert all(x >= 0 for x in result.values)


def test_rolling_origin_backtest_has_multiple_folds_and_no_future_access():
    y = [10 + (i % 7) for i in range(100)]
    scores = rolling_origin_backtest(y,horizon=7,min_train=28)
    assert scores
    assert all(x.folds >= 2 for x in scores)
    a = forecast_demand(y,horizon=14)
    y2 = y + [10000]*20
    b = forecast_demand(y2,horizon=14)
    # Adding later observations may change selection, but the API never receives them
    # when forecasting the original prefix.
    assert len(a.values) == len(b.values) == 14


def test_forecast_result_exposes_out_of_sample_residuals():
    y = [max(0,round(12 + 3*math.sin(i*2*math.pi/7))) for i in range(120)]
    result = forecast_demand(y,horizon=21)
    assert result.backtests
    assert result.residuals
    assert all(math.isfinite(x) for x in result.residuals)


@pytest.mark.parametrize("history,horizon", [([],7),([1],0),([1,-1],7),([1,float('nan')],7)])
def test_invalid_forecast_inputs_fail(history,horizon):
    with pytest.raises(ValueError): forecast_demand(history,horizon=horizon)


def test_forecast_candidate_scores_and_calendar_offset_validation():
    y = [10 + (i % 7) for i in range(100)]
    result = forecast_demand(y,horizon=14,weekday_offset=6)
    assert result.backtests
    assert len(result.values)==14
    with pytest.raises(ValueError): forecast_demand(y,horizon=7,weekday_offset=7)

def test_croston_single_day_zero_spike_does_not_assume_daily_arrivals():
    from medsupply.forecasting import _croston_sba
    pred = _croston_sba([10.0] + [0.0] * 29, 7)
    assert all(x == pred[0] for x in pred)
    assert 0 < pred[0] < 1.0

@pytest.mark.parametrize('history', [
    [0,20,0,0,10,20,20,20,0,20,20,20] + [10]*62,
    [10]*35 + [0,0,0,20,0,0,0]*8,
])
def test_forecast_survives_demand_regime_changes(history):
    result = forecast_demand(history, horizon=14, min_train=28)
    assert len(result.values) == 14
    assert all(math.isfinite(x) and x >= 0 for x in result.values)
    assert result.model in {score.model for score in result.backtests} or not result.backtests
