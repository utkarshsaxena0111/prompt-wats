"""Forecast, plan, certify and report; independent of HTTP and presentation."""
from __future__ import annotations

from collections import defaultdict
from typing import Iterable, Mapping, Sequence, TypedDict

from .domain import Plan
from .validation import validate_plan
from .forecasting import ForecastResult
from .generator import SyntheticScenario, generate_scenario
from .models import DailyDemand
from .planning import (
    ReplayMetrics,
    build_forecasts,
    build_stress_demands,
    evaluate_plan,
    plan_greedy,
    plan_milp,
    scenario_specs,
    validate_donor_stress,
    validate_forecast_replay,
)
from .risk import StockoutRisk, estimate_stockout_risk

ForecastMap = Mapping[tuple[str, str], ForecastResult]
Candidate = tuple[str, Plan]
_UNUSABLE = {'multiperiod_solver_error', 'multiperiod_no_incumbent'}


class SelectionAttempt(TypedDict):
    policy: str
    status: str
    accepted: bool
    reasons: list[str]


class SelectionDiagnostics(TypedDict):
    selected_policy: str | None
    fallback_used: bool
    fallback_reason: str | None
    selection_attempts: list[SelectionAttempt]
    realized_replay_fallbacks: tuple[str, ...]


class PlannerDiagnostics(SelectionDiagnostics):
    multiperiod_status: str
    multiperiod_warnings: tuple[str, ...]


class ScenarioAnalysis(TypedDict):
    scenario: SyntheticScenario
    forecasts: dict[tuple[str, str], ForecastResult]
    stress_demands: tuple[DailyDemand, ...]
    risk: dict[tuple[str, str], StockoutRisk]
    plan: Plan
    metrics: ReplayMetrics
    baseline: ReplayMetrics
    issues: tuple[str, ...]
    budget: float
    planner_diagnostics: PlannerDiagnostics


def plan_validation_issues(s: SyntheticScenario, plan: Plan, forecasts: ForecastMap,
                           budget: float, stress_demands: Sequence[DailyDemand] | None = None) -> tuple[str, ...]:
    """Static, forecast-path and donor-stress validation (no realized demand)."""
    if plan.status in _UNUSABLE:
        return ('optimizer returned no usable incumbent',)
    meds, facilities, routes, suppliers = scenario_specs(s)
    issues = validate_plan(plan, batches=s.batches, facilities=facilities, routes=routes,
                           medicines=meds, suppliers=suppliers, horizon_days=s.horizon_days,
                           budget=budget)
    if issues:
        # A malformed candidate need not (and sometimes cannot) be converted to
        # shipments/arrivals. Reject it whole before either expensive replay.
        return tuple(x.message for x in issues)
    physical = validate_forecast_replay(s, plan, forecasts)
    if physical:
        return tuple(str(x) for x in physical)
    return tuple(str(x) for x in validate_donor_stress(
        s, plan, forecasts, paths=200, seed=s.seed, stress_demands=stress_demands,
    ))


def select_replayable_plan(s: SyntheticScenario, candidates: Iterable[Candidate],
                           forecasts: ForecastMap, budget: float,
                           stress_demands: Sequence[DailyDemand] | None = None,
                           known_metrics: Mapping[str, ReplayMetrics] | None = None,
                           ) -> tuple[str | None, Plan | None, ReplayMetrics | None, tuple[SelectionAttempt, ...]]:
    """Pick the first certified candidate that executes under realized-demand FEFO.

    Never clamp a plan. Realized demand is an execution gate and evaluation input,
    not a forecasting or MILP input. This simulation policy is not a real-world
    guarantee about future executable plans.
    """
    attempts: list[SelectionAttempt] = []
    for policy, candidate in candidates:
        reasons = list(plan_validation_issues(s, candidate, forecasts, budget, stress_demands)) if policy != 'no_action' else []
        metrics = None
        if not reasons:
            try:
                metrics = (known_metrics or {}).get(policy) or evaluate_plan(s, candidate)
            except (ValueError, TypeError, AssertionError) as exc:
                reasons.append(f'realized FEFO replay rejected candidate: {type(exc).__name__}: {exc}')
        attempts.append({'policy': policy, 'status': candidate.status,
                         'accepted': metrics is not None, 'reasons': reasons})
        if metrics is not None:
            return policy, candidate, metrics, tuple(attempts)
    return None, None, None, tuple(attempts)


