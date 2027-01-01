import json
import tempfile
import unittest
from pathlib import Path

import worker
from pools import record

NOW = 1800000000
TARGET = dict(name='X', url='https://x.com', expected_status=200, timeout_ms=3500)
POLICIES = [dict(id='ALL', name='全部', services=[], custom_targets=[], keep=6, per_source=6, batch_size=12),
            dict(id='X', name='X', services=[], custom_targets=[TARGET], keep=6, per_source=6, batch_size=12)]


def node(sid, key, probes=()):
    return key, (sid, {'name': key, 'type': 'trojan', 'server': '192.0.2.1', 'port': 443}, 'US')


class ProbeStatus(unittest.TestCase):
    def setUp(self):
        self.sid = 's1'
        self.source = {'class': '自有', 'window': [], 'generation': 1}
        self.state = {'sources': {'s1': self.source}, 'nodes': {}}
        self.nodes = {}

    def add(self, key, base=True, custom=None):
        k, v = node(self.sid, key)
        self.nodes[k] = v
        e = self.state['nodes'].setdefault(k, {})
        if base:
            for _ in range(5):
                record(self.source, e, 'base', 50, NOW)
        if custom is not None:
            record(self.source, e, 'custom:' + worker._custom_target_key(TARGET)[7:], custom, NOW)
        return k

    def counts(self, jobs=()):
        return worker.policy_probe_status(self.nodes, self.state, NOW, POLICIES, jobs)['policies']['X']

    def test_missing_attempt_is_unmeasured_not_failed(self):
        self.add('a')
        self.add('b')
        c = self.counts()
        self.assertEqual((c['candidates'], c['unmeasured'], c['failed'], c['passed']), (2, 2, 0, 0))

    def test_passed_failed_pending_stale_are_disjoint(self):
        ok = self.add('ok', custom=120)
        bad = self.add('bad', custom=0)
        pend = self.add('pending')
        stale = self.add('stale', custom=90)
        self.state['nodes'][stale]['custom:' + worker._custom_target_key(TARGET)[7:]] = dict(
            at=NOW - 4000, ms=90, fail=0)
        c = self.counts(jobs=[(pend, 'custom:' + worker._custom_target_key(TARGET)[7:])])
        self.assertEqual(c['passed'], 1)
        self.assertEqual(c['failed'], 1)
        self.assertEqual(c['pending'], 1)
        self.assertEqual(c['stale'], 1)
        self.assertEqual(sum(c[k] for k in ('passed', 'failed', 'pending', 'stale', 'unmeasured')), c['candidates'])
        self.assertIn(ok, self.state['nodes'])

    def test_unhealthy_base_nodes_are_excluded(self):
        self.add('good', base=True)
        self.add('dead', base=False)
        c = self.counts()
        self.assertEqual(c['candidates'], 1)
        self.assertEqual(c['base_healthy'], 1)

    def test_no_raw_targets_or_node_identities_leak(self):
        self.add('a')
        payload = json.dumps(worker.policy_probe_status(self.nodes, self.state, NOW, POLICIES))
        self.assertNotIn('x.com', payload)
        self.assertNotIn('192.0.2.1', payload)


class PoolSubscriptionIds(unittest.TestCase):
    def test_active_and_standby_rows_carry_subscription_ids(self):
        sid = 's1'
        source = {'class': '自有', 'window': [], 'generation': 1,
                  'subscription_nodes': {'k1': ['sub-a', 'sub-b'], 'k2': 'sub-c'}}
        state = {'sources': {sid: source}, 'nodes': {'k1': {}, 'k2': {}}}
        proxies = {'k1': {'name': 'n1', 'type': 'trojan', 'server': '192.0.2.1', 'port': 443},
                   'k2': {'name': 'n2', 'type': 'trojan', 'server': '192.0.2.2', 'port': 443}}
        nodes = {k: (sid, v, 'US') for k, v in proxies.items()}
        for k in nodes:
            for _ in range(5):
                record(source, state['nodes'][k], 'base', 50, NOW)
        selection = [dict(key='k1', name='n1', output_name='自有-美国-01', policies=['ALL'], verified_policies=['ALL'],
                          candidate_policies=[], health='verified', score=10.0, grade='A', fingerprint='f1')]
        view = worker.pool_view(nodes, state, NOW, selection, {'sources': [{'url': 'u', 'name': '来源'}]})
        self.assertEqual(view['nodes'][0]['subscription_ids'], ['sub-a', 'sub-b'])
        self.assertEqual(view['standby'][0]['subscription_ids'], ['sub-c'])


class CustomFairness(unittest.TestCase):
    def test_custom_targets_do_not_starve_builtin_services(self):
        import os
        from unittest.mock import patch
        from pools import record as _record
        nodes = {}
        state = {'nodes': {}, 'sources': {'a': {'class': '公开', 'window': [], 'generation': 1}}}
        for i in range(4):
            key = 'k%d' % i
            proxy = dict(type='http', server='192.0.2.%d' % (i + 1), port=1000 + i, name=key)
            nodes[key] = ('a', proxy, 'US')
            for _ in range(3):
                _record(state['sources']['a'], state['nodes'].setdefault(key, {}), 'base', 55, NOW)
        target_key = worker._custom_target_key(TARGET)
        with patch.dict(os.environ, STEWARD_EXPLORATION='off'):
            jobs = worker.schedule(nodes, state, NOW, budget=4, limit=90, probe_targets={target_key: TARGET})
        services = [svc for _, svc in jobs]
        self.assertIn(target_key, services)
        self.assertTrue(any(svc in ('chatgpt', 'gemini', 'claude', 'youtube', 'spotify') for svc in services), services)


if __name__ == '__main__':
    unittest.main()
