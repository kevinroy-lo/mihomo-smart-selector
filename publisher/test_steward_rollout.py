"""Rollout contracts for fixed identities, AI supplement split and hysteresis.

All fixtures are synthetic and local: no live feed, subscription or proxy is
contacted.  The replay data is deliberately credential-free.
"""
import base64
import copy
import json
import os
import tempfile
import unittest
import urllib.parse as url
from pathlib import Path
from unittest.mock import patch

import yaml

import pools
import worker
from pools import ident, publish_with_policies_details, record
from worker import entries, write_publication_artifacts


NOW = 1800000000
PROXIES = [
    dict(type='trojan', server='192.0.2.10', port=1201, name='synthetic-a', password='fixture-only'),
    dict(type='trojan', server='192.0.2.11', port=1202, name='synthetic-b', password='fixture-only'),
    dict(type='trojan', server='192.0.2.12', port=1203, name='synthetic-c', password='fixture-only'),
    dict(type='trojan', server='192.0.2.13', port=1204, name='synthetic-d', password='fixture-only'),
]


def policies():
    def policy(pid, name, region='', services=()):
        return dict(id=pid, name=name, region=region, services=list(services),
                    custom_targets=[], keep=6, per_source=6, batch_size=12, enabled=True)
    return [
        policy('ALL', '全局高可用'),
        policy('AI', 'AI 通用', services=('chatgpt', 'gemini', 'claude')),
        policy('YOUTUBE', 'YouTube', services=('youtube',)),
        policy('US', '美国', region='US'),
        policy('JP', '日本', region='JP'),
        policy('HK', '香港', region='HK'),
    ]


def add_node(nodes, state, sid, proxy, region):
    parsed = entries(json.dumps({'proxies': [proxy]}).encode(), sid, region)
    key, row = next(iter(parsed.items()))
    nodes[key] = row
    state['sources'][sid] = {'class': '自有'}
    return key


def nodes_sid(state, key):
    # Synthetic tests use source IDs s0, s1, ... matching setup_nodes order.
    return 's%d' % list(state['nodes']).index(key)


def base_success(state, key, at=NOW):
    evidence = state['nodes'].setdefault(key, {})
    for offset in range(5):
        record(state['sources'][nodes_sid(state, key)], evidence, 'base', 50, at + offset)
    return evidence


def service(state, key, name, at, ms=50, outcome=None):
    # Synthetic tests use source IDs s0, s1, ... matching setup_nodes order.
    sid = 's%d' % list(state['nodes']).index(key)
    record(state['sources'][sid], state['nodes'][key], name, ms, at, outcome=outcome)


def setup_nodes(regions=('US',)):
    nodes = {}
    state = {'sources': {}, 'nodes': {}}
    for index, region in enumerate(regions):
        sid = 's%d' % index
        key = add_node(nodes, state, sid, PROXIES[index], region)
        base_success(state, key)
    return nodes, state


def feed_names(snapshot):
    yaml_names = [row['name'] for row in yaml.safe_load(snapshot['openbox'])['proxies']]
    sr_names = [url.unquote(line.rsplit('#', 1)[-1])
                for line in base64.b64decode(snapshot['sr']).decode().splitlines()]
    return yaml_names, sr_names


def write_manifest(snapshot, selection, state, nodes, policy_list):
    with tempfile.TemporaryDirectory() as folder:
        write_publication_artifacts(Path(folder), snapshot, selection, state,
                                    {'sources': []}, nodes, policy_list)
        return json.loads((Path(folder) / 'publication.json').read_text(encoding='utf-8'))


