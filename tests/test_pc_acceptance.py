"""Bounded terminal acceptance checks; no full regression suite nested in tests."""
import contextlib
import io
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch
import zipfile

from tools import pc_acceptance as acceptance


@unittest.skipUnless(shutil.which('git'), 'Git fixture is required')
class PinnedSourceAcceptanceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.checkout = self.base / 'checkout with spaces'
        self.checkout.mkdir()
        self.git('init', '--quiet')
        (self.checkout / 'fixture.py').write_text('print("reviewed fixture")\n')
        (self.checkout / 'nested').mkdir()
        (self.checkout / 'nested/input.txt').write_text('reviewed source bytes\n')
        self.git('add', '.')
        self.git('-c', 'user.name=Acceptance Fixture', '-c', 'user.email=fixture@example.invalid',
                 '-c', 'commit.gpgsign=false', 'commit', '--quiet', '-m', 'Local fixture only')
        self.commit = self.git('rev-parse', 'HEAD').decode().strip()

    def git(self, *arguments):
        proc = subprocess.run(['git', '-C', str(self.checkout), '-c', 'core.fsmonitor=false', *arguments],
                              stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, timeout=10, check=True)
        return proc.stdout

    def test_exact_commit_archive_matches_every_blob_and_preserves_untracked_files(self):
        untracked = self.checkout / 'my private notes.txt'
        untracked.write_text('Do not copy or delete this user file.')
        before = {p: p.read_bytes() for p in self.checkout.rglob('*') if p.is_file() and '.git' not in p.parts}
        work = self.base / 'acceptance'
        work.mkdir()
        inventory = acceptance.prepare_verified_source(self.checkout, self.commit, work,
                                                       env=acceptance.safe_environment(work))
        self.assertEqual(inventory['source_commit'], self.commit)
        self.assertEqual(set(inventory['files']), {'fixture.py', 'nested/input.txt'})
        self.assertFalse((work / 'source/my private notes.txt').exists())
        for name, row in inventory['files'].items():
            content = (work / 'source' / name).read_bytes()
            self.assertEqual(acceptance.git_blob_digest(content), row['git_blob_sha'])
            self.assertEqual(acceptance.digest(content), row['sha256'])
        self.assertEqual({p: p.read_bytes() for p in before}, before)
        self.assertTrue((work / 'SOURCE_INVENTORY.json').is_file())

    def test_wrong_or_abbreviated_commit_refuses_before_archiving(self):
        for commit in ('0' * 40, self.commit[:12], 'HEAD'):
            with self.subTest(commit=commit):
                with self.assertRaises(RuntimeError):
                    acceptance.checkout_inventory(self.checkout, commit)

    def test_dirty_tracked_source_is_refused_and_preserved(self):
        target = self.checkout / 'fixture.py'
        target.write_text('newer user work; do not restore\n')
        with self.assertRaisesRegex(RuntimeError, 'changed tracked files'):
            acceptance.checkout_inventory(self.checkout, self.commit)
        self.assertEqual(target.read_text(), 'newer user work; do not restore\n')

    def test_verification_failure_still_writes_local_summary_without_running_children(self):
        work = self.base / 'refused'
        with patch.object(acceptance.subprocess, 'Popen') as spawn, contextlib.redirect_stdout(io.StringIO()):
            # Popen is also used internally by subprocess.run, so refuse the
            # malformed explicit revision before any Git subprocess is needed.
            code = acceptance.main(['--source-root', str(self.checkout), '--source-commit', 'HEAD',
                                    '--work-dir', str(work), '--use-existing-python'])
        self.assertEqual(code, 1)
        spawn.assert_not_called()
        report = json.loads((work / 'ULTRON_TEST_SUMMARY.json').read_text())
        self.assertFalse(report['ok'])
        self.assertEqual(report['phases'], [])
        self.assertFalse(report['installed_runtime_updated_or_restarted'])
        self.assertEqual(report['owned_test_processes_remaining'], [])

    def test_existing_work_directory_is_never_overwritten(self):
        work = self.base / 'prior-run'
        work.mkdir()
        sentinel = work / 'ULTRON_TEST_SUMMARY.json'
        sentinel.write_text('previous user report')
        with contextlib.redirect_stdout(io.StringIO()):
            code = acceptance.main(['--source-root', str(self.checkout), '--source-commit', self.commit,
                                    '--work-dir', str(work)])
        self.assertEqual(code, 1)
        self.assertEqual(sentinel.read_text(), 'previous user report')

    def test_wrong_commit_and_dirty_checkout_fail_with_saved_summaries(self):
        for label, commit in [('wrong-commit', '0' * 40), ('dirty-checkout', self.commit)]:
            if label == 'dirty-checkout':
                (self.checkout / 'fixture.py').write_text('newer tracked user work\n')
            work = self.base / label
            with self.subTest(reason=label), contextlib.redirect_stdout(io.StringIO()):
                code = acceptance.main(['--source-root', str(self.checkout), '--source-commit', commit,
                                        '--work-dir', str(work), '--use-existing-python'])
                report = json.loads((work / 'ULTRON_TEST_SUMMARY.json').read_text())
                self.assertEqual(code, 1)
                self.assertFalse(report['ok'])
                self.assertEqual(report['phases'], [])
                self.assertFalse((work / 'source').exists())
        self.assertEqual((self.checkout / 'fixture.py').read_text(), 'newer tracked user work\n')

    def test_work_directory_cannot_overlap_source_or_installed_runtime(self):
        installed = self.base / 'installed'
        installed.mkdir()
        sentinel = installed / 'preserve.txt'
        sentinel.write_text('existing user installation')
        for work in (self.checkout / 'new-state', self.checkout, self.base,
                     installed / 'new-state', installed):
            with self.subTest(work=work), contextlib.redirect_stdout(io.StringIO()):
                code = acceptance.main(['--source-root', str(self.checkout), '--source-commit', self.commit,
                                        '--work-dir', str(work), '--installed-root', str(installed)])
                self.assertEqual(code, 1)
                self.assertFalse((work / 'ULTRON_TEST_SUMMARY.json').exists())
        self.assertFalse((self.checkout / 'new-state').exists())
        self.assertFalse((installed / 'new-state').exists())
        self.assertEqual(sentinel.read_text(), 'existing user installation')

    def test_git_symlink_is_refused_before_any_extraction(self):
        if os.name == 'nt':
            self.skipTest('Creating test symlinks may require Windows device privileges')
        (self.checkout / 'alias.py').symlink_to('fixture.py')
        self.git('add', 'alias.py')
        self.git('-c', 'user.name=Acceptance Fixture', '-c', 'user.email=fixture@example.invalid',
                 '-c', 'commit.gpgsign=false', 'commit', '--quiet', '-m', 'Alias fixture')
        commit = self.git('rev-parse', 'HEAD').decode().strip()
        with self.assertRaisesRegex(RuntimeError, 'alias'):
            acceptance.checkout_inventory(self.checkout, commit)


