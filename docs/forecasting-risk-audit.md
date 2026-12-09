# Forecasting / risk audit (v7.5.0)

## Correct as inspected
- Rolling-origin backtest trains on `y[:origin]` only and tests on the following block; model selection is by WAPE across folds; final refit uses history only.
- `build_forecasts` reads `s.history` only. Test `test_forecasts_and_plan_construction_ignore_realized_future_demand` perturbs realized demand: forecasts, greedy plans and (when optimal) MILP plans are unchanged.
- Seasonal-naive indexing `y[-7 + k % 7]` is the correct weekday phase for contiguous history.

## Findings
1. **`weekday_offset` is dead.** Validated, never used by any model. Mathematically redundant for contiguous history. Now documented as a no-op; the unused parameter was removed from `_seasonal_naive`.
2. **Bootstrap under-coverage (confirmed, Medium-High).** Paths resampled only day-level residuals, ignoring level/estimation error that persists over a horizon. Probe (120 series per process, 90-day history, 30-day totals, nominal 80%/90% central interval):

| process | before | after |
|---|---|---|
| smooth seasonal Poisson | 32% / 38% | 66% / 68% |
| overdispersed NegBin | 43% / 51% | 89% / 91% |
| intermittent | 35% / 44% | 60% / 62% |
| linear trend | 14% / 18% | 68% / 81% |

   Fix: one fold-level mean error per path (uncentered, so systematic bias is corrected). Still below nominal for three processes; probabilities are not calibrated.
3. **Selection optimism (not fixed).** Residuals come from the winning of seven models, so they are slightly optimistic.
4. **Acceptance uses realized demand (by design).** Plan *construction* is leakage-free; candidate *acceptance* replays on the realized path to guarantee executability. This is explicit, not leakage into the forecast.
5. **Donor stress** is a pointwise P90 trajectory, not a joint 90% guarantee. Stress construction deliberately keeps day-level noise only (`level_uncertainty=False`). Enabling level uncertainty there cut transfers from 16 to 7 and raised realized unmet units about 4% on seeds 1-6 (4x3x21 mixed): safer donors, worse network outcome. That is a policy choice, not applied here.
6. Python `round()` is banker's rounding on path values; effect negligible.
