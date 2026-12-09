# MedSupply model specification (v6)

## 1. Decision scope

The planner makes day-zero decisions for each synthetic facility/medicine pair over a finite planning horizon. It chooses (a) integer quantities to move from an existing batch along an eligible route and (b) supplier pack quantities to order. Uncovered forecast need is represented explicitly as unmet-demand slack. The current optimizer is an allocation MILP; the FEFO simulator performs the day-by-day execution replay.

## 2. Forecast layer

For each facility/medicine pair, the forecaster receives historical daily demand only. It computes:

- ADI = number of observed periods / number of non-zero periods.
- CV² = population variance of non-zero demand sizes / squared mean non-zero size.
- Syntetos-Boylan pattern labels using ADI 1.32 and CV² 0.49.
- Candidate forecasts: naive, 7-period moving average, SES, Holt, additive Holt-Winters and Croston-SBA as pattern-appropriate.
- Expanding-window rolling-origin validation with MAE, RMSE, WAPE and signed bias. Model residuals for uncertainty sampling are out-of-sample errors.

The selected forecast is rounded up only at integer inventory/order boundaries. The realized future demand is not passed to the forecaster or optimizer.

## 3. Probabilistic risk layer

For smooth/erratic demand, the model samples circular moving blocks of centered rolling-origin residuals and adds them to the forecast, clipping negative simulated daily demand at zero. For intermittent/lumpy demand, it separately samples occurrence indicators and positive demand sizes from history. Each path is integerized and replayed through FEFO. It reports the empirical probability of at least one unmet-demand day within 7, 14 and 30 days and strictly before the first committed replenishment, with Wilson intervals.

Intervals quantify Monte Carlo sampling error only. The current intermittent bootstrap is i.i.d. across days and does not preserve multi-day burst clustering. Clipping can change the simulated mean at low forecast levels. Empirical probability calibration against real hospital data has not been performed.

## 4. Allocation MILP

### Sets and input data

- `A`: eligible source-lot × route × medicine transfer arcs.
- `O`: eligible facility × medicine × supplier order choices.
- `K`: facility × medicine pairs.
- `q_a`: available source lot quantity; `cap_r`: daily route capacity.
- `g_k`: projected gap = rounded-up forecast sum + safety stock − usable opening stock − committed arrivals within horizon, floored at zero.
- `D_k`: aggregate donor allowance = sum of lot-specific stress caps computed from a historical-only pointwise P90 demand path, no-action FEFO replay, remaining lot quantities and minimum daily on-hand slack above safety stock.
- `pack_o`, `MOQ_o`, `cap_o`, `cost_o`, `lead_o`: supplier pack, minimum order, daily capacity, unit price and lead time.

### Variables

- `x_a ∈ Z_+`: units transferred on eligible arc `a` (day zero only).
- `p_o ∈ Z_+`: number of supplier packs ordered for choice `o`.
- `y_o ∈ {0,1}`: order activation indicator for MOQ.
- `z_r ∈ {0,1}`: route activation indicator for fixed dispatch cost.
- `u_k ∈ Z_+`: uncovered projected gap at pair `k`.

### Objective

Minimize transport and procurement cost plus a high explicit clinical unmet-demand penalty:

`sum_a (route_cost_a + transit_tie_break_a + expiry_tie_break_a) * x_a`

`+ sum_o (supplier_unit_cost_o * pack_o * p_o + fixed_order_activation * y_o)`

`+ sum_r fixed_dispatch_cost_r * z_r`

`+ sum_k clinical_penalty_k * u_k`.

The clinical penalty is currently a synthetic configurable default, not a validated health-economic valuation. The tiny transit/expiry terms are deterministic tie-break preferences, not clinical benefits.

### Constraints

1. Donor aggregate cap: `sum_{a from k} x_a <= D_k`.
2. Per-lot cap: `sum_{a from source lot b} x_a <= stress_cap_b`, where `stress_cap_b` is the batch-specific P90 stress-replay release quantity.
3. Route daily capacity/activation: `sum_{a on route r} x_a <= cap_r * z_r` (all decisions currently dispatch day zero).
4. Recipient balance: `sum_{a into k} x_a + sum_{o for k} pack_o*p_o + u_k = g_k`.
5. MOQ activation: `p_o <= max_packs_o*y_o`; `p_o >= min_packs_o*y_o`.
6. Supplier daily capacity: aggregate ordered units across medicines for a supplier/day do not exceed capacity.
7. Procurement budget: `sum_o supplier_cost_o*pack_o*p_o <= budget`.
8. Arc eligibility: known batch expiry must leave the medicine's minimum shelf life on arrival; cold-chain-required medicines require compatible source, route, supplier and destination.
9. Supplier eligibility: assortment, lead time within horizon, MOQ, pack size, cold-chain and minimum remaining shelf life.

Before optimization, donor lot caps are computed by simulating a historical-only pointwise P90 stress path with committed pipeline and FEFO. Only lots left unused at the stress horizon may be released, capped by the minimum daily on-hand slack above safety stock; in-plan receipts are not credited. The selected plan is independently replayed against the same stress path and rejected if any donor's cumulative unmet demand or cumulative safety-stock shortfall worsens on any day. This is a conservative static-cap certificate, not the full dynamic stress-path constraints inside the MILP.

The MILP is solved by SciPy `milp` (HiGHS). A feasible incumbent is returned as `milp_incumbent` if the solver stops without proving optimality; no incumbent triggers greedy fallback. The independent validator then checks every action. The simulator is the execution authority.

## 5. Greedy baseline

The greedy policy computes forecast gaps, ranks eligible routes by transport cost and transit, uses the same stress-replay lot caps as the MILP, transfers earliest-expiry eligible lots first, and fills residual gaps with the lowest-cost eligible supplier that satisfies MOQ, pack, capacity and budget. It is a baseline/fallback, not an optimality guarantee.

## 6. FEFO replay

Daily order is committed arrivals, expiry at start of day, dispatch, transfer receipt, demand consumption and end-of-day safety-stock measurement. A batch with expiry `e` is usable only for days `< e`. Lost sales are not backlogged. The replay reports unmet demand, expired units observed in horizon, safety-stock shortfall unit-days, unresolved lots and in-transit quantities.

## 7. Candidate selection and leakage boundary

Candidate selection uses historical forecasts, starting inventory, committed arrivals, routes, suppliers, and hard constraints only. Future realized demand is used only after a candidate is selected, to produce the FEFO replay evaluation shown in the dashboard and benchmark. It is not used to choose a candidate or adjust forecast parameters.

## 8. Known gaps before production-grade use

- No time-indexed multi-period inventory-flow MILP; decisions are day-zero only.
- No dynamic P90 stress-path donor-protection constraints yet; current donor cap is static and conservative.
- No explicit in-MILP FEFO consumption ordering; lot expiry eligibility and independent FEFO replay are used.
- No facility storage-capacity enforcement in the replay/optimizer.
- Synthetic medicine costs, shelf lives, cold-chain flags and supplier terms need replacement with validated domain data.
- Risk calibration, clustered intermittent-demand models, model uncertainty and out-of-distribution monitoring remain future work.
- Assistant is deterministic/read-only; no natural-language intent parser or LLM is used.
- Frontend build and Docker build need verification in an environment with npm/Docker access.
