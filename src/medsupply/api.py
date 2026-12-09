"""HTTP boundary: input validation, immutable scenario snapshots and serialization."""
from __future__ import annotations

import logging
import os
import threading
import time
from contextlib import contextmanager
from dataclasses import asdict, replace
from pathlib import Path
from typing import Annotated, Iterator
from uuid import uuid4

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import __version__
from .domain import Plan
from .planning import build_stress_demands, evaluate_plan
from .security import SlidingWindowLimiter, normalize_peer
from .store import ScenarioStore, Snapshot
from .service import (ScenarioAnalysis, answer_from_context, plan_candidates,
                      run_scenario, select_replayable_plan, selection_summary)

app = FastAPI(title='MedSupply Intelligence API', version=__version__,
              description='Auditable medicine inventory, risk and constrained planning demonstrator')
log = logging.getLogger('medsupply.api')


class ScenarioSnapshot(ScenarioAnalysis):
    _banned_arcs: frozenset[tuple[str, str, str, str]]
    _revision: int


_CACHE = ScenarioStore(limit=25)
_SOLVE_SLOTS = threading.BoundedSemaphore(2)
_RATE = SlidingWindowLimiter()
_ARCHETYPES = frozenset({'mixed', 'balanced', 'surplus-only', 'all-short', 'near-expiry',
                         'late-po', 'empty-facility', 'zero-demand', 'day-zero-stockout'})
_SECURITY_HEADERS = {
    'X-Content-Type-Options': 'nosniff', 'X-Frame-Options': 'DENY',
    'Referrer-Policy': 'no-referrer',
    'Permissions-Policy': 'camera=(), microphone=(), geolocation=()',
    'Content-Security-Policy': "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'",
}


@contextmanager
def _solver_slot() -> Iterator[None]:
    if not _SOLVE_SLOTS.acquire(blocking=False):
        raise HTTPException(503, 'Planner is busy; retry in a few seconds')
    try:
        yield
    finally:
        _SOLVE_SLOTS.release()


@contextmanager
def _planning_errors() -> Iterator[None]:
    """Unexpected solver/service errors are logged, never exposed as tracebacks."""
    try:
        yield
    except HTTPException:
        raise
    except Exception:
        log.exception('planning request failed')
        raise HTTPException(500, 'Internal planning error') from None


def _read_snapshot(scenario_id: str) -> Snapshot:
    entry = _CACHE.read(scenario_id)
    if entry is None:
        raise HTTPException(404, 'Scenario not found; create it first')
    return entry


def _get_snapshot(scenario_id: str) -> ScenarioSnapshot:
    return _read_snapshot(scenario_id).value


def _commit_snapshot(scenario_id: str, previous: Snapshot, updated: ScenarioSnapshot) -> None:
    if _CACHE.commit(scenario_id, previous, updated) != 'ok':
        raise HTTPException(409, 'Scenario changed during re-optimization; refresh the plan')


def _rate_limit() -> int:
    try:
        configured = int(os.environ.get('MEDSUPPLY_RATE_LIMIT', '60'))
    except ValueError:
        configured = 60
    return max(1, min(100000, configured))


def _client_ip(request: Request) -> str:
    # Uvicorn may resolve a peer through explicitly trusted proxy addresses.
    # Application code never interprets an untrusted raw X-Forwarded-For header.
    # Unknown/non-IP peers share one conservative bucket rather than becoming
    # arbitrary identity keys (e.g. an in-process ASGI test transport).
    return normalize_peer(request.client.host if request.client else None) or '0.0.0.0'


@app.middleware('http')
async def security_headers(request: Request, call_next):
    if request.method == 'POST' and request.url.path.startswith('/api/'):
        if not _RATE.allow(_client_ip(request), time.monotonic(), _rate_limit()):
            return JSONResponse({'detail': 'Rate limit exceeded; retry shortly'}, status_code=429,
                                headers={**_SECURITY_HEADERS, 'Retry-After': '60'})
    response = await call_next(request)
    for key, value in _SECURITY_HEADERS.items():
        response.headers.setdefault(key, value)
    return response


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError):
    # Pydantic can include non-finite numbers or very large raw values in its
    # error input. Echo only stable, useful metadata to avoid invalid JSON or
    # reflecting request contents; preserve the conventional 422 detail array.
    return JSONResponse({'detail': [{'loc': list(e['loc']), 'msg': e['msg'], 'type': e['type']}
                                    for e in exc.errors()]}, status_code=422)


class ScenarioRequest(BaseModel):
    seed: int = Field(42, ge=-(2**53-1), le=2**53-1)
    facilities: int = Field(4, ge=1, le=10)
    medicines: int = Field(3, ge=1, le=20)
    horizon: int = Field(14, ge=7, le=60)
    archetype: str = Field('mixed', max_length=32)
    budget: float = Field(1_000_000, ge=0, allow_inf_nan=False)


class QuestionRequest(BaseModel):
    question: str = Field(min_length=1, max_length=1000)


