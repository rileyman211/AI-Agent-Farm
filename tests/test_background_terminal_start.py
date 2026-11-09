"""Background startup contracts; actual children here are isolated HTTP fixtures."""
import contextlib
import json
import os
from pathlib import Path
import runpy
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import types
import unittest
from unittest.mock import Mock, patch

import ULTRON_CHAT_CONTROL_WINDOWS as control
from tools import runtime_autostart as auto


class BackgroundTerminalStartTests(unittest.TestCase):
    def setUp(self):
        self.stack = contextlib.ExitStack()
        self.addCleanup(self.stack.close)
        self.root = Path(self.stack.enter_context(tempfile.TemporaryDirectory())).resolve() / 'installed with spaces'
        (self.root / 'engine').mkdir(parents=True)
        (self.root / 'tools').mkdir()
        (self.root / 'data').mkdir()
        (self.root / 'config').mkdir()
        for rel in ('engine/__init__.py', 'engine/runtime_lock.py', 'tools/runtime_autostart.py'):
            shutil.copyfile(auto.ROOT / rel, self.root / rel)
        (self.root / 'ULTRON_LIVE_WINDOWS.bat').write_text('LEGACY_LAUNCHER_MUST_NOT_RUN\n')
        (self.root / 'ULTRON_START_WINDOWS.bat').write_text('VISIBLE_BROWSER_MUST_NOT_RUN\n')
        self.config = self.root / 'config/local.json'
        self.config.write_bytes(b'{"paused_lanes":"preserve"}\n')
        with socket.socket() as reserve:
            reserve.bind(('127.0.0.1', 0))
            self.port = reserve.getsockname()[1]
        (self.root / 'runtime.py').write_text(
            'from pathlib import Path\nfrom engine.runtime_lock import RuntimeSingletonLock\n' + auto.FENCE + '''
import json,os
from http.server import BaseHTTPRequestHandler,HTTPServer
root=Path(__file__).resolve().parent
class Handler(BaseHTTPRequestHandler):
    def log_message(self,*_):pass
    def do_GET(self):
        raw=b'{"ok":true,"synthetic_fixture":true}'
        self.send_response(200);self.send_header('Content-Length',str(len(raw)));self.end_headers();self.wfile.write(raw)
server=HTTPServer(('127.0.0.1',int(os.environ['ULTRON_PORT'])),Handler)
(root/'data/started.json').write_text(json.dumps({key:os.environ.get(key) for key in ('ULTRON_MODE','OLLAMA_MODEL','OLLAMA_NUM_CTX','ULTRON_AUTOMATION_CONCURRENCY')}))
server.serve_forever()
''')
        self.stack.enter_context(patch.object(control, 'ROOT', self.root))
        self.stack.enter_context(patch.object(control, 'BASE', f'http://127.0.0.1:{self.port}'))
        self.stack.enter_context(patch.dict(os.environ, {
            'OLLAMA_MODEL': 'fixture:small', 'ULTRON_PORT': str(self.port),
            'OLLAMA_NUM_CTX': '8192', 'ULTRON_AUTOMATION_CONCURRENCY': '1',
            'ULTRON_OPEN_BROWSER': '1', 'ULTRON_FORCE_RESTART': '1',
            'ULTRON_HOST': '127.0.0.1', 'OLLAMA_URL': 'http://127.0.0.1:11434/api/generate',
        }))
        self.children = []
        def cleanup():
            for child in self.children:
                if child.poll() is None:
                    child.terminate()  # Only this test's synthetic process.
                child.wait(timeout=5)
        self.addCleanup(cleanup)

    def helper(self, *, listener=False):
        scope = runpy.run_path(str(self.root / 'tools/runtime_autostart.py'), run_name='_fixture_background_guard')
        def present(_):
            if isinstance(listener, BaseException):
                raise listener
            return listener
        scope['RuntimeGuard'].__init__.__globals__['listener_present'] = present
        return scope

    def test_reviewed_lock_accepts_windows_crlf_only_without_weakening_fence(self):
        lock_path = self.root / 'engine/runtime_lock.py'
        runtime_path = self.root / 'runtime.py'
        canonical = lock_path.read_bytes().replace(b'\r\n', b'\n')
        self.assertNotIn(b'\r', canonical)
        windows = canonical.replace(b'\n', b'\r\n')
        lock_path.write_bytes(windows)
        runtime = runtime_path.read_bytes().replace(b'\r\n', b'\n')
        self.assertNotIn(b'\r', runtime)
        runtime_path.write_bytes(runtime.replace(b'\n', b'\r\n'))
        self.assertEqual(auto.require_fence(self.root).__name__, 'RuntimeSingletonLock')

        changed = windows.replace(b'ULTRON has an unfinished update', b'ULTRON has a finished update')
        self.assertNotEqual(changed, windows)
        lock_path.write_bytes(changed)
        with self.assertRaisesRegex(RuntimeError, 'Reviewed runtime singleton/maintenance protocol'):
            auto.require_fence(self.root)

        lock_path.write_bytes(windows.replace(b'\r\n', b'\n', 1))
        with self.assertRaisesRegex(RuntimeError, 'Reviewed runtime singleton/maintenance protocol'):
            auto.require_fence(self.root)

    def test_actual_owned_http_child_is_detached_and_healthy_without_legacy_launchers(self):
        real_popen = subprocess.Popen
        real_sleep = time.sleep
        launches = []
        def launch(args, **kwargs):
            self.assertEqual(args[0], sys.executable, 'Terminal startup must not invoke cmd/start or a BAT launcher')
            if os.name == 'nt':
                self.assertEqual(kwargs.get('creationflags'), 0x208)
            else:
                self.assertTrue(kwargs.get('start_new_session'))
            self.assertIs(kwargs.get('stdin'), subprocess.DEVNULL)
            child = real_popen(args, **kwargs)
            self.children.append(child); launches.append((args, kwargs))
            return child
        with patch.object(subprocess, 'Popen', side_effect=launch), \
                patch.object(time, 'sleep', side_effect=lambda seconds: real_sleep(min(seconds, .02))):
            control.start_runtime()
            self.assertTrue(control.health_ok())
            control.start_runtime()  # Existing health must not create another child.
        self.assertEqual(len(launches), 1)
        self.assertIsNone(self.children[0].poll())
        observed = json.loads((self.root / 'data/started.json').read_text())
        self.assertEqual(observed, {'ULTRON_MODE': 'ollama', 'OLLAMA_MODEL': 'fixture:small',
                                   'OLLAMA_NUM_CTX': '8192', 'ULTRON_AUTOMATION_CONCURRENCY': '1'})
        self.assertEqual(self.config.read_bytes(), b'{"paused_lanes":"preserve"}\n')

    def test_windows_spawn_uses_detached_guard_not_console_shell_or_browser(self):
        helper = self.helper()
        globals_ = helper['RuntimeGuard'].__init__.__globals__
        child = Mock(); child.poll.return_value = None
        launcher = Mock(return_value=child)
        globals_['os'] = types.SimpleNamespace(name='nt', environ=os.environ, path=os.path, replace=os.replace)
        globals_['subprocess'] = types.SimpleNamespace(Popen=launcher, DEVNULL=subprocess.DEVNULL,
            STDOUT=subprocess.STDOUT, DETACHED_PROCESS=0x8, CREATE_NEW_PROCESS_GROUP=0x200)
        with patch.object(runpy, 'run_path', return_value=helper), \
                patch.object(control, 'health_ok', side_effect=[False, True]), \
                patch.object(control.subprocess, 'Popen') as legacy:
            control.start_runtime()
        self.assertEqual(launcher.call_count, 1)
        args, kwargs = launcher.call_args
        self.assertEqual(args[0][0], sys.executable)
        self.assertEqual(kwargs['creationflags'], 0x208)
        self.assertIs(kwargs['stdin'], subprocess.DEVNULL)
        self.assertNotEqual(kwargs.get('shell'), True)
        self.assertEqual(kwargs['env']['OLLAMA_MODEL'], 'fixture:small')
        self.assertEqual(kwargs['env']['OLLAMA_NUM_CTX'], '8192')
        self.assertEqual(kwargs['env']['ULTRON_AUTOMATION_CONCURRENCY'], '1')
        child.terminate.assert_not_called(); child.kill.assert_not_called()
        legacy.assert_not_called()

    def test_missing_explicit_model_refuses_without_any_launcher_or_source_effect(self):
        with patch.dict(os.environ, {'OLLAMA_MODEL': ''}), \
                patch.object(control, 'health_ok', side_effect=[False, True]), \
                patch.object(control.subprocess, 'Popen') as launch:
            with self.assertRaisesRegex(RuntimeError, 'explicit.*OLLAMA_MODEL'):
                control.start_runtime()
        launch.assert_not_called()
        self.assertEqual(list((self.root / 'data').iterdir()), [])

    def test_existing_listener_and_maintenance_preserve_work_without_replacement(self):
        for label, maintenance, listener in (('listener', False, True),
                                             ('unknown_listener', False, TimeoutError()),
                                             ('maintenance', True, False)):
            with self.subTest(condition=label):
                marker = self.root / 'data/update_transaction.json'
                if maintenance:
                    marker.write_text('pending owned maintenance')
                helper = self.helper(listener=listener)
                with patch.object(runpy, 'run_path', return_value=helper), \
                        patch.object(control, 'health_ok', return_value=False), \
                        patch.object(control.subprocess, 'Popen') as launch, \
                        patch.object(time, 'time', side_effect=[0, 76]):
                    with self.assertRaisesRegex(RuntimeError, 'preserv|unfinished update'):
                        control.start_runtime()
                launch.assert_not_called()
                self.assertEqual(self.config.read_bytes(), b'{"paused_lanes":"preserve"}\n')
                if maintenance:
                    self.assertEqual(marker.read_text(), 'pending owned maintenance')
                    marker.unlink()

    def test_health_timeout_preserves_owned_live_child_and_never_relaunches(self):
        helper = self.helper()
        child = Mock(); child.poll.return_value = None
        globals_ = helper['RuntimeGuard'].__init__.__globals__
        launcher = Mock(return_value=child)
        globals_['subprocess'] = types.SimpleNamespace(Popen=launcher, DEVNULL=subprocess.DEVNULL,
            STDOUT=subprocess.STDOUT, DETACHED_PROCESS=0x8, CREATE_NEW_PROCESS_GROUP=0x200)
        with patch.object(runpy, 'run_path', return_value=helper), \
                patch.object(control, 'health_ok', return_value=False), \
                patch.object(time, 'monotonic', side_effect=[0, 76]), \
                patch.object(time, 'time', side_effect=[0, 76]), \
                patch.object(control.subprocess, 'Popen') as legacy:
            with self.assertRaisesRegex(RuntimeError, 'preserved'):
                control.start_runtime()
        self.assertEqual(launcher.call_count, 1)
        legacy.assert_not_called()
        child.terminate.assert_not_called(); child.kill.assert_not_called()

    def test_healthy_host_needs_no_model_selection_helper_or_process(self):
        with patch.dict(os.environ, {'OLLAMA_MODEL': ''}), \
                patch.object(control, 'health_ok', return_value=True), \
                patch.object(runpy, 'run_path') as helper, \
                patch.object(control.subprocess, 'Popen') as launch:
            control.start_runtime()
        helper.assert_not_called(); launch.assert_not_called()
        self.assertEqual(list((self.root / 'data').iterdir()), [])

    def test_actual_isolated_cli_starts_fixture_without_import_path_or_console_launcher(self):
        shutil.copyfile(Path(control.__file__).resolve(), self.root / 'ULTRON_CHAT_CONTROL_WINDOWS.py')
        # The wrapper owns/reaps every synthetic runtime it creates, including
        # on assertion/startup failure. The CLI itself must preserve live work.
        code = '''import json,runpy,subprocess,sys,time,types
from pathlib import Path
root=Path(sys.argv.pop(1));force_timeout=sys.argv.pop(1)=='timeout'
children=[];original=subprocess.Popen;pause=time.sleep;clock=time.monotonic
def launch(*args,**kwargs):
    child=original(*args,**kwargs);children.append(child);return child
subprocess.Popen=launch
sys.argv=['ULTRON_CHAT_CONTROL_WINDOWS.py','start','--json']
try:
    main=runpy.run_path(str(root/'ULTRON_CHAT_CONTROL_WINDOWS.py'),run_name='_isolated_cli_fixture')['main']
    # Keep the actual endpoint selection unchanged. Bound this fixture's
    # internal health wait to2.5seconds,well below the12second parent deadline.
    main.__globals__['time']=types.SimpleNamespace(monotonic=lambda:clock()*30,sleep=lambda seconds:pause(min(seconds,.02)))
    if force_timeout:main.__globals__['health_ok']=lambda:False
    raise SystemExit(main())
finally:
    live_before_cleanup=all(child.poll() is None for child in children)
    for child in children:
        if child.poll() is None:child.terminate()
        child.wait(timeout=5)
    (root/'data/owned-test-cleanup.json').write_text(json.dumps({'children':len(children),'all_reaped':all(child.poll() is not None for child in children),'live_before_cleanup':live_before_cleanup}))
'''
        for outcome in ('healthy', 'timeout'):
            with self.subTest(outcome=outcome):
                result = subprocess.run([sys.executable, '-I', '-B', '-c', code, str(self.root), outcome],
                                        capture_output=True, text=True, timeout=12)
                self.assertEqual(result.returncode, 0 if outcome == 'healthy' else 1, result.stdout + result.stderr)
                value = json.loads(result.stdout)
                if outcome == 'healthy':
                    self.assertTrue(value['ok'])
                    self.assertEqual(value['runtime'], 'healthy')
                else:
                    self.assertFalse(value['ok'])
                    self.assertIn('preserved', value['error'])
                self.assertNotIn('synthetic_fixture', result.stdout)
                self.assertEqual(json.loads((self.root / 'data/owned-test-cleanup.json').read_text()),
                                 {'children': 1, 'all_reaped': True, 'live_before_cleanup': True})
                self.assertEqual(self.config.read_bytes(), b'{"paused_lanes":"preserve"}\n')

    def test_invalid_configured_port_refuses_before_requests_or_launch(self):
        for port in ('0', '65536', '8765/path', '8765@external.invalid', '１２３４'):
            with self.subTest(port=port):
                with patch.dict(os.environ, {'ULTRON_PORT': port}), \
                        patch.object(control.urllib.request, 'urlopen') as request, \
                        patch.object(control.subprocess, 'Popen') as launch:
                    with self.assertRaisesRegex(RuntimeError, 'Invalid ULTRON_PORT'):
                        runpy.run_path(str(Path(control.__file__).resolve()), run_name='_invalid_port_fixture')
                request.assert_not_called(); launch.assert_not_called()


if __name__ == '__main__':
    unittest.main()