def selection_summary(policy: str | None, attempts: Sequence[SelectionAttempt]) -> SelectionDiagnostics:
    rejected = [a for a in attempts if not a['accepted']]
    reason = None
    if rejected:
        reason = '; '.join(f"{a['policy']} ({a['status']}) rejected: {(a['reasons'] or ['unknown'])[0]}" for a in rejected)
    return {'selected_policy': policy, 'fallback_used': bool(rejected), 'fallback_reason': reason,
            'selection_attempts': list(attempts),
            'realized_replay_fallbacks': tuple(r for a in rejected for r in a['reasons'] if 'realized FEFO' in r)}


def plan_candidates(s: SyntheticScenario, forecasts: ForecastMap, budget: float,
                    stress_demands: Sequence[DailyDemand] | None, *,
                    banned_arcs: frozenset = frozenset(), time_limit: float | None = None) -> tuple[Candidate, ...]:
    """Shared candidate construction; keep the submitted policy order and limits."""
    options = {} if time_limit is None else {'time_limit': time_limit}
    return (
        ('multiperiod_milp', plan_milp(s, forecasts, budget=budget, banned_arcs=banned_arcs,
                                     stress_demands=stress_demands, **options)),
        ('greedy', plan_greedy(s, forecasts, budget=budget, banned_arcs=banned_arcs,
                               stress_demands=stress_demands)),
        ('no_action', Plan()),
    )


