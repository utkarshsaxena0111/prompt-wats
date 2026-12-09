import sys,time,itertools
sys.path.insert(0,'src')
from medsupply.service import run_scenario
arch=["mixed","near-expiry","all-short","late-po","surplus-only","empty-facility"]
cfgs=[(4,3,21),(3,2,14)]
seeds=[7,11]+list(range(61,73))
bad=n=0;t0=time.time()
for seed in seeds:
  for a in arch:
    for (f,m,h) in cfgs:
      n+=1
      try:
        r=run_scenario(seed=seed,facilities=f,medicines=m,horizon=h,archetype=a,budget=100000,solver_seconds=1.5)
        if r['issues']: bad+=1;print('ISSUES',seed,a,f,m,h,r['issues'][:1],flush=True)
      except Exception as e: bad+=1;print('EXC',seed,a,f,m,h,str(e)[:100],flush=True)
print('DONE runs',n,'bad',bad,'sec',round(time.time()-t0),flush=True)
