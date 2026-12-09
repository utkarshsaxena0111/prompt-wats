# MedSupply Intelligence

> **Integrated v7.7 candidate — not released or deployed.** Built from the submitted v7.6.1 archive. Release metadata remains unchanged pending approval. See [FINAL_TEST_REPORT.md](FINAL_TEST_REPORT.md), [FINAL_CHANGELOG.md](FINAL_CHANGELOG.md) and [REMAINING_RISKS.md](REMAINING_RISKS.md) for fresh evidence and blocked gates. Do not replace the submitted service until all release gates pass.

**Predictive medicine supply intelligence:** demand forecasting, batch-level expiry simulation, stockout-risk estimation, constrained redistribution, procurement planning, and a grounded decision assistant.

All included data is synthetic. This is a decision-support prototype, not a validated clinical or production procurement system.

## Submission summary

- **Vertical:** healthcare supply chain: hospital/pharmacy medicine inventory across a facility network.
- **Approach:** (1) history-only demand forecasting with rolling-origin model selection, (2) batch-level FEFO expiry simulation as the single source of truth for outcomes, (3) a sparse day-indexed MILP (SciPy/HiGHS) that jointly decides inter-facility transfers and supplier orders, (4) a greedy heuristic and a no-action baseline as fallbacks, (5) a grounded, read-only decision assistant.
- **Logic:** every candidate plan must pass static constraint validation, forecast-path replay, donor stress certification, and finally execution on the realized-demand FEFO replay. A candidate that cannot execute is rejected whole (never edited) and the next one is tried: MILP → greedy → no action. The API and UI report the selected policy and the fallback reason.
- **Assumptions:** data are synthetic; `expiry_day` is the first unusable day; daily order is arrivals → expiry → dispatch → receipts → demand; no transshipment; lead times and costs are deterministic; demand uncertainty comes from a historical residual bootstrap (relative risk ranking, not calibrated probabilities).

## How the evaluation criteria are addressed

| Criterion | Evidence in repo |
|---|---|
| Code quality | Responsibility-focused sparse MILP builders, dedicated validation, typed candidate-selection pipeline, isolated scenario storage, typed React client and complete CI workflow |
| Security | Pydantic bounds on every input, CSP/nosniff/frame-deny headers, bounded per-peer rate limit (429), solver concurrency cap (503), revision-safe cache, non-root container, read-only assistant (no LLM/SQL/exec), frontend lockfile; deployment proxy trust explicitly disabled by default |
| Efficiency | Sparse MILP with indexed model construction, time limits, ledger-free replays, bounded isolated cache and solver slots; see measured trade-offs in PERFORMANCE_COMPARISON.md |
| Testing | Original suite retained; new mathematical reference, identity, validation, concurrency and rate-limit regressions. See fresh test report; frontend execution blocked offline. |
| Accessibility | Original labelled controls, table captions, live regions, skip link, focus styles, chart alternative and legend retained. Accessible pagination added. Historical axe report is not evidence for this candidate; a fresh browser scan is required. |
| Problem alignment | Stockout risk, FEFO expiry intelligence, constrained redistribution, procurement planning, grounded assistant and what-if comparison |

## What is implemented

