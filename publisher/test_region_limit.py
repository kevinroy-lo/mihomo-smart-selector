"""Local contracts for a shared, opt-in region cap on published nodes."""
import base64
import copy
import json
import os
import tempfile
import unittest
import urllib.parse
from collections import Counter
from pathlib import Path
from unittest.mock import patch

import yaml

from pools import REGION_NAMES, ident, publish, publish_with_policies_details, record
from worker import write_publication_artifacts

NOW = 1800000000


def policy(pid, keep=75, region='', services=()):
    return dict(id=pid, name=pid, keep=keep, per_source=75, region=region,
                services=list(services), custom_targets=[], enabled=True)


def fixture(regions):
    nodes = {}
    state = {'sources': {'s0': {'class': '自有'}, 's1': {'class': '公益'}},
             'nodes': {}}
    keys = []
    for index, region in enumerate(regions):
        sid = 's%d' % (index % 2)
        proxy = dict(type='trojan', name='synthetic-%d' % index,
                     server='192.0.2.%d' % (index + 1), port=12000 + index,
                     password='***')
        key = ident([sid, proxy])
        nodes[key] = (sid, proxy, region)
        evidence = state['nodes'].setdefault(key, {})
        for offset in range(5):
            record(state['sources'][sid], evidence, 'base', 50 + index, NOW - 10 + offset)
        keys.append(key)
    return nodes, state, keys


def mark_service(nodes, state, key, service, ms=50):
    record(state['sources'][nodes[key][0]], state['nodes'][key], service, ms, NOW - 1)


def regions_of(nodes, selection):
    return Counter(REGION_NAMES.get(str(nodes[row['key']][2] or '').upper(), '其他')
                   for row in selection)


