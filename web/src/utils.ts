export const POLICY_LABELS: Record<string, string> = {
  multiperiod_milp: 'Optimized (MILP)', greedy: 'Greedy heuristic', no_action: 'No action',
};
export const policyLabel = (policy: string | undefined, fallback: string) =>
  (policy && POLICY_LABELS[policy]) || fallback;
export const percent = (p: number) => `${Math.round(p * 100)}%`;
export const ARCHETYPES = ['balanced', 'surplus-only', 'all-short', 'near-expiry', 'late-po', 'empty-facility', 'zero-demand', 'day-zero-stockout'];
