"""Read-only remote lifecycle recovery using real loopback HTTP and saved state."""
import copy
import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch

from engine.provider_lifecycle import observe_provider_event, pending_provider_runs
from engine.providers import SimulationProvider, StarNetProvider
from engine.runner import WorkflowEngine
from engine.state import StateStore
from tests import test_engine as engines
from tests import test_provider_queue_recovery as queues


KEY = 'fixture-key-for-status-reconciliation'


class StatusHandler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, code, body):
        raw = json.dumps(body).encode()
        self.send_response(code)
        self.send_header('Content-Length', str(len(raw)))
        self.end_headers()
        try:
            self.wfile.write(raw)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def do_POST(self):
        self.server.calls.append(('POST', self.path))
        if self.server.before_post:
            self.server.before_post()
        self.reply(202, {'run_id': 'fixture-run', 'status': 'started'})

    def do_GET(self):
        self.server.calls.append(('GET', self.path))
        if self.server.before_get:
            self.server.before_get()
        if self.path.endswith('/events'):
            self.reply(200, {})
            return
        if self.server.redirect:
            self.send_response(302)
            self.send_header('Location', '/redirect-target')
            self.send_header('Content-Length', '0')
            self.end_headers()
            return
        if self.headers.get('Authorization') != 'Bearer ' + KEY:
            self.reply(401, {'error': 'fixture authentication failure'})
            return
        body = self.server.payload
        self.reply(self.server.code, body(self.path) if callable(body) else body)


