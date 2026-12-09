"""Synthetic held-out forecast and calibration comparison; not clinical validation."""
import argparse, hashlib, importlib, json, tempfile, zipfile
from pathlib import Path
from dataclasses import asdict
import numpy as np
from verify_optimizer_equivalence import EXPECTED, load_package


def sample(kind, seed):
    rng=np.random.default_rng(seed); t=np.arange(104)
    if kind=='poisson': return rng.poisson(15,104)
    if kind=='weekly': return rng.poisson(14+9*np.sin(2*np.pi*t/7))
    if kind=='lumpy': return rng.binomial(1,.2,104)*rng.poisson(30,104)
    if kind=='shift': return rng.poisson(np.where(t<90,8,25))
    return np.zeros(104,dtype=int)


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--archive',type=Path,required=True);p.add_argument('--output',type=Path,required=True);a=p.parse_args()
    assert hashlib.sha256(a.archive.read_bytes()).hexdigest()==EXPECTED
    report={}
    with tempfile.TemporaryDirectory() as t:
        with zipfile.ZipFile(a.archive) as z:z.extractall(t)
        old=load_package('cal_old',Path(t)/'prompt-wats-main/src/medsupply');new=load_package('cal_new',Path(__file__).resolve().parents[1]/'src/medsupply')
        fm=[importlib.import_module(p.generator.__package__+'.forecasting') for p in (old,new)]
        rm=[importlib.import_module(p.generator.__package__+'.risk') for p in (old,new)]
        for kind in ('poisson','weekly','lumpy','shift','zero'):
            errors=[];actual=[];cov80=[];cov90=[];prob=[];event=[];base={k:[] for k in ('naive','moving_average_7','seasonal_naive_7')}
            for seed in range(30):
                y=sample(kind,seed);h=y[:90].tolist();v=y[90:];f=[m.forecast_demand(h,horizon=14) for m in fm];assert asdict(f[0])==asdict(f[1]);paths=[np.asarray(m.bootstrap_forecast_paths(x,history=h,paths=300,seed=seed)) for m,x in zip(rm,f)];assert np.array_equal(*paths)
                prediction=np.asarray(f[1].values);errors.extend(prediction-v);actual.extend(v);total=paths[1].sum(axis=1);real=v.sum();threshold=round(prediction.sum());cov80.append(np.quantile(total,.1)<=real<=np.quantile(total,.9));cov90.append(np.quantile(total,.05)<=real<=np.quantile(total,.95));prob.append(np.mean(total>threshold));event.append(real>threshold)
                for k,pred in zip(base,([h[-1]]*14,[np.mean(h[-7:])]*14,h[-7:]*2)):base[k].extend(np.abs(np.asarray(pred)-v))
            e=np.asarray(errors);report[kind]={'mae':float(np.abs(e).mean()),'rmse':float(np.sqrt(np.mean(e**2))),'wape':float(np.abs(e).sum()/sum(actual)) if sum(actual) else None,'bias':float(e.mean()),'coverage80':float(np.mean(cov80)),'coverage90':float(np.mean(cov90)),'predicted_stockout':float(np.mean(prob)),'observed_stockout':float(np.mean(event)),'brier':float(np.mean((np.array(prob)-event)**2)),'baseline_mae':{k:float(np.mean(v)) for k,v in base.items()},'exact_baseline_forecast_and_paths':True}
            print(kind,report[kind],flush=True)
    a.output.write_text(json.dumps(report,indent=2)+'\n')
if __name__=='__main__':main()
