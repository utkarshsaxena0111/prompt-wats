# Repeated performance comparison

Final run: eight isolated process runs, two per version/workload; zero errors. Seed 42, mixed demand, budget 100000, solver limit 0.05 seconds. Small 2 facilities × 2 medicines × 14 days; large 5 × 3 × 28 days. Three construction/solve/full-plan samples, five FEFO/forecast samples and twenty store samples per process. API requests via ASGI. Whole-process peak RSS includes native solver and dependencies. Large workload uses preloaded scenario for read-only API, not scenario creation. Earlier 12-process pre-projection run retained separately. Final raw data: `reports/final/performance-final.json`.

Reproduce: `python scripts/benchmark_final.py --archive ../prompt-wats-main.zip --output reports/final/performance-final.json --process-repetitions 2`

All time values in ms: median [min, max]; n per version.

## small 

| Measurement | Baseline | Candidate | n |
|---|---:|---:|---:|
| construction | 8.3171 [7.8309, 11.0431] | 7.1233 [6.0090, 12.4101] | 6 |
| solve_total | 117.2227 [114.1005, 127.5931] | 116.4019 [113.3789, 121.4970] | 6 |
| full_plan | 164.1619 [159.1864, 168.4472] | 172.0854 [161.9027, 204.5298] | 6 |
| forecast | 6.2342 [5.9034, 6.6402] | 7.0656 [6.0140, 8.0640] | 10 |
| fefo | 0.5944 [0.5378, 0.7186] | 0.7460 [0.5627, 0.9405] | 10 |
| api_create | 391.7415 [379.0174, 471.2885] | 375.4980 [363.5610, 410.7188] | 4 |
| api_detail | 3.2161 [2.7884, 4.4830] | 4.3733 [3.8614, 5.3775] | 10 |
| api_assistant | 0.9262 [0.7729, 1.2396] | 1.6044 [1.3471, 3.6857] | 10 |
| store_put | 0.0001 [0.0001, 0.0012] | 3.3574 [3.0079, 30.4577] | 40 |
| store_read | 0.0001 [0.0001, 0.0005] | 3.1896 [2.8688, 4.0401] | 40 |

baseline: peak RSS (MiB) [168.8, 169.0]; solver status counts {1: 6}.

candidate: peak RSS (MiB) [170.0, 170.0]; solver status counts {1: 6}.

## large 

| Measurement | Baseline | Candidate | n |
|---|---:|---:|---:|
| construction | 1305.0713 [1277.8297, 1387.2697] | 220.3051 [198.9620, 248.4980] | 6 |
| solve_total | 1529.0550 [1493.1489, 1805.9286] | 434.5670 [403.6609, 468.2561] | 6 |
| full_plan | 1748.2933 [1698.0183, 1809.4445] | 701.4825 [670.1797, 731.7214] | 6 |
| forecast | 22.5504 [21.6104, 27.3982] | 24.2601 [21.3769, 26.4677] | 10 |
| fefo | 4.5646 [4.2459, 5.5165] | 4.7952 [4.2726, 10.2821] | 10 |
| api_detail | 9.2520 [8.5555, 14.2294] | 12.5502 [11.8087, 16.1837] | 10 |
| api_assistant | 1.1647 [1.0174, 1.6393] | 1.8662 [1.5418, 2.4035] | 10 |
| store_put | 0.0002 [0.0001, 0.0012] | 14.0013 [12.8978, 84.5991] | 40 |
| store_read | 0.0001 [0.0001, 0.0004] | 13.4400 [12.6997, 17.0528] | 40 |

baseline: peak RSS (MiB) [248.8, 249.8]; solver status counts {1: 6}.

candidate: peak RSS (MiB) [249.2, 249.1]; solver status counts {1: 6}.

Large model construction and full planning substantially faster in this local experiment. Small full planning and some read-only requests slower. Ownership copies are intentionally more expensive than baseline reference-only cache operations. Narrow read projections reduce but do not remove isolation overhead. Forecast/FEFO code is unchanged on tested valid inputs; small measured differences can reflect runtime noise. All time-limited solves reached status 1; end-to-end solve time includes construction. No browser benchmark, sustained production load, controlled hardware comparison, or official Efficiency score verification. Do not treat these limited distributions as proof of no regression.
