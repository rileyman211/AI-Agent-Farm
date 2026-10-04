import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
HELPER = ROOT / 'tools' / 'requeue_latest_commander_safe_failures.py'


class LatestCommanderRecoveryTests(unittest.TestCase):
    def test_only_safe_latest_batch_failure_is_requeued(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            data = root / 'data'
            data.mkdir(parents=True)

            latest_jobs = [{'job_id': 'safe-job'}, {'job_id': 'ship-job'}]
            (data / 'commander_batch.json').write_text(
                json.dumps({'runs': [{'jobs': latest_jobs}]}), encoding='utf-8'
            )
            state = {
                'missions': [
                    {
                        'id': 'm-safe',
                        'status': 'FAILED',
                        'error': "oracle may not write workspace path 'output/buyer_shortlist.json'",
                        'steps': [{'agent_id': 'oracle', 'status': 'FAILED'}],
                        'approval': {'status': 'NOT_REQUESTED'},
                        'external_action_approval': {'status': 'NOT_REQUESTED'},
                    },
                    {
                        'id': 'm-ship',
                        'status': 'FAILED',
                        'error': "oracle may not write workspace path 'output/x.json'",
                        'steps': [{'agent_id': 'shipper', 'status': 'FAILED'}],
                        'approval': {'status': 'NOT_REQUESTED'},
                        'external_action_approval': {'status': 'NOT_REQUESTED'},
                    },
                ]
            }
            (data / 'state.json').write_text(json.dumps(state), encoding='utf-8')

            con = sqlite3.connect(data / 'automation.sqlite3')
            con.execute(
                '''CREATE TABLE jobs(
                    id TEXT PRIMARY KEY, pack_id TEXT, state TEXT, mission_id TEXT,
                    retry_count INTEGER, finished_at TEXT, started_at TEXT,
                    error TEXT, updated_at TEXT
                )'''
            )
            con.execute(
                "INSERT INTO jobs VALUES(?,?,?,?,?,?,?,?,?)",
                ('safe-job', 'active_cash_buyer_scout', 'FAILED', 'm-safe', 1, 'x', 'x', 'prior', 'x'),
            )
            con.execute(
                "INSERT INTO jobs VALUES(?,?,?,?,?,?,?,?,?)",
                ('ship-job', 'verified_production', 'FAILED', 'm-ship', 1, 'x', 'x', 'prior', 'x'),
            )
            con.commit()
            con.close()

            cp = subprocess.run(
                [sys.executable, str(HELPER), '--root', str(root)],
                text=True, capture_output=True, check=False,
            )
            self.assertEqual(cp.returncode, 0, cp.stdout + cp.stderr)
            self.assertIn('SAFE_JOBS_REQUEUED=1', cp.stdout)

            con = sqlite3.connect(data / 'automation.sqlite3')
            safe = con.execute("SELECT state,mission_id,retry_count FROM jobs WHERE id='safe-job'").fetchone()
            ship = con.execute("SELECT state,mission_id,retry_count FROM jobs WHERE id='ship-job'").fetchone()
            con.close()
            self.assertEqual(safe, ('QUEUED', None, 0))
            self.assertEqual(ship, ('FAILED', 'm-ship', 1))

    def test_legacy_money_scout_qa_limit_is_safe_to_requeue_before_shipping(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            data = root / 'data'
            data.mkdir(parents=True)

            (data / 'commander_batch.json').write_text(
                json.dumps({'runs': [{'jobs': [{'job_id': 'money-job'}]}]}), encoding='utf-8'
            )
            (data / 'state.json').write_text(json.dumps({
                'missions': [{
                    'id': 'm-money',
                    'status': 'FAILED',
                    'error': 'QA revision limit exceeded',
                    'steps': [
                        {'agent_id':'oracle','status':'COMPLETE'},
                        {'agent_id':'vector','status':'COMPLETE'},
                        {'agent_id':'forge','status':'COMPLETE'},
                        {'agent_id':'watchdog','status':'COMPLETE'},
                    ],
                    'approval': {'status':'NOT_REQUESTED'},
                    'external_action_approval': {'status':'NOT_REQUESTED'},
                    'external_action_plan': None,
                    'external_action_receipts': [],
                }]
            }), encoding='utf-8')

            con = sqlite3.connect(data / 'automation.sqlite3')
            con.execute(
                '''CREATE TABLE jobs(
                    id TEXT PRIMARY KEY, pack_id TEXT, state TEXT, mission_id TEXT,
                    retry_count INTEGER, finished_at TEXT, started_at TEXT,
                    error TEXT, updated_at TEXT
                )'''
            )
            con.execute(
                "INSERT INTO jobs VALUES(?,?,?,?,?,?,?,?,?)",
                ('money-job','money_opportunity_scout','FAILED','m-money',1,'x','x','QA revision limit exceeded','x'),
            )
            con.commit(); con.close()

            cp = subprocess.run(
                [sys.executable, str(HELPER), '--root', str(root)],
                text=True, capture_output=True, check=False,
            )
            self.assertEqual(cp.returncode, 0, cp.stdout + cp.stderr)
            self.assertIn('SAFE_JOBS_REQUEUED=1', cp.stdout)
            con = sqlite3.connect(data / 'automation.sqlite3')
            row = con.execute("SELECT state,mission_id,retry_count FROM jobs WHERE id='money-job'").fetchone()
            con.close()
            self.assertEqual(row, ('QUEUED', None, 0))

    def test_helper_accepts_root_from_environment_without_quote_corruption(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            data = root / 'data'
            data.mkdir(parents=True)
            (data / 'commander_batch.json').write_text(json.dumps({'runs': []}), encoding='utf-8')
            (data / 'state.json').write_text(json.dumps({'missions': []}), encoding='utf-8')
            con = sqlite3.connect(data / 'automation.sqlite3'); con.close()

            env = dict(os.environ)
            env['ULTRON_REQUEUE_ROOT'] = str(root)
            cp = subprocess.run(
                [sys.executable, str(HELPER)],
                text=True, capture_output=True, check=False, env=env,
            )
            self.assertNotIn('missing required file', cp.stdout + cp.stderr)
            self.assertIn('contains no runs', cp.stdout + cp.stderr)

    def test_windows_requeue_launcher_prefers_stateful_known_install_and_env_handoff(self):
        text = (ROOT / 'ULTRON_REQUEUE_LATEST_SAFE_WINDOWS.bat').read_text(encoding='utf-8')
        self.assertIn(r'F:\Documents\Ultron\Ultron v v0.4\src', text)
        self.assertIn(r'data\commander_batch.json', text)
        self.assertIn(r'data\automation.sqlite3', text)
        self.assertIn(r'data\state.json', text)
        self.assertIn('ULTRON_REQUEUE_ROOT', text)
        self.assertNotIn('--root "%~dp0"', text)

    def test_active_cash_service_qa_limits_are_safe_to_requeue_before_approval(self):
        for pack_id in ('active_cash_white_label', 'active_cash_microservice'):
            with self.subTest(pack_id=pack_id), tempfile.TemporaryDirectory() as td:
                root = Path(td)
                data = root / 'data'
                data.mkdir(parents=True)
                (data / 'commander_batch.json').write_text(
                    json.dumps({'runs': [{'jobs': [{'job_id': 'job'}]}]}), encoding='utf-8'
                )
                (data / 'state.json').write_text(json.dumps({
                    'missions': [{
                        'id': 'm',
                        'status': 'FAILED',
                        'error': 'QA revision limit exceeded',
                        'steps': [{'agent_id': 'watchdog', 'status': 'COMPLETE'}],
                        'approval': {'status': 'NOT_REQUESTED'},
                        'external_action_approval': {'status': 'NOT_REQUESTED'},
                        'external_action_plan': None,
                        'external_action_receipts': [],
                    }]
                }), encoding='utf-8')

                con = sqlite3.connect(data / 'automation.sqlite3')
                con.execute(
                    '''CREATE TABLE jobs(
                        id TEXT PRIMARY KEY, pack_id TEXT, state TEXT, mission_id TEXT,
                        retry_count INTEGER, finished_at TEXT, started_at TEXT,
                        error TEXT, updated_at TEXT
                    )'''
                )
                con.execute(
                    "INSERT INTO jobs VALUES(?,?,?,?,?,?,?,?,?)",
                    ('job', pack_id, 'FAILED', 'm', 1, 'x', 'x', 'QA revision limit exceeded', 'x'),
                )
                con.commit()
                con.close()

                cp = subprocess.run(
                    [sys.executable, str(HELPER), '--root', str(root)],
                    text=True, capture_output=True, check=False,
                )
                self.assertEqual(cp.returncode, 0, cp.stdout + cp.stderr)
                self.assertIn('SAFE_JOBS_REQUEUED=1', cp.stdout)



if __name__ == '__main__':
    unittest.main()