- Reproducible multi-facility/multi-medicine scenarios with nine named archetypes, supplier networks, route capacities, facility cold-chain capability, and synthetic supplier constraints.
- History-only demand classification (ADI/CV²) and forecasting: naive, moving average, SES, Holt, additive Holt-Winters, and Croston-SBA; expanding-window rolling-origin backtests and out-of-sample residuals.
- Seeded demand-path simulation and FEFO-based stockout probability estimates for 7/14/30 days and before committed replenishment, with Wilson Monte Carlo intervals.
- Batch-level FEFO event simulator with expiry, arrivals, dispatch/receipt, lost sales, safety-stock shortfall, conservation ledger and horizon-censoring semantics.
- Sparse multi-period MILP using SciPy/HiGHS: facility/lot/day inventory and consumption states, daily transfer dispatch and route transit, daily supplier order decisions and lead times, MOQ/pack activation, shared supplier and route capacities, total procurement budget, shared storage capacity, explicit unmet-demand slack, and daily batch-level FEFO precedence constraints.
- Greedy baseline and no-action baseline. Candidate plans are schema/constraint validated before selection. The optimizer generates candidates from historical forecasts, starting inventory and network constraints only. Before a candidate is exposed by the service/API, the service independently replays it against the scenario's realized demand; an unexecutable candidate is rejected and the next candidate is tried. This post-optimization safety gate can affect which fallback is selected, but realized demand is never an input to forecasting or MILP optimization.
- FastAPI service and React/TypeScript dashboard with scenario generation, policy outcome comparison, transfer/procurement tables, forecast/risk portfolio, read-only deterministic assistant, and a reject-transfer/re-optimize workflow.
- Reproducible benchmark runner and automated tests.

## Important modeling boundaries

1. The optimizer is day-indexed across the full configured horizon. It models batch/lot inventory, daily consumption, daily transfer dispatch/receipt, and daily procurement arrival. It does not support transshipment of a received transfer, and it does not model vehicle routing or partial shipment travel beyond the configured route transit days. The FEFO simulator remains the final execution authority.
2. Daily FEFO precedence is encoded with binary constraints across simultaneously available lots. The independent FEFO replay still decides actual issue quantities and rejects physically infeasible plans. Do not claim optimality beyond the encoded MILP and solver result.
3. Donor protection uses dynamic prefix caps from a historical-only pointwise-P90 stress trajectory and an independent replay certificate. Cumulative unmet demand and cumulative safety-stock shortfall are checked separately at every prefix. This is a deterministic stress-path non-worsening guarantee, **not a joint 90% probability guarantee**. In-plan inbound transfers and procurement are not credited to donor availability.
4. Supplier assortment, lead time, MOQ, pack size, daily capacity, cold-chain compatibility, shelf-life-on-arrival and total budget are modeled. Orders arriving outside the horizon are omitted. Medicine costs, shelf life and cold-chain metadata are synthetic defaults in `scenario_specs`, not a real formulary or supplier catalog. Storage is represented as one capacity unit per medicine unit, not volume, temperature zones or cold-storage equipment.
5. Risk intervals quantify Monte Carlo sampling error conditional on the historical bootstrap model. They are not calibrated predictive intervals or model uncertainty estimates. No real-hospital calibration is claimed.
6. The decision assistant is deterministic and read-only. It does not call an LLM, execute SQL, or create recommendations outside the scenario results.
7. Future realized demand is never used for forecasting or optimization. It is used after candidate generation for independent FEFO evaluation and the service/API execution-safety gate; therefore it can determine whether a candidate is accepted or a fallback is selected.

## Architecture

- **Backend (`src/medsupply/`):** FastAPI service (`api.py`) wrapping scenario generation (`generator.py`), history-only demand classification & forecasting (`forecasting.py`), residual/block-bootstrap stockout risk (`risk.py`), batch-level FEFO event simulator (`fefo.py`), sparse day-indexed MILP & greedy planners (`planning.py`, `multiperiod.py`), and candidate execution-safety gate + read-only assistant (`service.py`).
- **Frontend (`web/`):** React 18 + TypeScript + Recharts dashboard served as static assets by FastAPI in production, calling relative `/api/...` endpoints with SPA fallback routing on refresh.
- **Container (`Dockerfile`):** Multi-stage build (`node:20-alpine` frontend build → `python:3.12-slim` non-root runtime) listening on `0.0.0.0:${PORT:-10000}` with `/health` check.

## Run locally

### Backend

```bash
python -m venv .venv
# Windows PowerShell: .venv\\Scripts\\Activate.ps1
# macOS/Linux: source .venv/bin/activate
pip install -e ".[test]"
pytest
uvicorn medsupply.api:app --no-proxy-headers --reload
```

API docs: `http://127.0.0.1:8000/docs`.

