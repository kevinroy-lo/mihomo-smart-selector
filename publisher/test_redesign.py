"""Tests for the redesigned panel data layer: subscription metrics + naming v2."""
import json, os, tempfile, unittest
from pathlib import Path
import worker
from worker import write_subscriptions
from pools import (NAMING_V2, node_alias, node_feature, naming_prefix,
                   stable_output_name_v2, publish_with_policies_details, ident, record as _record)
from pools import publish_tier

NOW = 1800000000


def seed_source(state, sid, cls='自有'):
    return state['sources'].setdefault(sid, {'class': cls})


class SubscriptionMetrics(unittest.TestCase):
    def make_state(self):
        url = 'https://fixture.invalid/ob'
        sid = ident(url)
        state = {'sources': {sid: {
            'class': '自有', 'label': 'Open-Box 自有订阅', 'at': NOW - 30, 'errors': 0, 'level': 0,
            'cache': {'k1': None, 'k2': None},
            'subscription_nodes': {'k1': 'subA', 'k2': 'subB'},
            'subscriptions': {
                'subA': dict(id='subA', name='一元', host='dp3.example', enabled=False,
                             nodeCount=1, error='', expireAt=NOW + 86400, trafficUsed=10,
                             trafficTotal=100, updatedAt=NOW - 100),
                'subB': dict(id='subB', name='虾120', host='ai.example', enabled=True,
                             nodeCount=1, error='bad response', expireAt=NOW - 10, trafficUsed=100,
                             trafficTotal=100, updatedAt=NOW - 200),
            },
        }}, 'nodes': {}}
        src = state['sources'][sid]
        for key, ok in (('k1', True), ('k2', False)):
            e = state['nodes'].setdefault(key, {})
            _record(src, e, 'base', 50 if ok else 0, NOW - 60)
            if ok:
                for _ in range(4):
                    _record(src, e, 'base', 50, NOW - 60)
        return sid, state

    def test_write_subscriptions_emits_rows_and_history(self):
        sid, state = self.make_state()
        cfg = {'sources': [{'url': 'https://fixture.invalid/ob', 'id': 'ob', 'kind': 'openbox',
                            'name': 'Open-Box 自有订阅', 'enabled': True}]}
        policies = [dict(id='AI', name='AI 通用', services=['chatgpt'], enabled=True),
                    dict(id='ALL', name='全局高可用', services=[], enabled=True)]
        selection = [dict(key='k1', verified_policies=['ALL', 'AI'], output_name='一元-香港01')]
        with tempfile.TemporaryDirectory() as d:
            folder = Path(d)
            write_subscriptions(folder, state, NOW, selection, cfg, policies)
            doc = json.loads((folder / 'subscriptions.json').read_text())
            rows = {r['name']: r for r in doc['subscriptions']}
            self.assertEqual(set(rows), {'一元', '虾120'})
            self.assertEqual(rows['一元']['healthy'], 1)
            self.assertEqual(rows['一元']['tested'], 1)
            self.assertEqual(rows['一元']['business'], {'AI': 1})
            self.assertEqual(rows['一元']['state'], 'ok')
            # enabled in Open-Box => paused, even though traffic is also exhausted
            self.assertEqual(rows['虾120']['state'], 'paused')
            self.assertEqual(rows['一元']['refresh']['error'], '')
            self.assertEqual(rows['虾120']['refresh']['error'], 'bad response')
            self.assertIn('ratios', rows['一元'])
            self.assertEqual(rows['一元']['ratios']['days'], 1)
            hist = json.loads((folder / 'subscription-history.json').read_text())
            self.assertEqual(len(hist), 1)

    def test_untested_subscription_is_distinct_from_dead(self):
        sid, state = self.make_state()
        state['sources'][sid]['subscriptions']['subB']['enabled'] = False
        state['sources'][sid]['subscriptions']['subB']['trafficTotal'] = 100
        state['sources'][sid]['subscriptions']['subB']['trafficUsed'] = 0
        state['sources'][sid]['subscriptions']['subB']['expireAt'] = NOW + 86400
        state['nodes'].pop('k2', None)
        cfg = {'sources': [{'url': 'https://fixture.invalid/ob', 'id': 'ob', 'kind': 'openbox',
                            'name': 'Open-Box 自有订阅', 'enabled': True}]}
        with tempfile.TemporaryDirectory() as d:
            write_subscriptions(Path(d), state, NOW, [], cfg, [])
            rows = {r['name']: r for r in json.loads((Path(d) / 'subscriptions.json').read_text())['subscriptions']}
            self.assertEqual(rows['虾120']['tested'], 0)
            self.assertEqual(rows['虾120']['state'], 'untested')

    def test_dead_and_expired_states(self):
        sid, state = self.make_state()
        state['sources'][sid]['subscriptions']['subA']['expireAt'] = NOW - 1
        state['sources'][sid]['subscriptions']['subB']['enabled'] = False
        cfg = {'sources': [{'url': 'https://fixture.invalid/ob', 'id': 'ob', 'kind': 'openbox',
                            'name': 'Open-Box 自有订阅', 'enabled': True}]}
        with tempfile.TemporaryDirectory() as d:
            write_subscriptions(Path(d), state, NOW, [], cfg, [])
            rows = {r['name']: r for r in json.loads((Path(d) / 'subscriptions.json').read_text())['subscriptions']}
            self.assertEqual(rows['一元']['state'], 'expired')
            # subB now enabled=false, but its only node failed: dead (traffic full too) -> expired wins
            self.assertIn(rows['虾120']['state'], ('expired', 'dead'))


