"""Leakage-safe demand classification, forecasting and rolling-origin validation.

The module accepts a historical sequence only. Future scenario realizations are not
part of its API, making accidental train/test leakage harder to introduce.
"""
from __future__ import annotations

from dataclasses import dataclass
from math import sqrt
from statistics import mean
from typing import Callable, Sequence


@dataclass(frozen=True, slots=True)
class DemandProfile:
    adi: float
    cv2: float
    nonzero_fraction: float
    mean_nonzero: float
    pattern: str


@dataclass(frozen=True, slots=True)
class BacktestScore:
    model: str
    folds: int
    mae: float
    rmse: float
    wape: float
    bias: float


@dataclass(frozen=True, slots=True)
class ForecastResult:
    model: str
    profile: DemandProfile
    values: tuple[float, ...]
    backtests: tuple[BacktestScore, ...]
    residuals: tuple[float, ...]
    fold_size: int = 7  # residuals are stored fold-by-fold, `fold_size` signed errors per fold


def _validate(history: Sequence[float], horizon: int) -> list[float]:
    if isinstance(horizon, bool) or not isinstance(horizon, int) or horizon < 1:
        raise ValueError("horizon must be a positive integer")
    values = [float(x) for x in history]
    if not values:
        raise ValueError("history must contain at least one observation")
    if any(x < 0 or not is_finite(x) for x in values):
        raise ValueError("demand observations must be finite and non-negative")
    return values


def is_finite(value: float) -> bool:
    return value == value and value not in (float("inf"), float("-inf"))


def classify_demand(history: Sequence[float]) -> DemandProfile:
    """Classify demand using standard ADI/CV² thresholds (1.32 and 0.49)."""
    values = _validate(history, 1)
    nz = [x for x in values if x > 0]
    if not nz:
        return DemandProfile(float("inf"), 0.0, 0.0, 0.0, "zero")
    adi = len(values) / len(nz)
    avg = mean(nz)
    variance = sum((x - avg) ** 2 for x in nz) / len(nz)
    cv2 = variance / (avg * avg) if avg else 0.0
    intermittent = adi >= 1.32
    variable = cv2 >= 0.49
    pattern = ("lumpy" if variable else "intermittent") if intermittent else ("erratic" if variable else "smooth")
    return DemandProfile(adi, cv2, len(nz) / len(values), avg, pattern)


def _naive(y: list[float], h: int) -> list[float]:
    return [y[-1]] * h


def _moving_average(y: list[float], h: int, window: int = 7) -> list[float]:
    value = mean(y[-min(window, len(y)):])
    return [value] * h


def _ses(y: list[float], h: int, alpha: float = 0.3) -> list[float]:
    level = y[0]
    for value in y[1:]: level = alpha * value + (1 - alpha) * level
    return [max(0.0, level)] * h


def _holt(y: list[float], h: int, alpha: float = 0.35, beta: float = 0.15) -> list[float]:
    if len(y) < 2: return _naive(y, h)
    level = y[0]
    trend = y[1] - y[0]
    for value in y[1:]:
        old = level
        level = alpha * value + (1-alpha) * (level + trend)
        trend = beta * (level-old) + (1-beta) * trend
    return [max(0.0, level + (step+1)*trend) for step in range(h)]


def _croston_sba(y: list[float], h: int, alpha: float = 0.2) -> list[float]:
    nonzero = [(i, x) for i, x in enumerate(y) if x > 0]
    if not nonzero: return [0.0] * h
    z = nonzero[0][1]
    # With only one non-zero event, its inter-arrival interval is unobserved.
    # Use the observation-window length rather than assuming a one-day interval.
    p = float(len(y) if len(nonzero) == 1 else nonzero[0][0] + 1)
    previous = nonzero[0][0]
    for index, value in nonzero[1:]:
        interval = float(index - previous)
        z = alpha * value + (1-alpha) * z
        p = alpha * interval + (1-alpha) * p
        previous = index
    rate = (1-alpha/2) * z / max(p, 1e-9)
    return [max(0.0, rate)] * h


def _seasonal_naive(y: list[float], h: int, period: int = 7) -> list[float]:
    if len(y) < period: return _moving_average(y, h, min(7, len(y)))
    # History is contiguous, so the last `period` observations already encode the weekday
    # phase: forecast step k repeats y[-period + k % period]. No calendar offset is needed.
    return [max(0.0, y[-period + (step % period)]) for step in range(h)]


def _holt_winters_additive(y: list[float], h: int, period: int = 7,
                           alpha: float = 0.3, beta: float = 0.1, gamma: float = 0.2) -> list[float]:
    if len(y) < 2 * period: return _seasonal_naive(y, h, period=period)
    first, second = y[:period], y[period:2*period]
    level = mean(first)
    trend = (mean(second) - mean(first)) / period
    seasonals = [x - level for x in first]
    for t in range(period, len(y)):
        seasonal = seasonals[t % period]
        old_level = level
        level = alpha * (y[t] - seasonal) + (1-alpha) * (level + trend)
        trend = beta * (level-old_level) + (1-beta) * trend
        seasonals[t % period] = gamma * (y[t]-level) + (1-gamma)*seasonal
    return [max(0.0, level+(step+1)*trend+seasonals[(len(y)+step)%period]) for step in range(h)]


