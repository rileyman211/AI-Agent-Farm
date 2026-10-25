"""Unknown native activity must never authorize offline source maintenance."""
from contextlib import closing, redirect_stdout
import io
import json
import os
from pathlib import Path
import sqlite3
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from tests.test_updater_maintenance import load_updater


class MaintenanceActivityObservationTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name) / 'install'
        self.data = self.root / 'data'
        self.data.mkdir(parents=True)
        self.state = self.data / 'state.json'
        self.state.write_text('{"missions":[]}', encoding='utf-8')
        self.database = self.data / 'automation.sqlite3'
        with closing(sqlite3.connect(self.database)) as connection:
            with connection:
                connection.execute('CREATE TABLE jobs(id TEXT, state TEXT)')
        (self.root / 'runtime.py').write_bytes(b'# user source remains unchanged\n')
        self.updater = load_updater()

    def assert_refused(self):
        source = (self.root / 'runtime.py').read_bytes()
        with patch.object(self.updater, '_port_open', return_value=False):
            with self.assertRaises(RuntimeError):
                with self.updater.maintenance(self.root):
                    self.fail('unknown activity authorized maintenance')
        self.assertEqual((self.root / 'runtime.py').read_bytes(), source)
        self.assertNotIn(self.root.resolve(), self.updater._ACTIVE_MAINTENANCE)
        self.assertFalse((self.data / 'update_transaction.json').exists())

    def symlink(self, path, target):
        try:
            path.symlink_to(target)
        except (OSError, NotImplementedError):
            self.skipTest('symlink fixture requires platform permission/support')

    def test_dangling_state_or_database_alias_is_not_known_absence(self):
        for path in (self.state, self.database):
            original = path.read_bytes()
            with self.subTest(path=path.name):
                path.unlink()
                self.symlink(path, self.root / 'missing-activity')
                try:
                    self.assert_refused()
                    self.assertTrue(path.is_symlink())
                finally:
                    path.unlink()
                    path.write_bytes(original)

    def test_readable_state_alias_is_refused_without_changing_target(self):
        outside = Path(self.temporary.name) / 'outside.json'
        outside.write_bytes(self.state.read_bytes())
        self.state.unlink()
        self.symlink(self.state, outside)
        self.assert_refused()
        self.assertEqual(outside.read_bytes(), b'{"missions":[]}')

    def test_hardlinked_activity_files_are_refused(self):
        for path in (self.state, self.database):
            alias = self.root / ('alias-' + path.name)
            with self.subTest(path=path.name):
                try:
                    os.link(path, alias)
                except (OSError, NotImplementedError):
                    self.skipTest('hardlink fixture requires filesystem support')
                try:
                    self.assert_refused()
                finally:
                    alias.unlink()

    def test_reparse_activity_file_is_refused(self):
        original = Path.lstat

        def reparse(path, *args, **kwargs):
            info = original(path, *args, **kwargs)
            if path == self.state:
                return SimpleNamespace(st_mode=info.st_mode, st_nlink=info.st_nlink,
                                       st_size=info.st_size, st_file_attributes=0x400)
            return info

        with patch.object(Path, 'lstat', reparse):
            self.assert_refused()

    def test_sqlite_sidecar_aliases_are_refused(self):
        for suffix in ('-wal', '-shm'):
            path = self.database.with_name(self.database.name + suffix)
            with self.subTest(suffix=suffix):
                self.symlink(path, self.root / 'unknown-outside-state')
                try:
                    self.assert_refused()
                finally:
                    path.unlink()

    def test_malformed_mission_and_step_shapes_are_not_idle(self):
        for payload in ({}, {'missions': [None]},
                        {'missions': [{'status': 'PAUSED', 'steps': {'hidden': {'status': 'RUNNING'}}}]},
                        {'missions': [{'status': 'PAUSED', 'steps': ['unreadable-step']}]},
                        {'missions': [{'status': 'PAUSED', 'steps': [{}]}]},
                        {'missions': [{'status': 'PAUSED', 'steps': [{'status': 'UNKNOWN'}]}]},
                        {'missions': [{'status': 'UNKNOWN_STATE'}]}):
            with self.subTest(payload=payload):
                self.state.write_text(json.dumps(payload))
                self.assert_refused()

    def test_duplicate_mission_keys_cannot_hide_active_work(self):
        self.state.write_bytes(b'{"missions":[{"status":"RUNNING"}],"missions":[]}')
        self.assert_refused()

    def test_nonfinite_state_is_refused(self):
        for value in (b'NaN', b'Infinity', b'-Infinity', b'1e9999', b'-1e9999'):
            with self.subTest(value=value):
                self.state.write_bytes(b'{"missions":[],"metrics":{"unreadable":' + value + b'}}')
                self.assert_refused()

    def test_unknown_or_null_queue_states_require_review(self):
        for value in ('UNRECOGNIZED_PENDING', None):
            with self.subTest(value=value):
                with closing(sqlite3.connect(self.database)) as connection:
                    with connection:
                        connection.execute('DELETE FROM jobs')
                        connection.execute('INSERT INTO jobs VALUES(?,?)', ('private-job-id', value))
                self.assert_refused()

    def test_oversized_state_is_refused_before_opening(self):
        with self.state.open('wb') as stream:
            stream.truncate(16 * 1024 * 1024 + 1)
        original = Path.open

        def refuse_read(path, *args, **kwargs):
            if path == self.state:
                raise AssertionError('oversized state was opened')
            return original(path, *args, **kwargs)

        with patch.object(Path, 'open', refuse_read):
            self.assert_refused()

    @unittest.skipUnless(hasattr(os, 'mkfifo'), 'FIFO fixture requires POSIX')
    def test_special_activity_file_is_refused_before_a_blocking_open(self):
        self.state.unlink()
        os.mkfifo(self.state)
        original = Path.open

        def refuse_fifo(path, *args, **kwargs):
            if path == self.state:
                raise AssertionError('special state file was opened')
            return original(path, *args, **kwargs)

        with patch.object(Path, 'open', refuse_fifo):
            self.assert_refused()

    def test_unreadable_state_refuses_before_archive_or_application_call(self):
        original = Path.open

        def deny(path, *args, **kwargs):
            if path == self.state:
                raise PermissionError('PRIVATE-ERROR-BODY')
            return original(path, *args, **kwargs)

        with patch.object(Path, 'open', deny), \
                patch.object(self.updater, 'resolve_root', return_value=self.root), \
                patch.object(self.updater, '_port_open', return_value=False), \
                patch.object(self.updater, 'create_private_repo_archive') as archive, \
                patch.object(self.updater, 'apply_update') as apply, \
                patch('sys.argv', ['updater', '--root', str(self.root)]):
            with self.assertRaises(RuntimeError) as caught, redirect_stdout(io.StringIO()):
                self.updater.main()
            self.assertNotIn('PRIVATE-ERROR-BODY', str(caught.exception))
            archive.assert_not_called()
            apply.assert_not_called()

    def test_known_missing_activity_stays_missing_and_allows_empty_installation(self):
        self.state.unlink()
        self.database.unlink()
        with patch.object(self.updater, '_port_open', return_value=False):
            with self.updater.maintenance(self.root):
                self.assertFalse(self.state.exists())
                self.assertFalse(self.database.exists())

    def test_stopped_missions_and_inactive_queue_states_are_preserved(self):
        missions = [{'status': status, 'steps': [{'status': 'INTERRUPTED'}]}
                    for status in ('QUEUED', 'PAUSED', 'AWAITING_APPROVAL',
                                   'AWAITING_ACTION_APPROVAL', 'ACTION_REVIEW',
                                   'COMPLETE', 'FAILED', 'CANCELLED')]
        self.state.write_text(json.dumps({'missions': missions}), encoding='utf-8-sig')
        before = self.state.read_bytes()
        rows = [(str(i), value) for i, value in enumerate(
            ('QUEUED', 'WAITING_HUMAN', 'PAUSED', 'COMPLETE', 'FAILED', 'CANCELLED', 'SKIPPED'))]
        with closing(sqlite3.connect(self.database)) as connection:
            with connection:
                connection.executemany('INSERT INTO jobs VALUES(?,?)', rows)
        with patch.object(self.updater, '_port_open', return_value=False):
            with self.updater.maintenance(self.root):
                self.assertEqual(self.state.read_bytes(), before)
        with closing(sqlite3.connect(self.database)) as connection:
            self.assertEqual(connection.execute('SELECT * FROM jobs ORDER BY id').fetchall(), rows)

    def test_orphaned_regular_sqlite_sidecar_requires_review(self):
        self.database.unlink()
        (self.data / 'automation.sqlite3-wal').write_bytes(b'unknown committed state')
        self.assert_refused()
        self.assertFalse(self.database.exists())

    def test_permission_loss_during_path_inspection_is_not_known_absence(self):
        original = Path.lstat

        def deny(path, *args, **kwargs):
            if path == self.state:
                raise PermissionError('PRIVATE-ERROR-BODY')
            return original(path, *args, **kwargs)

        with patch.object(Path, 'lstat', deny):
            self.assert_refused()

    def test_committed_live_wal_active_job_is_seen_outside_recent_history(self):
        with closing(sqlite3.connect(self.database)) as writer:
            writer.execute('PRAGMA journal_mode=WAL')
            writer.execute('PRAGMA wal_autocheckpoint=0')
            with writer:
                writer.executemany('INSERT INTO jobs VALUES(?,?)',
                                   [('old-active', 'RUNNING')] + [(str(i), 'COMPLETE') for i in range(105)])
            self.assert_refused()


if __name__ == '__main__':
    unittest.main()
