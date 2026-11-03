"""Loopback protocol fixtures, not native Ollama/model execution evidence."""
import json
import unittest

from engine.providers import OllamaProvider
from engine.state import StateStore
from tests import test_engine
from tests import test_ollama_completion_acceptance as fixtures


class OllamaUsageAvailabilityTests(unittest.TestCase):
    def setUp(self):
        self.http = fixtures.OllamaCompletionAcceptanceTests('runTest')
        self.http.setUp()
        self.addCleanup(self.http.tearDown)

    def engine_fixture(self):
        case = test_engine.EngineTests('runTest')
        case.setUp()
        self.addCleanup(case.tearDown)
        case.engine.provider = OllamaProvider()
        return case

    def unknown_counts(self):
        self.http.payload.pop('prompt_eval_count', None)
        self.http.payload.pop('eval_count', None)

    def recovered(self, case, mission):
        store = StateStore(case.store.path, test_engine.default_state)
        return next(m for m in store.state['missions'] if m['id'] == mission['id'])

    def test_missing_counts_remain_unknown_through_real_engine_and_reload(self):
        case = self.engine_fixture()
        self.unknown_counts()
        mission = case.engine.create_mission('Unknown usage fixture', 'Local protocol only.',
                                              run_mode='manual', token_budget=80000)
        case.engine.step(mission['id'])
        saved = self.recovered(case, mission)
        self.assertIs(saved['steps'][0]['provider_calls'][0].get('token_usage_observed'), False)
        self.assertTrue(saved.get('token_usage_unreported'))
        self.assertEqual(saved['tokens_used'], 0)  # sentinel lower bound, not measured total
        self.assertIsNone(saved['budget_remaining'])
        self.assertEqual(len(self.http.requests), 1)
        self.assertTrue((case.workspace.root(mission['id']) / 'intelligence/rejected.md').exists())

    def test_reported_integer_counts_including_zero_are_available(self):
        for incoming, outgoing in [(37,11), (0,0), (37,0), (0,11)]:
            with self.subTest(incoming=incoming, outgoing=outgoing):
                self.http.payload.update(prompt_eval_count=incoming, eval_count=outgoing)
                result = self.http.generate()
                self.assertEqual((result.input_tokens,result.output_tokens), (incoming,outgoing))
                self.assertIs(result.metadata.get('token_usage_observed'), True)

    def test_partial_counter_keeps_valid_lower_bound_without_claiming_full_usage(self):
        for missing in ['prompt_eval_count','eval_count']:
            with self.subTest(missing=missing):
                self.http.payload.update(prompt_eval_count=37, eval_count=11)
                self.http.payload.pop(missing)
                result = self.http.generate()
                expected = (0,11) if missing == 'prompt_eval_count' else (37,0)
                self.assertEqual((result.input_tokens,result.output_tokens),expected)
                self.assertIs(result.metadata.get('token_usage_observed'),False)

    def test_malformed_counter_is_not_coerced_to_observed_integer(self):
        for key in ['prompt_eval_count','eval_count']:
            for value in [None, True, False, '37', 'not-a-count', 2.5, -1, {}, []]:
                with self.subTest(key=key, value=value):
                    self.http.payload.update(prompt_eval_count=37, eval_count=11)
                    self.http.payload[key] = value
                    result = self.http.generate()
                    expected = (0,11) if key == 'prompt_eval_count' else (37,0)
                    self.assertEqual((result.input_tokens,result.output_tokens),expected)
                    self.assertIs(result.metadata.get('token_usage_observed'),False)

    def test_incomplete_generation_retains_unknown_flag_and_reported_partial_usage(self):
        case = self.engine_fixture()
        self.http.payload.pop('eval_count')
        self.http.payload['done_reason'] = 'length'
        mission = case.engine.create_mission('Incomplete usage fixture','No live model.',run_mode='manual')
        case.engine.step(mission['id'])
        saved = self.recovered(case, mission)
        self.assertEqual(saved['status'],'FAILED')
        self.assertEqual(saved['tokens_used'],37)
        self.assertIsNone(saved['budget_remaining'])
        call = saved['steps'][0]['provider_calls'][0]
        self.assertIs(call.get('token_usage_observed'),False)
        self.assertFalse(call['provider_returned_normally'])
        self.assertEqual(len(self.http.requests),1)
        self.assertFalse((case.workspace.root(mission['id']) / 'intelligence/rejected.md').exists())

    def test_json_repair_refuses_when_first_call_usage_is_unknown(self):
        case = self.engine_fixture()
        self.unknown_counts()
        self.http.payload['response'] = '{"writes":'
        original = case.engine.provider.generate
        def generate(prompt, *, context=None):
            result = original(prompt, context=context)
            if len(self.http.requests) == 1:
                self.http.payload.update(prompt_eval_count=7, eval_count=3,
                    response=json.dumps({'summary':'Recovered fixture','writes':[
                        {'path':'intelligence/repaired.md','content':'Fixture only.'}]}))
            return result
        case.engine.provider.generate = generate
        mission = case.engine.create_mission('Repair usage fixture','No live model.',run_mode='manual')
        case.engine.step(mission['id'])
        saved = self.recovered(case, mission)
        self.assertEqual([c.get('token_usage_observed') for c in saved['steps'][0]['provider_calls']],
                         [False])
        self.assertEqual(saved['tokens_used'],0)
        self.assertTrue(saved.get('token_usage_unreported'))
        self.assertIsNone(saved['budget_remaining'])
        self.assertEqual(saved['status'], 'FAILED')
        self.assertIn('BUDGET_ADMISSION_BLOCKED', saved['error'])
        self.assertEqual(len(self.http.requests),1)

    def test_reported_usage_still_enforces_existing_mission_budget(self):
        case = self.engine_fixture()
        # Admit the request conservatively, then simulate a server that reports
        # more tokens than its requested cap. Observed usage still wins.
        self.http.payload.update(prompt_eval_count=7000, eval_count=11)
        mission = case.engine.create_mission('Budget usage fixture','No live model.',
                                              run_mode='manual', token_budget=7000)
        case.engine.step(mission['id'])
        saved = self.recovered(case,mission)
        self.assertEqual(saved['status'],'FAILED')
        self.assertEqual(saved['tokens_used'],7011)
        self.assertEqual(saved['budget_remaining'],0)
        self.assertIs(saved['steps'][0]['provider_calls'][0].get('token_usage_observed'),True)
        self.assertFalse(saved.get('token_usage_unreported',False))
        self.assertFalse((case.workspace.root(mission['id']) / 'intelligence/rejected.md').exists())


if __name__ == '__main__':
    unittest.main()
