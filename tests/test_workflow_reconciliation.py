"""Explicit offline workflow migration against real local Git history."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from tests.test_updater_maintenance import load_updater


WORKFLOW = 'config/workflows/fixture.json'


def workflow(note):
    return {'id': 'fixture', 'require_approval': True, 'stages': [
        {'id': 'build', 'agent_id': 'forge', 'label': 'Build', 'instructions': note},
        {'id': 'qa', 'agent_id': 'watchdog', 'label': 'QA', 'on_revise': 'build'},
        {'id': 'ship', 'agent_id': 'shipper', 'label': 'Approved package'},
    ]}


class WorkflowReconciliationTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='ultron-workflow-reconcile-')
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name)
        self.install = self.base / 'install'
        self.source = self.base / 'source'
        self.install.mkdir()
        self.updater = load_updater()
        self.write(self.install, 'runtime.py', b"VERSION = 'old'\n")
        self.write(self.install, 'engine/commander.py', b'COMMANDER = True\n')
        self.write(self.install, WORKFLOW, json.dumps(workflow('old contract')).encode())
        for name in ('workflow_packs.json', 'agents.json', 'ultron_engineering_state.json'):
            self.write(self.install, 'config/' + name, b'{"preserved":"local"}\r\n')
        self.git('init', '-q')
        self.git('config', 'user.name', 'Fixture')
        self.git('config', 'user.email', 'fixture@example.test')
        self.git('add', '.')
        self.git('commit', '-qm', 'baseline')
        self.previous = self.git('rev-parse', 'HEAD')
        self.write(self.install, 'runtime.py', b"VERSION = 'incoming'\n")
        self.write(self.install, WORKFLOW, json.dumps(workflow('reviewed new contract')).encode())
        self.write(self.install, 'config/workflow_packs.json', b'{"enabled":true}')
        self.git('add', '.')
        self.git('commit', '-qm', 'incoming')
        self.incoming = self.git('rev-parse', 'HEAD')
        shutil.copytree(self.install, self.source, ignore=shutil.ignore_patterns('.git'))
        self.git('reset', '--hard', self.previous)
        self.write(self.install, 'data/state.json', b'{"missions":[]}')
        self.write(self.install, '.env', b'LOCAL_FIXTURE=preserved\r\n')
        self.marker = self.install / 'data/update_transaction.json'
        self.manifest = self.install / 'data/application_source_manifest.json'

    @staticmethod
    def write(root, relative, data):
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)

    def git(self, *args):
        return subprocess.check_output(['git', '-C', str(self.install), *args],
                                       stderr=subprocess.PIPE, text=True).strip()

    @contextmanager
    def maintenance(self):
        with patch.object(self.updater, '_port_open', return_value=False):
            with self.updater.maintenance(self.install):
                yield

    def apply(self, **kwargs):
        return self.updater.apply_update(self.source, self.install, revision=self.incoming,
                                         validator=kwargs.pop('validator', lambda root: None),
                                         reconcile_workflows=True, **kwargs)

    def snapshot(self):
        return {p.relative_to(self.install).as_posix(): p.read_bytes()
                for p in self.install.rglob('*') if p.is_file()
                and p.relative_to(self.install).parts[0] not in {'.git', '_update_backups'}
                and p.name != 'runtime.singleton.lock'}

    def target_revision(self, changes):
        checkout = self.base / 'next-target'
        self.git('worktree', 'add', '--detach', '--quiet', str(checkout), self.incoming)
        for rel, data in changes.items():
            if data is None:
                (checkout / rel).unlink()
            else:
                self.write(checkout, rel, data)
        subprocess.run(['git', '-C', str(checkout), 'add', '--', 'config/workflows'], check=True)
        subprocess.run(['git', '-C', str(checkout), 'commit', '-qm', 'next fixture defaults'], check=True)
        self.incoming = subprocess.check_output(['git', '-C', str(checkout), 'rev-parse', 'HEAD'], text=True).strip()
        shutil.rmtree(self.source)
        shutil.copytree(checkout, self.source, ignore=shutil.ignore_patterns('.git'))
        self.git('worktree', 'remove', str(checkout))

    def test_explicit_reconciliation_installs_verified_workflow_without_activation_or_user_config(self):
        before = self.snapshot()
        with self.maintenance():
            result = self.apply()
        self.assertEqual((self.install / WORKFLOW).read_bytes(), (self.source / WORKFLOW).read_bytes())
        self.assertEqual((self.install / 'runtime.py').read_bytes(), (self.source / 'runtime.py').read_bytes())
        for name in ('config/workflow_packs.json', 'config/agents.json',
                     'config/ultron_engineering_state.json', '.env', 'data/state.json'):
            self.assertEqual((self.install / name).read_bytes(), before[name])
        self.assertEqual(result['workflows_updated'], 1)
        saved = json.loads(self.manifest.read_text())
        self.assertEqual(saved['workflow_revision'], self.incoming)
        self.assertIn(WORKFLOW, saved['workflow_files'])
        self.assertNotIn(WORKFLOW, saved['files'])
        self.assertFalse(self.marker.exists())

    def test_ordinary_update_still_preserves_workflow_definitions(self):
        old = (self.install / WORKFLOW).read_bytes()
        with self.maintenance():
            self.updater.apply_update(self.source, self.install, revision=self.incoming,
                                       validator=lambda root: None)
        self.assertEqual((self.install / WORKFLOW).read_bytes(), old)

    def test_local_workflow_edit_or_deletion_refuses_before_any_application_write(self):
        old = (self.install / WORKFLOW).read_bytes()
        for mutation in ('edit', 'delete'):
            with self.subTest(mutation=mutation):
                if mutation == 'edit':
                    self.write(self.install, WORKFLOW, json.dumps(workflow('user override')).encode())
                else:
                    (self.install / WORKFLOW).unlink()
                before = self.snapshot()
                with self.maintenance(), self.assertRaises(RuntimeError):
                    self.apply()
                self.assertEqual(self.snapshot(), before)
                self.write(self.install, WORKFLOW, old)

    def test_incoming_source_drift_refuses_before_application_write(self):
        self.write(self.source, WORKFLOW, json.dumps(workflow('unreviewed source')).encode())
        before = self.snapshot()
        with self.maintenance(), self.assertRaises(RuntimeError):
            self.apply()
        self.assertEqual(self.snapshot(), before)

    def test_validator_failure_restores_workflow_application_and_manifest(self):
        before = self.snapshot()

        def rejected(root):
            self.assertEqual((root / WORKFLOW).read_bytes(), (self.source / WORKFLOW).read_bytes())
            raise RuntimeError('fixture rejects incoming installation')

        with self.maintenance(), self.assertRaises(RuntimeError):
            self.apply(validator=rejected)
        self.assertEqual(self.snapshot(), before)
        self.assertFalse(self.marker.exists())

    def test_interruption_recovers_application_and_workflow_in_one_transaction(self):
        before = self.snapshot()
        with self.maintenance(), self.assertRaises(KeyboardInterrupt):
            self.apply(validator=lambda root: (_ for _ in ()).throw(KeyboardInterrupt()))
        self.assertTrue(self.marker.exists())
        self.assertEqual((self.install / WORKFLOW).read_bytes(), (self.source / WORKFLOW).read_bytes())
        with self.maintenance():
            self.assertTrue(self.updater.recover_interrupted_update(self.install))
        self.assertEqual(self.snapshot(), before)

    def test_recovery_never_overwrites_newer_workflow_edit(self):
        with self.maintenance(), self.assertRaises(KeyboardInterrupt):
            self.apply(validator=lambda root: (_ for _ in ()).throw(KeyboardInterrupt()))
        newer = json.dumps(workflow('newer operator edit')).encode()
        self.write(self.install, WORKFLOW, newer)
        before = self.snapshot()
        with self.maintenance(), self.assertRaises(RuntimeError):
            self.updater.recover_interrupted_update(self.install)
        self.assertEqual(self.snapshot(), before)
        self.assertEqual((self.install / WORKFLOW).read_bytes(), newer)
        self.assertTrue(self.marker.exists())

    def test_workflow_option_does_not_bypass_lock_or_active_mission(self):
        with self.assertRaises(RuntimeError):
            self.apply()
        self.write(self.install, 'data/state.json', b'{"missions":[{"status":"RUNNING"}]}')
        before = self.snapshot()
        with self.assertRaises(RuntimeError), self.maintenance():
            self.apply()
        self.assertEqual(self.snapshot(), before)

    def test_new_workflow_adopts_only_an_absent_destination(self):
        value = workflow('new independent contract')
        value['id'] = 'added'
        self.target_revision({'config/workflows/added.json': json.dumps(value).encode()})
        with self.maintenance():
            result = self.apply()
        self.assertEqual(result['workflows_updated'], 2)
        self.assertEqual((self.install / 'config/workflows/added.json').read_bytes(),
                         (self.source / 'config/workflows/added.json').read_bytes())

    def test_untracked_workflow_collision_refuses_without_overwriting_user_file(self):
        value = workflow('new independent contract')
        value['id'] = 'added'
        self.target_revision({'config/workflows/added.json': json.dumps(value).encode()})
        self.write(self.install, 'config/workflows/added.json', b'USER-OWNED COLLISION')
        before = self.snapshot()
        with self.maintenance(), self.assertRaises(RuntimeError):
            self.apply()
        self.assertEqual(self.snapshot(), before)

    def test_upstream_unchanged_override_is_preserved_instead_of_becoming_a_baseline(self):
        self.target_revision({WORKFLOW: json.dumps(workflow('old contract')).encode()})
        custom = json.dumps(workflow('operator customization')).encode()
        self.write(self.install, WORKFLOW, custom)
        with self.maintenance():
            result = self.apply()
        self.assertEqual(result['workflows_updated'], 0)
        self.assertEqual((self.install / WORKFLOW).read_bytes(), custom)
        self.assertNotEqual(json.loads(self.manifest.read_text())['workflow_files'][WORKFLOW],
                            self.updater._digest(self.install / WORKFLOW))

    def test_recorded_workflow_baseline_survives_an_application_only_update(self):
        with self.maintenance():
            self.apply()
        baseline = json.loads(self.manifest.read_text())
        with self.maintenance():
            self.updater.apply_update(self.source, self.install, revision=self.incoming,
                                       validator=lambda root: None)
        saved = json.loads(self.manifest.read_text())
        self.assertEqual(saved['workflow_files'], baseline['workflow_files'])
        self.assertEqual(saved['workflow_revision'], self.incoming)
        with self.maintenance():
            self.assertEqual(self.apply()['workflows_updated'], 0)

    def test_forged_recorded_defaults_cannot_authorize_a_local_override(self):
        with self.maintenance():
            self.apply()
        self.write(self.install, WORKFLOW, json.dumps(workflow('unverified local default')).encode())
        saved = json.loads(self.manifest.read_text())
        saved['workflow_files'][WORKFLOW] = self.updater._digest(self.install / WORKFLOW)
        self.manifest.write_text(json.dumps(saved))
        before = self.snapshot()
        with self.maintenance(), self.assertRaises(RuntimeError):
            self.apply()
        self.assertEqual(self.snapshot(), before)

    def test_staging_source_drift_cannot_install_unreviewed_workflow(self):
        before = self.snapshot()
        original = shutil.copy2

        def changed(source, destination, *args, **kwargs):
            if Path(source) == self.source / WORKFLOW:
                self.write(self.source, WORKFLOW, json.dumps(workflow('drift after planning')).encode())
            return original(source, destination, *args, **kwargs)

        with self.maintenance(), patch.object(self.updater.shutil, 'copy2', side_effect=changed), self.assertRaises(RuntimeError):
            self.apply()
        self.assertEqual(self.snapshot(), before)

    def test_ancestor_windows_junction_is_refused_before_config_or_application_mutation(self):
        before = self.snapshot()
        original = Path.lstat
        junction = self.install / 'config'

        def observed(path, *args, **kwargs):
            info = original(path, *args, **kwargs)
            return SimpleNamespace(st_mode=info.st_mode, st_file_attributes=0x400) if path == junction else info

        with self.maintenance(), patch.object(Path, 'lstat', new=observed), self.assertRaisesRegex(RuntimeError, 'reparse'):
            self.apply()
        self.assertEqual(self.snapshot(), before)

    def test_recovery_workflow_scope_cannot_include_checkpoint_or_activation_files(self):
        with self.maintenance(), self.assertRaises(KeyboardInterrupt):
            self.apply(validator=lambda root: (_ for _ in ()).throw(KeyboardInterrupt()))
        saved = json.loads(self.marker.read_text())
        saved['workflow_paths'].append('config/ultron_engineering_state.json')
        self.marker.write_text(json.dumps(saved))
        before = self.snapshot()
        with self.maintenance(), self.assertRaisesRegex(RuntimeError, 'workflow recovery scope'):
            self.updater.recover_interrupted_update(self.install)
        self.assertEqual(self.snapshot(), before)
        self.assertTrue(self.marker.exists())

    def test_stale_target_revision_cannot_replace_a_newer_verified_installation(self):
        with self.maintenance():
            self.apply()
        self.incoming = self.previous
        before = self.snapshot()
        with self.maintenance(), self.assertRaises(RuntimeError):
            self.apply()
        self.assertEqual(self.snapshot(), before)

    def test_following_revision_uses_recorded_defaults_without_promoting_local_bytes(self):
        with self.maintenance():
            self.apply()
        next_bytes = json.dumps(workflow('next reviewed contract')).encode()
        self.target_revision({WORKFLOW: next_bytes})
        with self.maintenance():
            result = self.apply()
        self.assertEqual(result['workflows_updated'], 1)
        self.assertEqual((self.install / WORKFLOW).read_bytes(), next_bytes)
        self.assertEqual(json.loads(self.manifest.read_text())['workflow_revision'], self.incoming)

    def test_workflow_removal_requires_separate_pack_reference_reconciliation(self):
        added = workflow('retained incoming definition')
        added['id'] = 'added'
        self.target_revision({WORKFLOW: None, 'config/workflows/added.json': json.dumps(added).encode()})
        before = self.snapshot()
        with self.maintenance(), self.assertRaisesRegex(RuntimeError, 'removal'):
            self.apply()
        self.assertEqual(self.snapshot(), before)

    def test_incoming_symlink_or_hardlink_never_reaches_installed_workflow(self):
        path = self.source / WORKFLOW
        data = path.read_bytes()
        outside = self.base / 'outside-workflow.json'
        outside.write_bytes(data)
        before = self.snapshot()
        for kind in ('symlink', 'hardlink'):
            with self.subTest(kind=kind):
                path.unlink()
                if kind == 'symlink':
                    path.symlink_to(outside)
                else:
                    os.link(outside, path)
                with self.maintenance(), self.assertRaises(RuntimeError):
                    self.apply()
                self.assertEqual(self.snapshot(), before)
                path.unlink()
                path.write_bytes(data)


    def test_durable_recovery_interpreter_works_after_incoming_source_is_removed(self):
        before = self.snapshot()
        with self.maintenance(), self.assertRaises(KeyboardInterrupt):
            self.apply(validator=lambda root: (_ for _ in ()).throw(KeyboardInterrupt()))
        saved = json.loads(self.marker.read_text())
        interpreter = self.install / saved['backup'] / 'workflow_recovery/ULTRON_GET_LATEST_PYTHON.py'
        self.assertTrue(interpreter.is_file())
        shutil.rmtree(self.source)
        code = """
