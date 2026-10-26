"""Host-observed provider duration accompanies durable returned usage."""
import json
import unittest
from unittest.mock import patch

from engine.provider_context import ProviderContextError
from engine.policy_context import PolicyContextError
from engine.providers import ProviderResult, ProviderResultRejected
from engine.state import StateStore
from tests import test_engine
from tests.test_runner_cancellation_usage import ScriptedProvider, WRITE


class ProviderCallTimingTests(unittest.TestCase):
    def setUp(self):
        self.fixture = test_engine.EngineTests(methodName='runTest')
        self.fixture.setUp()
        self.addCleanup(self.fixture.tearDown)
        self.engine, self.store = self.fixture.engine, self.fixture.store

    def mission(self, replies):
        self.engine.provider = ScriptedProvider(replies)
        return self.engine.create_mission('Timing evidence fixture', 'No live provider.', run_mode='manual')

    def saved(self, mission):
        recovered = StateStore(self.store.path, test_engine.default_state)
        return next(row for row in recovered.state['missions'] if row['id'] == mission['id'])

    def assert_timing(self, call, expected):
        self.assertIn('host_timing', call)
        self.assertEqual(call['host_timing'], {'clock': 'monotonic_ns',
                                             'scope': 'provider.generate', 'elapsed_ns': expected})

    def test_returned_usage_and_host_timing_survive_reload_and_ignore_provider_claims(self):
        result = ProviderResult(text=json.dumps(WRITE), input_tokens=7, output_tokens=3,
                                metadata={'host_timing': {'elapsed_ns': 999999999},
                                          'duration_seconds': 999999999})
        mission = self.mission([result])
        with patch('engine.runner.time.monotonic_ns', side_effect=[1000000, 2250000]) as clock:
            self.engine.step(mission['id'])
        self.assertEqual(clock.call_count, 2)
        saved = self.saved(mission)
        self.assertEqual(saved['tokens_used'], 10)
        call = saved['steps'][-1]['provider_calls'][0]
        self.assert_timing(call, 1250000)
        self.assertTrue(call['provider_returned_normally'])
        self.assertNotIn('duration_seconds', call)

    def test_json_repair_has_its_own_duration_instead_of_overwriting_first_call(self):
        mission = self.mission([ProviderResult(text='{"writes":', input_tokens=9, output_tokens=4), WRITE])
        with patch('engine.runner.time.monotonic_ns', side_effect=[100, 350, 1000, 9000]):
            self.engine.step(mission['id'])
        saved = self.saved(mission)
        calls = saved['steps'][-1]['provider_calls']
        self.assertEqual(len(calls), 2)
        self.assertEqual([row['purpose'] for row in calls], ['stage', 'json_repair'])
        self.assert_timing(calls[0], 250)
        self.assert_timing(calls[1], 8000)
        self.assertEqual(saved['tokens_used'], 23)

    def test_rejected_observed_result_keeps_latency_and_usage_without_writes(self):
        observed = ProviderResult(text=json.dumps(WRITE), input_tokens=37, output_tokens=11)
        mission = self.mission([ProviderResultRejected('Rejected synthetic provider result', observed)])
        with patch('engine.runner.time.monotonic_ns', side_effect=[10, 110]):
            self.engine.step(mission['id'])
        saved = self.saved(mission)
        self.assertEqual(saved['status'], 'FAILED')
        self.assertEqual(saved['tokens_used'], 48)
        self.assert_timing(saved['steps'][-1]['provider_calls'][0], 100)
        self.assertFalse(saved['steps'][-1]['provider_calls'][0]['provider_returned_normally'])
        self.assertEqual(self.store.state['metrics']['tool_writes'], 0)

    def test_cancellation_after_provider_return_keeps_timing_but_discards_actions(self):
        def cancel(prompt, context):
            self.engine.cancel(context['mission_id'])
            return WRITE
        mission = self.mission([cancel])
        with patch('engine.runner.time.monotonic_ns', side_effect=[1, 1001]):
            self.engine.step(mission['id'])
        saved = self.saved(mission)
        self.assertEqual(saved['status'], 'CANCELLED')
        self.assertEqual(saved['tokens_used'], 10)
        self.assert_timing(saved['steps'][-1]['provider_calls'][0], 1000)
        self.assertEqual(self.store.state['metrics']['tool_writes'], 0)

    def test_post_call_policy_refusal_keeps_only_the_provider_interval_and_usage(self):
        mission = self.mission([WRITE])
        original_verify = self.engine.policy_context.verify
        def verify(*args):
            if self.engine.provider.calls:
                raise PolicyContextError('Synthetic policy changed after provider return')
            return original_verify(*args)
        with patch.object(self.engine.policy_context, 'verify', side_effect=verify), patch(
                'engine.runner.time.monotonic_ns', side_effect=[10, 110]) as clock:
            self.engine.step(mission['id'])
        self.assertEqual(clock.call_count, 2)
        saved = self.saved(mission)
        self.assertEqual(saved['status'], 'FAILED')
        self.assertEqual(saved['tokens_used'], 10)
        call = saved['steps'][-1]['provider_calls'][0]
        self.assert_timing(call, 100)
        self.assertFalse(call['provider_returned_normally'])
        self.assertEqual(self.store.state['metrics']['tool_writes'], 0)

    def test_refusal_without_observed_result_does_not_invent_generation_or_usage(self):
        error = ProviderContextError('CONTEXT_ADMISSION_BLOCKED: synthetic refusal',
                                     {'policy': 'conservative_utf8_byte_budget_v1', 'num_ctx': 8192})
        mission = self.mission([error])
        with patch('engine.runner.time.monotonic_ns', side_effect=[1, 1001]):
            self.engine.step(mission['id'])
        saved = self.saved(mission)
        self.assertEqual(saved['status'], 'FAILED')
        self.assertEqual(saved['tokens_used'], 0)
        self.assertFalse(saved['steps'][-1].get('provider_calls'))
        self.assertEqual(saved['steps'][-1]['context_admission_block']['num_ctx'], 8192)
        self.assertEqual(self.store.state['metrics']['tool_writes'], 0)


if __name__ == '__main__':
    unittest.main()
