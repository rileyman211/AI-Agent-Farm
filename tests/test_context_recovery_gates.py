"""Real queue/supervisor fixtures keep context refusals out of automatic recovery."""
from contextlib import closing
import json
import os
from pathlib import Path
import unittest
from unittest.mock import patch

from engine.agent_supervisor import AgentSupervisor
from engine.packs import WorkflowPackRegistry
from engine.providers import OllamaProvider, SimulationProvider
from engine.queueing import AutomationQueue
from tests import test_engine


DEFAULTS = {'OLLAMA_NUM_CTX': '8192', 'OLLAMA_NUM_PREDICT': '4096',
            'OLLAMA_MIN_OUTPUT_RESERVE': '1024', 'OLLAMA_CONTEXT_OVERHEAD': '256'}
MARKER = 'CONTEXT_ADMISSION_BLOCKED: required prompt exceeds unchanged local allowance'


class ContextRecoveryGateTests(unittest.TestCase):
    def fixture(self):
        case = test_engine.EngineTests('runTest')
        case.setUp()
        self.addCleanup(case.tearDown)
        case.engine.provider = OllamaProvider()
        packs = WorkflowPackRegistry(test_engine.ROOT / 'config/workflow_packs.json')
        queue = AutomationQueue(case.base / 'data/automation.sqlite3', packs, case.engine, case.store)
        self.addCleanup(queue.stop)
        return case, queue

    def failed_jobs(self, case, queue, count=2):
        with patch.dict(os.environ, DEFAULTS), patch('engine.providers.urlopen') as http, patch.object(case.engine.provider, 'generate') as generate:
            jobs = [queue.enqueue('service_demand_monitor', {}, [], idempotency_key=f'context-{n}') for n in range(count)]
            for _ in range(count + 1): queue.tick()
            http.assert_not_called()
            generate.assert_not_called()
        for job in jobs:
            self.assertEqual(queue.get_job(job['id'])['state'], 'FAILED')
            self.assertIsNone(queue.get_job(job['id'])['mission_id'])
        self.assertEqual(case.store.state['missions'], [])
        return jobs

    def supervisor(self, case, queue, fingerprint='loaded-a'):
        supervisor = AgentSupervisor(case.base / 'data/supervisor.sqlite3', queue, case.store,
                                     loaded_source_fingerprint=fingerprint)
        supervisor._code_fingerprint = lambda: fingerprint
        return supervisor

    def schedules(self, queue):
        affected = queue.add_schedule('Context fixture', 'service_demand_monitor', {}, interval_minutes=60)
        unrelated = queue.add_schedule('Other lane', 'price_marketing_scout', {}, interval_minutes=60)
        paused = queue.add_schedule('User-paused lane', 'service_demand_monitor', {}, interval_minutes=60, enabled=False)
        return affected, unrelated, paused

    def legacy(self, case, queue, jobs):
        # Reproduce the old classification using the actual current queue,
        # supervisor DB and hold transaction, with only its marker recognition
        # disabled. No old runtime, worker or model is started.
        supervisor = self.supervisor(case, queue)
        with patch('engine.agent_supervisor.is_context_admission_failure', return_value=False), patch.object(queue, '_failure_kind', return_value='OTHER'):
            supervisor.reconcile()
        row = supervisor.snapshot()['quarantines'][0]
        # The final SQL guard also protects old observations; restore precisely
        # the persisted legacy classification to exercise an upgrade read.
        old_signature = supervisor._failure_signature(row['pack_id'], 'OTHER', row['reason'])
        with closing(supervisor._connect()) as con, con:
            con.execute("""UPDATE quarantines SET failure_signature=?,state='ACTIVE',
                        failure_kind='OTHER',disposition='REVIEW' WHERE failure_signature=?""",
                        (old_signature, row['failure_signature']))
            con.execute("""UPDATE observations SET failure_signature=?,failure_kind='OTHER',disposition='REVIEW'
                        WHERE failure_signature=?""", (old_signature, row['failure_signature']))
            con.execute('UPDATE quarantine_schedules SET failure_signature=? WHERE failure_signature=?',
                        (old_signature, row['failure_signature']))
        with closing(queue._connect()) as con, con:
            con.execute('UPDATE schedule_quarantine_holds SET hold_id=? WHERE hold_id=?',
                        (old_signature, row['failure_signature']))
        row = supervisor.snapshot()['quarantines'][0]
        self.assertEqual(row['state'], 'ACTIVE')
        return row

    def resolve_legacy(self, supervisor, legacy, jobs, *, baseline=None):
        if baseline is None:
            baseline = {'fingerprint': legacy['code_fingerprint'],
                        'job_ids': [job['id'] for job in jobs], 'invalidated_by_job_ids': []}
        with closing(supervisor._connect()) as con, con:
            con.execute("""UPDATE quarantines SET state='RESOLVED',resolved_failure_count=?,
                        canary_baseline_json=? WHERE failure_signature=?""",
                        (len(jobs), json.dumps(baseline), legacy['failure_signature']))

    def test_actual_preflight_refusal_is_visible_as_context_gate_without_agent_failure_quarantine(self):
        case, queue = self.fixture()
        jobs = self.failed_jobs(case, queue, count=1)
        job = queue.get_job(jobs[0]['id'])
        self.assertEqual(job['failure_kind'], 'CONTEXT')
        self.assertEqual(job['recovery_state'], 'CONTEXT_BLOCKED')
        supervisor = self.supervisor(case, queue)
        supervisor.reconcile()
        snapshot = supervisor.snapshot()
        self.assertEqual(snapshot['next_action']['class'], 'CONTEXT_GATE')
        self.assertEqual(snapshot['recent_failures'][0]['disposition'], 'CONTEXT_GATE')
        self.assertEqual(snapshot['active_quarantines'], [])
        self.assertEqual(snapshot['recoveries'], [])
        self.assertIn('No automatic retry/canary', snapshot['next_action']['instruction'])

    def test_repeated_refusals_hold_only_matching_schedules_and_do_not_retry_after_source_change_or_restart(self):
        case, queue = self.fixture()
        affected, unrelated, paused = self.schedules(queue)
        jobs = self.failed_jobs(case, queue)
        for fingerprint in ('loaded-a', 'loaded-b', 'loaded-c'):
            supervisor = self.supervisor(case, queue, fingerprint)
            with patch.object(queue, 'enqueue', wraps=queue.enqueue) as enqueue:
                supervisor.reconcile(); supervisor.reconcile()
                enqueue.assert_not_called()
            snapshot = supervisor.snapshot()
            self.assertEqual(snapshot['next_action']['class'], 'CONTEXT_GATE')
            self.assertEqual(snapshot['active_quarantines'], [])
            self.assertEqual(len(snapshot['context_holds']), 1)
            self.assertEqual(snapshot['context_holds'][0]['state'], 'CONTEXT_BLOCKED')
            self.assertFalse(queue.get_schedule(affected['id'])['enabled'])
            self.assertTrue(queue.get_schedule(unrelated['id'])['enabled'])
            self.assertFalse(queue.get_schedule(paused['id'])['enabled'])
            self.assertEqual(len(queue.snapshot()['jobs']), 2)
            self.assertEqual(snapshot['recoveries'], [])
            packets = list(supervisor.remediation_dir.glob('*.json'))
            self.assertEqual(len(packets), 1)
            self.assertFalse(json.loads(packets[0].read_text())['automatic_canary_eligible'])
        self.assertTrue(all(queue.get_job(job['id'])['retry_count'] == 0 for job in jobs))

    def test_context_marker_overrides_transient_and_numeric_auth_keywords_but_not_ordinary_context_prose(self):
        for suffix in (' timed out', ' 14030 bytes', ' connection reset', ' invalid action json', ' token budget'):
            error = MARKER + suffix
            self.assertFalse(AutomationQueue._retryable_transient_error(error))
            self.assertEqual(AutomationQueue._failure_kind(error), 'CONTEXT')
            job = {'pack_id': 'active_cash_buyer_scout', 'error': error, 'failure_kind': 'PROVIDER_CONNECTIVITY', 'retry_count': 99}
            self.assertEqual(AgentSupervisor._classify(job, None, 1)['disposition'], 'CONTEXT_GATE')
        self.assertTrue(AutomationQueue._retryable_transient_error('provider context request timed out'))
        self.assertEqual(AutomationQueue._failure_kind('provider context request timed out'), 'PROVIDER_CONNECTIVITY')
        self.assertEqual(AutomationQueue._failure_kind('HTTP 403 unauthorized'), 'AUTH')

    def test_real_queue_retry_does_not_replay_context_error_with_transient_words_after_restart(self):
        case, queue = self.fixture()
        jobs = self.failed_jobs(case, queue, count=1)
        with closing(queue._connect()) as con, con:
            con.execute('UPDATE jobs SET error=?,retry_count=1 WHERE id=?', (MARKER + ' timed out', jobs[0]['id']))
        queue.stop()
        restarted = AutomationQueue(queue.path, queue.packs, case.engine, case.store)
        self.addCleanup(restarted.stop)
        with patch.object(case.engine, 'create_mission') as create:
            restarted.tick()
            create.assert_not_called()
        job = restarted.get_job(jobs[0]['id'])
        self.assertEqual(job['state'], 'FAILED')
        self.assertEqual(job['retry_count'], 1)
        self.assertEqual(job['recovery_state'], 'CONTEXT_BLOCKED')

    def test_legacy_active_context_hold_is_reclassified_without_duplicate_owner_or_source_canary(self):
        case, queue = self.fixture()
        affected, unrelated, paused = self.schedules(queue)
        jobs = self.failed_jobs(case, queue)
        legacy = self.legacy(case, queue, jobs)
        before_holds = queue.snapshot()['schedule_holds']
        supervisor = self.supervisor(case, queue, 'loaded-b')
        with patch.object(queue, 'enqueue', wraps=queue.enqueue) as enqueue:
            supervisor.reconcile(); supervisor.reconcile()
            enqueue.assert_not_called()
        snapshot = supervisor.snapshot()
        self.assertEqual(len(snapshot['quarantines']), 1)
        row = snapshot['context_holds'][0]
        self.assertEqual(row['failure_signature'], legacy['failure_signature'])
        self.assertEqual(row['state'], 'CONTEXT_BLOCKED')
        self.assertEqual(queue.snapshot()['schedule_holds'], before_holds)
        self.assertFalse(queue.get_schedule(affected['id'])['enabled'])
        self.assertTrue(queue.get_schedule(unrelated['id'])['enabled'])
        self.assertFalse(queue.get_schedule(paused['id'])['enabled'])

    def test_legacy_running_canary_identity_and_job_survive_without_schedule_release(self):
        case, queue = self.fixture()
        affected, unrelated, paused = self.schedules(queue)
        jobs = self.failed_jobs(case, queue)
        legacy = self.legacy(case, queue, jobs)
        canary = queue.enqueue('service_demand_monitor', {}, [], idempotency_key='legacy-canary-inflight')
        provider = case.engine.provider
        case.engine.provider = SimulationProvider()
        mission = case.engine.create_mission('Synthetic in-flight canary', 'No model or worker is started.',
                                             'service_demand_monitor', 'manual')
        case.engine.provider = provider
        mission['status'] = 'RUNNING'
        with closing(queue._connect()) as con, con:
            con.execute("UPDATE jobs SET state='RUNNING',mission_id=? WHERE id=?", (mission['id'], canary['id']))
        supervisor = self.supervisor(case, queue, 'loaded-b')
        with closing(supervisor._connect()) as con, con:
            con.execute("UPDATE quarantines SET state='CANARY_RUNNING',canary_job_id=? WHERE failure_signature=?", (canary['id'], legacy['failure_signature']))
        # Only supervisor reconciliation: do not ask the queue to dispatch,
        # cancel or reconcile an existing worker's job in this observation.
        with patch.object(queue, 'snapshot', return_value={'jobs':[queue.get_job(j['id']) for j in jobs], 'schedules':queue.snapshot()['schedules'], 'transient_retries':1}), patch.object(queue, 'enqueue') as enqueue, patch.object(queue, 'release_schedule_hold') as release:
            supervisor.reconcile()
            enqueue.assert_not_called(); release.assert_not_called()
        row = supervisor.snapshot()['context_holds'][0]
        self.assertEqual(row['canary_job_id'], canary['id'])
        self.assertEqual(queue.get_job(canary['id'])['state'], 'RUNNING')
        self.assertFalse(queue.get_schedule(affected['id'])['enabled'])

    def test_legacy_hold_outside_job_window_is_migrated_from_durable_reason(self):
        case, queue = self.fixture()
        jobs = self.failed_jobs(case, queue)
        legacy = self.legacy(case, queue, jobs)
        supervisor = self.supervisor(case, queue, 'loaded-b')
        with patch.object(queue, 'snapshot', return_value={'jobs':[], 'schedules':[], 'transient_retries':1}), patch.object(queue, 'enqueue') as enqueue:
            supervisor.reconcile()
            enqueue.assert_not_called()
            snapshot = supervisor.snapshot()
        self.assertEqual(snapshot['context_holds'][0]['failure_signature'], legacy['failure_signature'])
        self.assertEqual(snapshot['next_action']['class'], 'CONTEXT_GATE')

    def test_reclassification_preserves_resolved_legacy_history_until_a_new_distinct_refusal(self):
        case, queue = self.fixture()
        affected, unrelated, paused = self.schedules(queue)
        jobs = self.failed_jobs(case, queue)
        legacy = self.legacy(case, queue, jobs)
        supervisor = self.supervisor(case, queue, 'loaded-b')
        self.resolve_legacy(supervisor, legacy, jobs)
        queue.release_schedule_hold(legacy['failure_signature'])
        supervisor.reconcile()
        snapshot = supervisor.snapshot()
        self.assertEqual(snapshot['context_holds'], [])
        self.assertEqual(snapshot['context_blocks'], [])
        self.assertTrue(queue.get_schedule(affected['id'])['enabled'])
        with patch.dict(os.environ, DEFAULTS), patch.object(case.engine.provider, 'generate') as gen, patch('engine.providers.urlopen') as http:
            queue.enqueue('service_demand_monitor', {}, [], idempotency_key='new-distinct-context-refusal')
            queue.tick()
            gen.assert_not_called();http.assert_not_called()
        supervisor.reconcile()
        self.assertEqual(len(supervisor.snapshot()['context_holds']), 1)
        self.assertFalse(queue.get_schedule(affected['id'])['enabled'])
        self.assertFalse(queue.get_schedule(paused['id'])['enabled'])

    def test_new_context_identities_are_not_hidden_by_legacy_resolved_counts_outside_job_window(self):
        case, queue = self.fixture()
        affected, unrelated, paused = self.schedules(queue)
        old = self.failed_jobs(case, queue)
        legacy = self.legacy(case, queue, old)
        supervisor = self.supervisor(case, queue, 'loaded-b')
        self.resolve_legacy(supervisor, legacy, old)
        queue.release_schedule_hold(legacy['failure_signature'])
        with patch.dict(os.environ, DEFAULTS), patch.object(case.engine.provider, 'generate') as gen, patch('engine.providers.urlopen') as http:
            fresh = [queue.enqueue('service_demand_monitor', {}, [], idempotency_key=f'fresh-context-{n}') for n in range(2)]
            queue.tick(); queue.tick()
            gen.assert_not_called(); http.assert_not_called()
        limited = {'jobs': [queue.get_job(job['id']) for job in fresh],
                   'schedules': queue.snapshot()['schedules'], 'transient_retries': 1}
        with patch.object(queue, 'snapshot', return_value=limited), patch.object(queue, 'enqueue') as enqueue:
            supervisor.reconcile()
            snapshot = supervisor.snapshot()
            enqueue.assert_not_called()
        self.assertEqual(snapshot['context_block_count'], 2)
        self.assertEqual({row['job_id'] for row in snapshot['context_blocks']}, {job['id'] for job in fresh})
        self.assertEqual(snapshot['context_hold_count'], 1)
        self.assertEqual(snapshot['next_action']['class'], 'CONTEXT_GATE')
        self.assertFalse(queue.get_schedule(affected['id'])['enabled'])
        self.assertTrue(queue.get_schedule(unrelated['id'])['enabled'])

    def test_durable_context_gate_cannot_disappear_under_quarantine_and_observation_display_limits(self):
        case, queue = self.fixture()
        affected, unrelated, paused = self.schedules(queue)
        self.failed_jobs(case, queue)
        supervisor = self.supervisor(case, queue)
        supervisor.reconcile()
        with closing(supervisor._connect()) as con, con:
            con.executemany("""INSERT INTO quarantines(failure_signature,pack_id,state,code_fingerprint,updated_at)
                            VALUES(?, 'other-pack','RESOLVED','noise','2099-01-01')""",
                            [(f'newer-history-{n}',) for n in range(51)])
            con.executemany("""INSERT INTO observations(job_id,pack_id,job_state,last_seen)
                            VALUES(?, 'other-pack','COMPLETE','2099-01-01')""",
                            [(f'newer-observation-{n}',) for n in range(81)])
        snapshot = supervisor.snapshot()
        self.assertEqual(len(snapshot['recent_failures']), 80)
        self.assertTrue(all(row['job_state'] == 'COMPLETE' for row in snapshot['recent_failures']))
        self.assertEqual(len(snapshot['quarantines']), 50)
        self.assertTrue(all(row['state'] == 'RESOLVED' for row in snapshot['quarantines']))
        self.assertEqual(snapshot['context_counts_scope'], 'all_durable_rows')
        self.assertEqual(snapshot['context_hold_count'], 1)
        self.assertEqual(snapshot['context_block_count'], 2)
        self.assertEqual(len(snapshot['context_holds']), 1)
        self.assertEqual(len(snapshot['context_blocks']), 2)
        self.assertEqual(snapshot['next_action']['class'], 'CONTEXT_GATE')
        self.assertFalse(queue.get_schedule(affected['id'])['enabled'])

    def test_legacy_count_without_valid_persisted_identity_proof_does_not_certify_resolution(self):
        for bad in ({}, {'fingerprint':'wrong','job_ids':['old'],'invalidated_by_job_ids':[]},
                    {'fingerprint':'loaded-a','job_ids':['old'],'invalidated_by_job_ids':['new']}):
            with self.subTest(baseline=bad):
                case, queue = self.fixture()
                affected, unrelated, paused = self.schedules(queue)
                jobs = self.failed_jobs(case, queue)
                legacy = self.legacy(case, queue, jobs)
                supervisor = self.supervisor(case, queue, 'loaded-b')
                self.resolve_legacy(supervisor, legacy, jobs, baseline=bad)
                queue.release_schedule_hold(legacy['failure_signature'])
                with patch.object(queue, 'enqueue') as enqueue:
                    supervisor.reconcile()
                    enqueue.assert_not_called()
                snapshot = supervisor.snapshot()
                self.assertEqual(snapshot['context_hold_count'], 1)
                self.assertEqual(snapshot['context_block_count'], 2)
                self.assertEqual(snapshot['next_action']['class'], 'CONTEXT_GATE')
                self.assertFalse(queue.get_schedule(affected['id'])['enabled'])


if __name__ == '__main__':
    unittest.main()
