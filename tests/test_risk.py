from medsupply.forecasting import forecast_demand
from medsupply.models import Batch
from medsupply.risk import bootstrap_forecast_paths, estimate_stockout_risk


def test_bootstrap_is_reproducible_and_nonnegative():
    history=[10,12,9,11,10,13,8]*12
    f=forecast_demand(history,horizon=30)
    a=bootstrap_forecast_paths(f,history=history,paths=50,seed=7)
    b=bootstrap_forecast_paths(f,history=history,paths=50,seed=7)
    assert a==b
    assert len(a)==50 and all(len(x)==30 for x in a)
    assert all(v>=0 for path in a for v in path)


def test_intermitent_bootstrap_preserves_zero_occurrence():
    history=[8,0,0,0,7,0,0,0,9,0,0,0]*5
    f=forecast_demand(history,horizon=30)
    paths=bootstrap_forecast_paths(f,history=history,paths=100,seed=3)
    assert any(v==0 for p in paths for v in p)
    assert any(v>0 for p in paths for v in p)


def test_stockout_risk_detects_certain_shortage_and_wilson_bounds():
    history=[10]*60
    f=forecast_demand(history,horizon=30)
    risk=estimate_stockout_risk(f,history=history,
        batches=[Batch("lot-A","FAC-1","MED-1",0,60)],
        facility_id="FAC-1",medicine_id="MED-1",horizon_days=30,paths=100,seed=4)
    assert risk.within_7_days.probability==1.0
    assert risk.within_30_days.probability==1.0
    assert risk.within_7_days.lower <= 1.0 <= risk.within_7_days.upper
    assert risk.paths==100


def test_expired_or_zero_quantity_arrival_does_not_end_before_replenishment_window():
    from medsupply.risk import estimate_stockout_risk
    from medsupply.forecasting import forecast_demand
    from medsupply.models import Batch, Arrival
    forecast=forecast_demand([5]*35,horizon=7)
    risk=estimate_stockout_risk(
        forecast, history=[5]*35, batches=[Batch('b','f','m',1,20)],
        facility_id='f', medicine_id='m', horizon_days=7,
        arrivals=[Arrival('zero','f','m',0,0,10), Arrival('expired','f','m',5,1,1)],
        paths=20, seed=3,
    )
    assert risk.before_replenishment.probability == risk.within_30_days.probability


def test_intermittent_bootstrap_resamples_contiguous_observed_blocks(monkeypatch):
    from medsupply import risk
    monkeypatch.setattr(risk,'_fold_level_errors',lambda forecast: [])  # isolate block shape from level draws
    history=[0,0,0,8,9,10,0,0,0,0,15,16]*8
    f=forecast_demand(history,horizon=24)
    paths=bootstrap_forecast_paths(f,history=history,paths=30,block_size=4,seed=19)
    scale=sum(f.values)/len(f.values)/(sum(history)/len(history))
    allowed={tuple(max(0,int(round(history[(start+i)%len(history)]*scale))) for i in range(4))
             for start in range(len(history))}
    assert all(tuple(path[i:i+4]) in allowed for path in paths for i in range(0,24,4))
