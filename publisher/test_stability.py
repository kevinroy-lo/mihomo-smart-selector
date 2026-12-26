import unittest, json
from unittest.mock import patch
from pools import (publish, publish_with_policies_details, publish_tier, record,
                   PUBLISH_MIN_FILL, fault_domain, ha_score, health_grade)
from worker import entries
from test_worker import NOW, P


class Stability(unittest.TestCase):
    def setUp(self):
        self.nodes = entries(json.dumps({'proxies': P}), 'a', 'HK')
        self.state = {'nodes': {}, 'sources': {'a': {}}}
        self.keys = sorted(self.nodes)

    def seed(self, key, samples):
        e = self.state['nodes'].setdefault(key, {})
        for ms in samples:
            record(self.state['sources']['a'], e, 'base', ms, NOW)
        return e

    def test_single_success_is_not_publishable(self):
        self.seed(self.keys[0], [50])
        self.assertEqual(publish_tier(self.state['sources']['a'], self.state['nodes'][self.keys[0]], NOW), 0)

    def test_streak_of_successes_is_stable(self):
        self.seed(self.keys[0], [50] * 5)
        self.assertEqual(publish_tier(self.state['sources']['a'], self.state['nodes'][self.keys[0]], NOW), 2)

    def test_flaky_node_is_only_a_topup(self):
        # Old failures are forgiven once the recent window is clean, but a
        # broken streak still keeps the node out of the stable tier.
        self.seed(self.keys[0], [0, 0] + [50] * 10)
        self.assertEqual(publish_tier(self.state['sources']['a'], self.state['nodes'][self.keys[0]], NOW), 2)
        self.seed(self.keys[1], [0, 50, 0, 50, 50])
        self.assertEqual(publish_tier(self.state['sources']['a'], self.state['nodes'][self.keys[1]], NOW), 1)

    def test_mixed_recent_window_is_not_stable(self):
        self.seed(self.keys[0], [50, 0, 50, 0, 50])
        tier = publish_tier(self.state['sources']['a'], self.state['nodes'][self.keys[0]], NOW)
        self.assertLess(tier, 2)

    def test_clean_streak_cannot_launder_a_flaky_history(self):
        # 5 straight successes after 4 failures: 5/9 overall is still flaky.
        self.seed(self.keys[0], [0, 0, 0, 0] + [50] * 5)
        self.assertEqual(publish_tier(self.state['sources']['a'], self.state['nodes'][self.keys[0]], NOW), 1)

    def test_low_success_rate_is_not_stable(self):
        self.seed(self.keys[0], [50, 0, 50])
        tier = publish_tier(self.state['sources']['a'], self.state['nodes'][self.keys[0]], NOW)
        self.assertLess(tier, 2)

    def test_slow_node_is_excluded(self):
        self.seed(self.keys[0], [2000] * 5)
        self.assertEqual(publish_tier(self.state['sources']['a'], self.state['nodes'][self.keys[0]], NOW), 0)

    def test_recent_failure_breaks_publication(self):
        self.seed(self.keys[0], [50] * 5 + [0])
        self.assertEqual(publish_tier(self.state['sources']['a'], self.state['nodes'][self.keys[0]], NOW), 0)

    def test_topups_are_capped_at_min_fill(self):
        for key in self.keys:
            self.seed(key, [0, 50, 0, 50, 50])
        snap = publish(self.nodes, self.state, NOW, limit=6)
        self.assertEqual(snap['total'], PUBLISH_MIN_FILL)

    def test_stable_nodes_win_over_topups(self):
        self.seed(self.keys[0], [50] * 5)
        for key in self.keys[1:]:
            self.seed(key, [0, 50, 0, 50, 50])
        policies = [dict(id='ALL', name='全局高可用', region='', services=[],
                         keep=3, per_source=3, batch_size=12, enabled=True)]
        snap, selection = publish_with_policies_details(
            self.nodes, self.state, NOW, required=['ALL'], policies=policies)
        keys = {row['key'] for row in selection}
        self.assertIn(self.keys[0], keys)
        # one stable node plus top-ups up to the min-fill floor
        self.assertEqual(snap['counts']['ALL'], PUBLISH_MIN_FILL)

    def test_policy_publish_keeps_topups_unverified(self):
        self.seed(self.keys[0], [50] * 5)
        self.seed(self.keys[1], [0, 50, 0, 50, 50])
        policies = [dict(id='ALL', name='全局高可用', region='', services=[],
                         keep=6, per_source=6, batch_size=12, enabled=True)]
        snap, selection = publish_with_policies_details(
            self.nodes, self.state, NOW, required=['ALL'], policies=policies)
        verified = {row['key']: row['verified_policies'] for row in selection}
        self.assertEqual(verified[self.keys[0]], ['ALL'])
        self.assertEqual(verified[self.keys[1]], [])
        self.assertEqual(snap['counts']['ALL'], 2)

    def test_phase_two_score_and_grade_do_not_change_gate(self):
        e = self.seed(self.keys[0], [50] * 5)
        score = ha_score(e, NOW)
        self.assertGreater(score, 0)
        self.assertIn(health_grade(self.state['sources']['a'], e, NOW), {'S','A'})
        with patch.dict('os.environ', STEWARD_HA_PHASES='on'):
            snap, selection = publish_with_policies_details(
                self.nodes, self.state, NOW, required=['ALL'], policies=[
                    dict(id='ALL', name='全局高可用', region='', services=[],
                         keep=3, per_source=3, batch_size=12, enabled=True)])
        self.assertEqual(snap['counts']['ALL'], 1)
        self.assertTrue(all(row['grade'] for row in selection))

    def test_phase_three_prefers_distinct_server_domains(self):
        nodes = {}
        state = {'nodes': {}, 'sources': {'a': {}}}
        for i, key in enumerate(('one','two','three','four','five','six','seven')):
            # Names alone are deduplicated; distinct ports make same-server
            # connections compete for real policy slots.
            server = ('same.invalid' if i < 3 else
                      'fourth.invalid' if key == 'seven' else
                      'third.invalid' if key == 'six' else
                      'backup.invalid')
            nodes[key] = ('a', dict(P[0], name=key, port=8440+i, server=server), 'US')
            e = state['nodes'][key] = {}
            samples = [0, 0, 50, 50, 50] if key == 'five' else [50+i] * 5
            for ms in samples: record(state['sources']['a'], e, 'base', ms, NOW)
        policies = [dict(id='ALL', name='全局高可用', region='', services=[],
                         keep=3, per_source=7, batch_size=12, enabled=True)]
        def pick(mode, live):
            with patch.dict('os.environ', STEWARD_HA_PHASES=mode):
                _, selected = publish_with_policies_details(
                    live, state, NOW, required=['ALL'], policies=policies)
            return {row['key'] for row in selected}

        self.assertEqual(pick('off', nodes), {'one', 'two', 'three'})
        selected = pick('on', nodes)
        self.assertEqual(selected, {'one', 'four', 'six'})
        self.assertEqual(len({fault_domain(nodes[key][1]) for key in selected}), 3)
        self.assertEqual(publish_tier(state['sources']['a'], state['nodes']['five'], NOW), 1)
        same_domain = {k: v for k, v in nodes.items()
                       if fault_domain(v[1]) == fault_domain(nodes['one'][1])}
        self.assertEqual(pick('on', same_domain), {'one', 'two', 'three'})
        two_stable = {'one': nodes['one'], 'two': nodes['two'], 'five': nodes['five']}
        self.assertEqual(pick('on', two_stable), {'one', 'two'})
        # The top-up tier is not promoted just to replace a larger shortfall.
        with_topup = dict(same_domain, five=nodes['five'])
        self.assertEqual(pick('on', with_topup), {'one', 'two', 'three'})
        # With only one stable survivor, tier 1 may fill to the existing minimum of 2.
        survivor = pick('on', {'four': nodes['four'], 'five': nodes['five']})
        self.assertEqual(survivor, {'four', 'five'})



if __name__ == '__main__':
    unittest.main()