class ArchiveBoundaryAcceptanceTests(unittest.TestCase):
    def verify(self, members, expected=None):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            archive = base / 'source.zip'
            with zipfile.ZipFile(archive, 'w') as bundle:
                for name, content in members:
                    bundle.writestr(name, content)
            inventory = {'files': expected or {'safe.txt': {
                'git_blob_sha': acceptance.git_blob_digest(b'reviewed'), 'mode': '100644',
            }}}
            acceptance.extract_verified_archive(archive, base / 'source', inventory)
            return inventory

    def test_traversal_alias_and_nonportable_names_are_refused(self):
        for name in ('../escape.txt', '/escape.txt', 'C:/escape.txt', 'a\\escape.txt',
                     'a/../escape.txt', './safe.txt', 'a//safe.txt', 'NUL.txt', 'trailing.'):
            with self.subTest(name=name), self.assertRaises(RuntimeError):
                self.verify([(name, b'reviewed')])
        symlink = zipfile.ZipInfo('safe.txt')
        symlink.create_system = 3
        symlink.external_attr = (stat.S_IFLNK | 0o777) << 16
        with self.assertRaisesRegex(RuntimeError, 'alias'):
            self.verify([(symlink, b'reviewed')])

    def test_missing_extra_duplicate_and_unexpected_directory_are_refused(self):
        cases = [[], [('extra.txt', b'reviewed')], [('safe.txt', b'reviewed'), ('extra.txt', b'x')],
                 [('safe.txt', b'reviewed'), ('SAFE.TXT', b'reviewed')],
                 [('safe.txt', b'reviewed'), ('unreviewed/', b'')]]
        for members in cases:
            with self.subTest(members=members), self.assertRaises(RuntimeError):
                self.verify(members)

    def test_changed_archive_bytes_cannot_pass_the_git_blob_inventory(self):
        with self.assertRaisesRegex(RuntimeError, 'Git blob hash mismatch'):
            self.verify([('safe.txt', b'changed after review')])
        inventory = self.verify([('safe.txt', b'reviewed')])
        self.assertEqual(inventory['files']['safe.txt']['sha256'], acceptance.digest(b'reviewed'))