### Frontend (separate terminal)

```bash
cd web
npm install
npm run dev
```

Vite proxies `/api` to the FastAPI server. Open the URL printed by Vite.

### Docker

```bash
docker build -t medsupply-intelligence .
docker run --rm -p 8000:8000 medsupply-intelligence
```

## Benchmark

```bash
PYTHONPATH=src python scripts/benchmark.py --seeds 5 --facilities 4 --medicines 4 --horizon 21 --out benchmark-results.csv
```

The runner produces 45 seeded scenarios by default (5 seeds × 9 archetypes) and compares no-action, greedy, static MILP and time-indexed multi-period MILP policies. The captured 45-scenario run is in `reports/v6-benchmark-45.csv` with interpretation in `docs/benchmark-results-v6.md`. Increase seeds/network sizes for pre-submission stress testing. Do not report a single seed as general performance.

## API

- `GET /health` — liveness/readiness check (`{"status":"ok","service":"medsupply-intelligence"}`).
- `POST /api/scenarios` — create a seeded scenario and return forecast/risk summaries, selected plan and replay metrics.
- `GET /api/scenarios/{scenario_id}/detail` — inventory batches and historical demand; future ground truth is intentionally hidden.
- `POST /api/scenarios/{scenario_id}/what-if` — isolated counterfactual re-optimization (demand multiplier, budget, lead-time delta, closed routes).
- `POST /api/scenarios/{scenario_id}/assistant` — deterministic read-only Q&A.
- `POST /api/scenarios/{scenario_id}/reject-transfer` — ban the selected source/destination/medicine/batch transfer and re-optimize.

## Timeline and FEFO conventions

- `expiry_day=e` is the first unusable day; a lot can be consumed on days `< e`.
- Day order is committed arrivals → expiry → transfer dispatch → transfer receipts → demand consumption → end-of-day safety-stock measurement.
- Same-day forwarding of a just-received transfer is not supported. Generated route transit is at least one day.
- Transfers preserve manufacturer batch identity and expiry. Duplicate lot IDs within a medicine are rejected by the simulator.
- Unmet demand is lost sales; no backlog is carried.
- Horizon-censored stock is reported as unresolved, not expired.

## Test status

The repository's current test suite has **98 passing Python tests plus 7 frontend (Vitest) tests** (counted per test module; the combined run is slow) and covers FEFO and randomized oracles from the v5 core, forecasting edge cases, API schema/re-optimization behavior, donor stress certificates, leakage guards and nine archetype end-to-end scenarios. A passing local test suite is evidence for tested cases only; it does not establish correctness for all possible inputs or hidden judging tests. The frontend (`tsc -b && vite build`) was built successfully from the committed `package-lock.json` (v7.5.0, `npm ci` and `npm run build` both exit 0); the Docker image itself has not been built in the audit environment. CI (`.github/workflows/ci.yml`) runs each test module and the web build.

## Repository constraints

Keep the public repository below 10 MB, use one branch, exclude virtual environments, node_modules, generated datasets and benchmark outputs unless explicitly required. Review `git status`, repository size, and README claims before submission.


## v7.1 hardening update

This build adds: stable forecast-model registry across rolling origins; a seasonal-naive weekly candidate; expired-on-arrival waste accounting correction; UUID scenario sessions; accumulated transfer exclusions; typed, isolated what-if replanning (demand multiplier, budget, supplier lead-time shift, and route closures); peak pre-demand facility storage checks in FEFO replay; solver-exception heuristic fallback; and more accurate risk metadata/usable-arrival filtering.

### v7.1 historical scope boundary (superseded by v7.3 below)

At v7.1, the optimizer remained a day-zero aggregate allocation MILP. It is **not** a genuine multi-period inventory-flow optimizer: it does not yet make day-indexed transfer dispatch or procurement-order decisions, nor does it model exact batch-level FEFO consumption inside the MILP. Donor protection is still enforced by independent stress-path replay rather than fully embedded dynamic donor constraints. Storage capacity currently uses one unit of capacity per medicine unit and is enforced in FEFO physical replay; it is not a volumetric cold-storage model. What-if runs replan against transformed forecast values and evaluate on the same held-out realized scenario demand; they do not yet regenerate a calibrated counterfactual risk distribution.

