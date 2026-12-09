"""Residual bootstrap and inventory stockout-risk estimation."""
from __future__ import annotations

import random
from dataclasses import dataclass
from math import sqrt
from typing import Sequence

from .fefo import simulate_fefo
from .forecasting import ForecastResult
from .models import Arrival, Batch, DailyDemand, SafetyStock, Shipment


@dataclass(frozen=True, slots=True)
class ProbabilityInterval:
    probability: float
    lower: float
    upper: float
    events: int
    trials: int


@dataclass(frozen=True, slots=True)
class StockoutRisk:
    within_7_days: ProbabilityInterval
    within_14_days: ProbabilityInterval
    within_30_days: ProbabilityInterval
    before_replenishment: ProbabilityInterval
    paths: int
    seed: int


def _wilson(events: int, trials: int, z: float = 1.96) -> ProbabilityInterval:
    if trials <= 0: raise ValueError("trials must be positive")
    p=events/trials; den=1+z*z/trials
    center=(p+z*z/(2*trials))/den
    half=z*sqrt((p*(1-p)+z*z/(4*trials))/trials)/den
    return ProbabilityInterval(p,0.0 if events==0 else max(0.0,center-half),
                               1.0 if events==trials else min(1.0,center+half),events,trials)


def _fold_level_errors(forecast: ForecastResult) -> list[float]:
    """Mean signed error (actual - forecast) of each complete rolling-origin fold.

    Day-level resampling alone ignores level/estimation error, which persists across a
    horizon and dominates multi-week totals. Drawing one fold-level error per path restores
    that persistence (calibration probe: 30-day-total 90% interval coverage rose from
    18-51% to 68-91%). Fewer than three folds gives no usable estimate.
    """
    k=max(1,forecast.fold_size); res=forecast.residuals
    folds=[res[i:i+k] for i in range(0,len(res)-k+1,k)]
    return [sum(f)/k for f in folds] if len(folds)>=3 else []


def bootstrap_forecast_paths(forecast: ForecastResult, *, history: Sequence[float],
                              paths: int = 1000, block_size: int = 7,
                              seed: int = 42, level_uncertainty: bool = True) -> tuple[tuple[int, ...], ...]:
    """Create seeded integer demand paths using block-bootstrap residuals.

    Intermittent/lumpy series use moving blocks of the complete observed demand
    sequence, preserving clustering and occurrence-size dependence. Other profiles
    use moving blocks of rolling-origin forecast errors. With `level_uncertainty`, each
    path also draws one fold-level error (persistent over the horizon); donor stress
    construction disables it to keep its day-level pointwise-P90 definition.
    """
    if paths < 1 or block_size < 1: raise ValueError("paths and block_size must be positive")
    if not history: raise ValueError("history is required for residual bootstrap")
    rng=random.Random(seed); h=len(forecast.values); out=[]
    if forecast.profile.pattern in {"intermittent","lumpy"}:
        observed=[max(0.0,float(x)) for x in history]
        observed_mean=sum(observed)/len(observed)
        target_mean=sum(max(0.0,float(x)) for x in forecast.values)/max(1,h)
        # Preserve runs of zeros, bursts, and the empirical relationship between
        # occurrence and size. Scaling matches the forecast level; it is not a
        # calibrated posterior or a claim of real-world uncertainty calibration.
        scale=(target_mean/observed_mean) if observed_mean>0 else 0.0
        level=_fold_level_errors(forecast) if level_uncertainty else []
        for _ in range(paths):
            # Multiplicative level draw keeps the empirical clustering/zero-run shape.
            factor=max(0.0,(target_mean+rng.choice(level))/target_mean) if level and target_mean>0 else 1.0
            sample=[]
            while len(sample)<h:
                start=rng.randrange(len(observed))
                sample.extend(observed[(start+i)%len(observed)] for i in range(block_size))
            out.append(tuple(max(0,int(round(x*scale*factor))) for x in sample[:h]))
        return tuple(out)
    residuals=list(forecast.residuals)
    level=_fold_level_errors(forecast) if level_uncertainty else []
    if level:
        # Split signed errors into persistent fold level (kept uncentered so systematic
        # bias is corrected rather than hidden) and within-fold day-level noise.
        k=forecast.fold_size; usable=residuals[:len(level)*k]
        residuals=[x-level[i//k] for i,x in enumerate(usable)]
    else:
        if not residuals:
            avg=sum(history)/len(history)
            residuals=[x-avg for x in history]
        residual_mean=sum(residuals)/len(residuals)
        residuals=[x-residual_mean for x in residuals]
    for _ in range(paths):
        shift=rng.choice(level) if level else 0.0
        errors=[]
        while len(errors)<h:
            start=rng.randrange(len(residuals))
            errors.extend(residuals[(start+i)%len(residuals)] for i in range(block_size))
        out.append(tuple(max(0,int(round(forecast.values[i]+shift+errors[i]))) for i in range(h)))
    return tuple(out)


def estimate_stockout_risk(
    forecast: ForecastResult, *, history: Sequence[float], batches: Sequence[Batch],
    facility_id: str, medicine_id: str, horizon_days: int = 30,
    arrivals: Sequence[Arrival] = (), shipments: Sequence[Shipment] = (),
    safety_stock: int = 0, paths: int = 1000, seed: int = 42,
) -> StockoutRisk:
    """Estimate stockout probabilities by replaying sampled paths through FEFO.

    A stockout event means at least one unit of demand is unmet. Before-replenishment
    risk is measured strictly before the first committed arrival at this facility.
    """
    if horizon_days < 1 or horizon_days > len(forecast.values):
        raise ValueError("horizon_days must be within the forecast horizon")
    if safety_stock < 0: raise ValueError("safety_stock must be non-negative")
    sampled=bootstrap_forecast_paths(forecast,history=history,paths=paths,seed=seed)
    arrival_days=[a.arrival_day for a in arrivals if a.facility_id==facility_id and a.medicine_id==medicine_id and a.quantity>0 and a.arrival_day<a.expiry_day and a.arrival_day<horizon_days]
    replenishment=min(arrival_days,default=horizon_days)
    c7=c14=c30=cb=0
    for path in sampled:
        demand=[DailyDemand(facility_id,medicine_id,d,int(path[d])) for d in range(horizon_days)]
        result=simulate_fefo(batches,demand,horizon_days=horizon_days,arrivals=arrivals,
                             shipments=shipments,safety_stocks=[SafetyStock(facility_id,medicine_id,safety_stock)],
                             record_ledger=False)
        stockout_days=[x.day for x in result.daily if x.facility_id==facility_id and x.medicine_id==medicine_id and x.unmet>0]
        if any(d<min(7,horizon_days) for d in stockout_days): c7+=1
        if any(d<min(14,horizon_days) for d in stockout_days): c14+=1
        if stockout_days: c30+=1
        if any(d<replenishment for d in stockout_days): cb+=1
    return StockoutRisk(_wilson(c7,paths),_wilson(c14,paths),_wilson(c30,paths),
                        _wilson(cb,paths),paths,seed)