class RejectTransferRequest(BaseModel):
    shipment_id: str = Field(min_length=1, max_length=100)
    revision: int | None = Field(default=None, ge=0)


class WhatIfRequest(BaseModel):
    demand_multiplier: float = Field(default=1.0, ge=0.1, le=3.0, allow_inf_nan=False)
    budget: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    supplier_lead_time_delta: int = Field(default=0, ge=-5, le=30)
    close_routes: list[Annotated[str, Field(min_length=1, max_length=100)]] = Field(default_factory=list, max_length=100)


def _plan_json(plan: Plan) -> dict:
    return {'status': plan.status, 'objective_value': plan.objective_value, 'warnings': plan.warnings,
            'transfers': [asdict(x) for x in plan.transfers], 'orders': [asdict(x) for x in plan.orders]}


def _forecast_summary(result: ScenarioAnalysis) -> list[dict]:
    horizon = min(30, result['scenario'].horizon_days)
    out = []
    for (f, m), forecast in result['forecasts'].items():
        risk = result['risk'][(f, m)]
        out.append({'facility_id': f, 'medicine_id': m, 'model': forecast.model,
                    'pattern': forecast.profile.pattern,
                    'adi': forecast.profile.adi if forecast.profile.adi != float('inf') else None,
                    'cv2': forecast.profile.cv2, 'forecast_total': sum(forecast.values),
                    'stockout_risk_7d': risk.within_7_days.probability,
                    'stockout_risk_14d': risk.within_14_days.probability,
                    'stockout_risk_30d': risk.within_30_days.probability,
                    'risk_horizon_days': horizon, 'risk_paths': risk.paths,
                    'risk_30d_ci': [risk.within_30_days.lower, risk.within_30_days.upper]})
    return out


def _snapshot_json(sid: str, result: ScenarioSnapshot) -> dict:
    s = result['scenario']
    return {'scenario_id': sid, 'revision': result['_revision'],
            'summary': {'facilities': len(s.facilities), 'medicines': len(s.medicines),
                        'horizon_days': s.horizon_days, 'archetype': s.archetype},
            'metrics': result['metrics'], 'baseline': result['baseline'],
            'plan': _plan_json(result['plan']), 'forecast_summary': _forecast_summary(result),
            'planner_diagnostics': result['planner_diagnostics']}


@app.get('/health')
def health() -> dict[str, str]:
    return {'status': 'ok', 'service': 'medsupply-intelligence'}


@app.post('/api/scenarios')
def create_scenario(req: ScenarioRequest) -> dict:
    if req.archetype not in _ARCHETYPES:
        raise HTTPException(422, 'Unknown scenario archetype')
    with _planning_errors(), _solver_slot():
        try:
            result = run_scenario(req.seed, req.facilities, req.medicines, req.horizon, req.archetype, req.budget)
        except ValueError:
            log.exception('scenario generation rejected inventory or inputs')
            raise HTTPException(400, 'Invalid scenario inputs or inventory state') from None
    sid = str(uuid4())
    snapshot: ScenarioSnapshot = {**result, '_banned_arcs': frozenset(), '_revision': 0}
    _CACHE.put(sid, snapshot)
    return _snapshot_json(sid, snapshot)


@app.get('/api/scenarios/{scenario_id}')
def current_scenario(scenario_id: str) -> dict:
    """Read the current plan revision without running the optimizer again."""
    return _snapshot_json(scenario_id, _get_snapshot(scenario_id))


@app.post('/api/scenarios/{scenario_id}/what-if')
def what_if(scenario_id: str, req: WhatIfRequest) -> dict:
    result = _get_snapshot(scenario_id)
    s = result['scenario']
    budget = result['budget'] if req.budget is None else req.budget
    forecasts = {k: replace(v, values=tuple(x * req.demand_multiplier for x in v.values))
                 for k, v in result['forecasts'].items()}
    suppliers = tuple(replace(x, lead_time_days=max(0, x.lead_time_days + req.supplier_lead_time_delta))
                      for x in s.suppliers)
    closed = set(req.close_routes)
    known_routes = {f'{x.source_facility_id}->{x.destination_facility_id}' for x in s.routes}
    if closed - known_routes:
        raise HTTPException(422, 'Unknown route closure: ' + ', '.join(sorted(closed - known_routes)))
    routes = tuple(x for x in s.routes if f'{x.source_facility_id}->{x.destination_facility_id}' not in closed)
    # Scale realized demand too; retain the submitted additive residual bootstrap
    # policy. This counterfactual does not inherit the active plan's banned arcs.
    demand = tuple(replace(d, quantity=int(d.quantity * req.demand_multiplier + 0.5)) for d in s.demand)
    cf = replace(s, suppliers=suppliers, routes=routes, demand=demand)
    with _planning_errors(), _solver_slot():
        stress = build_stress_demands(cf, forecasts, paths=200, seed=s.seed)
        candidates = plan_candidates(cf, forecasts, budget, stress)
        policy, candidate, metrics, attempts = select_replayable_plan(cf, candidates, forecasts, budget, stress)
        if candidate is None:
            raise HTTPException(409, 'No counterfactual plan passed realized-demand FEFO replay')
        try:
            baseline = evaluate_plan(cf, Plan())
        except (ValueError, TypeError, AssertionError):
            baseline = None
    return {'counterfactual': True, 'original_scenario_unchanged': True,
            'source_revision': result['_revision'], 'assumptions': req.model_dump(),
            'plan': _plan_json(candidate), 'metrics': metrics, 'baseline': baseline,
            'selection': selection_summary(policy, attempts)}