def estimate_scenario_risk(s: SyntheticScenario, forecasts: ForecastMap) -> dict[tuple[str, str], StockoutRisk]:
    """Risk before new plan actions, using ordered history and committed arrivals."""
    history = defaultdict(list)
    for row in s.history:
        history[(row.facility_id, row.medicine_id)].append(row.quantity)
    batches = defaultdict(list)
    arrivals = defaultdict(list)
    safety = {(x.facility_id, x.medicine_id): x.quantity for x in s.safety_stocks}
    for b in s.batches:
        batches[(b.facility_id, b.medicine_id)].append(b)
    for a in s.arrivals:
        arrivals[(a.facility_id, a.medicine_id)].append(a)
    paths = max(20, min(100, 10000 // max(1, len(s.facilities) * len(s.medicines))))
    risk = {}
    for (f, m), forecast in forecasts.items():
        key = (f, m)
        risk[key] = estimate_stockout_risk(
            forecast, history=history.get(key, [0]), batches=batches[key],
            facility_id=f, medicine_id=m, horizon_days=min(30, s.horizon_days),
            arrivals=arrivals[key], safety_stock=safety.get(key, 0), paths=paths,
            seed=s.seed + sum(map(ord, f + m)),
        )
    return risk


def analyze_scenario(s: SyntheticScenario, *, budget: float = 1_000_000,
                     solver_seconds: float | None = None) -> ScenarioAnalysis:
    """Analyze an explicit scenario, enabling custom-network regression tests."""
    if solver_seconds is None:
        solver_seconds = 8.0 if len(s.facilities) * len(s.medicines) >= 12 else 1.5
    forecasts = build_forecasts(s)
    risk = estimate_scenario_risk(s, forecasts)
    stress = build_stress_demands(s, forecasts, paths=200, seed=s.seed)
    baseline_plan = Plan()
    baseline = evaluate_plan(s, baseline_plan)
    candidates = plan_candidates(s, forecasts, budget, stress, time_limit=solver_seconds)
    milp_candidate = candidates[0][1]
    policy, plan, metrics, attempts = select_replayable_plan(
        s, candidates, forecasts, budget, stress, known_metrics={'no_action': baseline},
    )
    if plan is None or metrics is None:
        # The baseline was already successfully replayed above.
        plan, metrics, policy = baseline_plan, baseline, 'no_action'
    diagnostics: PlannerDiagnostics = {'multiperiod_status': milp_candidate.status,
                                       'multiperiod_warnings': milp_candidate.warnings,
                                       **selection_summary(policy, attempts)}
    return {'scenario': s, 'forecasts': forecasts, 'stress_demands': stress,
            'risk': risk, 'plan': plan, 'metrics': metrics, 'baseline': baseline,
            'issues': (), 'budget': budget, 'planner_diagnostics': diagnostics}


def run_scenario(seed: int = 42, facilities: int = 5, medicines: int = 8, horizon: int = 30,
                 archetype: str = 'mixed', budget: float = 1_000_000,
                 solver_seconds: float | None = None) -> ScenarioAnalysis:
    if solver_seconds is None:
        solver_seconds = 8.0 if facilities * medicines >= 12 else 1.5
    s = generate_scenario(seed=seed, facility_count=facilities, medicine_count=medicines,
                          horizon_days=horizon, archetype=archetype)
    return analyze_scenario(s, budget=budget, solver_seconds=solver_seconds)


def answer_question(result: ScenarioAnalysis, question: str) -> dict:
    """Deterministic grounded assistant; never invents inventory or model results."""
    return answer_from_context(question, result['metrics'], result['baseline'], result['plan'],
                               result['risk'], result['scenario'].horizon_days)


def answer_from_context(question: str, metrics: ReplayMetrics, baseline: ReplayMetrics,
                        plan: Plan, risk: Mapping[tuple[str, str], StockoutRisk], horizon_days: int) -> dict:
    """Answer from a small isolated read projection, not the complete scenario history."""
    q = question.lower()
    if any(w in q for w in ('stockout risk', 'risk probability', 'probability of stockout')):
        horizon = min(30, horizon_days)
        ranked = sorted(risk.items(), key=lambda x: x[1].within_30_days.probability, reverse=True)[:5]
        evidence = [{'facility_id': k[0], 'medicine_id': k[1],
                     'p_stockout_7d': v.within_7_days.probability,
                     'p_stockout_14d': v.within_14_days.probability,
                     'p_stockout_30d': v.within_30_days.probability,
                     'risk_horizon_days': horizon,
                     'p_before_replenishment': v.before_replenishment.probability} for k, v in ranked]
        paths = max((v.paths for v in risk.values()), default=0)
        return {'answer': f'Highest estimated stockout probabilities over the available {horizon}-day horizon, before new plan actions, from {paths} seeded demand paths per series. The 7/14/30-day fields are capped at the available horizon; intervals quantify Monte Carlo sampling error, not forecast-model uncertainty.', 'evidence': evidence}
    if any(w in q for w in ('stockout', 'shortage', 'unmet')):
        return {'answer': f"The selected plan leaves {metrics['unmet_units']} unmet units, compared with {baseline['unmet_units']} under no action.",
                'evidence': {'plan_unmet_units': metrics['unmet_units'], 'no_action_unmet_units': baseline['unmet_units']}}
    if any(w in q for w in ('expiry', 'waste', 'expired')):
        return {'answer': f"The FEFO replay records {metrics['expired_units']} expired units under the selected plan, versus {baseline['expired_units']} under no action.",
                'evidence': {'plan_expired_units': metrics['expired_units'], 'no_action_expired_units': baseline['expired_units']}}
    if any(w in q for w in ('transfer', 'redistribut')):
        return {'answer': f'The current plan contains {len(plan.transfers)} transfer actions and {len(plan.orders)} procurement orders. All reported execution metrics come from FEFO replay.',
                'evidence': {'transfers': len(plan.transfers), 'orders': len(plan.orders)}}
    if any(w in q for w in ('procure', 'order', 'purchase')):
        return {'answer': f"The current plan contains {len(plan.orders)} procurement orders. Check each order's supplier, lead time, MOQ, pack size and budget before approval.",
                'evidence': {'orders': [{'supplier': o.supplier_id, 'facility': o.facility_id,
                                        'medicine': o.medicine_id, 'quantity': o.quantity,
                                        'arrival_day': o.arrival_day, 'unit_cost': o.unit_cost} for o in plan.orders]}}
    return {'answer': f"The plan is {plan.status}: {metrics['unmet_units']} unmet units, {metrics['expired_units']} expired units, {len(plan.transfers)} transfers and {len(plan.orders)} orders. I can only report figures returned by the current scenario replay.",
            'evidence': metrics}
