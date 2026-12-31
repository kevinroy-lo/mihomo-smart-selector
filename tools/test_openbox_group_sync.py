import contextlib
import copy
import importlib.util
import io
import json
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch, Mock

spec = importlib.util.spec_from_file_location('sync', Path(__file__).with_name('openbox-node-steward-group-sync.py'))
g = importlib.util.module_from_spec(spec)
spec.loader.exec_module(g)


class SyncContract(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        now = int(time.time())
        self.manifest = dict(at=now, expires=now+500, revision='a'*64, total=2,
            policy_groups={'ALL': '所有-自动', 'HK': '香港-自动', 'US': '美国-自动'},
            policy_members={'ALL': ['a', 'b'], 'HK': ['a'], 'US': []},
            selection=[dict(name='a', verified_policies=['ALL', 'HK']), dict(name='b', verified_policies=['ALL'])])
        self.panel = dict(availableNodes=[dict(name=n, subscription=g.OUTPUT) for n in 'ab'], groups=[
            {'name': '所有-手动', 'members': ['b', 'a'], 'type': 'selector'},
            {'name': '不受管', 'members': ['b'], 'type': 'selector'}])
        for k, name in self.manifest['policy_groups'].items():
            self.panel['groups'].append(dict(name=name, members=self.manifest['policy_members'][k][::-1],
                type='urltest', mode='static', interval='600s', tolerance=100, expectedStatus='204',
                testUrl='https://www.gstatic.com/generate_204'))
        self.subs = {'subscriptions': [{'name': g.OUTPUT, 'id': 'x', 'enabled': True}]}
        self.opener = Mock()
        self.opener.open.return_value = io.BytesIO(b'{"changed":true,"nodeCount":2}')
        self.put = Mock(side_effect=self.apply)
        files = {'LOCK_FILE': root/'lock', 'PENDING': root/'pending', 'PASSWORD_FILE': root/'fixture',
                 'BACKUP_DIR': root/'backup'}
        files['PASSWORD_FILE'].write_text('fixture')
        stack = contextlib.ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(patch.multiple(g, **files, route_guard=Mock(return_value=True),
            get_steward_json=Mock(return_value=self.manifest), get_json=Mock(side_effect=self.read), put_groups=self.put))
        stack.enter_context(patch.object(g.urllib.request, 'build_opener', return_value=self.opener))
        stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
        stack.enter_context(patch.object(g.os, 'umask'))

    def apply(self, opener, groups):
        self.panel['groups'] = copy.deepcopy(groups)
        return 200, ''

    def read(self, opener, path):
        return copy.deepcopy(self.subs if path.endswith('subscriptions') else self.panel)

    def test_permutation_is_a_noop(self):
        self.assertEqual(g.main(), 0)
        self.assertEqual(self.opener.open.call_count, 1)
        self.put.assert_not_called()
        self.assertFalse(g.BACKUP_DIR.exists())

    def test_openbox_short_names_map_to_group_members(self):
        self.manifest['selection'][0]['openbox_name'] = 'a 【AI】'
        self.manifest['selection'][1]['openbox_name'] = 'b'
        self.panel['availableNodes'] = [
            dict(name='a 【AI】', subscription=g.OUTPUT),
            dict(name='b', subscription=g.OUTPUT),
        ]
        self.assertEqual(g.main(), 0)
        self.put.assert_called_once()
        groups = {row['name']: row for row in self.panel['groups']}
        self.assertEqual(groups['所有-自动']['members'], ['a 【AI】', 'b'])
        self.assertEqual(groups['香港-自动']['members'], ['a 【AI】'])
        self.assertEqual(groups['所有-手动']['members'], ['a 【AI】', 'b'])

    def test_invalid_inputs_never_refresh_or_write(self):
        for k, v in (('at', self.manifest['at']+60), ('expires', self.manifest['at']),
                     ('expires', self.manifest['at']+1201), ('total', 3), ('revision', 'invalid'),
                     ('policy_members', {}), ('policy_groups', {}), ('selection', []),
                     ('selection', [self.manifest['selection'][0]]*2)):
            with patch.dict(self.manifest, {k: v}):
                self.assertNotEqual(g.main(), 0)
        for pool in ([], ['a','a'], ['a','ghost'], ['b'], 'a'):
            with patch.dict(self.manifest['policy_members'], {'ALL': pool}):
                self.assertNotEqual(g.main(), 0)
        self.opener.open.assert_not_called()
        self.put.assert_not_called()

    def test_route_gate_has_no_fallback_to_static_ip(self):
        g.route_guard.return_value = False
        self.assertNotEqual(g.main(), 0)
        self.opener.open.assert_not_called()
        g.get_steward_json.assert_not_called()

    def test_real_before_image_and_readback(self):
        self.panel['groups'][2]['members'] = ['a']
        prior = copy.deepcopy(self.panel)
        self.assertEqual(g.main(), 0)
        backup, = g.BACKUP_DIR.glob('*.json')
        self.assertEqual(json.loads(backup.read_bytes()), prior)
        self.assertEqual(backup.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.panel['groups'][1], prior['groups'][1])
        self.assertEqual(g.main(), 0)
        self.put.assert_called_once()

    def test_drop_needs_another_tick_not_same_revision(self):
        now = self.manifest['at']
        self.assertTrue(g.wait_for_drop(self.manifest, set('abcd'), now))
        self.assertTrue(g.wait_for_drop(self.manifest, set('abcd'), now+60))
        confirmed = dict(self.manifest, at=now+60, revision='b'*64)
        self.assertFalse(g.wait_for_drop(confirmed, set('abcd'), now+60))
        self.assertFalse(g.wait_for_drop(self.manifest, set('abc'), now+60))
        self.assertFalse(g.PENDING.exists())

    def test_no_clobber_on_intervening_edit(self):
        self.panel['groups'][2]['members'] = []
        modified = copy.deepcopy(self.panel)
        modified['groups'][1]['members'] = ['a']
        g.get_json.side_effect = [self.panel, self.subs, modified]
        self.assertNotEqual(g.main(), 0)
        self.put.assert_not_called()

    def test_changed_publication_aborts_put(self):
        self.panel['groups'][2]['members'] = []
        g.get_steward_json.side_effect = [self.manifest, dict(self.manifest, expires=0)]
        self.assertNotEqual(g.main(), 0)
        self.put.assert_not_called()

    def test_no_false_success_from_http_200(self):
        self.panel['groups'][2]['members'] = []
        self.put.side_effect = lambda *_: (200, '')
        self.assertEqual(g.main(), 1)
        self.put.assert_called_once()

    def test_refresh_uses_original_before_image(self):
        before = copy.deepcopy(self.panel)
        before['availableNodes'][0]['name'] = 'c'
        self.panel['groups'][2]['members'] = ['b']
        g.get_json.side_effect = [before, self.subs, copy.deepcopy(self.panel), copy.deepcopy(self.panel), self.panel]
        self.opener.open.side_effect = [io.BytesIO(), io.BytesIO(b'{"changed":true,"nodeCount":2}')]
        self.assertEqual(g.main(), 0)
        self.put.assert_called_once()
        self.assertEqual(json.loads(next(g.BACKUP_DIR.glob('*.json')).read_bytes()), before)

    def test_publication_unreachable(self):
        g.get_steward_json.side_effect = TimeoutError()
        self.assertEqual(g.main(), 1)
        self.opener.open.assert_not_called()


if __name__ == '__main__':
    unittest.main()