@app.post('/api/scenarios/{scenario_id}/assistant')
def assistant(scenario_id: str, req: QuestionRequest) -> dict:
    values = _CACHE.read_values(scenario_id, ('metrics',), ('baseline',), ('plan',),
                                ('risk',), ('scenario', 'horizon_days'))
    if values is None:
        raise HTTPException(404, 'Scenario not found; create it first')
    return answer_from_context(req.question, *values)


@app.post('/api/scenarios/{scenario_id}/reject-transfer')
def reject_transfer(scenario_id: str, req: RejectTransferRequest) -> dict:
    lease = _read_snapshot(scenario_id)
    previous = lease.value
    if req.revision is not None and req.revision != previous['_revision']:
        raise HTTPException(409, 'Stale plan revision; refresh the plan')
    selected = next((t for t in previous['plan'].transfers if t.shipment_id == req.shipment_id), None)
    if selected is None:
        raise HTTPException(404, 'Transfer action not found in current plan')
    banned = previous['_banned_arcs'] | frozenset({(selected.source_facility_id,
                                                    selected.destination_facility_id,
                                                    selected.medicine_id, selected.batch_id)})
    s, forecasts, budget = previous['scenario'], previous['forecasts'], previous['budget']
    stress = previous['stress_demands']
    with _planning_errors(), _solver_slot():
        candidates = plan_candidates(s, forecasts, budget, stress, banned_arcs=banned)
        policy, candidate, metrics, attempts = select_replayable_plan(s, candidates, forecasts, budget, stress)
    if candidate is None or metrics is None:
        raise HTTPException(409, 'Re-optimized plan failed realized-demand FEFO replay and was not committed')
    revision = previous['_revision'] + 1
    candidate = replace(candidate,
                        transfers=tuple(replace(t, shipment_id=f'R{revision}-{uuid4().hex[:10]}') for t in candidate.transfers),
                        orders=tuple(replace(o, order_id=f'R{revision}-{uuid4().hex[:10]}') for o in candidate.orders))
    selection = selection_summary(policy, attempts)
    milp_candidate = candidates[0][1]
    updated: ScenarioSnapshot = {
        **previous, '_banned_arcs': banned, '_revision': revision, 'plan': candidate,
        'metrics': metrics, 'issues': (),
        'planner_diagnostics': {'multiperiod_status': milp_candidate.status,
                                'multiperiod_warnings': milp_candidate.warnings, **selection},
    }
    _commit_snapshot(scenario_id, lease, updated)
    old = previous['metrics']
    return {'revision': revision, 'rejected_arc_count': len(banned), 'selection': selection,
            'planner_diagnostics': updated['planner_diagnostics'], 'plan': _plan_json(candidate),
            'metrics': metrics,
            'delta': {'unmet_units': metrics['unmet_units'] - old['unmet_units'],
                      'expired_units': metrics['expired_units'] - old['expired_units'],
                      'safety_shortfall_unit_days': metrics['safety_shortfall_unit_days'] - old['safety_shortfall_unit_days']}}


@app.get('/api/scenarios/{scenario_id}/detail')
def detail(scenario_id: str) -> dict:
    values = _CACHE.read_values(scenario_id, ('scenario', 'batches'), ('scenario', 'history'))
    if values is None:
        raise HTTPException(404, 'Scenario not found; create it first')
    batches, history = values
    return {'inventory': [asdict(b) for b in batches],
            'demand_history': [asdict(d) for d in history], 'future_demand_hidden': True}


_web_dist = Path(os.environ.get('MEDSUPPLY_WEB_DIST', str(Path(__file__).resolve().parents[2] / 'web' / 'dist')))
if _web_dist.exists() and (_web_dist / 'index.html').is_file():
    _web_root = _web_dist.resolve()
    if (_web_root / 'assets').is_dir():
        app.mount('/assets', StaticFiles(directory=_web_root / 'assets'), name='assets')

    @app.get('/{full_path:path}', include_in_schema=False)
    def spa_fallback(full_path: str):
        if full_path == 'api' or full_path.startswith('api/'):
            raise HTTPException(404, 'Not found')
        if full_path:
            candidate = (_web_root / full_path).resolve()
            if candidate.is_relative_to(_web_root) and candidate.is_file():
                return FileResponse(candidate)
        return FileResponse(_web_root / 'index.html')
