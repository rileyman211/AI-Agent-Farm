"""Unreadable installed bytes cannot become preservation or revision evidence."""
import contextlib
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from tools import pc_acceptance as acceptance


class InstalledAcceptanceObservationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.install = self.base / 'installed'
        self.install.mkdir()
        (self.install / 'engine.py').write_bytes(b'CURRENT = True\n')
        (self.install / 'config').mkdir()
        (self.install / 'config/agents.json').write_bytes(b'{"reviewed":true}')
        self.inventory = {
            'engine.py': {'sha256': acceptance.digest(b'CURRENT = True\n')},
            'config/agents.json': {'sha256': acceptance.digest(b'{"reviewed":true}')},
        }

    def run_acceptance(self, *, mutate=None):
        checkout, work = self.base / 'checkout', self.base / 'run'
        checkout.mkdir()
        inventory = {'source_commit': 'a' * 40, 'source_tree': 'b' * 40, 'files': self.inventory}
        def prepare(*args, **kwargs):
            (work / 'source').mkdir()
            return inventory
        def spawn(command, **kwargs):
            if 'tools/cloud_runtime_smoke.py' in command:
                kwargs['stdout'].write(b'{"ok":true,"runtime_reaped":true,"temporary_state_removed":true}\n')
                if mutate:
                    mutate()
            child = Mock(pid=12345)
            child.wait.return_value = 0
            child.poll.return_value = 0
            return child
        with patch.object(acceptance, 'prepare_verified_source', side_effect=prepare), \
                patch.object(acceptance.subprocess, 'Popen', side_effect=spawn), \
                patch.object(acceptance, 'native_windows_checks'), \
                contextlib.redirect_stdout(io.StringIO()):
            code = acceptance.main(['--source-root', str(checkout), '--source-commit', 'a' * 40,
                '--work-dir', str(work), '--installed-root', str(self.install), '--use-existing-python'])
        return code, json.loads((work / 'ULTRON_TEST_SUMMARY.json').read_text())

    def test_matching_source_and_config_are_separate_complete_revision_observations(self):
        before = {p: p.read_bytes() for p in self.install.rglob('*') if p.is_file()}
        code, report = self.run_acceptance()
        self.assertEqual(code, 0)
        observed = report['installed_before']
        self.assertTrue(observed['installed_source_version_verified'])
        self.assertTrue(observed.get('installed_configuration_version_verified'))
        self.assertTrue(observed.get('installed_source_and_config_version_verified'))
        self.assertTrue(observed.get('file_observation_complete'))
        self.assertTrue(report['installed_source_and_config_preserved'])
        self.assertEqual({p: p.read_bytes() for p in before}, before)

    def test_local_configuration_override_is_preserved_but_cannot_claim_tested_defaults(self):
        target = self.install / 'config/agents.json'
        content = b'{"PRIVATE_LOCAL_OVERRIDE":"DO_NOT_EXPORT"}'
        target.write_bytes(content)
        code, report = self.run_acceptance()
        self.assertEqual(code, 0)
        observed = report['installed_before']
        self.assertTrue(observed['installed_source_version_verified'])
        self.assertIs(observed.get('installed_configuration_version_verified'), False)
        self.assertIs(observed.get('installed_source_and_config_version_verified'), False)
        self.assertEqual(observed.get('different_configuration_files'), ['config/agents.json'])
        self.assertTrue(report['installed_source_and_config_preserved'])
        self.assertNotIn('DO_NOT_EXPORT', json.dumps(report))
        self.assertEqual(target.read_bytes(), content)

    def test_missing_configuration_is_an_explicit_stable_absence_not_a_matching_default(self):
        (self.install / 'config/agents.json').unlink()
        code, report = self.run_acceptance()
        self.assertEqual(code, 0)
        observed = report['installed_before']
        self.assertEqual(observed.get('missing_configuration_files'), ['config/agents.json'])
        self.assertIs(observed.get('installed_configuration_version_verified'), False)
        self.assertTrue(observed.get('file_observation_complete'))
        self.assertTrue(report['installed_source_and_config_preserved'])
        self.assertFalse((self.install / 'config/agents.json').exists())

    def test_persistent_permission_failure_prevents_a_pass_without_leaking_exception_body(self):
        original = acceptance._regular_read
        def read(path):
            if Path(path).name == 'agents.json':
                raise PermissionError('PRIVATE_PERMISSION_ERROR_BODY')
            return original(path)
        with patch.object(acceptance, '_regular_read', side_effect=read):
            code, report = self.run_acceptance()
        self.assertEqual(code, 1)
        self.assertFalse(report['ok'])
        self.assertIsNone(report['installed_source_and_config_preserved'])
        self.assertEqual(report['phases'], [])
        observed = report['installed_before']
        self.assertFalse(observed.get('file_observation_complete', True))
        self.assertIn('config/agents.json', observed.get('unreadable_configuration_files', {}))
        self.assertNotIn('PRIVATE_PERMISSION_ERROR_BODY', json.dumps(report))
        self.assertEqual((self.install / 'config/agents.json').read_bytes(), b'{"reviewed":true}')

    @unittest.skipIf(os.name == 'nt', 'Symlink creation may require Windows privileges')
    def test_dangling_configuration_alias_is_unknown_and_never_preserved_true(self):
        path = self.install / 'config/agents.json'
        path.unlink()
        path.symlink_to(self.base / 'absent')
        code, report = self.run_acceptance()
        self.assertEqual(code, 1)
        self.assertFalse(report['ok'])
        self.assertIsNone(report['installed_source_and_config_preserved'])
        self.assertIn('config/agents.json', report['installed_before'].get('unreadable_configuration_files', {}))
        self.assertTrue(path.is_symlink())
        self.assertFalse((self.base / 'absent').exists())

    @unittest.skipIf(os.name == 'nt', 'Symlink creation may require Windows privileges')
    def test_configuration_parent_alias_is_refused_even_when_leaf_bytes_match(self):
        (self.install / 'config/agents.json').unlink()
        (self.install / 'config').rmdir()
        external = self.base / 'private-external'
        external.mkdir()
        target = external / 'agents.json'
        target.write_bytes(b'{"reviewed":true}')
        (self.install / 'config').symlink_to(external, target_is_directory=True)
        with patch.object(acceptance, '_regular_read', wraps=acceptance._regular_read) as reads:
            code, report = self.run_acceptance()
        self.assertEqual(code, 1)
        self.assertIsNone(report['installed_source_and_config_preserved'])
        self.assertFalse(any(Path(call.args[0]) == self.install / 'config/agents.json' for call in reads.call_args_list))
        self.assertEqual(target.read_bytes(), b'{"reviewed":true}')

    def test_disappearing_config_during_run_is_changed_and_never_restored(self):
        target = self.install / 'config/agents.json'
        code, report = self.run_acceptance(mutate=target.unlink)
        self.assertEqual(code, 1)
        self.assertFalse(report['installed_source_and_config_preserved'])
        self.assertIn('no files were restored', report['error'])
        self.assertFalse(target.exists())

    def test_permission_loss_after_successful_phases_is_unknown_not_preserved(self):
        inaccessible = [False]
        original = acceptance._regular_read
        def read(path):
            if Path(path).name == 'agents.json' and inaccessible[0]:
                raise PermissionError('PRIVATE_POST_RUN_ERROR')
            return original(path)
        with patch.object(acceptance, '_regular_read', side_effect=read):
            code, report = self.run_acceptance(mutate=lambda: inaccessible.__setitem__(0, True))
        self.assertEqual(code, 1)
        self.assertIsNone(report['installed_source_and_config_preserved'])
        self.assertTrue(report['phases'])
        self.assertTrue(all(row['exit_code'] == row['expected_code'] for row in report['phases']))
        self.assertNotIn('PRIVATE_POST_RUN_ERROR', json.dumps(report))
        self.assertEqual((self.install / 'config/agents.json').read_bytes(), b'{"reviewed":true}')

    def test_post_run_root_permission_failure_is_unknown_rather_than_a_claimed_deletion(self):
        inaccessible = [False]
        original = Path.resolve
        def resolve(path, *args, **kwargs):
            if path == self.install and inaccessible[0]:
                raise PermissionError('PRIVATE_ROOT_PERMISSION_ERROR')
            return original(path, *args, **kwargs)
        with patch.object(Path, 'resolve', new=resolve):
            code, report = self.run_acceptance(mutate=lambda: inaccessible.__setitem__(0, True))
        self.assertEqual(code, 1)
        self.assertIsNone(report['installed_source_and_config_preserved'])
        self.assertIn('could not be verified', report['error'])
        self.assertNotIn('PRIVATE_ROOT_PERMISSION_ERROR', json.dumps(report))
        self.assertEqual((self.install / 'engine.py').read_bytes(), b'CURRENT = True\n')

    def test_unreadable_source_is_not_silently_accepted_before_tests(self):
        original = acceptance._regular_read
        def read(path):
            if Path(path).name == 'engine.py':
                raise PermissionError('PRIVATE_SOURCE_ERROR')
            return original(path)
        with patch.object(acceptance, '_regular_read', side_effect=read):
            code, report = self.run_acceptance()
        self.assertEqual(code, 1)
        self.assertEqual(report['phases'], [])
        self.assertIsNone(report['installed_source_and_config_preserved'])
        self.assertIn('engine.py', report['installed_before'].get('unreadable_source_files', {}))
        self.assertFalse(report['installed_before']['installed_source_version_verified'])
        self.assertNotIn('PRIVATE_SOURCE_ERROR', json.dumps(report))

    def test_absent_installation_is_reported_separately_from_source_only_test_success(self):
        (self.install / 'config/agents.json').unlink()
        (self.install / 'config').rmdir()
        (self.install / 'engine.py').unlink()
        self.install.rmdir()
        code, report = self.run_acceptance()
        self.assertEqual(code, 0)
        self.assertFalse(report['installed_before']['exists'])
        self.assertFalse(report['installed_before']['installed_source_and_config_version_verified'])
        self.assertIsNone(report['installed_source_and_config_preserved'])
        self.assertFalse(self.install.exists())

    @unittest.skipIf(os.name == 'nt', 'Symlink creation may require Windows privileges')
    def test_explicit_configured_root_alias_is_resolved_once_without_descendant_aliases(self):
        alias = self.base / 'configured-current-version'
        alias.symlink_to(self.install, target_is_directory=True)
        actual = acceptance.installed_snapshot(self.install, self.inventory)
        selected = acceptance.installed_snapshot(alias, self.inventory)
        self.assertTrue(selected['installed_source_and_config_version_verified'])
        self.assertEqual(actual['file_observations'], selected['file_observations'])
        self.assertTrue(acceptance.installed_preservation(actual, selected))

    def test_empty_source_inventory_cannot_vacuously_verify_an_installed_revision(self):
        for inventory in ({}, {'config/agents.json': self.inventory['config/agents.json']}):
            with self.subTest(inventory=inventory):
                observed = acceptance.installed_snapshot(self.install, inventory)
                self.assertFalse(observed['installed_source_version_verified'])
                self.assertIs(observed.get('installed_source_and_config_version_verified'), False)


if __name__ == '__main__':
    unittest.main()
