"""Integration versions of Claude's concurrency tests plus adversarial regressions.

The public store/limiter interfaces differ intentionally. Keep the original
assertions about boundedness, revision isolation, one winner and spoofing; add
new assertions for the defects discovered in the pre-integration probes.
"""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from ipaddress import IPv4Address

import pytest
from medsupply.security import SlidingWindowLimiter, normalize_peer
from medsupply.store import ScenarioStore
from medsupply import api
from fastapi.testclient import TestClient


def test_store_is_bounded_fifo():
    st = ScenarioStore(limit=3)
    for k in 'abc':
        st.put(k, {'_revision': 0})
    assert st.read('a') is not None
    st.put('d', {'_revision': 0})
    assert len(st) == 3 and 'a' not in st and 'b' in st and 'd' in st
    # Preserve submitted FIFO, not Claude's LRU behavior.


def test_commit_is_revision_checked_and_copy_on_write():
    st = ScenarioStore()
    st.put('s', {'_revision': 0, 'plan': 'p0'})
    before = st.read('s')
    assert st.commit('s', before, {'plan': 'p1', '_revision': 99}) == 'ok'
    assert before.value['plan'] == 'p0' and st['s']['plan'] == 'p1'
    assert st['s']['_revision'] == 1
    assert st.commit('s', before, {'plan': 'stale'}) == 'conflict'
    assert st['s']['plan'] == 'p1'
    assert st.commit('gone', before, {}) == 'missing'
    assert st.commit('s', st.read('s'), {'plan': 'p2'}) == 'ok'
    assert st['s']['_revision'] == 2


def test_concurrent_commits_exactly_one_wins():
    st = ScenarioStore(); st.put('s', {'_banned_arcs': set(), 'nested': {'x': []}})
    barrier = Barrier(16)
    def worker(i):
        lease = st.read('s')
        lease.value['nested']['x'].append(i)
        barrier.wait(timeout=5)
        return st.commit('s', lease, lease.value)
    with ThreadPoolExecutor(max_workers=16) as pool:
        results = list(pool.map(worker, range(16)))
    assert results.count('ok') == 1 and results.count('conflict') == 15
    assert st['s']['_revision'] == 1 and len(st['s']['nested']['x']) == 1


def test_nested_isolation_and_eviction_generation():
    st = ScenarioStore(limit=1)
    original = {'nested': {'rows': [{'qty': 7}], 'set': {1}}}
    st.put('a', original)
    original['nested']['rows'][0]['qty'] = -1
    lease = st.read('a')
    assert lease.value['nested']['rows'][0]['qty'] == 7
    lease.value['nested']['rows'][0]['qty'] = 8
    lease.value['nested']['set'].add(2)
    assert st['a']['nested'] == {'rows': [{'qty': 7}], 'set': {1}}
    assert st.commit('a', lease, lease.value) == 'ok'
    lease.value['nested']['rows'][0]['qty'] = 9
    assert st['a']['nested']['rows'][0]['qty'] == 8
    old = st.read('a')
    st.put('b', {})
    assert st.commit('a', old, {}) == 'missing'
    st.put('a', {'nested': {'rows': []}})
    assert st['a']['_revision'] == 0
    assert st.commit('a', old, {}) == 'conflict'
    assert st['a']['nested']['rows'] == []
    same_revision = st.read('a')
    st.clear(); st.put('a', {'new': True})
    assert st.commit('a', same_revision, {}) == 'conflict'
    assert st['a']['new']


def test_rate_limiter_window_and_bounded_table():
    rl = SlidingWindowLimiter(window=10.0, max_clients=100, max_events=300)
    assert [rl.allow('192.0.2.1', t, 2) for t in (0, 1, 2)] == [True, True, False]
    assert rl.allow('192.0.2.1', 11.5, 2)
    for i in range(1000):
        rl.allow(str(IPv4Address(0x0A000000+i)), 20.0, 5)
    clients, events = rl.counts()
    assert clients <= 100 and events <= 300


def test_saturation_preserves_exact_and_bounds_overflow():
    rl = SlidingWindowLimiter(window=10, max_clients=2, max_events=80, overflow_limit=8)
    assert rl.allow('192.0.2.1', 0, 3)
    assert rl.allow('192.0.2.2', 1, 3)
    assert sum(rl.allow(str(IPv4Address(0x0A000000+i)), 2, 3) for i in range(1000)) == 3
    assert not rl.allow('203.0.113.1', 2, 3)
    assert rl.allow('192.0.2.1', 2, 3)
    assert rl.allow('192.0.2.1', 2, 3)
    assert not rl.allow('192.0.2.1', 2, 3)
    # The exact B slot expires at t=11; overflow must not reset at promotion.
    assert not rl.allow('10.0.0.0', 11, 3)
    assert rl.allow('10.0.0.0', 12, 3)
    assert rl.counts()[0] <= 2 and rl.counts()[1] <= 80


def test_rate_limiter_concurrent_and_normalized_ip():
    rl = SlidingWindowLimiter()
    barrier = Barrier(16)
    def hit(i):
        barrier.wait(timeout=5)
        return rl.allow('::ffff:192.0.2.1' if i%2 else '192.0.2.1', 1, 3)
    with ThreadPoolExecutor(max_workers=16) as pool:
        assert sum(pool.map(hit, range(16))) == 3
    assert normalize_peer('2001:0db8:0000:0000:0000:0000:0000:0001') == '2001:db8::1'
    for bad in ('not-an-ip', '1.2.3.4, 5.6.7.8', '1.2.3.4:80', 'fe80::1%eth0', '', None):
        assert normalize_peer(bad) is None
        assert not rl.allow(bad, 2, 3)


def test_forwarded_for_cannot_be_spoofed(monkeypatch):
    monkeypatch.setenv('MEDSUPPLY_RATE_LIMIT', '1')
    monkeypatch.setattr(api, '_RATE', SlidingWindowLimiter())
    c = TestClient(api.app)
    assert c.post('/api/scenarios', json={'archetype': 'invalid'}, headers={'X-Forwarded-For': '203.0.113.9'}).status_code == 422
    assert c.post('/api/scenarios', json={'archetype': 'invalid'}, headers={'X-Forwarded-For': '2001:db8::1'}).status_code == 429
