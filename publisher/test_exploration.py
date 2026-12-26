import copy
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import worker
from pools import SERVICES, record, publish_tier, BREAKER_WINDOW

NOW = 1800000000


class Exploration(unittest.TestCase):
    def setUp(self):
        self.nodes = {}
        self.state = {'nodes': {}, 'sources': {'a': {'class': '自有'}, 'b': {'refresh': 1}}}
        for sid in ('a', 'b'):
            for j in range(6):
                key = sid + str(j)
                self.nodes[key] = (sid, {'name': key, 'server': key + '.invalid'}, 'US' if j < 3 else 'JP')
                e = self.state['nodes'][key] = {}
                if j < 2:
                    for target in ('base', *SERVICES):
                        record(self.state['sources'][sid], e, target, 90, NOW - 600)

    def plan(self, mode, budget=24, now=NOW, **kw):
        s = copy.deepcopy(self.state)
        with patch.dict(os.environ, STEWARD_READY_TARGET='2', STEWARD_EXPLORATION=mode):
            jobs = worker.schedule(self.nodes, s, now, budget=budget, limit=90, **kw)
        self.assertEqual(len(jobs), len(set(jobs)))
        self.assertLessEqual(len(jobs), budget)
        self.assertEqual(len(jobs), sum(s['scheduler'][k] for k in ('active_refresh','discovery','service')))
        return jobs, s

    def test_shadow_only_changes_diagnostics(self):
        jobs, original = self.plan('off')
        for mode in ('', 'unexpected'):
            self.assertEqual(self.plan(mode), (jobs, original))
        other, shadow = self.plan('shadow')
        self.assertEqual(other, jobs)
        report = shadow['scheduler'].pop('exploration')
        self.assertEqual((report['proposed'], report['applied']), (2, 0))
        self.assertEqual(shadow, original)

    def test_saturated_keeps_base_and_prioritizes_missing_regions(self):
        old, _ = self.plan('off')
        new, s = self.plan('on')
        self.assertEqual(len(old), len(new))
        self.assertEqual(set(new)-set(old), {('a3','base'), ('b3','base')})
        self.assertTrue(all(t != 'base' for _,t in set(old)-set(new)))
        self.assertEqual(s['scheduler']['exploration']['applied'], 2)
        self.assertEqual(s['scheduler']['discovery'], 2)
        self.assertEqual(s['nodes'], self.state['nodes'])
        for key, target in set(new)-set(old):
            source = s['sources'][self.nodes[key][0]]
            record(source, s['nodes'][key], target, 100, NOW)
            self.assertEqual(publish_tier(source, s['nodes'][key], NOW), 0)

    def test_never_replaces_first_failed_or_expiring_checks(self):
        for e in self.state['nodes'].values():
            if 'base' in e:
                del e['youtube']
                e['spotify']['ms'] = 0
                for t in ('chatgpt','claude','gemini'):
                    e[t]['at'] = NOW - 1801
        self.assertEqual(self.plan('on')[0], self.plan('off')[0])
        self.state['nodes']['a0']['claude']['at'] = NOW - 1800
        old = self.plan('off')[0]
        self.assertEqual(set(old)-set(self.plan('on')[0]), {('a0','claude')})

    def test_no_aliases_backoff_or_recovery_bypass(self):
        for k in ('a2','a3','a4'):
            self.nodes[k][1]['server'] = 'b1.invalid'
        record(self.state['sources']['a'], self.state['nodes']['a5'], 'base', 0, NOW-10)
        self.state['sources']['b'].update(level=1, until=NOW+600)
        self.assertEqual(self.plan('on')[0], self.plan('off')[0])
        self.state['sources']['b']['until'] = NOW
        self.assertEqual(self.plan('on')[0], self.plan('off')[0])

    def test_discovery_already_scheduled_and_aliases_across_sources(self):
        for k, (_, proxy, _) in self.nodes.items():
            if not self.state['nodes'][k]:
                proxy['server'] = 'same.invalid'
        new, _ = self.plan('on')
        self.assertEqual(len(set(new)-set(self.plan('off')[0])), 1)
        self.state['nodes']['a0'] = {}
        self.nodes['a0'][1]['server'] = 'same.invalid'
        self.assertEqual(self.plan('on')[0], self.plan('off')[0])

    def test_remaining_budget_floor_and_rotation(self):
        for n in range(25):
            old, _ = self.plan('off', n)
            new, _ = self.plan('on', n)
            self.assertEqual(len(new),len(old))
            self.assertLessEqual(len(set(new)-set(old)),2)
            self.assertTrue(all(t != 'base' for _,t in set(old)-set(new)))
            self.assertGreaterEqual(sum(t!='base' for _,t in new), min(4,sum(t!='base' for _,t in old)))
        sources = set()
        for now in (NOW, NOW+60):
            old = self.plan('off', 9, now)[0]
            new = self.plan('on', 9, now)[0]
            sources.update(self.nodes[k][0] for k,_ in set(new)-set(old))
        self.assertEqual(sources, {'a','b'})

    def test_near_breaker_does_not_add_risk(self):
        for source in self.state['sources'].values():
            source['window'] = [0]*(BREAKER_WINDOW-3)
        self.assertEqual(self.plan('on')[0], self.plan('off')[0])

    def test_unknown_region_gets_a_turn_and_old_samples_are_not_new(self):
        for sid in ('a', 'b'):
            for n in ('4', '5'):
                k = sid+n
                self.nodes[k] = (sid, self.nodes[k][1], '')
            self.state['nodes'][sid+'4']['samples'] = [0]
        old = self.plan('off')[0]
        new = self.plan('on')[0]
        self.assertEqual(sum(not self.nodes[k][2] for k,_ in set(new)-set(old)), 1)
        self.assertFalse(any(k.endswith('4') for k,_ in new))
        self.assertFalse(any(not self.nodes[k][2] for k,_ in self.plan('on', now=NOW+60)[0]))

    def test_planning_failure_preserves_original_jobs(self):
        old, _ = self.plan('off')
        with patch.object(worker, '_exploration_swaps', side_effect=ValueError('private')):
            jobs, s = self.plan('on')
        self.assertEqual(jobs, old)
        self.assertEqual(s['scheduler']['exploration'],
                         dict(mode='on', proposed=0, applied=0, error='ValueError'))

    def test_tick_executes_one_batch_and_keeps_newcomers_unpublished(self):
        # Exercise the real worker and artifact writes without making network requests.
        initial = copy.deepcopy(self.state)
        for k, (sid, proxy, _) in self.nodes.items():
            proxy.update(type='trojan', password='fixture-only', port=443)
            if initial['nodes'][k]:
                for _ in range(4):
                    record(initial['sources'][sid], initial['nodes'][k], 'base', 90, NOW-600)
        runs = {}
        for mode in ('off', 'shadow', 'on'):
            calls = []

            class LocalEngine(worker.Core):
                def __init__(self, *args): pass
                def probe(self, k, target, custom_specs=None):
                    calls.append((k, target))
                    return 85
                def close(self): pass

            with tempfile.TemporaryDirectory() as d, patch.dict(os.environ,
                    STEWARD_READY_TARGET='2', STEWARD_EXPLORATION=mode), \
                    patch.object(worker, 'catalog', return_value=self.nodes):
                folder = Path(d)
                (folder/'state.json').write_text(json.dumps(initial))
                worker.tick(folder, {}, NOW, engine=LocalEngine, budget=24, workers=2)
                state = json.loads((folder/'state.json').read_text())
                manifest = json.loads((folder/'publication.json').read_text())
                self.assertEqual(manifest['total'], 4)
                self.assertEqual(len(calls), 24)
                self.assertEqual(len(calls), len(set(calls)))
                runs[mode] = calls, state, manifest
        self.assertCountEqual(runs['off'][0], runs['shadow'][0])
        self.assertEqual(runs['off'][2], runs['shadow'][2])
        self.assertEqual(len(set(runs['on'][0])-set(runs['off'][0])), 2)
        self.assertEqual(runs['on'][1]['scheduler']['exploration']['applied'], 2)

    def test_manual_batch_reservation_leaves_no_service_slots_to_lend(self):
        with tempfile.TemporaryDirectory() as d, patch.dict(os.environ,
                STEWARD_READY_TARGET='2', STEWARD_EXPLORATION='on'), \
                patch.object(worker, 'catalog', return_value=self.nodes), \
                patch.object(worker, 'refresh_batch', return_value=16), \
                patch.object(worker, 'apply_jobs') as apply:
            folder = Path(d)
            (folder/'state.json').write_text(json.dumps(self.state))
            worker.tick(folder, {}, NOW, budget=24, workers=2)
            apply.assert_called_once()
            jobs = apply.call_args.args[3]
            self.assertEqual(jobs, self.plan('off', 8)[0])
            self.assertEqual(len(jobs), 8)

    def test_equal_age_preserves_earlier_service_priority(self):
        old, _ = self.plan('off')
        new, s = self.plan('on')
        self.assertEqual(old[:-2], new[:-2])
        for key, _ in new[-2:]:
            source = s['sources'][self.nodes[key][0]]
            self.assertTrue(source['service_next'])
            self.assertEqual(source['base_turn'], 3)
