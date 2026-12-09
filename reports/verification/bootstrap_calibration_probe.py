import sys; sys.path.insert(0,'src')
import numpy as np
from medsupply.forecasting import forecast_demand
from medsupply.risk import bootstrap_forecast_paths
rng=np.random.default_rng(1)
def gen(kind,n):
    t=np.arange(n)
    if kind=='smooth_seasonal': mu=20*(1+0.3*np.sin(2*np.pi*t/7)); return rng.poisson(mu)
    if kind=='overdispersed': mu=15*(1+0.25*np.sin(2*np.pi*t/7)); return rng.negative_binomial(5,5/(5+mu))
    if kind=='intermittent': return rng.binomial(1,0.25,n)*rng.poisson(8,n)
    if kind=='trend': mu=10+0.15*t; return rng.poisson(mu)
for kind in ['smooth_seasonal','overdispersed','intermittent','trend']:
    cov80=cov90=0;N=120;mods={}
    for _ in range(N):
        y=gen(kind,120); hist,fut=y[:90],y[90:]
        f=forecast_demand([float(x) for x in hist],horizon=30); mods[f.model]=mods.get(f.model,0)+1
        P=np.array(bootstrap_forecast_paths(f,history=[float(x) for x in hist],paths=300,seed=3)).sum(1)
        tot=fut.sum()
        cov80+= np.percentile(P,10)<=tot<=np.percentile(P,90)
        cov90+= np.percentile(P,5)<=tot<=np.percentile(P,95)
    print(kind,'nominal80 emp',round(cov80/N,2),'nominal90 emp',round(cov90/N,2),mods)
