"""Independent regressions for Astra's intentional behavior changes."""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from medsupply import api
from medsupply.forecasting import DemandProfile, ForecastResult, rolling_origin_backtest
from medsupply.generator import SyntheticScenario, Facility
from medsupply.models import Batch, DailyDemand
from medsupply.planning import plan_milp, evaluate_plan
from medsupply.security import SlidingWindowLimiter


def test_shared_batch_labels_across_medicines():
    s = SyntheticScenario(('A',), ('M1', 'M2'),
        (Batch('shared', 'A', 'M1', 2, 10), Batch('shared', 'A', 'M2', 7, 10)),
        (), (), (DailyDemand('A', 'M1', 0, 2), DailyDemand('A', 'M2', 0, 7)), (),
        (Facility('A', True, 100),), (), (), 2, 1, 1, 'oracle', 0, 0)
    forecasts = {('A', m): ForecastResult('oracle', DemandProfile(1, 0, 1, q, 'smooth'), (float(q), 0.), (), ())
                 for m, q in [('M1', 2), ('M2', 7)]}
    plan = plan_milp(s, forecasts, budget=0, time_limit=2)
    assert plan.status == 'multiperiod_optimal'
    assert plan.objective_value < 0.01
    assert evaluate_plan(s, plan)['unmet_units'] == 0


def test_limiter_bounded_and_reclaims_expired_clients():
    limiter = SlidingWindowLimiter(window=60, max_clients=2, max_events=3)
    assert limiter.allow('192.0.2.1', 0, 2)
    assert limiter.allow('192.0.2.1', 1, 2)
    assert not limiter.allow('192.0.2.1', 2, 2)
    assert limiter.allow('192.0.2.2', 2, 2)
    assert not limiter.allow('192.0.2.3', 3, 2)
    assert limiter.counts() == (2, 3)
    assert limiter.allow('192.0.2.3', 63, 2)
    assert limiter.counts() == (1, 1)


def test_forwarded_ip_cannot_bypass_limit(monkeypatch):
    monkeypatch.setenv('MEDSUPPLY_RATE_LIMIT', '2')
    api._RATE.clear()
    try:
        client = TestClient(api.app)
        for i in range(3):
            r = client.post('/api/scenarios', json={'archetype': 'invalid'}, headers={'X-Forwarded-For': f'1.2.3.{i}'})
            assert r.status_code == (422 if i < 2 else 429)
    finally:
        api._RATE.clear()


def test_nonfinite_budget_is_valid_json_error():
    r = TestClient(api.app).post('/api/scenarios', content='{"budget":1e999}', headers={'Content-Type':'application/json'})
    assert r.status_code == 422
    assert all('input' not in e for e in r.json()['detail'])


def test_atomic_cache_commit_prevents_lost_updates(monkeypatch):
    sid = 'astra-concurrency-test'
    previous = {'_revision': 0, '_banned_arcs': frozenset()}
    from medsupply.store import ScenarioStore
    monkeypatch.setattr(api, '_CACHE', ScenarioStore(limit=1))
    api._CACHE.put(sid, previous)
    lease = api._read_snapshot(sid)
    barrier = Barrier(2)
    def attempt(i):
        updated = {**previous, '_revision': 1, 'writer': i}
        barrier.wait(timeout=5)
        try:
            api._commit_snapshot(sid, lease, updated)
            return 200
        except HTTPException as exc:
            return exc.status_code
    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(attempt, range(2))) == [200, 409]
    assert previous['_revision'] == 0
    assert api._CACHE[sid]['_revision'] == 1
    api._CACHE.put('replacement', {'_revision': 0})
    with pytest.raises(HTTPException) as exc:
        api._commit_snapshot(sid, lease, previous)
    assert exc.value.status_code == 409
    assert sid not in api._CACHE


def test_invalid_backtest_step_rejected():
    with pytest.raises(ValueError):
        rolling_origin_backtest([1.0] * 35, step=0)
