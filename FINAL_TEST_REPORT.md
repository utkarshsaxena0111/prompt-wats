# Final test report

## Executed final backend suite

```
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 python -m coverage run --source=medsupply -m pytest -p no:cacheprovider -o addopts='' -q --tb=short
python -m coverage report -m
python -m coverage json -o reports/final/coverage.json
```

133 passed in 130.12 s; exit 0; zero failures and skips; statement coverage 90.76% (1896/2089). Initial integrated run 124 passed; final refinements added nine tests. All 99 original tests preserved byte-identically. Original suite includes 3000 independent FEFO and 4000 adaptive transfer oracle seeds. Claude frozen reference optimizer and validator retained alongside Astra archive-based comparisons. Full final run includes matrix and validation equivalence regressions plus collision, concurrency, proxy, saturation, nonfinite, malformed identifier and snapshot isolation tests. Historical baseline run 99 passed in 102.83 s was without the same coverage overhead, not a controlled runtime comparison.

## Independent harnesses

Run from project root with baseline ZIP alongside directory; scripts use the original archive as independent reference. See `--help` for options; default reproduction output paths can be overridden:

```
python scripts/verify_optimizer_equivalence.py --archive ../prompt-wats-main.zip --output reports/final/optimizer.json
python scripts/verify_large_models.py --archive ../prompt-wats-main.zip --output reports/final/large-models.json
python scripts/verify_astra_boundaries.py --archive ../prompt-wats-main.zip --output reports/final/boundaries.json
python scripts/verify_forecast_calibration.py --archive ../prompt-wats-main.zip --output reports/final/calibration.json
python scripts/compare_source_metrics.py --archive ../prompt-wats-main.zip --output reports/final/source-metrics.json
python scripts/smoke_final.py --output reports/final/smoke.json
```

Independent integrated comparison: 64 ordinary + 8 larger matrix-only cases, 12 + 4 real solver cases, 1 forced exception = 89 cases, zero errors. All matrix entries, objective, bounds, integrality and solver settings matched. Of 16 real solves, 15 optimal and one no incumbent, with identical solver status, vectors where present, decoded decisions, replay and selected policy. Intentional cross-medicine collision case separately reproduced: baseline no incumbent, candidate optimal objective 0.00099. 64 boundary scenarios zero errors (54 MILP, 10 greedy; 50 optimal, 4 incumbent, 10 no incumbent). Full replay conservation, static feasibility, donor and fallback checks. Forecast/bootstrap outputs match baseline on 150 synthetic histories; empirical 80/90 coverage Poisson 73.3/86.7%, weekly 76.7/80%, lumpy 46.7/46.7%, shift 0/0%, zero demand 100/100%. Not clinical calibration. Independent harnesses ran before last storage/validation refinements; optimizer byte-identical throughout; final regression suite passed afterward. Legacy JSON field names `astra`/`astra_seconds` represent integrated candidate in these runs.

Actual Uvicorn smoke: 11 checks, no errors; health, OpenAPI, create, current/detail, assistant, what-if, stale 409, invalid 422, missing 404. Smoke seed had no transfer to reject; full backend suite tests actual rejection. Production frontend dist absent, not tested.

## Frontend gates

`npm ci --offline --no-audit --no-fund` exit 1 (uncached yallist 3.1.1). `tsc --noEmit -p tsconfig.json` exit 2 (missing React/dependency declarations); `npm test` exit 127 (missing Vitest); `npm run build` exit 1. Full frontend tests/build/semantic check/accessibility NOT verified. TypeScript 5.8.3 transpiled 14 files with zero syntax diagnostics. `tsc --noEmit --strict --target ES2020 --module ESNext --moduleResolution Bundler src/api.ts src/types.ts src/utils.ts` exit 0 in web directory. 39 frontend tests authored including pagination 0,1,12,13,100,1000 and later-page actions; execution blocked. Docker unavailable. Raw logs in reports/final. Re-run npm ci, npm test, npm run build and browser accessibility checks in dependency-enabled environment before release.

## Environment

Linux-6.18.64-x86_64-with-glibc2.41 Python 3.13.5
- numpy 2.3.5
- scipy 1.17.0
- fastapi 0.128.2
- uvicorn 0.48.0
- pydantic 2.13.5
- pytest 9.0.2
- coverage 7.13.3
- httpx 0.28.1
- hypothesis unavailable
- ruff unavailable
- mypy unavailable
- radon unavailable
- bandit unavailable
- vulture unavailable
- Node 22.16.0; npm 10.9.2; global TypeScript 5.8.3
