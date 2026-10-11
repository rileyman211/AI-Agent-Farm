"""Regression: orphaned scheduled missions must not block hourly first-cash jobs."""
import sqlite3
import sys
import unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from engine.queueing import AutomationQueue

class OrphanedScheduleRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.db=sqlite3.connect(':memory:')
        self.db.row_factory=sqlite3.Row
        self.db.execute('CREATE TABLE jobs (id TEXT PRIMARY KEY,state TEXT,finished_at TEXT,error TEXT,updated_at TEXT)')
        self.engine=object.__new__(AutomationQueue)

    def tearDown(self):self.db.close()

    def check_state(self, initial, exists, expected):
        key='job_'+initial
        self.db.execute("INSERT INTO jobs (id,state) VALUES (?,?)",(key,initial))
        self.engine._mission=lambda ident: {'id':'mission_exists','status':'PAUSED'} if exists else None
        row={'id':key,'state':initial,'mission_id':'missing' if not exists else 'mission_exists'}
        self.engine._reconcile_row(self.db,row)
        output=self.db.execute('SELECT * FROM jobs WHERE id=?',(key,)).fetchone()
        self.assertEqual(output['state'],expected)
        if exists:
            self.assertIsNone(output['finished_at'])
            self.assertIsNone(output['error'])
        else:
            self.assertTrue(output['finished_at'])
            self.assertEqual(output['error'],'Mission record unavailable after restart')

    def test_orphaned_open_jobs_become_terminal(self):
        for state in ('RUNNING','WAITING_HUMAN','PAUSED','STARTING'):
            with self.subTest(state=state):self.check_state(state,False,'FAILED')

    def test_legitimate_paused_mission_is_preserved(self):
        self.check_state('PAUSED',True,'PAUSED')

if __name__=='__main__': unittest.main(verbosity=2)
