import json
import tempfile
import threading
import time
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import urlopen

from apipulse.core import Sample, Target, load_targets, percentile, probe
from apipulse.dashboard import make_handler
from apipulse.store import Store
from apipulse.cli import main
from examples.demo_server import Handler


class LocalServer:
    def __init__(self, handler):
        self.server = ThreadingHTTPServer(('127.0.0.1', 0), handler)
        self.url = f'http://127.0.0.1:{self.server.server_port}'

    def __enter__(self):
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        return self.url

    def __exit__(self, *args):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()


class ProbeTests(unittest.TestCase):
    def test_expected_status(self):
        with LocalServer(Handler) as url:
            self.assertEqual(probe(Target('ok', url + '/health')).outcome, 'ok')

    def test_http_error_is_response(self):
        with LocalServer(Handler) as url:
            sample = probe(Target('bad', url + '/unavailable'))
            self.assertEqual((sample.status, sample.outcome), (503, 'unexpected_status'))
            self.assertEqual(probe(Target('expected', url + '/unavailable', expected=(503,))).outcome, 'ok')

    def test_slow_response(self):
        with LocalServer(Handler) as url:
            self.assertEqual(probe(Target('slow', url + '/slow', latency_ms=100)).outcome, 'slow')

    def test_transport_error(self):
        from unittest.mock import patch
        from urllib.error import URLError
        with patch('apipulse.core.urlopen', side_effect=URLError(TimeoutError('secret'))):
            sample = probe(Target('down', 'http://example.invalid'))
        self.assertIsNone(sample.status)
        self.assertEqual(sample.outcome, 'transport_error')
        self.assertNotIn('secret', sample.detail)

    def test_validation(self):
        for url in ('file:///tmp/file', 'https://user:pass@example.com', 'http:///abc'):
            with self.assertRaises(ValueError):
                Target('invalid', url)
        with self.assertRaises(ValueError):
            Target('invalid', 'https://example.com', failure_threshold=0)

    def test_percentiles(self):
        self.assertEqual(percentile([4, 2, 1, 3], 50), 2)
        self.assertEqual(percentile([1, 2, 3, 4], 95), 4)
        self.assertIsNone(percentile([], 95))


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / 'pulse.db'
        self.store = Store(self.path)
        self.target = Target('api', 'http://example.invalid', failure_threshold=2, recovery_threshold=2)
        self.now = time.time()

    def tearDown(self):
        self.tmp.cleanup()

    def add(self, outcome, i, status=200, latency=50):
        return self.store.record(self.target, Sample('api', self.now + i, status, latency, outcome))

    def test_incident_lifecycle_and_restart(self):
        self.assertIsNone(self.add('slow', 0))
        self.store = Store(self.path)
        self.assertEqual(self.add('slow', 1), 'opened')
        self.assertIsNone(self.add('slow', 2))
        self.assertIsNone(self.add('ok', 3))
        self.assertIsNone(self.add('slow', 4))
        self.assertIsNone(self.add('ok', 5))
        self.assertEqual(self.add('ok', 6), 'recovered')
        incidents = self.store.incidents(0)
        self.assertEqual(len(incidents), 1)
        self.assertIsNotNone(incidents[0]['closed_at'])

    def test_summary_and_retention(self):
        self.add('ok', 0, latency=25)
        self.add('slow', 1, latency=1500)
        self.add('unexpected_status', 2, 503, 50)
        self.add('transport_error', 3, None, 5000)
        row = self.store.summary(0)[0]
        self.assertEqual(row['availability_pct'], 50)
        self.assertEqual(row['healthy_pct'], 25)
        self.assertEqual(row['p95_ms'], 1500)
        self.assertEqual(row['transport_errors'], 1)
        self.assertEqual(self.store.prune(self.now + 1), 1)
        self.assertEqual(len(self.store.samples(0)), 3)

    def test_dashboard(self):
        self.add('ok', 0)
        with LocalServer(make_handler(self.store)) as url:
            with urlopen(url + '/') as response:
                self.assertIn(b'API Pulse', response.read())
            with urlopen(url + '/api/summary?hours=24') as response:
                data = json.load(response)
                self.assertEqual(data['summary'][0]['count'], 1)
            with self.assertRaises(HTTPError) as exc:
                urlopen(url + '/api/summary?hours=999')
            self.assertEqual(exc.exception.code, 400)

    def test_cli_export(self):
        self.add('ok', 0)
        out = Path(self.tmp.name) / 'export.csv'
        self.assertEqual(main(['--db', str(self.path), 'export', '--output', str(out)]), 0)
        self.assertIn('api,', out.read_text())
        self.assertEqual(main(['--db', str(self.path), 'export', '--output', str(out)]), 1)

    def test_duplicate_names(self):
        cfg = Path(self.tmp.name) / 'targets.json'
        cfg.write_text(json.dumps({'targets': [{'name':'a','url':'http://example.invalid'}]*2}))
        with self.assertRaises(ValueError):
            load_targets(cfg)


if __name__ == '__main__':
    unittest.main()