class ProcessCleanupAcceptanceTests(unittest.TestCase):
    def test_failed_windows_taskkill_still_kills_and_reaps_the_owned_child(self):
        for error in (FileNotFoundError('missing taskkill'), subprocess.TimeoutExpired('taskkill', 10)):
            child = Mock(pid=12345)
            child.poll.return_value = None
            with self.subTest(error=type(error).__name__), patch.object(acceptance.subprocess, 'run', side_effect=error):
                acceptance.terminate_owned_process(child, io.BytesIO(), windows=True)
            child.kill.assert_called_once_with()
            child.wait.assert_called_with(timeout=10)

    @unittest.skipIf(os.name == 'nt', 'POSIX process-group acceptance')
    def test_actual_owned_sleeping_child_is_terminated_and_reaped(self):
        child = subprocess.Popen([sys.executable, '-I', '-c', 'import time; time.sleep(30)'],
                                 start_new_session=True, stdout=subprocess.DEVNULL,
                                 stderr=subprocess.DEVNULL)
        try:
            acceptance.terminate_owned_process(child, subprocess.DEVNULL, windows=False)
            self.assertIsNotNone(child.poll())
        finally:
            if child.poll() is None:
                child.kill()
            child.wait(timeout=3)

    def test_child_environment_drops_credentials_and_forces_simulation(self):
        with patch.dict(os.environ, {'PATH': '/usr/bin', 'GH_TOKEN': 'never-copy',
                                    'OPENAI_API_KEY': 'never-copy', 'ULTRON_MODE': 'openai'}, clear=True):
            env = acceptance.safe_environment(Path('/fixture-work'))
        self.assertNotIn('GH_TOKEN', env)
        self.assertNotIn('OPENAI_API_KEY', env)
        self.assertEqual(env['ULTRON_MODE'], 'simulation')
        self.assertEqual(env['ULTRON_LOCAL_WEB_RESEARCH'], '0')