The benchmark is synthetic. Monte Carlo Wilson intervals quantify simulation sampling error conditional on the demand-path model, not real-world forecast or model uncertainty. No real hospital dataset calibration is claimed.

## v7.2 optimization and risk hardening

The MILP constraint matrix uses sparse COO/CSR assembly. Intermittent and lumpy demand scenarios use moving-block resampling of complete historical demand sequences, preserving observed clustering and occurrence-size dependence. Solver failures are explicitly labeled and require replay validation.

## v7.3 time-indexed optimization

The production MILP is now day-indexed and sparse. It creates lot/facility/day inventory and consumption states; schedules transfer dispatches by day and receives them after route transit; schedules supplier orders by order day and lead time; and enforces daily route/supplier capacities, MOQ/pack activation, total budget, expiry eligibility, and shared facility storage at the pre-demand peak event. A separate `plan_milp_static` remains available as a benchmark baseline.

Dynamic donor protection is represented inside the optimizer by time-dependent, lot-specific dispatch caps derived from one immutable historical-only pointwise-P90 stress replay. The caps reserve baseline future lot consumption and a safety-stock reserve while allowing stock that would otherwise expire unused to move. In-plan inbound stock is not credited to donor availability. The independent donor stress certificate and FEFO replay remain mandatory final validators.

In v7.3, horizons longer than seven days used weekly decision dates and an expiry-priority objective tie-break; these limitations are superseded by v7.4 below. The FEFO simulator remains the execution authority. A deterministic pointwise-P90 stress path is not a joint 90% probability guarantee over the full horizon. Synthetic benchmarks are not real-hospital calibration. See `docs/v7.3-change-log.md` and `reports/v7.3-benchmark-9.csv` for implementation boundaries and the small paired synthetic benchmark.

## Deploy (Render) — instructions for a future approved release

**Do not execute these deployment steps for this unapproved candidate.** The existing live submission is intentionally untouched.

This repository includes a `render.yaml` Blueprint and a multi-stage Dockerfile. To deploy:

1. Push this repository to the public GitHub repository (`main` branch).
2. In Render (`https://dashboard.render.com/`), choose **New → Web Service** (or **New → Blueprint** using `render.yaml`), connect `https://github.com/utkarshsaxena0111/prompt-wats`, select **Docker** runtime, **Free** instance type, region nearest India (e.g. **Singapore**), and health check path `/health`.
3. Wait for the Docker build and deployment to finish. Render injects `PORT=10000` (matching `Dockerfile` default `10000`) and checks `/health`.
4. Open the generated `https://*.onrender.com` URL and run the default 4-facility / 3-medicine / 14-day scenario to test forecasts, transfers, procurement, batch inventory, what-if simulations (demand multiplier, budget, lead-time delta, route closures), assistant questions, and transfer rejection/re-optimization.

The app serves the React build and API from the same origin; no frontend API URL or paid model key is required. Scenario sessions are held in process memory and are not durable across Render Free sleep/restarts or multiple instances (free instances spin down after 15 minutes of inactivity and take ~1 minute to wake). The hosted service is a hackathon demonstration, not a clinical production system. Do not enter patient-identifiable information.

For local Docker deployment:

```bash
docker build -t medsupply-intelligence .
docker run --rm -p 10000:10000 medsupply-intelligence
```

Then open `http://localhost:10000` and check `http://localhost:10000/health`.

## v7.4 submission hardening

The planner now creates transfer and procurement decisions on every day of the full horizon. Procurement candidate generation uses a forecast-only FEFO no-action replay to retain orders that can arrive before projected future shortages; it no longer drops an order just because stock covers demand up to the arrival date. The sparse MILP adds binary daily FEFO precedence constraints across all simultaneously available lots of each medicine at each facility. The independent FEFO simulator remains the final execution authority.