class ProviderReconciliationTests(unittest.TestCase):
    def setUp(self):
        self.fixture = engines.EngineTests(methodName='runTest')
        self.fixture.setUp()
        self.addCleanup(self.fixture.tearDown)
        self.server = ThreadingHTTPServer(('127.0.0.1', 0), StatusHandler)
        self.server.calls = []
        self.server.payload = {'run_id': 'fixture-run', 'status': 'completed',
            'output': '{"writes":[{"path":"output/forbidden.md","content":"unaccepted"}]}',
            'usage': {'prompt_tokens': 999, 'completion_tokens': 999}}
        self.server.code = 200
        self.server.redirect = False
        self.server.before_get = self.server.before_post = None
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self.close_server)
        with patch.dict('os.environ', {'STARNET_BASE_URL': 'http://127.0.0.1:' + str(self.server.server_port),
                'STARNET_API_KEY': KEY, 'STARNET_AGENT_ORACLE': 'ORACLE',
                'STARNET_ASYNC_RUNS': '1', 'STARNET_RETRY_INTERRUPTED': '0'}):
            self.provider = StarNetProvider()
        self.engine = self.fixture.engine
        self.engine.provider = self.provider
        self.mission = self.engine.create_mission('Fixture recovery', 'No live provider operations.', 'core_handoff', 'manual')
        self.mid = self.mission['id']
        identity = getattr(self.provider, 'reconciliation_identity', lambda: {'provider': 'baseline-missing'})()
        self.row = {'request_id': 'fixture-request', 'run_id': 'fixture-run',
            'session_id': 'fixture-session', 'model': 'ORACLE', 'transport': 'async_runs',
            'provider_identity': identity, 'status': 'STOP_REQUESTED', 'terminal_verified': False,
            'stop_outcome': 'response_received'}
        self.mission['provider_runs'] = {'fixture-request': copy.deepcopy(self.row)}
        self.fixture.store.save()

    def close_server(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(2)
        self.assertFalse(self.thread.is_alive())

    def reconcile(self):
        method = getattr(self.engine, 'reconcile_provider_runs', None)
        self.assertTrue(callable(method), 'engine lacks a read-only provider reconciliation bridge')
        return method(self.mid)

    def saved(self):
        return next(row for row in json.loads(self.fixture.store.path.read_text())['missions'] if row['id'] == self.mid)

    def test_terminal_get_is_durable_without_accepting_output_usage_or_restarting(self):
        before = copy.deepcopy(self.mission)
        metrics = copy.deepcopy(self.fixture.store.state['metrics'])
        with patch.object(self.provider, 'generate', side_effect=AssertionError('must not generate')), \
                patch.object(self.provider, '_stop_run', side_effect=AssertionError('must not stop')):
            report = self.reconcile()
        self.assertEqual(self.server.calls, [('GET', '/v1/runs/fixture-run')])
        self.assertEqual(report['results'][0]['outcome'], 'TERMINAL_OBSERVED')
        self.assertEqual(report['remaining_pending'], 0)
        saved = self.saved()
        self.assertEqual(saved['status'], before['status'])
        self.assertEqual(saved['tokens_used'], before['tokens_used'])
        self.assertEqual(self.fixture.store.state['metrics'], metrics)
        self.assertTrue(saved['provider_runs']['fixture-request']['terminal_verified'])
        self.assertTrue(saved['recovery_required'])
        self.assertTrue(saved['provider_recovery_review_required'])
        self.assertNotIn('unaccepted', json.dumps(saved))
        self.assertNotIn(KEY, json.dumps(saved))
        self.assertFalse((self.fixture.workspace.root(self.mid) / 'output/forbidden.md').exists())
        self.engine.start_auto(self.mid)
        self.assertEqual(self.engine._workers, {})

    def test_nonterminal_read_preserves_stop_facts_and_retry_fence(self):
        self.server.payload = {'run_id': 'fixture-run', 'status': 'running'}
        report = self.reconcile()
        self.assertEqual(report['results'][0]['outcome'], 'STILL_PENDING')
        row = self.saved()['provider_runs']['fixture-request']
        self.assertEqual(row['status'], 'STOP_REQUESTED')
        self.assertEqual(row['stop_outcome'], 'response_received')
        self.assertFalse(row['terminal_verified'])
        self.assertEqual(len(pending_provider_runs(self.mission)), 1)

    def test_missing_mismatched_and_conflicting_status_evidence_remains_pending(self):
        for response in ([], {'status': 'completed'}, {'run_id': 'wrong', 'status': 'completed'},
                {'run_id': 'fixture-run', 'status': 'unknown'},
                {'run_id': 'fixture-run', 'status': 'completed', 'starnet': {'status': 'running'}},
                {'run_id': 'fixture-run', 'status': 'completed', 'session_id': 'wrong'},
                {'run_id': 'fixture-run', 'status': 'completed', 'model': 'wrong'}):
            with self.subTest(response=response):
                self.server.payload = response
                self.assertEqual(self.reconcile()['results'][0]['outcome'], 'BLOCKED')
                self.assertFalse(self.saved()['provider_runs']['fixture-request']['terminal_verified'])

    def test_changed_credential_or_endpoint_and_missing_binding_make_no_get(self):
        for field, value in (('key', 'different-fixture-key'), ('base_url', 'http://127.0.0.1:1')):
            with self.subTest(field=field), patch.object(self.provider, field, value):
                self.assertEqual(self.reconcile()['results'][0]['outcome'], 'BLOCKED')
        self.mission['provider_runs']['fixture-request'].pop('provider_identity')
        self.assertEqual(self.reconcile()['results'][0]['outcome'], 'BLOCKED')
        self.assertEqual(self.server.calls, [])

    def test_unknown_creation_cannot_be_adopted_from_a_caller_supplied_run(self):
        self.mission['provider_runs']['fixture-request']['run_id'] = None
        self.assertEqual(self.reconcile()['results'][0]['outcome'], 'BLOCKED')
        self.assertEqual(self.server.calls, [])
        self.assertEqual(len(pending_provider_runs(self.mission)), 1)

    def test_sync_completion_ids_are_not_native_run_ids(self):
        self.mission['provider_runs']['fixture-request']['transport'] = 'chat_completions'
        self.assertEqual(self.reconcile()['results'][0]['outcome'], 'BLOCKED')
        self.assertEqual(self.server.calls, [])

    def test_legacy_run_without_saved_scope_stays_fenced(self):
        self.mission['provider_runs'] = {}
        self.mission['steps'] = [{'provider_events': [{'event': 'run.started', 'run_id': 'legacy'}]}]
        self.assertEqual(self.reconcile()['results'][0]['outcome'], 'BLOCKED')
        self.assertEqual(len(pending_provider_runs(self.mission)), 1)
        self.assertEqual(self.server.calls, [])

    def test_http_failure_never_proves_absence_and_does_not_save_response_body(self):
        for code in (401, 403, 404, 500):
            with self.subTest(code=code):
                self.server.code = code
                self.server.payload = {'error': 'fixture-private-error-body'}
                self.assertEqual(self.reconcile()['results'][0]['outcome'], 'BLOCKED')
                self.assertNotIn('fixture-private-error-body', json.dumps(self.saved()))
        self.assertEqual(len(pending_provider_runs(self.mission)), 1)
        self.assertTrue(all(method == 'GET' for method, path in self.server.calls))

    def test_status_redirect_is_not_followed_with_credentials(self):
        self.server.redirect = True
        self.assertEqual(self.reconcile()['results'][0]['outcome'], 'BLOCKED')
        self.assertEqual(self.server.calls, [('GET', '/v1/runs/fixture-run')])

    def test_oversized_status_body_remains_fenced(self):
        self.server.payload['output'] = 'x' * (1024 * 1024 + 1)
        self.assertEqual(self.reconcile()['results'][0]['outcome'], 'BLOCKED')
        self.assertEqual(len(pending_provider_runs(self.mission)), 1)

    def test_saved_terminal_is_not_read_again_or_downgraded(self):
        self.reconcile()
        self.server.calls.clear()
        self.server.payload = {'run_id': 'fixture-run', 'status': 'running'}
        self.assertEqual(self.reconcile()['results'], [])
        self.assertEqual(self.server.calls, [])
        self.assertTrue(self.saved()['provider_runs']['fixture-request']['terminal_verified'])

    def test_failed_state_save_does_not_open_memory_or_restart_retry_gates(self):
        with patch.object(self.fixture.store, 'save', side_effect=OSError('fixture state disk failure')):
            with self.assertRaisesRegex(OSError, 'state disk'):
                self.reconcile()
        self.assertEqual(len(pending_provider_runs(self.mission)), 1)
        self.assertFalse(self.saved()['provider_runs']['fixture-request']['terminal_verified'])
        self.assertEqual(self.reconcile()['remaining_pending'], 0)

    def test_changed_request_during_status_read_cannot_receive_old_proof(self):
        def change():
            with self.fixture.store.lock:
                self.mission['provider_runs']['fixture-request']['run_id'] = 'newer-run'
                self.fixture.store.save()
        self.server.before_get = change
        self.assertEqual(self.reconcile()['results'][0]['outcome'], 'STALE')
        self.assertEqual(self.saved()['provider_runs']['fixture-request']['run_id'], 'newer-run')
        self.assertEqual(len(pending_provider_runs(self.mission)), 1)

    def test_replaced_provider_during_read_cannot_receive_old_scope_proof(self):
        self.server.before_get = lambda: setattr(self.engine, 'provider', SimulationProvider())
        self.assertEqual(self.reconcile()['results'][0]['outcome'], 'STALE')
        self.assertEqual(len(pending_provider_runs(self.mission)), 1)

    def test_concurrent_check_is_refused_and_late_proof_does_not_resurrect_cancel(self):
        entered, release = threading.Event(), threading.Event()
        errors, reports = [], []
        def hold():
            entered.set()
            if not release.wait(3): raise AssertionError('fixture status release missing')
        self.server.before_get = hold
        def run():
            try: reports.append(self.reconcile())
            except Exception as exc: errors.append(exc)
        worker = threading.Thread(target=run)
        worker.start()
        try:
            self.assertTrue(entered.wait(2))
            with self.assertRaisesRegex(RuntimeError, 'already in progress'): self.reconcile()
            self.engine.cancel(self.mid)
        finally:
            release.set()
            worker.join(4)
        self.assertFalse(worker.is_alive())
        self.assertEqual(errors, [])
        self.assertEqual(reports[0]['remaining_pending'], 0)
        self.assertEqual(self.saved()['status'], 'CANCELLED')
        self.assertEqual(self.fixture.store.state['metrics']['completed'], 0)
        self.assertEqual(len(self.server.calls), 1)

    def test_active_work_is_not_disrupted_by_a_status_check(self):
        for patch_value in ({'step_in_progress': True}, {'active_agent': 'oracle'},
                {'external_execution': {'status': 'RUNNING'}}):
            with self.subTest(patch_value=patch_value), patch.dict(self.mission, patch_value):
                with self.assertRaisesRegex(RuntimeError, 'active work'): self.reconcile()
        self.assertEqual(self.server.calls, [])

    def test_batch_is_bounded_and_unchecked_requests_remain_pending(self):
        self.mission['provider_runs'] = {str(i): {**self.row, 'request_id': str(i), 'run_id': 'run-' + str(i)} for i in range(10)}
        self.server.payload = lambda path: {'run_id': path.rsplit('/', 1)[-1], 'status': 'completed'}
        report = self.reconcile()
        self.assertEqual(len(self.server.calls), 8)
        self.assertEqual(report['remaining_pending'], 2)
        self.assertEqual(len(report['results']), 8)

    def test_unresolvable_prefix_does_not_starve_a_later_known_run(self):
        self.mission['provider_runs'] = {'unknown-' + str(i): {**self.row,
            'request_id': 'unknown-' + str(i), 'run_id': None} for i in range(8)}
        self.mission['provider_runs']['fixture-request'] = copy.deepcopy(self.row)
        self.assertEqual(self.reconcile()['remaining_pending'], 9)
        report = self.reconcile()
        self.assertEqual(report['remaining_pending'], 8)
        self.assertTrue(self.saved()['provider_runs']['fixture-request']['terminal_verified'])
        self.assertEqual(self.server.calls, [('GET', '/v1/runs/fixture-run')])

    def test_new_generation_scope_is_on_disk_before_run_creation(self):
        self.mission['provider_runs'] = {}
        snapshots = []
        self.server.before_post = lambda: snapshots.append(self.saved())
        self.server.payload = {'run_id': 'fixture-run', 'status': 'refused'}
        self.engine.step(self.mid)
        self.assertEqual(len(snapshots), 1)
        rows = list(snapshots[0]['provider_runs'].values())
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['status'], 'CREATING')
        self.assertIn('provider_identity', rows[0])
        self.assertEqual(rows[0]['provider_identity'], self.row['provider_identity'])
        self.assertEqual(rows[0]['model'], 'ORACLE')
        self.assertNotIn(KEY, json.dumps(snapshots))

    def test_read_only_terminal_does_not_enable_real_sqlite_queue_replay(self):
        fixture = queues.ProviderQueueRecoveryTests(methodName='runTest')
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        job, mission = fixture.failed_job(ledger={'fixture-request': copy.deepcopy(self.row)})
        previous_store, previous_mid = self.engine.store, self.mid
        self.engine.store, self.mid = fixture.fixture.store, mission['id']
        try: self.reconcile()
        finally: self.engine.store, self.mid = previous_store, previous_mid
        fixture.fixture.q.tick()
        self.assertEqual(fixture.fixture.q.get_job(job['id'])['retry_count'], 0)
        self.assertEqual(fixture.fixture.q.get_job(job['id'])['mission_id'], mission['id'])
        queue, engine = fixture.rebuild()
        queue.tick()
        self.assertEqual(queue.get_job(job['id'])['state'], 'FAILED')
        self.assertEqual(engine.created, 0)

    def test_reconstructed_engine_keeps_terminal_proof_and_manual_review_hold(self):
        self.reconcile()
        restored = StateStore(self.fixture.store.path, engines.default_state)
        engine = WorkflowEngine(restored, self.fixture.workflows, self.fixture.permissions,
            self.fixture.artifacts, self.fixture.workspace, self.provider, 'starnet')
        saved = engine._mission(self.mid)
        self.assertFalse(pending_provider_runs(saved))
        self.assertTrue(saved['recovery_required'])
        self.assertTrue(saved['provider_recovery_review_required'])
        engine.start_auto(self.mid)
        self.assertEqual(engine._workers, {})

    def test_foreign_terminal_cannot_replace_a_known_run_identity(self):
        observe_provider_event(self.mission, {}, {'event': 'run.completed',
            'request_id': 'fixture-request', 'run_id': 'different-run'})
        self.assertEqual(len(pending_provider_runs(self.mission)), 1)
        self.assertEqual(self.mission['provider_runs']['fixture-request']['run_id'], 'fixture-run')
        observe_provider_event(self.mission, {}, {'event': 'run.completed', 'run_id': 'fixture-run'})
        self.assertEqual(pending_provider_runs(self.mission), [])

    def test_explicit_manual_step_can_continue_after_status_review(self):
        self.reconcile()
        self.engine.provider = SimulationProvider()
        self.engine.step(self.mid)
        self.assertFalse(self.saved()['provider_recovery_review_required'])
        self.assertFalse(self.saved()['recovery_required'])
        self.assertEqual(self.saved()['steps'][-1]['status'], 'COMPLETE')

    def test_explicit_resume_is_distinct_from_status_reconciliation(self):
        self.reconcile()
        with patch.object(self.engine, 'start_auto') as start:
            self.engine.resume(self.mid)
        start.assert_called_once_with(self.mid)
        self.assertFalse(self.saved()['provider_recovery_review_required'])

    def test_status_read_cannot_bypass_an_existing_approval_gate(self):
        self.mission['status'] = 'AWAITING_APPROVAL'
        approval = copy.deepcopy(self.mission['approval'])
        self.reconcile()
        with self.assertRaisesRegex(RuntimeError, 'Commander approval'): self.engine.resume(self.mid)
        self.assertEqual(self.saved()['status'], 'AWAITING_APPROVAL')
        self.assertEqual(self.saved()['approval'], approval)
        self.assertTrue(self.saved()['provider_recovery_review_required'])

    def test_unsupported_provider_keeps_original_uncertainty(self):
        self.engine.provider = SimulationProvider()
        self.assertEqual(self.reconcile()['results'][0]['outcome'], 'BLOCKED')
        self.assertEqual(self.server.calls, [])
        self.assertEqual(len(pending_provider_runs(self.mission)), 1)

    def test_scope_change_during_get_is_refused(self):
        self.server.before_get = lambda: setattr(self.provider, 'key', 'rotated-fixture-key')
        self.assertEqual(self.reconcile()['results'][0]['outcome'], 'BLOCKED')
        self.assertEqual(len(pending_provider_runs(self.mission)), 1)

    def test_deadline_is_checked_while_reading_status_bytes(self):
        with patch('engine.providers.time.monotonic', side_effect=[0, 4]):
            self.assertEqual(self.reconcile()['results'][0]['outcome'], 'BLOCKED')
        self.assertEqual(len(pending_provider_runs(self.mission)), 1)

    def test_engine_rejects_adapter_proof_with_wrong_identity_or_terminal_type(self):
        good = {'run_id': 'fixture-run', 'provider_identity': self.row['provider_identity'],
                'source': 'authenticated_run_status', 'status': 'completed', 'terminal_verified': True}
        for change in ({'run_id': 'wrong'}, {'provider_identity': {}}, {'source': 'agent_claim'},
                {'terminal_verified': 'true'}, {'status': 'running'}):
            with self.subTest(change=change), patch.object(self.provider, 'reconcile_run', return_value={**good, **change}, create=True):
                self.assertEqual(self.reconcile()['results'][0]['outcome'], 'BLOCKED')
                self.assertEqual(len(pending_provider_runs(self.mission)), 1)


if __name__ == '__main__':
    unittest.main()
