import importlib.util
import json
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('ultron_operator_v20', ROOT / 'ultron_operator.py')
ultron_operator = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ultron_operator)


def run_cli(*args, check=True):
    p = subprocess.run([sys.executable, str(ROOT / 'ultron_operator.py'), *args], capture_output=True, text=True, check=check)
    return p, json.loads(p.stdout)


class OperatorV20Tests(unittest.TestCase):
    def test_operator_status_is_truth_bounded(self):
        _, x = run_cli('status')
        self.assertEqual(x['version'], '0.50')
        self.assertIn('truth_boundary', x)
        self.assertEqual(set(x['external_dependencies']), {'github_repository_ready','etsy_seller_ready','content_channel_ready','affiliate_program_ready'})

    def test_operator_doctor_checks_local_tree_and_dependencies(self):
        _, x = run_cli('doctor')
        self.assertEqual(x['version'], '0.50')
        self.assertTrue(x['local_pass'])
        self.assertTrue(all(i['ok'] for i in x['local_checks']))
        self.assertTrue(all(i['ok'] for i in x['dependency_checks']))

    def test_backup_verify_restore_round_trip_including_nested_artifact(self):
        with tempfile.TemporaryDirectory() as td:
            tmp_path = Path(td)
            source_data = tmp_path / 'source_data'; source_data.mkdir()
            (source_data / 'state.json').write_text('{"hello":"world"}', encoding='utf-8')
            nested = source_data/'client_cases'/'case-1'; nested.mkdir(parents=True)
            (nested/'proposal.pdf').write_bytes(b'%PDF-1.4\nlocal-proof')
            db = sqlite3.connect(source_data / 'sample.sqlite3')
            db.execute('create table t(v text)')
            db.execute('insert into t(v) values (?)', ('one',))
            db.commit(); db.close()

            out = tmp_path / 'backup'
            result = ultron_operator.backup(out, data_dir=source_data)
            self.assertTrue(result['ok'])
            self.assertIn('client_cases/case-1/proposal.pdf', result['files'])
            verify = ultron_operator.verify_backup(out)
            self.assertTrue(verify['ok'])

            restored = tmp_path / 'restored'; restored.mkdir()
            (restored / 'state.json').write_text('{"old":true}', encoding='utf-8')
            (restored / 'stale.json').write_text('{"stale":true}', encoding='utf-8')
            result = ultron_operator.restore(out, 'RESTORE LOCAL STATE', data_dir=restored, enforce_runtime_check=False, backup_root=tmp_path/'safety')
            self.assertTrue(result['ok'])
            self.assertEqual(json.loads((restored/'state.json').read_text()), {'hello':'world'})
            self.assertFalse((restored/'stale.json').exists())
            self.assertEqual((restored/'client_cases'/'case-1'/'proposal.pdf').read_bytes(), b'%PDF-1.4\nlocal-proof')
            db = sqlite3.connect(restored/'sample.sqlite3')
            self.assertEqual(db.execute('select v from t').fetchone()[0], 'one')
            db.close()
            self.assertIsNotNone(result['pre_restore_backup'])

    def test_backup_open_wal_database_is_consistent_and_sidecars_are_excluded(self):
        with tempfile.TemporaryDirectory() as td:
            tmp_path = Path(td)
            data = tmp_path / 'data'; data.mkdir()
            (data / 'state.json').write_text('{"ok":true}', encoding='utf-8')
            db_path = data / 'live.sqlite3'
            db = sqlite3.connect(db_path)
            try:
                db.execute('PRAGMA journal_mode=WAL')
                db.execute('create table t(v text)')
                db.execute('insert into t(v) values (?)', ('committed-in-wal',))
                db.commit()
                # Simulate other transient SQLite sidecars that may disappear while
                # Windows is enumerating the data tree.
                (data / 'orphan.sqlite3-shm').write_bytes(b'transient')
                (data / 'orphan.sqlite3-journal').write_bytes(b'transient')

                out = tmp_path / 'backup'
                result = ultron_operator.backup(out, data_dir=data)
                self.assertTrue(result['ok'])
                self.assertIn('live.sqlite3', result['files'])
                self.assertNotIn('orphan.sqlite3-shm', result['files'])
                self.assertNotIn('orphan.sqlite3-journal', result['files'])

                copied = sqlite3.connect(out / 'live.sqlite3')
                try:
                    self.assertEqual(copied.execute('select v from t').fetchone()[0], 'committed-in-wal')
                    self.assertEqual(copied.execute('PRAGMA integrity_check').fetchone()[0].lower(), 'ok')
                finally:
                    copied.close()
                self.assertTrue(ultron_operator.verify_backup(out)['ok'])
            finally:
                db.close()

    def test_backup_tamper_is_detected(self):
        with tempfile.TemporaryDirectory() as td:
            tmp_path = Path(td)
            data = tmp_path/'data'; data.mkdir()
            (data/'state.json').write_text('{"a":1}', encoding='utf-8')
            out=tmp_path/'backup'
            ultron_operator.backup(out, data_dir=data)
            (out/'state.json').write_text('{"a":2}', encoding='utf-8')
            check=ultron_operator.verify_backup(out)
            self.assertFalse(check['ok'])
            self.assertTrue(any('checksum mismatch' in e for e in check['errors']))

    def test_backup_path_traversal_is_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            tmp_path=Path(td); out=tmp_path/'backup'; out.mkdir()
            (out/'BACKUP_MANIFEST.json').write_text(json.dumps({
                'schema':3,'created_at':'x','source':'x','files':[{'path':'../escape.json','size':2,'sha256':'0'*64}],
                'truth_boundary':'x'
            }), encoding='utf-8')
            check=ultron_operator.verify_backup(out)
            self.assertFalse(check['ok'])
            self.assertTrue(any('unsafe backup path' in e for e in check['errors']))

    def test_restore_requires_exact_confirmation(self):
        with tempfile.TemporaryDirectory() as td:
            tmp_path = Path(td)
            data=tmp_path/'data'; data.mkdir(); (data/'state.json').write_text('{}', encoding='utf-8')
            out=tmp_path/'backup'; ultron_operator.backup(out, data_dir=data)
            with self.assertRaisesRegex(ValueError, 'RESTORE LOCAL STATE'):
                ultron_operator.restore(out, 'yes', data_dir=tmp_path/'restore', enforce_runtime_check=False)

    def test_launch_plan_is_local_truth_only(self):
        _, x = run_cli('launch-plan','--mode','simulation')
        self.assertEqual(x['version'], '0.50')
        self.assertEqual(x['mode'], 'simulation')
        self.assertIn('truth_boundary', x)
        self.assertIsInstance(x['external_dependencies'], dict)


if __name__ == '__main__':
    unittest.main()