Donor dispatch limits are applied at every daily prefix using the current stress-replay releasable surplus, not a historical maximum. Optimizer caps, service/API validation and the benchmark use the same deterministic 200-path pointwise-P90 trajectory and seed. This is a deterministic stress-trajectory non-worsening check, not a joint 90% probability guarantee.

The UI navigation now targets real sections, assistant/rejection actions expose loading and error states, and the Render Blueprint is included. API request limits and an in-memory scenario-cache bound reduce accidental resource exhaustion. The cache is ephemeral; use a single service instance for the demonstration.

See `docs/v7.4-change-log.md`, `reports/v7.4-benchmark-summary.md` and `docs/DEPLOYMENT.md`. Docker startup and frontend production build still require external tooling/network access and must be checked during deployment.


### v7.4.1 realized-demand replay hardening
Every selected service/API candidate must now pass realized-demand FEFO replay before acceptance. Failed incumbents fall through to the next validated candidate and ultimately no action; what-if and rejection flows use the same gate and do not commit failed candidates. The unused `statsmodels` dependency was removed. See `docs/v7.4-change-log.md`.


### Raw planner contract and service execution gate

`plan_milp()` and `plan_greedy()` return optimizer/heuristic candidates validated against planning inputs; they do not certify that a candidate will execute against the held-out realized-demand trajectory. Direct callers that need realized-demand feasibility must call `evaluate_plan()` and handle replay failure. The supported scenario/API contract is stronger: `run_scenario()` and API what-if/rejection flows try candidates in priority order, run independent realized-demand FEFO replay, reject failures, and return only a replayable candidate (or an explicit conflict if no candidate passes). `planner_diagnostics.selected_policy` identifies the selected policy, while `realized_replay_fallbacks` records rejected candidates and reasons. This is an execution-safety gate, not a claim that the MILP itself guarantees feasibility under all realized demand.


## Known limits (honest scope)
- Risk probabilities come from a residual/block bootstrap with a per-path level-uncertainty term. On known synthetic processes (Poisson/NegBin/intermittent/trend, 90-day history, 30-day totals) its nominal 80%/90% intervals covered about 60-89% / 62-91%, up from 14-51% before v7.5 (`docs/forecasting-risk-audit.md`). Improved, not calibrated: treat probabilities as relative risk ranking. Wilson intervals describe Monte Carlo sampling error only.
- `weekday_offset` has no effect on forecasts: contiguous history already encodes weekday phase.
- Donor stress-path certification is a deterministic P90 trajectory, not a guarantee for every realized demand path. The service therefore replays each candidate on realized demand and falls back (MILP → greedy → no action) if replay fails.
- A time-limited MILP incumbent can be weaker than optimal; the response reports the planner status.
- Data is synthetic; results are decision-support demonstrations.


## Historical submitted release: v7.6.1

See `docs/v7.6.1-change-log.md` for Render production serving (`PORT=10000`, SPA fallback routing, proxy-aware rate limiting) and full UI wiring (What-If simulation with route closures and original-vs-counterfactual comparison, plus batch inventory inspection).

## Integrated candidate evidence

All new evidence is under `reports/final/`. The original historical benchmark and accessibility logs in `reports/verification/` and `reports/v*.csv` are preserved for provenance only. They are not results for this candidate. The project package version remains 7.6.1 and the baseline API `__version__` string remains 7.6.0 until explicit release approval.

### Integrated candidate evidence

See `FINAL_TEST_REPORT.md`, `FINAL_CHANGELOG.md`, `BASELINE_TO_FINAL_DIFF.md`, `PERFORMANCE_COMPARISON.md`, `SECURITY_AUDIT.md`, `CODE_QUALITY_REPORT.md`, `REMAINING_RISKS.md`, and `reports/final/` for the integrated candidate. Historical verification records are not claims about this candidate. Do not deploy until remaining release gates pass.
