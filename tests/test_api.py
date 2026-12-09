from fastapi.testclient import TestClient
from medsupply.api import app

client=TestClient(app)

def test_health_and_scenario_api():
    assert client.get('/health').json()['status']=='ok'
    r=client.post('/api/scenarios',json={'seed':2,'facilities':2,'medicines':2,'horizon':14,'archetype':'balanced','budget':100000})
    assert r.status_code==200, r.text
    data=r.json(); assert 'metrics' in data and 'plan' in data
    sid=data['scenario_id']
    q=client.post(f'/api/scenarios/{sid}/assistant',json={'question':'How many stockouts remain?'})
    assert q.status_code==200 and 'answer' in q.json()

def test_invalid_scenario_is_rejected():
    r=client.post('/api/scenarios',json={'facilities':0})
    assert r.status_code==422

def test_reject_transfer_reoptimizes_when_transfer_exists():
    r=client.post('/api/scenarios',json={'seed':0,'facilities':4,'medicines':4,'horizon':21,'archetype':'mixed','budget':1000000})
    assert r.status_code==200, r.text
    data=r.json()
    if data['plan']['transfers']:
        shipment_id=data['plan']['transfers'][0]['shipment_id']
        response=client.post(f"/api/scenarios/{data['scenario_id']}/reject-transfer",json={'shipment_id':shipment_id})
        assert response.status_code==200, response.text
        assert all(not (t['source_facility_id']==data['plan']['transfers'][0]['source_facility_id'] and t['destination_facility_id']==data['plan']['transfers'][0]['destination_facility_id'] and t['medicine_id']==data['plan']['transfers'][0]['medicine_id'] and t['batch_id']==data['plan']['transfers'][0]['batch_id']) for t in response.json()['plan']['transfers'])

def test_scenario_sessions_with_nearby_budgets_have_distinct_ids():
    a=client.post('/api/scenarios',json={'seed':1,'facilities':1,'medicines':1,'horizon':7,'archetype':'balanced','budget':1000000}).json()
    b=client.post('/api/scenarios',json={'seed':1,'facilities':1,'medicines':1,'horizon':7,'archetype':'balanced','budget':1000001}).json()
    assert a['scenario_id'] != b['scenario_id']

def test_what_if_is_typed_counterfactual_and_does_not_mutate_original():
    r=client.post('/api/scenarios',json={'seed':5,'facilities':2,'medicines':2,'horizon':14,'archetype':'balanced','budget':100000})
    assert r.status_code==200, r.text
    sid=r.json()['scenario_id']
    before=client.get(f'/api/scenarios/{sid}/detail').json()
    w=client.post(f'/api/scenarios/{sid}/what-if',json={'demand_multiplier':1.25,'budget':50000,'supplier_lead_time_delta':2})
    assert w.status_code==200, w.text
    assert w.json()['counterfactual'] is True
    assert w.json()['original_scenario_unchanged'] is True
    after=client.get(f'/api/scenarios/{sid}/detail').json()
    assert before==after


def test_default_deployment_scenario_uses_multiperiod_optimizer():
    r=client.post('/api/scenarios',json={})
    assert r.status_code==200, r.text
    data=r.json()
    assert data['summary']=={'facilities':4,'medicines':3,'horizon_days':14,'archetype':'mixed'}
    assert data['planner_diagnostics']['multiperiod_status'] in {'multiperiod_optimal','multiperiod_incumbent'}
    assert data['plan']['status'].startswith('multiperiod_')


import copy
from medsupply import api, service
from medsupply.domain import Plan


def _snapshot(sid):
    r = api._CACHE[sid]
    return copy.deepcopy({k: r[k] for k in ('plan', 'metrics', '_revision', '_banned_arcs', 'issues')})


def _scenario_with_transfer():
    for seed in (0, 1, 2, 3, 4, 5, 6, 8):
        r = client.post('/api/scenarios', json={'seed': seed, 'facilities': 4, 'medicines': 4, 'horizon': 21, 'archetype': 'mixed', 'budget': 1000000})
        assert r.status_code == 200, r.text
        if r.json()['plan']['transfers']:
            return r.json()
    raise AssertionError('no scenario with transfers found')


def _fail_nonempty(monkeypatch):
    real = service.evaluate_plan
    def guarded(s, plan):
        if plan.transfers or plan.orders:
            raise ValueError('forced realized FEFO failure')
        return real(s, plan)
    monkeypatch.setattr(service, 'evaluate_plan', guarded)


def test_selection_skips_realized_fefo_failure_and_reports_reason(monkeypatch):
    _fail_nonempty(monkeypatch)
    s = service.generate_scenario(seed=1, facility_count=3, medicine_count=2, horizon_days=14, archetype='mixed')
    from medsupply.domain import TransferAction
    bad = Plan(transfers=(TransferAction('BAD', 'x', 'm', 'a', 'b', 1, 0, 1, 10),), status='multiperiod_incumbent')
    monkeypatch.setattr(service, 'plan_validation_issues', lambda *a, **k: ())
    policy, plan, metrics, attempts = service.select_replayable_plan(s, (('multiperiod_milp', bad), ('no_action', Plan())), {}, 1e6)
    assert policy == 'no_action' and plan.status == Plan().status
    summary = service.selection_summary(policy, attempts)
    assert summary['fallback_used'] and 'forced realized FEFO failure' in summary['fallback_reason']
    assert attempts[0]['accepted'] is False and attempts[1]['accepted'] is True


