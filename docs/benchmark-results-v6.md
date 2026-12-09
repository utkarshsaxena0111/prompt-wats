# v6 benchmark snapshot

Generated locally with `scripts/benchmark.py --seeds 5 --facilities 4 --medicines 4 --horizon 21`. This is a synthetic, deterministic engineering smoke benchmark, not evidence of real-world clinical performance. Future demand is used only for FEFO replay scoring.

- Scenarios: **45** (5 seeds × 9 archetypes)
- Selected-plan validation failures: **0**
- Selected policies: **milp 39, greedy 0, no_action 6**

| Archetype | MILP selected | Greedy selected | No-action selected | Mean no-action unmet | Mean selected unmet | Mean unmet units avoided |
|---|---:|---:|---:|---:|---:|---:|
| all-short | 5 | 0 | 0 | 5529.6 | 5116.4 | 413.2 |
| balanced | 3 | 0 | 2 | 20.4 | 17.8 | 2.6 |
| day-zero-stockout | 5 | 0 | 0 | 3722.6 | 3391.8 | 330.8 |
| empty-facility | 3 | 0 | 2 | 838.0 | 641.0 | 197.0 |
| late-po | 3 | 0 | 2 | 123.2 | 120.4 | 2.8 |
| mixed | 5 | 0 | 0 | 1473.2 | 717.6 | 755.6 |
| near-expiry | 5 | 0 | 0 | 2552.0 | 2485.2 | 66.8 |
| surplus-only | 5 | 0 | 0 | 0.0 | 0.0 | 0.0 |
| zero-demand | 5 | 0 | 0 | 0.0 | 0.0 | 0.0 |

## Interpretation

- The selected plans passed the implemented structural validator and historical-only P90 donor stress replay in all 45 scenarios. This is bounded to the tested generator settings and assumptions.
- The MILP was selected whenever it passed those checks; no-action remained selected in balanced/empty-facility/late-PO seeds where candidate transfer plans failed the stress certificate or offered no safe improvement.
- The benchmark does not yet compare objective values under a full time-indexed MILP, dynamic stress-protection MILP, real supplier data, or held-out real hospital data.
- Expired-unit totals can be high in the near-expiry archetype by design. The benchmark must be read alongside the archetype definition, not as an operational wastage estimate.