class NamingV2(unittest.TestCase):
    def test_alias_and_feature_helpers(self):
        self.assertEqual(node_alias('karing（本地节点）'), 'karing')
        self.assertEqual(node_alias('SubsCheckPro 公益'), 'SubsCheckPro')
        self.assertEqual(node_feature('香港-IPV6-01'), 'IPv6')
        self.assertEqual(node_feature('日本-家宽02'), '家宽')
        self.assertEqual(node_feature('普通节点'), '')

    def test_prefix_and_stable_name(self):
        state = {'published_names': {}, 'published_name_next': {}, 'sources': {
            'sid': {'subscription_nodes': {'k1': 'subA'}, 'subscriptions': {'subA': {'name': '一元（备份）'}}}}}
        nodes = {'k1': ('sid', {'name': '香港-IPV6-01'}, 'HK')}
        self.assertEqual(naming_prefix(state, nodes, 'k1', '自有'), '一元')
        first = stable_output_name_v2(state, 'fp1', '一元', '香港', 'IPv6')
        self.assertEqual(first, '一元-香港01-IPv6')
        self.assertEqual(stable_output_name_v2(state, 'fp1', '一元', '香港', 'IPv6'), first)
        self.assertEqual(stable_output_name_v2(state, 'fp2', '一元', '香港', ''), '一元-香港02')

    def test_public_upstream_prefix(self):
        state = {'sources': {'sid': {'class': '公益'}}, 'published_names': {}}
        nodes = {'k1': ('sid', {'name': 'US_42|passionsu-free-nodes'}, 'US')}
        self.assertEqual(naming_prefix(state, nodes, 'k1', '公益'), '公益-passionsu')
        nodes2 = {'k1': ('sid', {'name': 'US_42'}, 'US')}
        self.assertEqual(naming_prefix(state, nodes2, 'k1', '公益'), '公益')

    def test_naming_feeds_publication(self):
        import pools
        nodes = {}
        raw = json.dumps({'proxies': [
            dict(type='trojan', server='192.0.2.1', port=1000, name='香港-IPV6-01', password='test-only'),
            dict(type='trojan', server='192.0.2.2', port=1001, name='日本-家宽02', password='test-only'),
        ]}).encode()
        from worker import entries
        parsed = entries(raw, 'sid')
        state = {'nodes': {}, 'sources': {'sid': {
            'class': '自有', 'subscription_nodes': {k: 'subA' for k in parsed},
            'subscriptions': {'subA': {'name': '一元'}}}}}
        for key in parsed:
            e = state['nodes'].setdefault(key, {})
            for _ in range(5):
                _record(state['sources']['sid'], e, 'base', 50, NOW)
        policies = [dict(id='ALL', name='全局', services=[], keep=6, per_source=6, enabled=True)]
        old = pools.NAMING_V2
        pools.NAMING_V2 = True
        try:
            snap, selection = publish_with_policies_details(parsed, state, NOW, required=['ALL'], policies=policies)
            names = sorted(row['output_name'] for row in selection)
            self.assertTrue(all(n.startswith('一元-') for n in names), names)
            self.assertTrue(any('IPv6' in n for n in names), names)
            self.assertTrue(any('家宽' in n for n in names), names)
        finally:
            pools.NAMING_V2 = old


if __name__ == '__main__':
    unittest.main()