class FixedIdentity(unittest.TestCase):
    def test_openbox_short_tags_keep_publication_identity(self):
        nodes, state = setup_nodes(('US',))
        key = next(iter(nodes))
        service(state, key, 'youtube', NOW + 10)
        policy_list = policies()
        with patch.dict(os.environ, {
            'STEWARD_STABLE_NAMES': '1', 'STEWARD_OPENBOX_SHORT_TAGS': '1'
        }, clear=False):
            snapshot, selection = publish_with_policies_details(
                nodes, state, NOW + 20, required=['ALL'], policies=policy_list)
            manifest = write_manifest(snapshot, selection, state, nodes, policy_list)
            yaml_names, sr_names = feed_names(snapshot)
        self.assertIn('YOUTUBE', selection[0]['verified_policies'])
        self.assertEqual(sr_names, [selection[0]['output_name']])
        self.assertEqual(yaml_names, [selection[0]['openbox_name']])
        self.assertIn('【YT】', yaml_names[0])
        self.assertEqual(manifest['selection'][0]['name'], selection[0]['output_name'])
        self.assertEqual(manifest['selection'][0]['openbox_name'], yaml_names[0])

    def test_switch_keeps_identity_when_business_verification_changes(self):
        nodes, state = setup_nodes(('US',))
        key = next(iter(nodes))
        service(state, key, 'youtube', NOW + 10)
        policy_list = policies()

        with patch.dict(os.environ, {'STEWARD_STABLE_NAMES': '1'}, clear=False):
            first, first_selection = publish_with_policies_details(
                nodes, state, NOW + 20, required=['ALL'], policies=policy_list)
            first_manifest = write_manifest(first, first_selection, state, nodes, policy_list)
            first_yaml, first_sr = feed_names(first)
            service(state, key, 'youtube', NOW + 21, ms=0)
            second, second_selection = publish_with_policies_details(
                nodes, state, NOW + 30, required=['ALL'], policies=policy_list)
            second_manifest = write_manifest(second, second_selection, state, nodes, policy_list)
            second_yaml, second_sr = feed_names(second)

        self.assertIn('YOUTUBE', first_selection[0]['verified_policies'])
        self.assertNotIn('YOUTUBE', second_selection[0]['verified_policies'])
        # The identity name is unchanged even though business membership
        # changed; the legacy default still keeps the business suffix.
        self.assertEqual(first_yaml, first_sr)
        self.assertEqual(first_yaml, [row['name'] for row in first_manifest['selection']])
        self.assertEqual(second_yaml, second_sr)
        self.assertEqual(second_yaml, [row['name'] for row in second_manifest['selection']])
        self.assertEqual(first_yaml, second_yaml)
        self.assertTrue(all(' · ' not in name for name in first_yaml))

    def test_legacy_default_still_uses_business_suffix(self):
        nodes, state = setup_nodes(('US',))
        key = next(iter(nodes))
        service(state, key, 'youtube', NOW + 10)
        policy_list = policies()
        with patch.dict(os.environ, {'STEWARD_STABLE_NAMES': '0'}, clear=False):
            snapshot, selection = publish_with_policies_details(
                nodes, state, NOW + 20, required=['ALL'], policies=policy_list)
            manifest = write_manifest(snapshot, selection, state, nodes, policy_list)
        yaml_names, sr_names = feed_names(snapshot)
        self.assertEqual(yaml_names, sr_names)
        self.assertEqual(yaml_names, [row['name'] for row in manifest['selection']])
        self.assertTrue(any(' · YouTube' in name for name in yaml_names))
        self.assertIn('YOUTUBE', selection[0]['verified_policies'])


class AIVerifiedSplit(unittest.TestCase):
    def test_ai_members_are_verified_only_and_us_jp_backup_is_separate(self):
        nodes, state = setup_nodes(('US', 'US', 'JP', 'HK'))
        keys = list(nodes)
        for name in ('chatgpt', 'gemini', 'claude'):
            service(state, keys[0], name, NOW + 10)
        policy_list = policies()
        snapshot, selection = publish_with_policies_details(
            nodes, state, NOW + 20, required=['ALL'], policies=policy_list)
        manifest = write_manifest(snapshot, selection, state, nodes, policy_list)
        by_key = {row['key']: row for row in selection}
        ai_name = by_key[keys[0]]['output_name']
        backup = {by_key[keys[1]]['output_name'], by_key[keys[2]]['output_name']}
        hk_name = by_key[keys[3]]['output_name']

        self.assertEqual(set(manifest['policy_members']['AI']), {ai_name})
        self.assertEqual(set(manifest['supplemental']['AI']), backup)
        self.assertNotIn(hk_name, manifest['supplemental']['AI'])
        self.assertTrue(set(manifest['policy_members']['AI']).isdisjoint(manifest['supplemental']['AI']))
        self.assertEqual(set(manifest['policy_groups']),
                         {'ALL', 'AI', 'YOUTUBE', 'US', 'JP', 'HK'})


