import copy
import json
import unittest
from unittest.mock import patch

import pools
import worker


class PublicRenames(unittest.TestCase):
    now = 1800000000

    def setUp(self):
        self.url = 'https://fixture.invalid/source'
        self.sid = pools.ident(self.url)
        self.proxy = dict(name='HK 001', type='http', server='192.0.2.1', port=1234)
        self.old = self.rows(self.proxy)
        self.new = self.rows(dict(self.proxy, name='HK 002'))
        self.source = {'class': '公益', 'at': self.now - 3600, 'generation': 4, 'cache': self.old}
        self.evidence = {next(iter(self.old)): {'base': {'ms': 90, 'generation': 4, 'at': self.now-90},
                                              'recent': {'base': [98, 112, 81, 80, 90]}}}

    def rows(self, *ps):
        return worker.entries(json.dumps({'proxies': ps}).encode(), self.sid)

    def migrate(self):
        return worker.retain_public_probe_history(self.sid, self.source, self.new, self.evidence, self.now)

    def test_catalog_preserves_exact_history_and_no_renewal(self):
        prior = copy.deepcopy(next(iter(self.evidence.values())))
        state = {'sources': {self.sid: self.source}, 'nodes': self.evidence}
        body = json.dumps({'proxies': [dict(self.proxy, name='HK 002')]}).encode()
        with patch.object(worker, 'fetch', side_effect=AssertionError):
            live = worker.catalog({'sources': [{'url': self.url}]}, state, self.now, lambda url: body)
        self.assertEqual(live, self.new)
        self.assertEqual(state['nodes'], {next(iter(self.new)): prior})
        self.assertEqual(pools.publish_tier(self.source, prior, self.now), 2)
        self.assertEqual(pools.publish_tier(self.source, prior, self.now+1710), 0)

    def test_no_crossing_source_region_or_connection_changes(self):
        for changes in ({'name': 'US 001'}, {'server': '192.0.2.2'}, {'port': 1235},
                        {'username': 'other'}, {'password': 'fixture-only'}):
            self.new = self.rows({**self.proxy, **changes})
            self.assertEqual(self.migrate(), 0)
        self.new = self.rows(dict(self.proxy, name='HK 002'))
        self.sid = 'different-source'
        self.assertEqual(self.migrate(), 0)

    def test_ambiguous_names_do_not_merge(self):
        self.source['cache'] = self.rows(self.proxy, dict(self.proxy, name='HK 003'))
        self.assertEqual(self.migrate(), 0)
        self.source['cache'] = self.old
        self.new = self.rows(dict(self.proxy, name='HK 003'), dict(self.proxy, name='HK 004'))
        self.assertEqual(self.migrate(), 0)

    def test_cooling_stale_or_private_source(self):
        for changes in ({'generation': 8}, {'level': 1}, {'class': '自有'}, {'at': self.now-21600}):
            with patch.dict(self.source, changes):
                self.assertEqual(self.migrate(), 0)
        next(iter(self.evidence.values()))['base']['at'] = self.now - 1800
        self.assertEqual(self.migrate(), 0)

    def test_failures_not_erased(self):
        prior = next(iter(self.evidence.values()))
        prior['base'].update(ms=0, fail=1)
        prior['recent']['base'].append(0)
        self.assertEqual(self.migrate(), 1)
        self.assertEqual(self.evidence[next(iter(self.new))], prior)
        self.assertEqual(pools.publish_tier(self.source, prior, self.now), 0)

    def test_unchanged_and_existing_evidence(self):
        self.evidence[next(iter(self.new))] = {'base': {'fail': 2}}
        self.assertEqual(self.migrate(), 0)
        self.new = self.old
        self.assertEqual(self.migrate(), 0)
