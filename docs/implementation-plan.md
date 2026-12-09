# Implementation status

## Completed in v6

- [x] v5 FEFO simulator, randomized oracles, forecasting, rolling-origin validation and bootstrap risk.
- [x] Single-observation Croston-SBA interval correction and regression test.
- [x] Domain specifications for medicines, facilities, suppliers and routes.
- [x] Plan/action schemas and pre-flight validation (lot, route, capacity, MOQ, pack, lead time, supplier capacity, cold chain, shelf-life and budget).
- [x] Greedy transfer/procurement baseline.
- [x] Historical-only pointwise P90 donor stress path, FEFO leftover lot caps, daily safety-stock slack, and post-plan donor certificate (static cap, not dynamic MILP constraints).
- [x] Integer allocation MILP with lot-route transfer variables, supplier pack/order activation, MOQ, supplier capacity, budget and explicit unmet-demand slack.
- [x] No-action baseline and independent FEFO replay for selected policy.
- [x] Historical-only forecast and risk summary in service/API; future-demand leakage regression test.
- [x] FastAPI endpoints, Pydantic request validation, deterministic assistant and React/TypeScript dashboard source.
- [x] Reject-transfer/re-optimize endpoint and UI action.
- [x] Nine-archetype end-to-end tests and reproducible benchmark runner.

## Not yet complete / must be reviewed

- [ ] Dynamic P90 stress-path cumulative donor protection in the MILP.
- [ ] Time-indexed multi-period inventory-flow MILP with procurement/transfer timing decisions.
- [ ] Full static-cap vs dynamic stress-protected MILP comparison and policy benchmark report.
- [ ] Facility storage capacity in both planning and FEFO replay.
- [ ] Better lumpy-demand block/cluster bootstrap and empirical calibration (Brier score, reliability plots, ECE).
- [ ] Stronger randomized property/mutation tests for planner constraints and solver timeout behavior.
- [ ] Frontend npm build, axe accessibility checks and responsive manual review.
- [ ] Docker build/run verification.
- [ ] Public GitHub repo audit: single branch, under 10 MB, clean secrets, README accuracy.
- [ ] Independent Claude and Gemini audits against the full v6 ZIP.

## Release gate

Do not use a submission attempt until all known critical defects are fixed, frontend/backend run together, benchmark results are reproducible, the README matches implementation, and external review findings are independently verified.
