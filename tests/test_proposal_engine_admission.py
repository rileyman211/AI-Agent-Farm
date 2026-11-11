"""Bound proposal admission/accounting against owned engine and HTTP fixtures."""
import json
import unittest
from unittest.mock import patch

from tests import test_mission_bound_policy_passes as binding_fixtures
from engine.mission_review_binding import MissionReviewBinding
from engine.queueing import AutomationQueue
from tests.pack_fixture import enabled_pack_registry
from tools.build_service_offer_review import ROOT
from tools import run_service_offer_qa_pass as runner


class ProposalEngineAdmissionTests(unittest.TestCase):
    setUp = binding_fixtures.MissionBoundPolicyPassTests.setUp
    create_mission = binding_fixtures.MissionBoundPolicyPassTests.create_mission
    execute = binding_fixtures.MissionBoundPolicyPassTests.execute
    def test_exhausted_mission_budget_blocks_before_http(self):
        self.mission.update(tokens_used=100, token_budget=100)
        with self.assertRaisesRegex(RuntimeError, 'budget'):
            self.execute()
        self.assertEqual(len(self.http.requests), 0)

    def test_observed_proposal_usage_is_charged_to_mission(self):
        before = self.mission['tokens_used']
        self.execute()
        self.assertEqual(self.mission['tokens_used'], before + 48)
        self.assertEqual(self.mission['policy_proposal_usage']['input_tokens'], 37)
        self.assertEqual(self.mission['policy_proposal_execution']['status'], 'RECORDED')
        self.assertFalse(self.marker().exists())

    def marker(self):
        return self.case.store.path.parent / 'proposal_execution.lock'

    def queue(self):
        packs = enabled_pack_registry(ROOT/'config/workflow_packs.json',
            self.case.base/'packs.json', ['verified_production'])
        queue = AutomationQueue(self.case.base/'queue.sqlite3', packs, self.case.engine, self.case.store)
        self.addCleanup(queue.stop)
        job = queue.enqueue('verified_production', {'subject':'Admission fixture', 'instructions':'No actual job launch.'})
        return queue, job

    def test_sequential_calls_charge_once_and_preserve_qa_gate(self):
        self.execute(); self.execute()
        usage = self.mission['policy_proposal_usage']
        self.assertEqual(self.mission['tokens_used'], 96)
        self.assertEqual(len(usage['provider_calls']), 2)
        ids = [row['provider_call_id'] for row in usage['provider_calls']]
        self.assertEqual(len(set(ids)), 2)
        self.assertEqual(self.mission['status'], 'PAUSED')
        self.assertEqual(self.mission['next_stage_id'], 'qa')
        self.assertEqual(self.mission['steps'], [])
        self.assertEqual(self.mission['approval']['status'], 'NOT_REQUESTED')
        self.assertEqual(len(self.http.requests), 2)

    def test_budget_overrun_keeps_usage_rejects_proposal_and_blocks_next_call(self):
        # Admit the current complete policy prompt; the isolated HTTP response
        # then reports an observed overrun of the finite stage allowance.
        self.mission['stage_token_limit'] = 11000
        self.http.payload['prompt_eval_count'] = 10000
        self.http.payload['eval_count'] = 1001
        self.assertEqual(self.execute()['status'], 'BUDGET_EXCEEDED')
        self.assertEqual(self.mission['tokens_used'], 11001)
        saved = json.loads((self.state/'SESSION.json').read_text())
        self.assertNotIn('proposal', saved['calls'][0])
        self.state = self.case.base/'fresh-state'
        with self.assertRaisesRegex(RuntimeError, 'stage token'):
            self.execute()
        self.assertEqual(len(self.http.requests), 1)

    def test_unknown_usage_cannot_become_a_fresh_full_budget(self):
        self.http.payload.pop('prompt_eval_count')
        self.execute()
        self.assertEqual(self.mission['tokens_used'], 11)
        self.assertTrue(self.mission['token_usage_unreported'])
        self.assertIsNone(self.mission['budget_remaining'])
        self.state = self.case.base/'fresh-state'
        with self.assertRaisesRegex(RuntimeError, 'unknown'):
            self.execute()
        self.assertEqual(len(self.http.requests), 1)

    def test_admitted_call_blocks_step_resume_queue_claim_and_second_proposal(self):
        queue, job = self.queue()
        provider = self.case.engine.provider; original = provider.generate
        def inspect(*args, **kwargs):
            self.assertTrue(self.marker().is_file())
            self.assertEqual(queue.get_job(job['id'])['state'], 'QUEUED')
            self.assertIsNone(queue._claim_next())
            self.assertEqual(queue.get_job(job['id'])['state'], 'QUEUED')
            for method in (self.case.engine.step, self.case.engine.resume):
                with self.assertRaisesRegex(RuntimeError, 'proposal'):
                    method(self.mission['id'])
            self.case.engine.external_actions = object()  # No broker operation can run.
            with self.assertRaisesRegex(RuntimeError, 'proposal'):
                self.case.engine.approve_external_actions(self.mission['id'], confirm='EXECUTE EXTERNAL ACTIONS')
            self.case.engine.start_auto(self.mission['id'])
            self.assertNotIn(self.mission['id'], self.case.engine._workers)
            other = MissionReviewBinding(self.case.engine, self.mission['id'])
            with self.assertRaisesRegex(RuntimeError, 'proposal'):
                runner.run_next(self.packet, self.case.base/'parallel', root=ROOT,
                                provider=provider, mission_binding=other)
            return original(*args, **kwargs)
        provider.generate = inspect
        self.assertEqual(self.execute()['status'], 'PARTIAL_OBSERVED_PROPOSALS')
        self.assertEqual(queue._claim_next()['id'], job['id'])
        self.assertEqual(len(self.http.requests), 1)

    def test_starting_queue_job_blocks_proposal_without_launching_or_changing_job(self):
        queue, job = self.queue()
        queue._claim_next()
        with self.assertRaisesRegex(RuntimeError, 'active queue'):
            self.execute()
        self.assertEqual(queue.get_job(job['id'])['state'], 'STARTING')
        self.assertEqual(len(self.http.requests), 0)

    def test_other_mission_unresolved_provider_or_external_work_blocks_admission(self):
        other = self.create_mission()
        for key, value in [('provider_runs', {'pending': {'run_id':'fixture-run', 'status':'RUNNING', 'terminal_verified':False}}),
                           ('external_execution', {'status':'RUNNING'})]:
            with self.subTest(key=key):
                other[key] = value
                with self.assertRaisesRegex(RuntimeError, 'active engine'):
                    self.execute()
                other.pop(key)
        self.assertEqual(len(self.http.requests), 0)

    def test_cancelled_and_rejected_calls_still_charge_observed_usage(self):
        provider = self.case.engine.provider; original = provider.generate
        def cancel(*args, **kwargs):
            result = original(*args, **kwargs)
            self.case.engine.cancel(self.mission['id'])
            return result
        provider.generate = cancel
        self.assertEqual(self.execute()['status'], 'CANCELLED')
        self.assertEqual(self.mission['tokens_used'], 48)
        self.assertEqual(self.mission['policy_proposal_usage']['provider_calls'][0]['input_tokens'], 37)
        self.assertFalse(self.marker().exists())

    def test_provider_rejection_or_invalid_proposal_keeps_mission_usage(self):
        for payload_key, value, expected in [('done',False,'PROVIDER_REJECTED'),
                                             ('response','{"writes":[]}', 'INVALID_PROPOSAL')]:
            with self.subTest(key=payload_key):
                old = self.http.payload[payload_key]; self.http.payload[payload_key] = value
                self.state = self.case.base/('rejected-'+payload_key)
                self.assertEqual(self.execute()['status'], expected)
                self.http.payload[payload_key] = old
        self.assertEqual(self.mission['tokens_used'], 96)

    def test_transport_uncertainty_blocks_new_session_resume_and_recovery(self):
        def uncertain(*args, **kwargs):
            raise ConnectionError('private exception must not leak')
        self.case.engine.provider.generate = uncertain
        self.assertEqual(self.execute()['status'], 'UNCERTAIN')
        self.assertTrue(self.marker().is_file())
        self.assertTrue(self.mission['token_usage_unreported'])
        self.assertIsNone(self.mission['budget_remaining'])
        self.case.engine._migrate_state()
        self.state = self.case.base/'fresh-state'
        for operation in (self.execute, lambda:self.case.engine.resume(self.mission['id']),
                          lambda:self.case.engine.step(self.mission['id'])):
            with self.assertRaises(RuntimeError): operation()
        self.assertEqual(self.mission['tokens_used'], 0)  # No invented usage.
        self.assertEqual(len(self.http.requests), 0)

    def test_hard_interruption_and_lost_engine_state_leave_independent_fence(self):
        def interrupted(*args, **kwargs): raise KeyboardInterrupt()
        self.case.engine.provider.generate = interrupted
        with self.assertRaises(KeyboardInterrupt): self.execute()
        self.assertTrue(self.marker().exists())
        # A separate durable fence survives loss of the ordinary state marker.
        self.mission.pop('policy_proposal_execution')
        self.mission['recovery_required'] = False
        self.case.store.save(); self.case.engine._migrate_state()
        self.assertTrue(self.case.engine._proposal_execution_blocked_locked())
        with self.assertRaisesRegex(RuntimeError, 'proposal'):
            self.case.engine.step(self.mission['id'])
        self.state = self.case.base/'after-loss'
        with self.assertRaises(RuntimeError): self.execute()
        self.assertEqual(len(self.http.requests), 0)

    def test_pre_http_sync_failure_refuses_and_leaves_reconciliation_hold(self):
        from engine import mission_review_binding as binding
        with patch.object(binding, '_sync_directory', side_effect=OSError('fixture sync unavailable')):
            with self.assertRaises(OSError): self.execute()
        self.assertEqual(len(self.http.requests), 0)
        self.assertTrue(self.case.engine._proposal_execution_blocked_locked())

    def test_post_http_journal_failure_keeps_charged_usage_and_durable_hold(self):
        original = runner._save
        def fail_after_http(directory, session):
            if session['calls'][-1].get('input_tokens') is not None:
                raise OSError('fixture result journal failed')
            original(directory, session)
        with patch.object(runner, '_save', fail_after_http):
            with self.assertRaises(OSError): self.execute()
        self.assertEqual(self.mission['tokens_used'], 48)
        self.assertTrue(self.marker().exists())
        self.assertEqual(self.mission['policy_proposal_execution']['status'], 'UNCERTAIN')
        self.state = self.case.base/'fresh-state'
        with self.assertRaises(RuntimeError): self.execute()
        self.assertEqual(len(self.http.requests), 1)

    def test_full_qa_stage_cannot_spend_proposal_budget_again(self):
        self.mission['stage_token_limit'] = 11000
        self.http.payload['prompt_eval_count'] = 10000
        self.http.payload['eval_count'] = 1000
        self.assertEqual(self.execute()['status'], 'PARTIAL_OBSERVED_PROPOSALS')
        self.assertEqual(len(self.http.requests), 1)
        self.assertEqual(self.mission['tokens_used'], 11000)
        error = self.case.engine._stage_budget_error(self.mission,
            {'stage_id':'qa', 'input_tokens':0, 'output_tokens':0}, before_call=True)
        self.assertIn('stage token', error)

    def test_full_qa_provider_receives_actual_remaining_budget(self):
        from engine.providers import ProviderResult
        self.mission['stage_token_limit'] = 11000
        self.mission['token_budget'] = 20000
        self.assertEqual(self.execute()['status'], 'PARTIAL_OBSERVED_PROPOSALS')
        self.assertEqual(len(self.http.requests), 1)
        captured = []
        def result(prompt, *, context=None):
            captured.append(context)
            return ProviderResult(text='{}', metadata={'token_usage_observed':True})
        self.case.engine.provider.generate = result
        stage = next(s for s in self.case.workflows.get('service_offer_factory')['stages'] if s['id']=='qa')
        step = {'stage_id':'qa', 'status':'RUNNING', 'input_tokens':0, 'output_tokens':0}
        self.mission['steps'].append(step)
        self.case.engine._generate_stage_result('Isolated context capture only', {}, self.mission, stage)
        self.assertEqual(captured[0]['stage_tokens_remaining'], 10952)
        self.assertEqual(captured[0]['mission_tokens_remaining'], 19952)
        self.assertEqual(self.mission['tokens_used'], 48)

    def test_finite_qa_refuses_unknown_proposal_usage_before_provider(self):
        from engine.providers import ProviderResult
        self.http.payload.pop('prompt_eval_count')
        self.execute()
        captured = []
        def result(prompt, *, context=None):
            captured.append(context)
            return ProviderResult(text='{}', metadata={'token_usage_observed':True})
        self.case.engine.provider.generate = result
        stage = next(s for s in self.case.workflows.get('service_offer_factory')['stages'] if s['id']=='qa')
        self.mission['stage_token_limit'] = 11000
        self.mission['steps'].append({'stage_id':'qa', 'status':'RUNNING', 'input_tokens':0, 'output_tokens':0})
        with self.assertRaisesRegex(RuntimeError, 'unreported.*finite.*budget'):
            self.case.engine._generate_stage_result('Isolated unknown context capture', {}, self.mission, stage)
        self.assertEqual(captured, [])
        self.assertEqual(self.mission['steps'][-1].get('provider_calls'), None)
        self.assertEqual(self.mission['tokens_used'], 11)

    def test_finite_qa_refuses_second_call_if_first_ollama_usage_was_not_observed(self):
        from engine.providers import ProviderResult
        captured = []
        def result(prompt, *, context=None):
            captured.append(context)
            return ProviderResult(text='{}', metadata={'token_usage_observed': True})
        self.case.engine.provider.generate = result
        stage = next(s for s in self.case.workflows.get('service_offer_factory')['stages'] if s['id']=='qa')
        self.mission['stage_token_limit'] = 11000
        self.mission['steps'].append({'stage_id':'qa', 'status':'RUNNING', 'input_tokens':60,
                                      'output_tokens':10, 'provider_calls':[
                                          {'provider':'ollama', 'input_tokens':60, 'output_tokens':10}]})
        with self.assertRaisesRegex(RuntimeError, 'unreported.*finite.*budget'):
            self.case.engine._generate_stage_result('Isolated second-call guard', {}, self.mission, stage)
        self.assertEqual(captured, [])
        self.assertEqual(len(self.mission['steps'][-1]['provider_calls']), 1)

    def test_synced_intents_precede_http_and_usage_precedes_fence_release(self):
        provider = self.case.engine.provider; original = provider.generate
        def inspect(*args, **kwargs):
            state = json.loads(self.case.store.path.read_text())
            current = next(m for m in state['missions'] if m['id']==self.mission['id'])
            call_id = current['policy_proposal_execution']['call_id']
            self.assertEqual(self.marker().read_text(), call_id)
            journal = json.loads((self.state/'SESSION.json').read_text())
            self.assertEqual(journal['calls'][0]['engine_call_id'], call_id)
            self.assertEqual(journal['calls'][0]['status'], 'IN_FLIGHT')
            return original(*args, **kwargs)
        provider.generate = inspect
        self.execute()
        saved = json.loads(self.case.store.path.read_text())
        current = next(m for m in saved['missions'] if m['id']==self.mission['id'])
        self.assertEqual(current['tokens_used'], 48)
        self.assertTrue(current['policy_proposal_execution']['usage_accounted'])
        self.assertFalse(self.marker().exists())


if __name__ == '__main__':
    unittest.main()
