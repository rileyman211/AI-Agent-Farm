"""Observe existing terminal/runtime state without implicitly launching a host."""
import contextlib
import http.server
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

import ULTRON_CHAT_CONTROL_WINDOWS as control


class TerminalObservationTests(unittest.TestCase):
    def setUp(self):
        self.stack = contextlib.ExitStack()
        self.addCleanup(self.stack.close)
        self.root = Path(self.stack.enter_context(tempfile.TemporaryDirectory())).resolve()
        (self.root / 'data').mkdir()
        (self.root / 'ULTRON_LIVE_WINDOWS.bat').write_text('synthetic launcher sentinel\n')
        self.history = self.root / 'data/history.jsonl'
        self.calls = []
        self.health = {'ok': True}
        self.redirect = None
        case = self
        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *_): pass
            def do_GET(self):
                case.calls.append(('GET', self.path))
                if self.path == '/api/health' and case.redirect:
                    self.send_response(302)
                    self.send_header('Location', case.redirect)
                    self.end_headers()
                    return
                payload = case.health if self.path == '/api/health' else (
                    {'token': 'fixture-token'} if self.path == '/api/bootstrap' else {})
                raw = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
                self.send_response(200)
                self.send_header('Content-Length', str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
            def do_POST(self):
                case.calls.append(('POST', self.path))
                self.send_error(405)
        self.server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, kwargs={'poll_interval': 0.01})
        self.thread.start()
        def close_server():
            self.server.shutdown()
            self.server.server_close()
            self.thread.join(timeout=3)
            self.assertFalse(self.thread.is_alive())
        self.addCleanup(close_server)
        self.stack.enter_context(patch.object(control, 'BASE', f'http://127.0.0.1:{self.server.server_port}'))
        self.stack.enter_context(patch.object(control, 'ROOT', self.root))
        self.stack.enter_context(patch.object(control, 'HISTORY', self.history))

    def test_health_uses_only_health_endpoint_and_never_obtains_token_or_launches(self):
        with patch.object(control, 'start_runtime') as start, \
                patch.object(control.subprocess, 'Popen') as launch, \
                patch.object(control, 'token') as token:
            result = control.execute(control.parse_command('health'))
        self.assertTrue(result['ok'])
        self.assertTrue(result['observation_only'])
        self.assertFalse(result['runtime_started'])
        start.assert_not_called(); launch.assert_not_called(); token.assert_not_called()
        self.assertEqual(self.calls, [('GET', '/api/health')])
        self.assertEqual(list((self.root / 'data').iterdir()), [])

    def test_unhealthy_observations_do_not_start_or_read_reconciling_dashboards(self):
        self.health = {'ok': False}
        for action in sorted(control.OBSERVATION_ACTIONS):
            with self.subTest(action=action):
                self.calls.clear()
                with patch.object(control, 'start_runtime') as start, \
                        patch.object(control.subprocess, 'Popen') as launch, \
                        patch.object(control, 'token') as token:
                    result = control.execute({'action': action})
                self.assertFalse(result['ok'])
                self.assertEqual(result['runtime'], 'unreachable_or_unhealthy')
                self.assertFalse(result['runtime_started'])
                start.assert_not_called(); launch.assert_not_called(); token.assert_not_called()
                self.assertEqual(self.calls, [('GET', '/api/health')])
        self.assertEqual(list((self.root / 'data').iterdir()), [])

    def test_live_detailed_observations_preserve_existing_reads_without_starting_host(self):
        for action in sorted(control.OBSERVATION_ACTIONS):
            with self.subTest(action=action):
                self.calls.clear()
                with patch.object(control, 'start_runtime') as start, \
                        patch.object(control.subprocess, 'Popen') as launch:
                    result = control.execute({'action': action})
                self.assertTrue(result['ok'])
                start.assert_not_called(); launch.assert_not_called()
                self.assertIn(('GET', '/api/bootstrap'), self.calls)
                self.assertTrue(all(method == 'GET' for method, _ in self.calls))
        # Some legacy GET dashboards reconcile state. Their existing behavior
        # is retained; only health is the non-reconciling endpoint-only probe.

    def test_truthy_invalid_oversized_or_redirected_health_never_reports_healthy(self):
        for payload in ({'ok': 'false'}, {'ok': 1}, [], b'{', b'x' * 16385):
            with self.subTest(payload_kind=type(payload).__name__):
                self.health = payload
                self.calls.clear()
                result = control.execute({'action': 'health'})
                self.assertFalse(result['ok'])
                self.assertFalse(result['runtime_started'])
                self.assertEqual(self.calls, [('GET', '/api/health')])
        self.health = {'ok': True}
        self.redirect = '/api/automation'
        self.calls.clear()
        self.assertFalse(control.execute({'action': 'health'})['ok'])
        self.assertEqual(self.calls, [('GET', '/api/health')])

    def test_unreachable_socket_is_unknown_without_launching_a_replacement(self):
        import urllib.error
        with patch.object(control.urllib.request.OpenerDirector, 'open',
                          side_effect=urllib.error.URLError('fixture connection refused')), \
                patch.object(control, 'start_runtime') as start:
            result = control.execute({'action': 'status'})
        self.assertFalse(result['ok'])
        self.assertEqual(result['runtime'], 'unreachable_or_unhealthy')
        start.assert_not_called()

    def test_vacation_marker_is_observed_without_start_or_auth_and_is_not_live_proof(self):
        marker = self.root / 'data/vacation_mode.json'
        marker.write_text(json.dumps({'active': True, 'heartbeat_at': 'stale fixture'}))
        before = marker.read_bytes()
        self.health = {'ok': False}
        with patch.object(control, 'start_runtime') as start, patch.object(control, 'token') as token:
            result = control.execute(control.parse_command('vacation status'))
        start.assert_not_called(); token.assert_not_called()
        self.assertTrue(result['vacation']['active'])
        self.assertFalse(result['runtime_healthy'])
        self.assertFalse(result['marker_is_live_runtime_proof'])
        self.assertEqual(marker.read_bytes(), before)
        self.assertEqual(self.calls, [('GET', '/api/health')])

    def test_explicit_start_and_unsupported_action_are_separate_from_observations(self):
        with patch.object(control, 'start_runtime') as start:
            self.assertTrue(control.execute({'action': 'start'})['ok'])
        start.assert_called_once_with()
        with patch.object(control, 'start_runtime') as start, patch.object(control, 'token') as token:
            with self.assertRaises(ValueError): control.execute({'action': 'unsupported'})
        start.assert_not_called(); token.assert_not_called()

    def test_actual_isolated_health_cli_exports_no_body_and_writes_only_local_command_history(self):
        source = str(Path(control.__file__).resolve().parent)
        code = '''import sys
sys.path.insert(0,sys.argv.pop(1))
import ULTRON_CHAT_CONTROL_WINDOWS as c
from pathlib import Path
c.BASE=sys.argv.pop(1);c.ROOT=Path(sys.argv.pop(1));c.HISTORY=c.ROOT/'data/history.jsonl'
sys.argv=['ULTRON_CHAT_CONTROL_WINDOWS.py','health','--json']
raise SystemExit(c.main())
'''
        for healthy in (True, False):
            with self.subTest(healthy=healthy):
                self.health = {'ok': healthy, 'private_fixture': 'DO_NOT_EXPORT_FIXTURE_BODY'}
                self.calls.clear()
                child = subprocess.run([sys.executable, '-I', '-B', '-c', code, source, control.BASE, str(self.root)],
                                       capture_output=True, text=True, timeout=10)
                self.assertEqual(child.returncode, 0 if healthy else 1, child.stderr)
                result = json.loads(child.stdout)
                self.assertEqual(result['ok'], healthy)
                self.assertFalse(result['runtime_started'])
                self.assertNotIn('DO_NOT_EXPORT', child.stdout + self.history.read_text())
                self.assertEqual(self.calls, [('GET', '/api/health')])
                self.assertEqual(list((self.root / 'data').iterdir()), [self.history])
                row = json.loads(self.history.read_text().splitlines()[-1])
                self.assertEqual(row['command'], 'health')
                self.assertEqual(row['result'], result)


if __name__ == '__main__':
    unittest.main()