Model = Callable[[list[float], int], list[float]]


def _candidate_models(profile: DemandProfile, n: int) -> dict[str, Model]:
    """Return a stable registry so backtest selection is always fit-able.

    Eligibility is intentionally not coupled to the demand class at the final
    origin: regime changes must not leave a selected model absent at refit time.
    Short histories are handled by each model's own deterministic fallback.
    """
    return {
        "naive": _naive,
        "moving_average_7": _moving_average,
        "ses": _ses,
        "holt": _holt,
        "holt_winters_additive": _holt_winters_additive,
        "croston_sba": _croston_sba,
        "seasonal_naive_7": _seasonal_naive,
    }


def _score(model: str, errors: list[float], actual: list[float]) -> BacktestScore:
    mae = mean(abs(e) for e in errors)
    rmse = sqrt(mean(e*e for e in errors))
    denom = sum(actual)
    wape = sum(abs(e) for e in errors) / denom if denom else (0.0 if not any(errors) else float("inf"))
    bias = sum(errors) / len(errors)
    return BacktestScore(model, 0, mae, rmse, wape, bias)


def rolling_origin_backtest(history: Sequence[float], *, horizon: int = 7,
                             min_train: int = 28, step: int | None = None) -> tuple[BacktestScore, ...]:
    """Compare candidates using expanding-window folds; each fold sees past only."""
    y = _validate(history, horizon)
    if min_train < 2: raise ValueError("min_train must be at least 2")
    if len(y) <= min_train + horizon - 1:
        return ()
    step = horizon if step is None else step
    if step < 1: raise ValueError("step must be positive")
    profile = classify_demand(y[:min_train])
    candidates = _candidate_models(profile, len(y))
    errors: dict[str, list[float]] = {name: [] for name in candidates}
    actuals: dict[str, list[float]] = {name: [] for name in candidates}
    folds = {name: 0 for name in candidates}
    for origin in range(min_train, len(y)-horizon+1, step):
        train, test = y[:origin], y[origin:origin+horizon]
        fold_profile = classify_demand(train)
        fold_candidates = _candidate_models(fold_profile, len(train))
        for name in candidates:
            fn = fold_candidates.get(name)
            if fn is None: continue
            pred = fn(train, horizon)
            errors[name].extend(p-a for p,a in zip(pred,test))
            actuals[name].extend(test)
            folds[name] += 1
    scores=[]
    for name in candidates:
        if folds[name]:
            score=_score(name,errors[name],actuals[name])
            scores.append(BacktestScore(score.model,folds[name],score.mae,score.rmse,score.wape,score.bias))
    return tuple(sorted(scores,key=lambda x:(x.wape,x.mae,x.model)))


def forecast_demand(history: Sequence[float], *, horizon: int = 30,
                    weekday_offset: int = 0, backtest_horizon: int = 7,
                    min_train: int = 28) -> ForecastResult:
    """Select a candidate by rolling-origin WAPE and forecast from history only.

    `weekday_offset` is validated but intentionally has NO effect: every model infers
    weekday phase from the position of the contiguous history. It is accepted only for
    call-site compatibility with the scenario's calendar metadata.
    """
    y = _validate(history, horizon)
    if isinstance(weekday_offset,bool) or not isinstance(weekday_offset,int) or not 0<=weekday_offset<7:
        raise ValueError("weekday_offset must be an integer from 0 through 6")
    profile=classify_demand(y)
    scores=rolling_origin_backtest(y,horizon=backtest_horizon,min_train=min_train)
    candidates=_candidate_models(profile,len(y))
    if scores:
        selected=scores[0].model
    elif profile.pattern in {"intermittent","lumpy"}:
        selected="croston_sba" if "croston_sba" in candidates else "naive"
    elif profile.pattern=="zero":
        selected="zero"
    else:
        selected="moving_average_7" if len(y)>1 else "naive"
    if selected=="zero": values=[0.0]*horizon
    else: values=candidates[selected](y,horizon)
    # All forecasts are nonnegative; round only at inventory/order boundaries.
    values=[max(0.0,float(x)) for x in values]
    residuals: tuple[float,...]=()
    if scores:
        # Preserve signed out-of-sample errors from the selected model for bootstrap.
        errors=[]
        for origin in range(min_train,len(y)-backtest_horizon+1,backtest_horizon):
            train=y[:origin]; actual=y[origin:origin+backtest_horizon]
            fold_profile=classify_demand(train); fn=_candidate_models(fold_profile,len(train)).get(selected)
            if fn:
                errors.extend(a-p for p,a in zip(fn(train,backtest_horizon),actual))
        residuals=tuple(errors)
    return ForecastResult(selected,profile,tuple(values),scores,residuals,backtest_horizon)
