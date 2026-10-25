"""Explicit role-permission migration with real Git and offline transactions."""
from contextlib import contextmanager, redirect_stdout
import io
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from tests.test_updater_maintenance import load_updater
from tests import test_workflow_reconciliation as fixtures

ROOT = Path(__file__).resolve().parents[1]
AGENTS = 'config/agents.json'
WORKFLOW = 'config/workflows/fixture.json'


class AgentContractReconciliationTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix='ultron-agent-reconcile-')
        self.addCleanup(self.temporary.cleanup)
        self.base = Path(self.temporary.name)
        self.install = self.base / 'install'
        self.source = self.base / 'source'
        self.install.mkdir()
        self.updater = load_updater()
        current = json.loads((ROOT / AGENTS).read_text())
        old = json.loads(json.dumps(current))
        old['agents'][0]['read_paths'] = ['input', 'intelligence']
        self.old = json.dumps(old).encode()
        self.new = json.dumps(current).encode()
        self.write(self.install, 'runtime.py', b"VERSION = 'old'\n")
        self.write(self.install, 'engine/commander.py', b'# fixture\n')
        self.write(self.install, AGENTS, self.old)
        self.write(self.install, WORKFLOW, json.dumps(fixtures.workflow('old')).encode())
        self.write(self.install, 'config/workflow_packs.json', b'{"activation":"preserve"}')
        self.git('init', '-q'); self.git('config', 'user.name', 'Fixture')
        self.git('config', 'user.email', 'fixture@example.test')
        self.git('add', '.'); self.git('commit', '-qm', 'old role defaults')
        self.previous = self.git('rev-parse', 'HEAD')
        self.write(self.install, 'runtime.py', b"VERSION = 'incoming'\n")
        self.write(self.install, AGENTS, self.new)
        self.write(self.install, WORKFLOW, json.dumps(fixtures.workflow('new')).encode())
        self.git('add', '.'); self.git('commit', '-qm', 'reviewed role defaults')
        self.incoming = self.git('rev-parse', 'HEAD')
        shutil.copytree(self.install, self.source, ignore=shutil.ignore_patterns('.git'))
        self.git('reset', '--hard', self.previous)
        self.write(self.install, 'data/state.json', b'{"missions":[]}')
        self.write(self.install, '.env', b'LOCAL_FIXTURE=preserve\r\n')
        self.marker = self.install / 'data/update_transaction.json'
        self.manifest = self.install / 'data/application_source_manifest.json'

    @staticmethod
    def write(root, relative, data):
        path = root / relative; path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)

    def git(self, *args):
        return subprocess.check_output(['git', '-C', str(self.install), *args], text=True,
                                       stderr=subprocess.PIPE).strip()

    @contextmanager
    def maintenance(self):
        with patch.object(self.updater, '_port_open', return_value=False):
            with self.updater.maintenance(self.install):
                yield

    def apply(self, **kwargs):
        return self.updater.apply_update(self.source, self.install, revision=self.incoming,
            validator=kwargs.pop('validator', lambda root: None), **kwargs)

    def snapshot(self):
        return {name: (self.install / name).read_bytes()
                for name in ('runtime.py', AGENTS, WORKFLOW, 'config/workflow_packs.json', '.env', 'data/state.json')}

    def target_roles(self, value):
        checkout = self.base / 'next-target'
        self.git('worktree', 'add', '--detach', '--quiet', str(checkout), self.incoming)
        self.write(checkout, AGENTS, json.dumps(value).encode())
        subprocess.run(['git', '-C', str(checkout), 'add', '--', AGENTS], check=True)
        subprocess.run(['git', '-C', str(checkout), 'commit', '-qm', 'next role fixture'], check=True)
        self.incoming = subprocess.check_output(['git', '-C', str(checkout), 'rev-parse', 'HEAD'], text=True).strip()
        shutil.rmtree(self.source)
        shutil.copytree(checkout, self.source, ignore=shutil.ignore_patterns('.git'))
        self.git('worktree', 'remove', str(checkout))

    def test_default_application_workflow_update_preserves_old_role_contract(self):
        with self.maintenance():
            self.apply(reconcile_workflows=True)
        self.assertEqual((self.install / AGENTS).read_bytes(), self.old)
        self.assertNotEqual((self.install / AGENTS).read_bytes(), self.new)

    def test_explicit_option_updates_source_workflow_and_role_in_one_transaction(self):
        before = self.snapshot()
        with self.maintenance():
            result = self.apply(reconcile_workflows=True, reconcile_agents=True)
        self.assertEqual(result['agents_updated'], 1)
        for name in ('runtime.py', AGENTS, WORKFLOW):
            self.assertEqual((self.install / name).read_bytes(), (self.source / name).read_bytes())
        for name in ('config/workflow_packs.json', '.env', 'data/state.json'):
            self.assertEqual((self.install / name).read_bytes(), before[name])
        saved = json.loads(self.manifest.read_text())
        self.assertEqual(saved['agent_revision'], self.incoming)
        self.assertEqual(set(saved['agent_files']), {AGENTS})
        self.assertNotIn(AGENTS, saved['files'])

    def test_user_role_edit_refuses_entire_update_without_partial_source_change(self):
        self.write(self.install, AGENTS, self.old + b'\n')
        before = self.snapshot()
        with self.maintenance(), self.assertRaisesRegex(RuntimeError, 'agent.*conflict'):
            self.apply(reconcile_workflows=True, reconcile_agents=True)
        self.assertEqual(self.snapshot(), before)
        self.assertFalse(self.marker.exists())

    def test_changed_or_deleted_incoming_role_file_is_not_a_git_default(self):
        path = self.source / AGENTS
        for body in (self.new + b'\n', None):
            with self.subTest(body_missing=body is None):
                if body is None: path.unlink()
                else: path.write_bytes(body)
                before = self.snapshot()
                with self.maintenance(), self.assertRaises(RuntimeError):
                    self.apply(reconcile_agents=True)
                self.assertEqual(self.snapshot(), before)
                path.write_bytes(self.new)

    def test_application_only_update_does_not_certify_old_roles_as_new_defaults(self):
        with self.maintenance():
            self.apply()
        self.assertEqual((self.install / AGENTS).read_bytes(), self.old)
        with self.maintenance():
            result = self.apply(reconcile_agents=True)
        self.assertEqual(result['agents_updated'], 1)
        self.assertEqual((self.install / AGENTS).read_bytes(), self.new)

    def test_role_baseline_survives_ordinary_update_and_preserves_unchanged_override(self):
        with self.maintenance():
            self.apply(reconcile_agents=True)
        saved = json.loads(self.manifest.read_text())
        self.write(self.install, AGENTS, self.new + b'\n')
        with self.maintenance():
            self.apply()
            result = self.apply(reconcile_agents=True)
        self.assertEqual(result['agents_updated'], 0)
        self.assertEqual((self.install / AGENTS).read_bytes(), self.new + b'\n')
        after = json.loads(self.manifest.read_text())
        self.assertEqual(after['agent_files'], saved['agent_files'])

    def test_forged_recorded_role_baseline_is_refused(self):
        with self.maintenance():
            self.apply(reconcile_agents=True)
        data = json.loads(self.manifest.read_text()); data['agent_files'][AGENTS] = '0' * 64
        self.manifest.write_text(json.dumps(data))
        before = self.snapshot()
        with self.maintenance(), self.assertRaises(RuntimeError):
            self.apply(reconcile_agents=True)
        self.assertEqual(self.snapshot(), before)

    def test_validation_failure_restores_source_workflow_role_and_manifest(self):
        before = self.snapshot()
        with self.maintenance(), self.assertRaisesRegex(RuntimeError, 'fixture validation'):
            self.apply(reconcile_agents=True, reconcile_workflows=True,
                       validator=lambda root: (_ for _ in ()).throw(RuntimeError('fixture validation')))
        self.assertEqual(self.snapshot(), before)
        self.assertFalse(self.marker.exists())
        self.assertFalse(self.manifest.exists())

    def interrupt(self):
        with self.maintenance(), self.assertRaises(KeyboardInterrupt):
            self.apply(reconcile_agents=True, reconcile_workflows=True,
                       validator=lambda root: (_ for _ in ()).throw(KeyboardInterrupt()))
        self.assertEqual(json.loads(self.marker.read_text())['version'], 3)

    def test_interruption_recovers_from_retained_bundle_after_incoming_source_removed(self):
        before = self.snapshot()
        self.interrupt()
        marker = json.loads(self.marker.read_text())
        helper = self.install / marker['backup'] / 'workflow_recovery/ULTRON_GET_LATEST_PYTHON.py'
        shutil.rmtree(self.source)
        code = """import importlib.util, pathlib, sys
sys.path.insert(0,str(pathlib.Path(sys.argv[1]).parent))
spec=importlib.util.spec_from_file_location('retained',sys.argv[1])
module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
module._port_open=lambda **kwargs:False
sys.argv=['retained','--root',sys.argv[2],'--recover-only']
module.main()
"""
        result = subprocess.run([sys.executable, '-I', '-c', code, str(helper), str(self.install)],
                                capture_output=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr.decode())
        self.assertEqual(self.snapshot(), before)
        self.assertFalse(self.marker.exists())

    def test_newer_role_edit_keeps_interrupted_transaction_fenced(self):
        self.interrupt()
        self.write(self.install, AGENTS, b'{"newer":"user edit"}')
        before = self.snapshot()
        with self.maintenance(), self.assertRaises(RuntimeError):
            self.updater.recover_interrupted_update(self.install)
        self.assertEqual(self.snapshot(), before)
        self.assertTrue(self.marker.exists())

    def test_recovery_scope_cannot_target_other_preserved_configuration(self):
        self.interrupt()
        data = json.loads(self.marker.read_text())
        data['agent_paths'] = ['config/workflow_packs.json']
        self.marker.write_text(json.dumps(data))
        before = self.snapshot()
        with self.maintenance(), self.assertRaises(RuntimeError):
            self.updater.recover_interrupted_update(self.install)
        self.assertEqual(self.snapshot(), before)
        self.assertTrue(self.marker.exists())

    def test_v2_marker_cannot_grant_agent_recovery_scope(self):
        self.interrupt()
        data = json.loads(self.marker.read_text()); data['version'] = 2
        self.marker.write_text(json.dumps(data))
        before = self.snapshot()
        with self.maintenance(), self.assertRaises(RuntimeError):
            self.updater.recover_interrupted_update(self.install)
        self.assertEqual(self.snapshot(), before)

    def test_git_role_defaults_must_keep_canonical_permissions_and_approval_boundaries(self):
        for change in ('duplicate', 'write-boundary', 'network', 'activation'):
            with self.subTest(change=change):
                value = json.loads(self.new)
                if change == 'duplicate': value['agents'].append(dict(value['agents'][0]))
                elif change == 'write-boundary': value['agents'][2]['write_paths'].append('input')
                elif change == 'network': value['agents'][-1]['deny'].remove('network')
                else: value['enabled'] = True
                self.target_roles(value)
                before = self.snapshot()
                with self.maintenance(), self.assertRaises(RuntimeError):
                    self.apply(reconcile_agents=True)
                self.assertEqual(self.snapshot(), before)

    def test_cli_flag_uses_one_offline_transaction_and_keeps_other_config(self):
        def archive(root, work, destination):
            with zipfile.ZipFile(destination, 'w') as bundle:
                for path in self.source.rglob('*'):
                    if path.is_file(): bundle.write(path, 'source/' + path.relative_to(self.source).as_posix())
            return self.incoming, 'local fixture'

        before = self.snapshot()
        with patch.object(self.updater, 'resolve_root', return_value=self.install), \
                patch.object(self.updater, '_port_open', return_value=False), \
                patch.object(self.updater, '_assert_runtime_protocol'), \
                patch.object(self.updater, 'validate'), \
                patch.object(self.updater, 'create_private_repo_archive', side_effect=archive) as fetch, \
                patch('sys.argv', ['updater', '--root', str(self.install), '--reconcile-agents']), \
                redirect_stdout(io.StringIO()):
            self.updater.main()
        fetch.assert_called_once()
        self.assertEqual((self.install / AGENTS).read_bytes(), self.new)
        for name in ('config/workflow_packs.json', '.env', 'data/state.json', WORKFLOW):
            self.assertEqual((self.install / name).read_bytes(), before[name])

    def test_worker_exit_keeps_startup_fenced_until_exact_role_rollback(self):
        from engine.runtime_lock import RuntimeSingletonLock
        before = self.snapshot()
        code = """import importlib.util, os, pathlib, sys
sys.path.insert(0,sys.argv[1])
spec=importlib.util.spec_from_file_location('crash_updater',sys.argv[2])
module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
module._port_open=lambda **kwargs:False
with module.maintenance(pathlib.Path(sys.argv[3])):
    module.apply_update(pathlib.Path(sys.argv[4]),pathlib.Path(sys.argv[3]),revision=sys.argv[5],reconcile_agents=True,reconcile_workflows=True,validator=lambda root:os._exit(71))
"""
        result = subprocess.run([sys.executable, '-I', '-c', code, str(ROOT),
            str(ROOT / 'ULTRON_GET_LATEST_PYTHON.py'), str(self.install), str(self.source), self.incoming],
            capture_output=True, timeout=15)
        self.assertEqual(result.returncode, 71, result.stderr.decode())
        self.assertEqual((self.install / AGENTS).read_bytes(), self.new)
        with self.assertRaises(RuntimeError):
            RuntimeSingletonLock(self.install / 'data/runtime.singleton.lock')
        with self.maintenance():
            self.assertTrue(self.updater.recover_interrupted_update(self.install))
        self.assertEqual(self.snapshot(), before)
        self.assertFalse(self.marker.exists())


if __name__ == '__main__':
    unittest.main()
