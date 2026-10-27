"""Task registration acknowledgments do not prove the registered contract."""
import os
import contextlib
import io
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET

from tools import runtime_autostart as auto


class RuntimeAutostartReadbackTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve() / 'installed with spaces'
        (self.root / 'engine').mkdir(parents=True)
        for name in ('runtime.py', 'engine/__init__.py', 'engine/runtime_lock.py'):
            shutil.copyfile(auto.ROOT / name, self.root / name)
        (self.root / 'config').mkdir()
        self.config = self.root / 'config/local.json'
        self.config.write_bytes(b'{"preserve_local_configuration":true}\n')
        self.sid = 'S-1-5-21-123'
        python = Path(sys.executable).with_name('pythonw.exe')
        if not python.is_file():
            python = Path(sys.executable)
        self.expected = auto.task_xml(self.root, python, 'qwen3:8b', self.sid)

    def install_with(self, readback, *, existing=False, cli=False):
        calls, queries = [], 0

        def runner(args, **kwargs):
            nonlocal queries
            calls.append((args, kwargs))
            if '/user' in args:
                return subprocess.CompletedProcess(args, 0, '"fixture","' + self.sid + '"\n', '')
            if '/Query' in args:
                queries += 1
                self.assertEqual(kwargs['stdin'], subprocess.DEVNULL)
                self.assertEqual(kwargs['timeout'], 15)
                if queries == 1 and not existing:
                    return subprocess.CompletedProcess(args, 1, b'', b'not found')
                if isinstance(readback, BaseException):
                    raise readback
                return subprocess.CompletedProcess(args, readback[0], readback[1], b'')
            self.assertIn('/Create', args)
            self.assertNotIn('/F', args)
            self.assertEqual(kwargs['stdin'], subprocess.DEVNULL)
            self.assertEqual(Path(args[-1]).read_bytes(), self.expected)
            return subprocess.CompletedProcess(args, 0, b'', b'')

        try:
            with patch.dict(os.environ, {'SYSTEMROOT': str(self.root)}), \
                    patch.object(auto.subprocess, 'run', side_effect=runner):
                if cli:
                    original_install = auto.install
                    output = io.StringIO()
                    with patch.object(auto, 'ROOT', self.root), \
                            patch.object(sys, 'argv', ['runtime_autostart.py', 'install', '--model', 'qwen3:8b']), \
                            patch.object(auto, 'install', side_effect=lambda root, model, **kw: original_install(root, model, _windows=True, **kw)), \
                            contextlib.redirect_stdout(output):
                        code = auto.main()
                    return code, json.loads(output.getvalue())
                return auto.install(self.root, 'qwen3:8b', _windows=True)
        finally:
            self.calls = calls
            self.assertEqual(self.config.read_bytes(), b'{"preserve_local_configuration":true}\n')
            self.assertFalse(list((self.root / 'data').glob('*.xml')))
            self.assertFalse(any('/Run' in args or '/Delete' in args or '/End' in args
                                 or '/Change' in args for args, _ in calls))

    def test_create_acknowledged_but_unavailable_readback_never_reports_installed(self):
        for result in ((1, b''), subprocess.TimeoutExpired('fixture-query', 15)):
            with self.subTest(result=type(result).__name__):
                with self.assertRaisesRegex(RuntimeError, 'readback.*unverified'):
                    self.install_with(result)
                self.assertEqual(sum('/Create' in args for args, _ in self.calls), 1)
                self.assertEqual(sum('/Query' in args for args, _ in self.calls), 2)

    def test_create_acknowledged_but_wrong_or_malformed_task_is_preserved(self):
        wrong = ET.fromstring(self.expected)
        wrong.find('./t:Settings/t:ExecutionTimeLimit', {'t': auto.NS}).text = 'PT1H'
        for raw in (ET.tostring(wrong), b'<malformed', b'<Task/>'):
            with self.subTest(raw=raw[:30]):
                with self.assertRaisesRegex(RuntimeError, 'readback.*unverified'):
                    self.install_with((0, raw))
                self.assertEqual(sum('/Create' in args for args, _ in self.calls), 1)
                self.assertEqual(sum('/Query' in args for args, _ in self.calls), 2)

    def test_matching_readback_is_explicit_and_does_not_claim_started_or_boot_service(self):
        # Windows may omit schema defaults on readback.
        normalized = ET.fromstring(self.expected)
        trigger = normalized.find('./t:Triggers/t:LogonTrigger', {'t': auto.NS})
        trigger.remove(trigger.find('t:Delay', {'t': auto.NS}))
        for existing in (False, True):
            with self.subTest(existing=existing):
                result = self.install_with((0, ET.tostring(normalized)), existing=existing)
                self.assertTrue(result['installed'])
                self.assertTrue(result.get('task_contract_readback_verified'))
                self.assertIs(result.get('started_now'), False)
                self.assertIs(result.get('boot_before_login_configured'), False)
                self.assertIs(result.get('continuous_uptime_verified'), False)
                self.assertEqual(sum('/Create' in args for args, _ in self.calls), 0 if existing else 1)

    def test_cli_reports_uncertainty_without_claiming_absence_or_exporting_task_xml(self):
        code, result = self.install_with((0, b'<private-task-DO_NOT_EXPORT'), cli=True)
        self.assertEqual(code, 1)
        self.assertFalse(result['ok'])
        self.assertEqual(result.get('installation_state'), 'UNVERIFIED_AFTER_REGISTRATION')
        self.assertIs(result.get('task_contract_readback_verified'), False)
        self.assertIs(result.get('registration_attempted'), True)
        self.assertIs(result.get('automatic_retry_performed'), False)
        self.assertNotIn('installed', result, 'Unknown task state must not be mislabeled absent')
        self.assertNotIn('DO_NOT_EXPORT', json.dumps(result))
        self.assertEqual(sum('/Create' in args for args, _ in self.calls), 1)
        self.assertEqual(sum('/Query' in args for args, _ in self.calls), 2)


if __name__ == '__main__':
    unittest.main()
