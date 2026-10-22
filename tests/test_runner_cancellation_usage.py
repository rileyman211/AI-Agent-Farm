"""Actual-engine stop boundaries and durable observed-usage acceptance."""
import json
import threading
import unittest
from unittest.mock import Mock, patch

from engine.providers import BaseProvider, ProviderResult, ProviderResultRejected, SimulationProvider
from engine.runner import WorkflowEngine
from engine.state import StateStore
from tests import test_engine as fixtures


class ScriptedProvider(BaseProvider):
    name = 'simulation'
    model = 'FIXTURE'

    def __init__(self, replies):
        self.replies = replies
        self.calls = 0

    def generate(self, prompt, *, context=None):
        index = self.calls
        self.calls += 1
        reply = self.replies[index]
        if callable(reply):
            reply = reply(prompt, context)
        if isinstance(reply, Exception):
            raise reply
        if isinstance(reply, ProviderResult):
            return reply
        return ProviderResult(text=json.dumps(reply), input_tokens=7, output_tokens=3,
                              metadata={'provider': self.name, 'model': self.model})


WRITE = {'summary': 'fixture result', 'writes': [
    {'path': 'intelligence/accepted.md', 'content': 'fixture bytes'}]}


class RunnerCancellationUsageTests(unittest.TestCase):
    def setUp(self):
        self.fixture = fixtures.EngineTests(methodName='runTest')
        self.fixture.setUp()
        self.addCleanup(self.fixture.tearDown)
        self.engine = self.fixture.engine
        self.store = self.fixture.store

    def mission(self, provider, **kwargs):
        self.engine.provider = provider
        return self.engine.create_mission('Stop acceptance', 'Isolated fixture only.',
                                          kwargs.pop('workflow_id', 'core_handoff'), 'manual', **kwargs)

    def assert_cancelled(self, mission, calls=None):
        self.assertEqual(mission['status'], 'CANCELLED')
        self.assertFalse(mission['step_in_progress'])
        self.assertIsNone(mission['active_agent'])
        self.assertIsNone(mission['active_worker'])
        self.assertIsNone(mission['next_stage_id'])
        self.assertEqual(self.store.state['metrics']['cancelled'], 1)
        self.assertEqual(self.store.state['metrics']['failed'], 0)
        if mission['steps']:
            self.assertEqual(mission['steps'][-1]['status'], 'CANCELLED')
        for agent in self.store.state['agents']:
            self.assertNotEqual(agent.get('mission_id'), mission['id'])
        if calls is not None:
            self.assertEqual(self.engine.provider.calls, calls)

    def assert_usage(self, mission, incoming, outgoing):
        self.assertEqual(mission['tokens_used'], incoming + outgoing)
        self.assertEqual(mission['steps'][-1]['input_tokens'], incoming)
        self.assertEqual(mission['steps'][-1]['output_tokens'], outgoing)
        self.assertEqual(self.store.state['metrics']['input_tokens'], incoming)
        self.assertEqual(self.store.state['metrics']['output_tokens'], outgoing)
        persisted = json.loads(self.store.path.read_text())
        saved = next(row for row in persisted['missions'] if row['id'] == mission['id'])
        self.assertEqual(saved['tokens_used'], incoming + outgoing)

    def test_cancel_during_generation_discards_all_actions_and_is_idempotent(self):
        def cancel_then_return(prompt, context):
            self.engine.cancel(context['mission_id'])
            return {**WRITE, 'host_actions': [{'tool': 'fs.write', 'path': 'output/no.md', 'content': 'no'}]}
        provider = ScriptedProvider([cancel_then_return])
        mission = self.mission(provider)
        with patch.object(self.engine.host_tools, 'execute_many') as tools:
            result = self.engine.step(mission['id'])
        self.assertTrue(result['terminal'])
        self.assert_cancelled(mission, 1)
        tools.assert_not_called()
        self.assertFalse((self.fixture.workspace.root(mission['id']) / 'intelligence/accepted.md').exists())
        self.assert_usage(mission, 7, 3)
        self.engine.step(mission['id'])
        self.engine.cancel(mission['id'])
        self.assert_cancelled(mission, 1)

    def test_idle_cancel_finalizes_without_requiring_another_tick(self):
        provider = ScriptedProvider([])
        mission = self.mission(provider)
        self.engine.cancel(mission['id'])
        self.assert_cancelled(mission, 0)

    def test_cancelled_invalid_json_never_requests_repair(self):
        def cancelled(prompt, context):
            self.engine.cancel(context['mission_id'])
            return ProviderResult(text='{"writes":', input_tokens=9, output_tokens=4)
        mission = self.mission(ScriptedProvider([cancelled]))
        self.engine.step(mission['id'])
        self.assert_cancelled(mission, 1)
        self.assert_usage(mission, 9, 4)

    def test_cancel_during_json_repair_preserves_both_results(self):
        def cancelled(prompt, context):
            self.assertIn('STRUCTURED OUTPUT REPAIR REQUIRED', prompt)
            self.engine.cancel(context['mission_id'])
            return WRITE
        mission = self.mission(ScriptedProvider([
            ProviderResult(text='{"writes":', input_tokens=9, output_tokens=4), cancelled]))
        self.engine.step(mission['id'])
        self.assert_cancelled(mission, 2)
        self.assert_usage(mission, 16, 7)
        self.assertEqual(self.store.state['metrics']['tool_writes'], 0)

    def test_cancel_during_scope_repair_cannot_write_or_repair_again(self):
        def cancelled(prompt, context):
            self.assertIn('ROLE-SCOPE WRITE REPAIR REQUIRED', prompt)
            self.engine.cancel(context['mission_id'])
            return WRITE
        provider = ScriptedProvider([{'writes': [{'path': 'output/wrong.md', 'content': 'wrong'}]}, cancelled])
        mission = self.mission(provider)
        self.engine.step(mission['id'])
        self.assert_cancelled(mission, 2)
        self.assert_usage(mission, 14, 6)
        self.assertEqual(self.store.state['metrics']['tool_writes'], 0)

    def test_cancel_during_required_file_repair_cannot_materialize(self):
        def cancelled(prompt, context):
            self.assertIn('REPAIR', prompt)
            self.engine.cancel(context['mission_id'])
            return {'writes': [{'path': 'output/guide.md', 'content': 'fixture'}]}
        provider = ScriptedProvider([{'writes': []}, cancelled])
        mission = self.mission(provider, workflow_id='content_affiliate_pilot')
        mission['next_stage_id'] = 'drafts'
        self.engine.step(mission['id'])
        self.assert_cancelled(mission, 2)
        self.assert_usage(mission, 14, 6)
        self.assertEqual(self.store.state['metrics']['tool_writes'], 0)

    def test_cancel_during_host_action_stops_rest_of_batch_and_followup(self):
        provider = ScriptedProvider([{'writes': [], 'host_actions': [
            {'tool': 'fs.list'}, {'tool': 'fs.list'}]}])
        mission = self.mission(provider)
        calls = []
        def execute(agent, mid, actions):
            calls.extend(actions)
            self.engine.cancel(mid)
            return [{'tool': 'fs.list', 'ok': True, 'files': []} for action in actions]
        with patch.object(self.engine.host_tools, 'execute_many', side_effect=execute):
            self.engine.step(mission['id'])
        self.assertEqual(len(calls), 1)
        self.assert_cancelled(mission, 1)
        self.assertEqual(len(mission['host_tool_audit']), 1)
        self.assertEqual(self.store.state['metrics']['host_tool_execs'], 1)

    def test_real_thread_cancel_does_not_wait_for_provider_and_late_result_is_discarded(self):
        entered, release = threading.Event(), threading.Event()
        def blocked(prompt, context):
            entered.set()
            if not release.wait(3):
                raise AssertionError('fixture provider was not released')
            return WRITE
        mission = self.mission(ScriptedProvider([blocked]))
        worker = threading.Thread(target=self.engine.step, args=(mission['id'],))
        worker.start()
        try:
            self.assertTrue(entered.wait(2))
            self.engine.cancel(mission['id'])
            self.assertTrue(mission['cancel_requested'])
        finally:
            release.set()
            worker.join(3)
        self.assertFalse(worker.is_alive())
        self.assert_cancelled(mission, 1)
        self.assertEqual(self.store.state['metrics']['tool_writes'], 0)

    def test_manifest_failure_cannot_leave_cancel_latched_or_drop_usage(self):
        def cancelled(prompt, context):
            self.engine.cancel(context['mission_id'])
            return WRITE
        mission = self.mission(ScriptedProvider([cancelled]))
        with patch.object(self.engine.artifacts, 'write_manifest', side_effect=OSError('fixture disk failure')):
            self.engine.step(mission['id'])
        self.assert_cancelled(mission, 1)
        self.assertIn('fixture disk failure', mission['artifact_manifest_error'])
        self.assert_usage(mission, 7, 3)

    def test_over_budget_result_is_durable_before_any_effect(self):
        mission = self.mission(ScriptedProvider([
            ProviderResult(text=json.dumps(WRITE), input_tokens=60, output_tokens=60)
        ]), stage_token_limit=100, token_budget=1000)
        self.engine.step(mission['id'])
        self.assertEqual(mission['status'], 'FAILED')
        self.assertEqual(self.store.state['metrics']['tool_writes'], 0)
        self.assert_usage(mission, 60, 60)
        self.assertEqual(mission['budget_remaining'], 880)

    def test_parse_failure_preserves_all_three_observed_results(self):
        bad = ProviderResult(text='{"writes":', input_tokens=7, output_tokens=3)
        mission = self.mission(ScriptedProvider([bad, bad, bad]))
        self.engine.step(mission['id'])
        self.assertEqual(mission['status'], 'FAILED')
        self.assert_usage(mission, 21, 9)

    def test_result_exactly_at_limit_cannot_request_another_model_call(self):
        bad = ProviderResult(text='{"writes":', input_tokens=7, output_tokens=3)
        mission = self.mission(ScriptedProvider([bad, WRITE]), stage_token_limit=10)
        self.engine.step(mission['id'])
        self.assertEqual(self.engine.provider.calls, 1)
        self.assertEqual(mission['status'], 'FAILED')
        self.assert_usage(mission, 7, 3)

    def test_scope_repair_budget_breach_accounts_result_before_rejecting_writes(self):
        wrong = {'writes': [{'path': 'output/wrong.md', 'content': 'no'}]}
        mission = self.mission(ScriptedProvider([wrong, WRITE]), stage_token_limit=15)
        self.engine.step(mission['id'])
        self.assertEqual(mission['status'], 'FAILED')
        self.assert_usage(mission, 14, 6)
        self.assertEqual(self.store.state['metrics']['tool_writes'], 0)

    def test_completed_results_are_accounted_once_across_real_restart(self):
        mission = self.mission(ScriptedProvider([WRITE]))
        self.engine.step(mission['id'])
        self.assert_usage(mission, 7, 3)
        restored = StateStore(self.store.path, fixtures.default_state)
        engine = WorkflowEngine(restored, self.fixture.workflows, self.fixture.permissions,
                                self.fixture.artifacts, self.fixture.workspace, SimulationProvider(), 'simulation')
        recovered = engine._mission(mission['id'])
        self.assertEqual(recovered['tokens_used'], 10)
        self.assertEqual(restored.state['metrics']['input_tokens'], 7)
        self.assertEqual(restored.state['metrics']['output_tokens'], 3)

    def test_cancel_requested_before_crash_is_terminal_on_real_reconstruction(self):
        mission = self.mission(ScriptedProvider([]))
        mission.update(cancel_requested=True, step_in_progress=True, active_agent='oracle')
        mission['steps'].append({'stage_id': 'recon', 'agent_id': 'oracle', 'status': 'RUNNING'})
        self.store.save()
        restored = StateStore(self.store.path, fixtures.default_state)
        provider = ScriptedProvider([])
        engine = WorkflowEngine(restored, self.fixture.workflows, self.fixture.permissions,
                                self.fixture.artifacts, self.fixture.workspace, provider, 'simulation')
        saved = engine._mission(mission['id'])
        self.assertEqual(saved['status'], 'CANCELLED')
        self.assertEqual(saved['steps'][-1]['status'], 'CANCELLED')
        self.assertFalse(saved['step_in_progress'])
        self.assertTrue(engine.step(mission['id'])['terminal'])
        self.assertEqual(provider.calls, 0)
        self.assertEqual(restored.state['metrics']['cancelled'], 1)

    def test_cancel_before_local_commit_prevents_writes(self):
        mission = self.mission(ScriptedProvider([WRITE]))
        original = self.engine._repair_required_stage_write
        def repair(*args, **kwargs):
            result = original(*args, **kwargs)
            self.engine.cancel(mission['id'])
            return result
        with patch.object(self.engine, '_repair_required_stage_write', side_effect=repair):
            self.engine.step(mission['id'])
        self.assert_cancelled(mission, 1)
        self.assertEqual(self.store.state['metrics']['tool_writes'], 0)

    def test_cancel_at_write_boundary_retains_completed_write_and_stops_remaining(self):
        payload = {'writes': [*WRITE['writes'], {'path': 'intelligence/second.md', 'content': 'no'}]}
        mission = self.mission(ScriptedProvider([payload]))
        original = self.fixture.workspace.write_text
        def write(*args):
            receipt = original(*args)
            self.engine.cancel(mission['id'])
            return receipt
        with patch.object(self.fixture.workspace, 'write_text', side_effect=write):
            self.engine.step(mission['id'])
        self.assert_cancelled(mission, 1)
        self.assertEqual(self.store.state['metrics']['tool_writes'], 1)
        self.assertTrue((self.fixture.workspace.root(mission['id']) / 'intelligence/accepted.md').is_file())
        self.assertFalse((self.fixture.workspace.root(mission['id']) / 'intelligence/second.md').exists())

    def test_cancel_during_qa_does_not_create_approval(self):
        mission = self.mission(SimulationProvider())
        for _ in range(3):
            self.engine.step(mission['id'])
        def cancelled(prompt, context):
            self.engine.cancel(context['mission_id'])
            return SimulationProvider().generate(prompt, context=context)
        self.engine.provider = ScriptedProvider([cancelled])
        self.engine.step(mission['id'])
        self.assert_cancelled(mission, 1)
        self.assertEqual(self.store.state['metrics']['approval_requests'], 0)
        self.assertIsNone(mission['host_quality'])

    def test_cancel_during_shipping_does_not_publish_bundle(self):
        mission = self.mission(SimulationProvider())
        self.fixture.run_manual_to_approval(mission['id'])
        self.engine.approve(mission['id'])
        def cancelled(prompt, context):
            self.engine.cancel(context['mission_id'])
            return SimulationProvider().generate(prompt, context=context)
        self.engine.provider = ScriptedProvider([cancelled])
        self.engine.step(mission['id'])
        self.assert_cancelled(mission, 1)
        self.assertIsNone(mission['outbox_file'])
        self.assertEqual(self.store.state['metrics']['completed'], 0)
        self.assertEqual(list((self.fixture.base / 'outbox').glob('*.zip')), [])

    def test_exception_with_observed_usage_is_accounted_without_accepting_content(self):
        observed = ProviderResult(text=json.dumps(WRITE), input_tokens=11, output_tokens=8)
        mission = self.mission(ScriptedProvider([ProviderResultRejected('fixture remote failure', observed)]))
        self.engine.step(mission['id'])
        self.assertEqual(mission['status'], 'FAILED')
        self.assert_usage(mission, 11, 8)
        self.assertEqual(self.store.state['metrics']['tool_writes'], 0)

    def test_unknown_retry_exception_preserves_earlier_usage_without_inventing_more(self):
        bad = ProviderResult(text='{"writes":', input_tokens=7, output_tokens=3)
        mission = self.mission(ScriptedProvider([bad, RuntimeError('fixture unknown usage')]))
        self.engine.step(mission['id'])
        self.assertEqual(mission['status'], 'FAILED')
        self.assert_usage(mission, 7, 3)

    def test_mission_budget_stops_repair_and_preserves_excess_usage(self):
        bad = ProviderResult(text='{"writes":', input_tokens=7, output_tokens=3)
        mission = self.mission(ScriptedProvider([bad, WRITE]), token_budget=15, stage_token_limit=100)
        self.engine.step(mission['id'])
        self.assertEqual(mission['status'], 'FAILED')
        self.assert_usage(mission, 14, 6)
        self.assertEqual(mission['budget_remaining'], 0)
        self.assertEqual(self.store.state['metrics']['tool_writes'], 0)

    def test_crash_after_usage_save_recovers_manual_stage_without_double_accounting(self):
        mission = self.mission(ScriptedProvider([WRITE]))
        with patch.object(self.engine, '_parse_agent_payload', side_effect=SystemExit('fixture crash')):
            with self.assertRaises(SystemExit):
                self.engine.step(mission['id'])
        self.assert_usage(mission, 7, 3)
        self.assertTrue(mission['step_in_progress'])
        restored = StateStore(self.store.path, fixtures.default_state)
        engine = WorkflowEngine(restored, self.fixture.workflows, self.fixture.permissions,
                                self.fixture.artifacts, self.fixture.workspace, ScriptedProvider([]), 'simulation')
        saved = engine._mission(mission['id'])
        self.assertEqual(saved['steps'][-1]['status'], 'INTERRUPTED')
        self.assertFalse(saved['step_in_progress'])
        self.assertTrue(saved['recovery_required'])
        self.assertEqual(saved['tokens_used'], 10)

    def test_pending_remote_request_survives_restart_and_blocks_manual_and_auto_replay(self):
        def pending(prompt, context):
            context['event_sink']({'event': 'ultron.provider.request_started',
                                   'request_id': 'fixture-pending', 'transport': 'async_runs'})
            context['event_sink']({'event': 'ultron.provider.run_created',
                                   'request_id': 'fixture-pending', 'run_id': 'remote-fixture'})
            raise SystemExit('fixture host crash')
        mission = self.mission(ScriptedProvider([pending]))
        with self.assertRaises(SystemExit):
            self.engine.step(mission['id'])
        restored = StateStore(self.store.path, fixtures.default_state)
        provider = ScriptedProvider([])
        engine = WorkflowEngine(restored, self.fixture.workflows, self.fixture.permissions,
                                self.fixture.artifacts, self.fixture.workspace, provider, 'simulation')
        with self.assertRaisesRegex(RuntimeError, 'requires reconciliation'):
            engine.step(mission['id'])
        with self.assertRaisesRegex(RuntimeError, 'requires reconciliation'):
            engine.resume(mission['id'])
        engine.start_auto(mission['id'])
        self.assertEqual(provider.calls, 0)
        self.assertTrue(engine._mission(mission['id'])['recovery_required'])

    def test_stop_response_never_substitutes_for_remote_terminal_evidence(self):
        def pending(prompt, context):
            sink = context['event_sink']
            sink({'event': 'ultron.provider.request_started', 'request_id': 'fixture-pending'})
            sink({'event': 'ultron.provider.run_created', 'request_id': 'fixture-pending', 'run_id': 'fixture-run'})
            sink({'event': 'ultron.provider.stop_requested', 'run_id': 'fixture-run'})
            sink({'event': 'ultron.provider.stop_result', 'run_id': 'fixture-run', 'outcome': 'response_received'})
            raise RuntimeError('fixture timed out')
        mission = self.mission(ScriptedProvider([pending]))
        self.engine.step(mission['id'])
        row = mission['provider_runs']['fixture-pending']
        self.assertFalse(row['terminal_verified'])
        self.assertEqual(row['stop_outcome'], 'response_received')
        self.assertEqual(row['run_id'], 'fixture-run')
        saved = json.loads(self.store.path.read_text())['missions'][0]
        self.assertFalse(saved['provider_runs']['fixture-pending']['terminal_verified'])

    def test_returned_content_cannot_bypass_unresolved_provider_operation(self):
        def pending(prompt, context):
            context['event_sink']({'event': 'ultron.provider.request_started', 'request_id': 'fixture'})
            return WRITE
        mission = self.mission(ScriptedProvider([pending]))
        self.engine.step(mission['id'])
        self.assertEqual(mission['status'], 'FAILED')
        self.assertIn('requires reconciliation', mission['error'])
        self.assertEqual(self.store.state['metrics']['tool_writes'], 0)
        self.assert_usage(mission, 7, 3)

    def test_cancel_during_approved_external_call_preserves_receipt_without_late_completion(self):
        mission = self.mission(SimulationProvider())
        self.fixture.run_manual_to_approval(mission['id'])
        self.engine.approve(mission['id'])
        # Fixture-only planned action; the broker performs no network activity.
        plan = {'plan_hash': 'fixture-plan', 'actions': [{'action_id': 'fixture-action'}]}
        self.engine.external_actions = Mock()
        self.engine.external_actions.plan.return_value = plan
        self.engine.allow_raw_external_actions = True
        self.engine.provider = ScriptedProvider([{'writes': [], 'external_actions': [{}]}])
        self.engine.step(mission['id'])
        self.assertEqual(mission['status'], 'AWAITING_ACTION_APPROVAL')
        def execute(mid, actions, **callbacks):
            self.engine.cancel(mid)
            return [{'action_id': 'fixture-action', 'status': 'SUCCEEDED'}]
        self.engine.external_actions.execute_plan.side_effect = execute
        self.engine.approve_external_actions(mission['id'], confirm='EXECUTE EXTERNAL ACTIONS')
        self.assertEqual(mission['status'], 'CANCELLED')
        self.assertIsNone(mission['outbox_file'])
        saved = json.loads(self.store.path.read_text())['missions'][0]
        self.assertEqual(saved['external_action_receipts'][0]['status'], 'SUCCEEDED')
        self.assertEqual(self.store.state['metrics']['completed'], 0)


if __name__ == '__main__':
    unittest.main()