class RegionLimit(unittest.TestCase):
    def setUp(self):
        self.environment = patch.dict(os.environ, {
            'STEWARD_REGION_LIMIT': '8', 'STEWARD_STABLE_NAMES': '1',
            'STEWARD_OPENBOX_SHORT_TAGS': '1', 'STEWARD_BUSINESS_HYSTERESIS': '0',
            'STEWARD_HA_PHASES': 'on',
        })
        self.environment.start()
        self.addCleanup(self.environment.stop)

    def test_cap_applies_to_union_not_only_individual_pools(self):
        nodes, state, keys = fixture(['US'] * 16 + ['JP'] * 10 + ['HK'] * 3)
        for key in keys[8:16]:
            mark_service(nodes, state, key, 'youtube')
        policies = [policy('ALL', 8), policy('US', 8, 'US'),
                    policy('JP', 8, 'JP'), policy('HK', 8, 'HK'),
                    policy('YOUTUBE', 8, services=['youtube'])]
        with patch.dict(os.environ, STEWARD_REGION_LIMIT='0'):
            _, unlimited = publish_with_policies_details(
                nodes, copy.deepcopy(state), NOW, policies=policies)
        self.assertGreater(regions_of(nodes, unlimited)['美国'], 8)
        snapshot, selected = publish_with_policies_details(nodes, state, NOW, policies=policies)
        self.assertTrue(all(count <= 8 for count in regions_of(nodes, selected).values()))
        self.assertEqual(regions_of(nodes, selected)['日本'], 8)
        self.assertEqual(regions_of(nodes, selected)['香港'], 3)
        self.assertGreater(snapshot['counts']['YOUTUBE'], 0)
        self.assertEqual(snapshot['total'], len(selected))

    def test_scarce_verified_business_is_not_lost_to_faster_generic_nodes(self):
        nodes, state, keys = fixture(['US'] * 12)
        for offset in range(5):
            record(state['sources'][nodes[keys[-1]][0]], state['nodes'][keys[-1]],
                   'base', 900, NOW - 5 + offset)
        mark_service(nodes, state, keys[-1], 'spotify')
        snapshot, selected = publish_with_policies_details(nodes, state, NOW, policies=[
            policy('ALL'), policy('US', 15, 'US'),
            policy('SPOTIFY', 15, services=['spotify']),
        ])
        self.assertEqual(len(selected), 8)
        by_key = {row['key']: row for row in selected}
        self.assertIn(keys[-1], by_key)
        self.assertIn('SPOTIFY', by_key[keys[-1]]['verified_policies'])
        self.assertIn('【SP】', by_key[keys[-1]]['openbox_name'])
        self.assertEqual(snapshot['counts']['SPOTIFY'], 1)

    def test_unknown_regions_share_the_other_display_budget(self):
        nodes, state, _ = fixture(['DE'] * 6 + ['FR'] * 6 + [''] * 4 + ['US'] * 10)
        _, selected = publish_with_policies_details(nodes, state, NOW, policies=[policy('ALL')])
        self.assertEqual(regions_of(nodes, selected), Counter({'其他': 8, '美国': 8}))

    def test_zero_unset_and_invalid_values_preserve_legacy_selection(self):
        nodes, state, _ = fixture(['US'] * 12 + ['JP'] * 3)
        policies = [policy('ALL'), policy('US', 15, 'US'), policy('JP', 15, 'JP')]
        with patch.dict(os.environ, STEWARD_REGION_LIMIT='0'):
            expected = publish_with_policies_details(nodes, copy.deepcopy(state), NOW, policies=policies)
        for value in ('', 'not-a-number', '-1'):
            with self.subTest(value=value), patch.dict(os.environ, STEWARD_REGION_LIMIT=value):
                actual = publish_with_policies_details(nodes, copy.deepcopy(state), NOW, policies=policies)
                self.assertEqual(actual, expected)
        with patch.dict(os.environ):
            os.environ.pop('STEWARD_REGION_LIMIT', None)
            self.assertEqual(publish_with_policies_details(
                nodes, copy.deepcopy(state), NOW, policies=policies), expected)

    def test_legacy_publication_path_also_obeys_limit(self):
        nodes, state, _ = fixture(['US'] * 12 + ['JP'] * 3)
        snapshot = publish(nodes, state, NOW, limit=20)
        names = [row['name'] for row in yaml.safe_load(snapshot['openbox'])['proxies']]
        self.assertEqual(snapshot['total'], 11)
        self.assertEqual(sum('-美国-' in name for name in names), 8)
        self.assertEqual(sum('-日本-' in name for name in names), 3)

    def test_deduplicated_connection_uses_one_shared_slot(self):
        nodes, state, keys = fixture(['US'] * 12)
        sid, proxy, region = nodes[keys[0]]
        other_sid = 's1' if sid == 's0' else 's0'
        duplicate_key = ident([other_sid, proxy])
        nodes[duplicate_key] = (other_sid, dict(proxy), region)
        state['nodes'][duplicate_key] = copy.deepcopy(state['nodes'][keys[0]])
        _, selected = publish_with_policies_details(nodes, state, NOW, policies=[
            policy('ALL'), policy('US', 15, 'US')])
        self.assertEqual(len(selected), 8)
        self.assertEqual(len({row['fingerprint'] for row in selected}), 8)

    def test_feeds_counts_and_manifest_share_the_capped_selection(self):
        nodes, state, keys = fixture(['US'] * 12 + ['JP'] * 10 + ['SG'] * 2)
        for key in keys[4:12]:
            mark_service(nodes, state, key, 'youtube')
        policies = [policy('ALL'), policy('US', 15, 'US'), policy('JP', 15, 'JP'),
                    policy('SG', 15, 'SG'), policy('YOUTUBE', 10, services=['youtube'])]
        snapshot, selected = publish_with_policies_details(nodes, state, NOW, policies=policies)
        self.assertEqual(regions_of(nodes, selected), Counter({'美国': 8, '日本': 8, '新加坡': 2}))
        self.assertEqual(snapshot['counts'], dict(Counter(
            tag for row in selected for tag in row['policies'])))
        yaml_names = {row['name'] for row in yaml.safe_load(snapshot['openbox'])['proxies']}
        sr_names = {urllib.parse.unquote(line.rsplit('#', 1)[-1])
                    for line in base64.b64decode(snapshot['sr']).decode().splitlines()}
        self.assertEqual(yaml_names, {row['openbox_name'] for row in selected})
        self.assertEqual(sr_names, {row['output_name'] for row in selected})
        with tempfile.TemporaryDirectory() as folder:
            write_publication_artifacts(Path(folder), snapshot, selected, state,
                                        {'sources': []}, nodes, policies)
            manifest = json.loads((Path(folder) / 'publication.json').read_text())
        self.assertEqual(manifest['total'], len(selected))
        for pid, members in manifest['policy_members'].items():
            self.assertEqual(set(members), {row['name'] for row in manifest['selection']
                                          if pid in row['verified_policies']})


if __name__ == '__main__':
    unittest.main()