class BusinessHysteresis(unittest.TestCase):
    def publish(self, nodes, state, now, policy_list=None):
        policy_list = policy_list or policies()
        snapshot, selection = publish_with_policies_details(
            nodes, state, now, required=['ALL'], policies=policy_list)
        manifest = write_manifest(snapshot, selection, state, nodes, policy_list)
        return snapshot, selection, manifest

    def test_two_consecutive_successes_are_required_when_enabled(self):
        nodes, state = setup_nodes(('US',))
        key = next(iter(nodes))
        policy_list = policies()
        with patch.dict(os.environ, {'STEWARD_BUSINESS_HYSTERESIS': '1'}, clear=False):
            service(state, key, 'youtube', NOW + 10)
            _, selection, manifest = self.publish(nodes, state, NOW + 20, policy_list)
            self.assertNotIn('YOUTUBE', selection[0]['verified_policies'])
            self.assertEqual(manifest['policy_members']['YOUTUBE'], [])
            service(state, key, 'youtube', NOW + 21)
            _, selection, manifest = self.publish(nodes, state, NOW + 30, policy_list)
            self.assertIn('YOUTUBE', selection[0]['verified_policies'])
            self.assertEqual(manifest['policy_members']['YOUTUBE'], [selection[0]['output_name']])

    def test_explicit_failure_expiry_and_base_loss_exit_immediately(self):
        nodes, state = setup_nodes(('US', 'US'))
        key, other = list(nodes)
        policy_list = policies()
        with patch.dict(os.environ, {'STEWARD_BUSINESS_HYSTERESIS': '1'}, clear=False):
            for offset in (10, 11):
                service(state, key, 'youtube', NOW + offset)
            _, selection, _ = self.publish(nodes, state, NOW + 20, policy_list)
            self.assertIn('YOUTUBE', {row['key']: row['verified_policies'] for row in selection}[key])

            service(state, key, 'youtube', NOW + 21, ms=0)
            _, selection, manifest = self.publish(nodes, state, NOW + 30, policy_list)
            self.assertNotIn('YOUTUBE', {row['key']: row['verified_policies'] for row in selection}[key])
            self.assertNotIn(selection[0]['output_name'], manifest['policy_members']['YOUTUBE'])

            # Two successes again, then move beyond the service evidence TTL.
            for offset in (40, 41):
                service(state, key, 'youtube', NOW + offset)
            _, selection, _ = self.publish(nodes, state, NOW + 50, policy_list)
            self.assertIn('YOUTUBE', {row['key']: row['verified_policies'] for row in selection}[key])
            base_success(state, key, at=NOW + 3700)
            base_success(state, other, at=NOW + 3700)
            _, selection, _ = self.publish(nodes, state, NOW + 3720, policy_list)
            self.assertNotIn('YOUTUBE', {row['key']: row['verified_policies'] for row in selection}[key])

            # Base invalidation drops the node and its business membership.
            for offset in (3740, 3741):
                service(state, key, 'youtube', NOW + offset)
            base_success(state, other, at=NOW + 3740)
            base_success(state, key, at=NOW + 3740)
            _, selection, _ = self.publish(nodes, state, NOW + 3750, policy_list)
            self.assertIn('YOUTUBE', {row['key']: row['verified_policies'] for row in selection}[key])
            record(state['sources']['s0'], state['nodes'][key], 'base', 0, NOW + 3751)
            _, selection, _ = self.publish(nodes, state, NOW + 3760, policy_list)
            self.assertNotIn(key, {row['key'] for row in selection})

    def test_timeout_retains_once_and_recheck_is_prioritized(self):
        nodes, state = setup_nodes(('US', 'US'))
        key, other = list(nodes)
        policy_list = policies()
        with patch.dict(os.environ,
                        {'STEWARD_BUSINESS_HYSTERESIS': '1', 'STEWARD_STABLE_NAMES': '1'},
                        clear=False):
            for offset in (10, 11):
                service(state, key, 'youtube', NOW + offset)
            _, selection, _ = self.publish(nodes, state, NOW + 20, policy_list)
            self.assertIn('YOUTUBE', {row['key']: row['verified_policies'] for row in selection}[key])
            service(state, key, 'youtube', NOW + 21, ms=0, outcome='timeout')
            _, selection, _ = self.publish(nodes, state, NOW + 30, policy_list)
            self.assertIn('YOUTUBE', {row['key']: row['verified_policies'] for row in selection}[key])
            self.assertIn('youtube', state['nodes'][key].get('recheck', {}))
            jobs = worker.schedule(nodes, state, NOW + 31, budget=1)
            self.assertEqual(jobs, [(key, 'youtube')])
            self.assertLessEqual(len(jobs), 1)

    def test_default_off_keeps_one_success_verification(self):
        nodes, state = setup_nodes(('US',))
        key = next(iter(nodes))
        policy_list = policies()
        with patch.dict(os.environ, {'STEWARD_BUSINESS_HYSTERESIS': '0'}, clear=False):
            service(state, key, 'youtube', NOW + 10)
            _, selection, _ = self.publish(nodes, state, NOW + 20, policy_list)
        self.assertIn('YOUTUBE', selection[0]['verified_policies'])