class TemporaryStorageAcceptanceTests(unittest.TestCase):
    def test_actual_isolated_child_and_grandchild_use_owned_temp_and_preserve_parent(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory).resolve()
            inherited = base / 'inherited temp'
            inherited.mkdir()
            (inherited / 'keep.txt').write_bytes(b'existing user temporary data')
            work = base / 'separate work drive'
            (work / 'temp').mkdir(parents=True)
            with patch.dict(os.environ, {'TEMP': str(inherited), 'TMP': str(inherited),
                                        'TMPDIR': str(inherited), 'Temp': str(inherited)}):
                before = dict(os.environ)
                env = acceptance.safe_environment(work)
                program = '''import json,pathlib,runpy,subprocess,sys,tempfile
helper=runpy.run_path(sys.argv[1])
checked=helper['verify_temporary_root'](sys.argv[2])
with tempfile.TemporaryDirectory() as path:
    pathlib.Path(path,'test.txt').write_bytes(b'disposable')
    nested=subprocess.run([sys.executable,'-I','-B','-c',
        'import tempfile;print(tempfile.gettempdir())'],check=True,
        capture_output=True,text=True,timeout=10).stdout.strip()
    print(json.dumps({'checked':checked,'created':path,'nested':nested}))
'''
                child = subprocess.run([sys.executable, '-I', '-B', '-c', program,
                                        acceptance.__file__, str(work / 'temp')], env=env,
                                       capture_output=True, text=True, timeout=15, check=True)
                self.assertEqual(dict(os.environ), before)
            observed = json.loads(child.stdout)
            self.assertEqual(Path(observed['checked']), work / 'temp')
            self.assertEqual(Path(observed['created']).parent, work / 'temp')
            self.assertEqual(Path(observed['nested']), work / 'temp')
            self.assertEqual(list((work / 'temp').iterdir()), [])
            self.assertEqual(list(inherited.iterdir()), [inherited / 'keep.txt'])
            self.assertEqual((inherited / 'keep.txt').read_bytes(), b'existing user temporary data')
            self.assertEqual(env['PIP_CACHE_DIR'], str(work / 'pip-cache'))
            self.assertEqual({k.upper() for k in env if k.upper() in {'TEMP', 'TMP', 'TMPDIR'}},
                             {'TEMP', 'TMP', 'TMPDIR'})
            self.assertEqual(sum(k.upper() == 'TEMP' for k in env), 1)

    def test_actual_child_refuses_unexpected_temp_location_before_workload(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory).resolve()
            work = base / 'work'
            (work / 'temp').mkdir(parents=True)
            other = base / 'unexpected temp'
            other.mkdir()
            env = acceptance.safe_environment(work)
            env.update(TEMP=str(other), TMP=str(other), TMPDIR=str(other))
            program = '''import pathlib,runpy,sys
helper=runpy.run_path(sys.argv[1])
helper['verify_temporary_root'](sys.argv[2])
pathlib.Path(sys.argv[3]).write_text('must not run')
'''
            sentinel = base / 'workload-started'
            child = subprocess.run([sys.executable, '-I', '-B', '-c', program,
                                    acceptance.__file__, str(work / 'temp'), str(sentinel)],
                                   env=env, capture_output=True, text=True, timeout=15)
            self.assertNotEqual(child.returncode, 0)
            self.assertIn('differs from the owned work directory', child.stderr)
            self.assertFalse(sentinel.exists())
            self.assertEqual(list((work / 'temp').iterdir()), [])
            self.assertEqual(list(other.iterdir()), [])

    def test_owned_temp_creation_failure_is_saved_before_any_child_or_source_copy(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            checkout = base / 'checkout'
            checkout.mkdir()
            work = base / 'work'
            original = Path.mkdir
            def mkdir(path, *args, **kwargs):
                if path == work / 'temp':
                    raise OSError('fixture test drive unavailable')
                return original(path, *args, **kwargs)
            with patch.object(Path, 'mkdir', new=mkdir), \
                    patch.object(acceptance, 'prepare_verified_source') as prepare, \
                    patch.object(acceptance.subprocess, 'Popen') as spawn, \
                    contextlib.redirect_stdout(io.StringIO()):
                code = acceptance.main(['--source-root', str(checkout), '--source-commit', 'a' * 40,
                                        '--work-dir', str(work), '--use-existing-python'])
            self.assertEqual(code, 1)
            prepare.assert_not_called()
            spawn.assert_not_called()
            summary = json.loads((work / 'ULTRON_TEST_SUMMARY.json').read_text())
            self.assertFalse(summary['ok'])
            self.assertEqual(summary['phases'], [])
            self.assertEqual(summary['owned_test_processes_remaining'], [])


class InstalledObservationAcceptanceTests(unittest.TestCase):
    def test_listener_observation_is_bounded_and_omits_freeform_fields(self):
        response = io.BytesIO(json.dumps({'ok': True, 'version': 'PRIVATE MESSAGE',
                                         'mode': 'PRIVATE CONTACT', 'token': 'PRIVATE KEY'}).encode())
        with patch.object(acceptance, 'build_opener') as opener:
            opener.return_value.open.return_value = response
            observed = acceptance.existing_listener_snapshot()
        self.assertEqual(observed, {'ok': True})
        self.assertNotIn('PRIVATE', json.dumps(observed))
        with patch.object(acceptance, 'build_opener') as opener:
            opener.return_value.open.return_value = io.BytesIO(b'x' * 16385)
            with self.assertRaisesRegex(RuntimeError, 'bounded'):
                acceptance.existing_listener_snapshot()

    def test_preservation_hashes_all_source_owned_configurations(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config = root / 'config'
            config.mkdir()
            target = config / 'service_demand_monitor.json'
            target.write_text('{"scope":"before"}')
            inventory = {'config/service_demand_monitor.json': {}}
            before = acceptance.installed_snapshot(root, inventory)
            target.write_text('{"scope":"newer user edit"}')
            after = acceptance.installed_snapshot(root, inventory)
            self.assertNotEqual(before['configuration_hashes'], after['configuration_hashes'])
            self.assertEqual(target.read_text(), '{"scope":"newer user edit"}')
            self.assertNotIn('newer user edit', json.dumps(after))

    def test_state_observation_exports_aggregate_performance_without_private_content(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'data').mkdir()
            private = 'PRIVATE_MISSION_BRIEF_OR_CONTACT_DO_NOT_EXPORT'
            state = root / 'data/state.json'
            state.write_text(json.dumps({'missions': [{
                'id': private, 'brief': private, 'status': 'COMPLETE',
                'steps': [{'agent_id': 'oracle', 'status': 'COMPLETE', 'stage_id': 'research',
                           'output': private, 'input_tokens': 7, 'output_tokens': 3,
                           'provider_calls': [{'provider': 'simulation'}]}],
            }]}))
            before = state.read_bytes()
            snapshot = acceptance.installed_snapshot(root, {})
            self.assertTrue(snapshot['agent_performance']['ok'])
            cohort = snapshot['agent_performance']['role_provider_cohorts'][0]
            self.assertEqual(cohort['role'], 'oracle')
            self.assertEqual(cohort['provider_cohort'], 'simulation')
            self.assertEqual(cohort['recorded_input_tokens'], 7)
            self.assertNotIn(private, json.dumps(snapshot))
            self.assertEqual(state.read_bytes(), before)

    def test_missing_or_invalid_state_is_reported_without_creation_or_reset(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            state = root / 'data/state.json'
            self.assertFalse(acceptance.installed_snapshot(root, {})['agent_performance']['ok'])
            self.assertFalse(state.exists())
            state.parent.mkdir()
            state.write_text('invalid state that must not be reset')
            before = state.read_bytes()
            snapshot = acceptance.installed_snapshot(root, {})
            self.assertFalse(snapshot['agent_performance']['ok'])
            self.assertEqual(state.read_bytes(), before)

    def test_final_preservation_failure_overrides_successful_test_phases(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            checkout, work = base / 'checkout', base / 'acceptance'
            checkout.mkdir()
            inventory = {'source_commit': 'a' * 40, 'source_tree': 'b' * 40, 'files': {}}

            def prepare(*arguments, **kwargs):
                (work / 'source').mkdir()
                return inventory

            def spawn(command, **kwargs):
                if 'tools/cloud_runtime_smoke.py' in command:
                    kwargs['stdout'].write(b'{"ok":true,"runtime_reaped":true,"temporary_state_removed":true}\n')
                child = Mock(pid=12345)
                child.wait.return_value = 0
                child.poll.return_value = 0
                return child

            snapshots = [
                {'configured': True, 'exists': True, 'source_hashes': {'fixture.py': 'before'}},
                {'configured': True, 'exists': True, 'source_hashes': {'fixture.py': 'newer user edit'}},
            ]
            with patch.object(acceptance, 'prepare_verified_source', side_effect=prepare), \
                    patch.object(acceptance, 'installed_snapshot', side_effect=snapshots), \
                    patch.object(acceptance, 'native_windows_checks'), \
                    patch.object(acceptance.subprocess, 'Popen', side_effect=spawn), \
                    contextlib.redirect_stdout(io.StringIO()):
                code = acceptance.main(['--source-root', str(checkout), '--source-commit', 'a' * 40,
                                        '--work-dir', str(work), '--installed-root', str(base / 'installed'),
                                        '--use-existing-python'])
            report = json.loads((work / 'ULTRON_TEST_SUMMARY.json').read_text())
            self.assertEqual(code, 1)
            self.assertFalse(report['ok'])
            self.assertFalse(report['installed_source_and_config_preserved'])
            self.assertIn('no files were restored', report['error'])


if __name__ == '__main__':
    unittest.main()
