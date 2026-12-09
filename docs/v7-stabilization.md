# v7 stabilization changes (incremental from v6)

## Implemented and regression-tested
- Forecasting now uses a stable candidate registry across rolling-origin folds and final refit, preventing a demand-regime change from selecting a model absent from the final candidate set. All candidates are compared on the same rolling origins; seasonal-naive is included as a weekly baseline.
- Expiry-waste projection no longer adds expired-on-arrival arrivals twice when the arrival was already processed by FEFO replay. Out-of-horizon expired arrivals remain separately reportable.
- Scenario sessions use unique UUIDs, avoiding collisions between nearby floating-point budgets and separating mutable session state.
- Transfer rejections accumulate across plan revisions for the lifetime of a scenario session.
- MILP solver exceptions fall back to the greedy planner and annotate the fallback status/warning.
- Aggregate procurement balance now permits explicit excess inventory, so feasible MOQ and pack-size orders are not excluded solely because they exceed the immediate aggregate gap.
- Benchmark output reports candidate validation failures and selected-plan validity instead of the former always-zero `validation_issues` field.
- Static frontend path can be overridden with `MEDSUPPLY_WEB_DIST` for deployment.

## Verification performed in this working copy
- Python test suite: 73 passed.
- 45-scenario benchmark: completed and written to `reports/v7-benchmark-45.csv`.
- Python compile check: passed.

## Known limitations — not represented as completed
- The planner remains a day-zero aggregate allocation MILP, not a multi-period inventory-flow optimizer. Demand timing, late arrivals, and near-expiry depletion can still make aggregate gaps misleading.
- Storage capacity is still not enforced as a time-indexed physical constraint.
- Donor protection remains the existing static stress-cap plus replay validation; it is not a dynamic in-model donor protection formulation.
- What-if endpoint remains an assistant response, not a parameterized counterfactual rerun.
- Full browser/accessibility testing and Docker build/startup were not run in this environment. The frontend lockfile is not present; Docker still uses `npm install`.
- Forecast and risk calibration remain synthetic; no real hospital data validation is claimed.

This is a stabilization increment, not a final-submission certification.
