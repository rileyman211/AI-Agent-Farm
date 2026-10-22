"""Real SQLite retry gates for unresolved remote provider operations."""
import unittest

from engine.queueing import AutomationQueue
from engine.state import StateStore
from tests import test_automation as fixtures


class ProviderQueueRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.fixture = fixtures.AutomationTests(methodName='runTest')
        self.fixture.setUp()
        self.addCleanup(self.fixture.tearDown)

    def failed_job(self, *, ledger=None, legacy_events=None):
        fixture = self.fixture
        job = fixture.q.enqueue('verified_production', {'subject': 'Fixture', 'instructions': 'No provider calls.'})
        fixture.q.tick()
        current = fixture.q.get_job(job['id'])
        mission = next(row for row in fixture.store.state['missions'] if row['id'] == current['mission_id'])
        mission.update(status='FAILED', error='fixture StarNet run timed out',
                       provider_runs=ledger or {}, steps=[{'agent_id': 'oracle', 'provider_events': legacy_events or []}])
        fixture.store.save()
        return job, mission

    def rebuild(self):
        fixture = self.fixture
        fixture.q.stop()
        store = StateStore(fixture.store.path, fixtures.default_state)
        engine = fixtures.FakeEngine(store)
        queue = AutomationQueue(fixture.base / 'automation.sqlite3', fixture.packs, engine, store,
                                max_concurrency=1, tick_seconds=.05)
        self.addCleanup(queue.stop)
        return queue, engine

    def test_unknown_run_creation_is_not_retried_during_tick_or_restart(self):
        job, mission = self.failed_job(ledger={'fixture': {
            'request_id': 'fixture', 'run_id': None, 'status': 'CREATING', 'terminal_verified': False}})
        self.fixture.q.tick()
        row = self.fixture.q.get_job(job['id'])
        self.assertEqual(row['state'], 'FAILED')
        self.assertEqual(row['mission_id'], mission['id'])
        self.assertEqual(row['retry_count'], 0)
        queue, engine = self.rebuild()
        queue.tick()
        self.assertEqual(queue.get_job(job['id'])['state'], 'FAILED')
        self.assertEqual(engine.created, 0)

    def test_stop_response_without_terminal_event_does_not_allow_retry(self):
        job, mission = self.failed_job(ledger={'fixture': {
            'request_id': 'fixture', 'run_id': 'fixture-run', 'status': 'STOP_REQUESTED',
            'stop_outcome': 'response_received', 'terminal_verified': False}})
        queue, engine = self.rebuild()
        queue.tick()
        self.assertEqual(queue.get_job(job['id'])['state'], 'FAILED')
        self.assertEqual(engine.created, 0)

    def test_legacy_known_run_without_terminal_evidence_is_fenced_after_restart(self):
        job, mission = self.failed_job(legacy_events=[
            {'event': 'ultron.provider.run_created', 'run_id': 'legacy-run'},
            {'event': 'tool.completed', 'run_id': 'legacy-run'}])
        queue, engine = self.rebuild()
        queue.tick()
        self.assertEqual(queue.get_job(job['id'])['state'], 'FAILED')
        self.assertEqual(engine.created, 0)

    def test_verified_remote_terminal_preserves_existing_bounded_transient_recovery(self):
        job, mission = self.failed_job(ledger={'fixture': {
            'request_id': 'fixture', 'run_id': 'fixture-run', 'status': 'run.interrupted', 'terminal_verified': True}})
        self.fixture.q.tick()
        row = self.fixture.q.get_job(job['id'])
        self.assertEqual(row['retry_count'], 1)
        self.assertNotEqual(row['mission_id'], mission['id'])
        self.assertEqual(self.fixture.engine.created, 2)


if __name__ == '__main__':
    unittest.main()
