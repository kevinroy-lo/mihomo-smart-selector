"""Keep every POST in the Open-Box catalog path CSRF-compatible."""
import io
import json
import os
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest.mock import patch

import worker

BASE = 'http://192.0.2.1:3036'
PROXY = dict(type='trojan', name='日本-01', server='192.0.2.10',
             port=443, password='***')


class Response:
    def __init__(self, value):
        self.value = value

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self, *args):
        return json.dumps(self.value, ensure_ascii=False).encode()

    def __iter__(self):
        return iter([self.read() + b'\n'])


class SameOriginClient:
    def __init__(self):
        self.requests = []

    def open(self, request, timeout=None):
        self.requests.append(request)
        if request.get_method() == 'POST':
            if (request.get_header('Origin') != BASE
                    or request.get_header('Referer') != BASE + '/'):
                raise urllib.error.HTTPError(request.full_url, 403, 'CSRF', {},
                                             io.BytesIO(b'CSRF'))
        if request.full_url.endswith('/api/auth/login'):
            return Response({'authenticated': True})
        if request.full_url.endswith('/api/openbox/subscriptions'):
            return Response({'subscriptions': [dict(id='one', name='Test', enabled=False,
                                                    urls=['https://source.invalid/nodes'])]})
        if request.full_url.endswith('/preview'):
            return Response({'result': {'nodes': [dict(tag='日本-01', originalTag='jp-raw')]}})
        if request.full_url.endswith('/node-share'):
            return Response({'link': json.dumps({'proxies': [dict(PROXY, name='raw')]})})
        raise AssertionError('Unexpected endpoint')


class OpenBoxCSRF(unittest.TestCase):
    def test_catalog_login_carries_origin_and_referer(self):
        client = SameOriginClient()
        with tempfile.TemporaryDirectory() as directory:
            secret = Path(directory) / 'password'
            secret.write_text('***')
            with patch.dict(os.environ, OPENBOX_BASE_URL=BASE, OPENBOX_PASSWORD_FILE=str(secret)), \
                    patch.object(worker.u, 'build_opener', return_value=client), \
                    patch.object(worker, '_openbox_subscription_nodes', return_value=[PROXY]):
                nodes, attribution, metadata = worker.openbox_catalog(
                    dict(url='openbox://test'), 1800000000)
        self.assertEqual(len(nodes), 1)
        self.assertEqual({row[2] for row in nodes.values()}, {'JP'})
        self.assertEqual(metadata['one']['nodeCount'], 1)
        self.assertEqual(client.requests[0].get_header('Content-type'), 'application/json')

    def test_preview_carries_same_origin_and_stream_accept(self):
        client = SameOriginClient()
        result = worker._openbox_preview(client, BASE, 'https://source.invalid/nodes')
        self.assertEqual(result['nodes'][0]['tag'], '日本-01')
        self.assertEqual(client.requests[0].get_header('Accept'), 'application/x-ndjson')

    def test_node_share_carries_same_origin_and_keeps_canonical_name(self):
        client = SameOriginClient()
        nodes = worker._openbox_node_share(client, BASE, 'https://source.invalid/nodes',
                                          'jp-raw', '日本-01')
        self.assertEqual(nodes[0]['name'], '日本-01')
        self.assertEqual(nodes[0]['password'], '***')


if __name__ == '__main__':
    unittest.main()
