"""Unreported usage remains unknown through real engine accounting/recovery."""
import json
import unittest

from engine.providers import ProviderResult, ProviderResultRejected
from engine.state import StateStore
from tests import test_engine
from tests.test_runner_cancellation_usage import ScriptedProvider, WRITE


class TokenUsageAvailabilityTests(unittest.TestCase):
    def setUp(self):
        self.fixture = test_engine.EngineTests(methodName='runTest')
        self.fixture.setUp()
        self.addCleanup(self.fixture.tearDown)
        self.engine, self.store = self.fixture.engine, self.fixture.store

    def mission(self, replies):
        self.engine.provider = ScriptedProvider(replies)
        return self.engine.create_mission('Usage availability', 'No live calls.',
                                          run_mode='manual', token_budget=1000)

    def saved(self, mission):
        recovered = StateStore(self.store.path, test_engine.default_state)
        return next(m for m in recovered.state['missions'] if m['id'] == mission['id'])

    def unknown(self, text=None):
        return ProviderResult(text=json.dumps(WRITE) if text is None else text,
                              metadata={'token_usage_observed': False})

    def test_unknown_zero_is_durable_and_not_a_full_remaining_budget(self):
        mission = self.mission([self.unknown()])
        self.engine.step(mission['id'])
        saved = self.saved(mission)
        step = saved['steps'][0]
        self.assertIs(step['provider_calls'][0].get('token_usage_observed'), False)
        self.assertTrue(step.get('token_usage_unreported', False))
        self.assertTrue(saved.get('token_usage_unreported', False))
        self.assertEqual(saved['tokens_used'], 0)  # reported lower bound only
        self.assertIsNone(saved['budget_remaining'])
        self.assertTrue((self.fixture.workspace.root(mission['id']) /
                         'intelligence/accepted.md').exists())

    def test_repair_with_reported_usage_does_not_erase_unknown_first_call(self):
        known = ProviderResult(text=json.dumps(WRITE), input_tokens=7, output_tokens=3,
                               metadata={'token_usage_observed': True})
        mission = self.mission([self.unknown('{"writes":'), known])
        self.engine.step(mission['id'])
        saved = self.saved(mission)
        self.assertEqual([c.get('token_usage_observed') for c in saved['steps'][0]['provider_calls']],
                         [False, True])
        self.assertEqual(saved['tokens_used'], 10)
        self.assertTrue(saved.get('token_usage_unreported', False))
        self.assertIsNone(saved['budget_remaining'])

    def test_rejected_unknown_result_keeps_flag_without_applying_writes(self):
        mission = self.mission([ProviderResultRejected('fixture rejection', self.unknown())])
        self.engine.step(mission['id'])
        saved = self.saved(mission)
        self.assertEqual(saved['status'], 'FAILED')
        self.assertTrue(saved.get('token_usage_unreported', False))
        self.assertIs(saved['steps'][0]['provider_calls'][0].get('token_usage_observed'), False)
        self.assertFalse((self.fixture.workspace.root(mission['id']) /
                          'intelligence/accepted.md').exists())

    def test_observed_zero_is_distinct_from_unreported_zero(self):
        result = ProviderResult(text=json.dumps(WRITE), metadata={'token_usage_observed': True})
        mission = self.mission([result])
        self.engine.step(mission['id'])
        saved = self.saved(mission)
        self.assertIs(saved['steps'][0]['provider_calls'][0].get('token_usage_observed'), True)
        self.assertFalse(saved.get('token_usage_unreported', False))
        self.assertEqual(saved['budget_remaining'], 1000)

    def test_legacy_step_metadata_is_recovered_without_inventing_call_receipts(self):
        mission = self.mission([WRITE])
        self.engine.step(mission['id'])
        step = mission['steps'][0]
        step['provider_metadata'] = {'token_usage_observed': False}
        calls = json.loads(json.dumps(step['provider_calls']))
        self.store.save()
        self.engine._migrate_state()
        saved = self.saved(mission)
        self.assertTrue(saved.get('token_usage_unreported', False))
        self.assertTrue(saved['steps'][0].get('token_usage_unreported', False))
        self.assertIsNone(saved['budget_remaining'])
        self.assertEqual(saved['steps'][0]['provider_calls'], calls)

    def test_followup_context_does_not_claim_unknown_remaining_tokens(self):
        contexts = []
        def known(prompt, context):
            contexts.append(context)
            return WRITE
        mission = self.mission([self.unknown('{"writes":'), known])
        self.engine.step(mission['id'])
        self.assertEqual(len(contexts), 1)
        self.assertIsNone(contexts[0]['mission_tokens_remaining'])
        self.assertIsNone(contexts[0]['stage_tokens_remaining'])
        self.assertTrue(contexts[0]['token_usage_unreported'])


if __name__ == '__main__':
    unittest.main()