import importlib.util, pathlib, sys
sys.path.insert(0, str(pathlib.Path(sys.argv[1]).parent))
spec=importlib.util.spec_from_file_location('retained_updater',sys.argv[1])
module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
module._port_open=lambda *args,**kwargs:False
sys.argv=[sys.argv[1], '--root', sys.argv[2], '--recover-only']
module.main()
"""
        child = subprocess.run([sys.executable, '-E', '-c', code, str(interpreter), str(self.install)],
                               stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                               stderr=subprocess.PIPE, timeout=20, check=False)
        self.assertEqual(child.returncode, 0, child.stderr.decode(errors='replace'))
        self.assertIn(b'rolled back', child.stdout)
        self.assertEqual(self.snapshot(), before)

    def test_corrupt_recovery_interpreter_blocks_restore_and_keeps_marker(self):
        with self.maintenance(), self.assertRaises(KeyboardInterrupt):
            self.apply(validator=lambda root: (_ for _ in ()).throw(KeyboardInterrupt()))
        saved = json.loads(self.marker.read_text())
        interpreter = self.install / saved['backup'] / 'workflow_recovery/ULTRON_GET_LATEST_PYTHON.py'
        interpreter.write_bytes(b'# tampered fixture interpreter\n')
        before = self.snapshot()
        with self.maintenance(), self.assertRaisesRegex(RuntimeError, 'interpreter changed'):
            self.updater.recover_interrupted_update(self.install)
        self.assertEqual(self.snapshot(), before)
        self.assertTrue(self.marker.exists())


if __name__ == '__main__':
    unittest.main()
