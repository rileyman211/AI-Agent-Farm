"""Queue totals must not hide work outside the displayed history window."""
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from engine.packs import WorkflowPackRegistry
from engine.queueing import AutomationQueue
from engine.state import StateStore
from tests.test_automation import FakeEngine, ROOT, default_state


class AutomationSnapshotTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        base = Path(self.temporary.name)
        self.store = StateStore(base / 'state.json', default_state)
        self.queue = AutomationQueue(
            base / 'automation.sqlite3',
            WorkflowPackRegistry(ROOT / 'config/workflow_packs.json'),
            FakeEngine(self.store), self.store,
        )
        self.addCleanup(self.queue.stop)

    def seed_history(self):
        active = self.queue.enqueue('verified_production',
                                    {'subject': 'Old work', 'instructions': 'Still running.'})
        self.queue.tick()
        with self.queue._connect() as connection:
            connection.execute("UPDATE jobs SET created_at='2000-01-01' WHERE id=?", (active['id'],))
            connection.executemany(
                """INSERT INTO jobs(id,pack_id,params_json,inputs_json,state,created_at,updated_at)
                   VALUES(?,'verified_production','{}','[]',?,'2026-01-01','2026-01-01')""",
                [(f'history-{i}', 'COMPLETE') for i in range(105)]
                + [('queued-old', 'QUEUED'), ('held-old', 'WAITING_HUMAN'), ('future-state', 'REVIEW_REQUIRED')],
            )
            connection.execute("UPDATE jobs SET created_at='2000-01-01' WHERE id IN ('queued-old','held-old','future-state')")
        # Keep the held job linked to an actual held mission through reconciliation.
        with self.store.lock:
            self.store.state['missions'].append({'id': 'held-mission', 'status': 'AWAITING_APPROVAL'})
            self.store.save()
        with self.queue._connect() as connection:
            connection.execute("UPDATE jobs SET mission_id='held-mission' WHERE id='held-old'")
        return active['id']

    def test_old_active_queued_and_held_jobs_remain_counted_outside_history(self):
        active_id = self.seed_history()
        expected = {'RUNNING': 1, 'QUEUED': 1, 'WAITING_HUMAN': 1,
                    'COMPLETE': 105, 'REVIEW_REQUIRED': 1}
        for limit in (0, 1, 100, 200):
            with self.subTest(limit=limit):
                snapshot = self.queue.snapshot(job_limit=limit)
                self.assertEqual(snapshot['counts'], expected)
                self.assertEqual(len(snapshot['jobs']), min(limit, 109))
                self.assertEqual(snapshot['job_total'], 109)
                self.assertEqual(snapshot['counts_scope'], 'all_jobs')
                self.assertEqual(snapshot['jobs_truncated'], limit < 109)
                if 0 < limit <= 100:
                    self.assertNotIn(active_id, [job['id'] for job in snapshot['jobs']])

    def test_empty_queue_totals_are_explicit(self):
        snapshot = self.queue.snapshot()
        self.assertEqual(snapshot['counts'], {})
        self.assertEqual(snapshot['job_total'], 0)
        self.assertEqual(snapshot['counts_scope'], 'all_jobs')
        self.assertFalse(snapshot['jobs_truncated'])

    def test_counts_follow_reconciled_mission_even_when_job_details_are_omitted(self):
        self.seed_history()
        with self.store.lock:
            self.store.state['missions'][0]['status'] = 'COMPLETE'
            self.store.save()
        snapshot = self.queue.snapshot(job_limit=0)
        self.assertEqual(snapshot['jobs'], [])
        self.assertEqual(snapshot['counts'].get('RUNNING', 0), 0)
        self.assertEqual(snapshot['counts']['COMPLETE'], 106)

    def test_concurrent_commit_does_not_mix_old_job_details_with_new_totals(self):
        job = self.queue.enqueue('verified_production',
                                 {'subject': 'Concurrent', 'instructions': 'Observe consistently.'})
        original_job = self.queue._job
        committed = False

        def export_with_concurrent_completion(row):
            nonlocal committed
            if not committed:
                with closing(sqlite3.connect(self.queue.path, timeout=2)) as writer:
                    with writer:
                        writer.execute("UPDATE jobs SET state='COMPLETE' WHERE id=?", (job['id'],))
                committed = True
            return original_job(row)

        with patch.object(self.queue, '_job', side_effect=export_with_concurrent_completion):
            snapshot = self.queue.snapshot()
        self.assertTrue(committed)
        self.assertEqual(snapshot['jobs'][0]['state'], 'QUEUED')
        self.assertEqual(snapshot['counts'], {'QUEUED': 1})
        fresh = self.queue.snapshot()
        self.assertEqual(fresh['jobs'][0]['state'], 'COMPLETE')
        self.assertEqual(fresh['counts'], {'COMPLETE': 1})


if __name__ == '__main__':
    unittest.main()