class Replay(unittest.TestCase):
    def test_same_sanitized_sequence_replays_both_modes(self):
        """Replay one synthetic batch with each switch state; no live probes."""
        nodes, initial = setup_nodes(('US',))
        key = next(iter(nodes))
        policy_list = policies()

        # Credential-free probe sequence: base is already stable; business
        # evidence progresses success -> success -> timeout -> explicit failure.
        steps = [
            ('success', NOW + 10),
            ('success', NOW + 11),
            ('timeout', NOW + 12),
            ('failure', NOW + 13),
        ]

        def run(env):
            state = copy.deepcopy(initial)
            outputs = []
            with patch.dict(os.environ, env, clear=False):
                for outcome, at in steps:
                    if outcome == 'success':
                        service(state, key, 'youtube', at)
                    elif outcome == 'timeout':
                        service(state, key, 'youtube', at, ms=0, outcome='timeout')
                    else:
                        service(state, key, 'youtube', at, ms=0)
                    snapshot, selection, manifest = BusinessHysteresis.publish(
                        self, nodes, state, at + 1, policy_list)
                    yaml_names, sr_names = feed_names(snapshot)
                    self.assertEqual(yaml_names, sr_names)
                    self.assertEqual(yaml_names,
                                     [row['name'] for row in manifest['selection']])
                    outputs.append({
                        'verified': list(selection[0]['verified_policies']),
                        'members': list(manifest['policy_members'].get('YOUTUBE', [])),
                        'supplemental': list(manifest.get('supplemental', {}).get('AI', [])),
                        'groups': list(manifest['policy_groups']),
                    })
            return outputs

        legacy = run({'STEWARD_BUSINESS_HYSTERESIS': '0', 'STEWARD_STABLE_NAMES': '0'})
        hardened = run({'STEWARD_BUSINESS_HYSTERESIS': '1', 'STEWARD_STABLE_NAMES': '1'})

        self.assertIn('YOUTUBE', legacy[0]['verified'])
        self.assertNotIn('YOUTUBE', hardened[0]['verified'])
        self.assertIn('YOUTUBE', hardened[1]['verified'])
        # A timeout is retained only in hardened mode; the next explicit
        # failure removes membership in both modes.
        self.assertIn('YOUTUBE', hardened[2]['verified'])
        self.assertNotIn('YOUTUBE', hardened[3]['verified'])
        self.assertNotIn('YOUTUBE', legacy[3]['verified'])
        self.assertEqual(legacy[0]['groups'], hardened[0]['groups'])
        self.assertTrue(all(' · ' not in name for step in hardened for name in step['members']))


if __name__ == '__main__':
    unittest.main()