def test_reject_transfer_failed_candidates_never_mutate_cache(monkeypatch):
    data = _scenario_with_transfer(); sid = data['scenario_id']
    before = _snapshot(sid)
    monkeypatch.setattr(service, 'evaluate_plan', lambda s, p: (_ for _ in ()).throw(ValueError('forced realized FEFO failure')))
    resp = client.post(f'/api/scenarios/{sid}/reject-transfer', json={'shipment_id': data['plan']['transfers'][0]['shipment_id']})
    assert resp.status_code == 409
    assert _snapshot(sid) == before


def test_reject_transfer_fallback_reports_policy_and_commits_only_replayed_plan(monkeypatch):
    data = _scenario_with_transfer(); sid = data['scenario_id']
    _fail_nonempty(monkeypatch)
    resp = client.post(f'/api/scenarios/{sid}/reject-transfer', json={'shipment_id': data['plan']['transfers'][0]['shipment_id']})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body['selection']['selected_policy'] == 'no_action' and body['selection']['fallback_used']
    assert body['plan']['transfers'] == [] and body['revision'] == 1
    assert api._CACHE[sid]['_revision'] == 1 and not api._CACHE[sid]['plan'].transfers


def test_what_if_failed_candidates_return_409_and_never_mutate_cache(monkeypatch):
    data = _scenario_with_transfer(); sid = data['scenario_id']
    before = _snapshot(sid)
    monkeypatch.setattr(service, 'evaluate_plan', lambda s, p: (_ for _ in ()).throw(ValueError('forced realized FEFO failure')))
    resp = client.post(f'/api/scenarios/{sid}/what-if', json={'demand_multiplier': 1.2})
    assert resp.status_code == 409
    assert _snapshot(sid) == before


def test_what_if_fallback_reports_selection(monkeypatch):
    data = _scenario_with_transfer(); sid = data['scenario_id']
    before = _snapshot(sid)
    _fail_nonempty(monkeypatch)
    resp = client.post(f'/api/scenarios/{sid}/what-if', json={'demand_multiplier': 1.2})
    assert resp.status_code == 200, resp.text
    sel = resp.json()['selection']
    assert sel['selected_policy'] == 'no_action' and sel['fallback_used'] and sel['fallback_reason']
    assert _snapshot(sid) == before


def test_what_if_demand_multiplier_changes_realized_metrics():
    sid = client.post('/api/scenarios', json={'seed': 5, 'facilities': 3, 'medicines': 2, 'horizon': 14, 'archetype': 'balanced', 'budget': 100000}).json()['scenario_id']
    lo = client.post(f'/api/scenarios/{sid}/what-if', json={'demand_multiplier': 0.5}).json()['metrics']['demand_units']
    hi = client.post(f'/api/scenarios/{sid}/what-if', json={'demand_multiplier': 2.0}).json()['metrics']['demand_units']
    assert hi > 2 * lo * 0.9 and hi > lo


def test_create_response_exposes_selection():
    d = client.post('/api/scenarios', json={'seed': 3, 'facilities': 2, 'medicines': 2, 'horizon': 14}).json()['planner_diagnostics']
    assert d['selected_policy'] in {'multiperiod_milp', 'greedy', 'no_action'}
    assert 'fallback_used' in d and 'selection_attempts' in d


def test_security_headers_present():
    r = client.get('/health')
    assert r.headers['x-content-type-options'] == 'nosniff'
    assert r.headers['x-frame-options'] == 'DENY'
    assert "default-src 'self'" in r.headers['content-security-policy']


def test_rate_limit_returns_429(monkeypatch):
    monkeypatch.setenv('MEDSUPPLY_RATE_LIMIT', '2')
    api._RATE.clear()
    codes = [client.post('/api/scenarios', json={'archetype': 'nope'}).status_code for _ in range(4)]
    assert codes[:2] == [422, 422] and 429 in codes[2:]
    monkeypatch.setenv('MEDSUPPLY_RATE_LIMIT', '100000'); api._RATE.clear()


def test_busy_planner_returns_503():
    held = [api._SOLVE_SLOTS.acquire(blocking=False) for _ in range(2)]
    try:
        r = client.post('/api/scenarios', json={'seed': 1, 'facilities': 1, 'medicines': 1, 'horizon': 7})
        assert r.status_code == 503
    finally:
        for h in held:
            if h: api._SOLVE_SLOTS.release()


def test_unknown_scenario_is_404_not_500():
    assert client.post('/api/scenarios/nope/assistant', json={'question': 'x'}).status_code == 404


def test_spa_fallback_serves_index_and_keeps_api_404(tmp_path, monkeypatch):
    dist = tmp_path / 'dist'
    (dist / 'assets').mkdir(parents=True)
    (dist / 'index.html').write_text('<!doctype html><html><body>MedSupply SPA</body></html>', encoding='utf-8')
    (dist / 'assets' / 'app.js').write_text('console.log("ok");', encoding='utf-8')
    monkeypatch.setenv('MEDSUPPLY_WEB_DIST', str(dist))
    import importlib
    reloaded = importlib.reload(api)
    spa_client = TestClient(reloaded.app)
    try:
        assert spa_client.get('/').status_code == 200
        assert 'MedSupply SPA' in spa_client.get('/dashboard/refresh').text
        assert spa_client.get('/assets/app.js').status_code == 200
        assert spa_client.get('/health').json()['status'] == 'ok'
        assert spa_client.get('/api/scenarios/nope/detail').status_code == 404
    finally:
        monkeypatch.delenv('MEDSUPPLY_WEB_DIST', raising=False)
        importlib.reload(api)
