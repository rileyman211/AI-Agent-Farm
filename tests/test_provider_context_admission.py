"""No-inference acceptance for declared local-provider input allocations."""
import json
import os
import unittest
from unittest.mock import patch

from engine.provider_context import ProviderContextError, admit_ollama_prompt
from engine.providers import OllamaProvider, ProviderResultRejected
from engine.state import StateStore
from tests import test_engine
from tests.ollama_fixture import MODEL_METADATA


class Response:
    def __init__(self, payload):
        self.payload = payload
        self.data = json.dumps(payload).encode('utf-8')
        self.offset = 0

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self, size=None):
        size = len(self.data) - self.offset if size is None else size
        chunk = self.data[self.offset:self.offset + size]
        self.offset += len(chunk)
        return chunk


class ProviderContextAdmissionTests(unittest.TestCase):
    allocation = {'OLLAMA_NUM_CTX': '1024', 'OLLAMA_NUM_PREDICT': '256', 'OLLAMA_CONTEXT_OVERHEAD': '128', 'OLLAMA_MIN_OUTPUT_RESERVE': '1024'}

    def setUp(self):
        env = patch.dict(os.environ, self.allocation)
        env.start()
        self.addCleanup(env.stop)

    def fixture(self):
        fixture = test_engine.EngineTests(methodName='runTest')
        fixture.setUp()
        self.addCleanup(fixture.tearDown)
        return fixture

    def test_exact_local_byte_budget_boundary_and_one_byte_over(self):
        metadata = admit_ollama_prompt('x' * 640, 'fixture')
        self.assertEqual(metadata['prompt_utf8_bytes'], 640)
        self.assertEqual(metadata['max_prompt_utf8_bytes'], 640)
        self.assertFalse(metadata['tokenizer_verified'])
        self.assertFalse(metadata['provider_input_retention_verified'])
        with self.assertRaises(ProviderContextError) as caught:
            admit_ollama_prompt('x' * 641, 'fixture')
        self.assertEqual(caught.exception.admission['prompt_utf8_bytes'], 641)
        self.assertIn('Decompose', str(caught.exception))

    def test_non_ascii_is_counted_as_utf8_bytes_not_characters(self):
        self.assertEqual(admit_ollama_prompt('é' * 320, 'fixture')['prompt_utf8_bytes'], 640)
        with self.assertRaises(ProviderContextError):
            admit_ollama_prompt('é' * 321, 'fixture')

    def test_invalid_unbounded_or_excessive_limits_never_send_http(self):
        invalid = ['0', '-1', '-2', 'inf', 'nan', '1.5', '', '1048577', '9' * 5000]
        for key in ('OLLAMA_NUM_CTX', 'OLLAMA_NUM_PREDICT', 'OLLAMA_MIN_OUTPUT_RESERVE'):
            for value in invalid:
                with self.subTest(key=key, value=value[:20]), patch.dict(os.environ, {key: value}), patch('engine.providers.urlopen') as request:
                    with self.assertRaises(ProviderContextError):
                        OllamaProvider().generate('small prompt')
                    request.assert_not_called()
        for value in ('-1', 'nan', '1048577'):
            with self.subTest(overhead=value), patch.dict(os.environ, {'OLLAMA_CONTEXT_OVERHEAD': value}), patch('engine.providers.urlopen') as request:
                with self.assertRaises(ProviderContextError):
                    OllamaProvider().generate('small prompt')
                request.assert_not_called()

    def test_output_and_template_reserves_cannot_consume_the_input_allocation(self):
        for output, overhead in [('1024', '0'), ('896', '128'), ('900', '128')]:
            with self.subTest(output=output, overhead=overhead), patch.dict(os.environ, {'OLLAMA_NUM_PREDICT': output, 'OLLAMA_CONTEXT_OVERHEAD': overhead}), patch('engine.providers.urlopen') as request:
                with self.assertRaisesRegex(ProviderContextError, 'leaves no input budget'):
                    OllamaProvider().generate('x')
                request.assert_not_called()

    def test_admitted_request_keeps_prompt_model_limits_and_refusal_flags(self):
        observed = []
        def request(req, timeout):
            if req.full_url.endswith('/api/show'):
                return Response(MODEL_METADATA)
            observed.append(json.loads(req.data))
            return Response({'response': '{"summary":"fixture","writes":[]}', 'done': True, 'done_reason': 'stop', 'prompt_eval_count': 3, 'eval_count': 2})
        text = 'é' * 320
        with patch('engine.providers.urlopen', request):
            result = OllamaProvider().generate(text, context={'model': 'fixture-model'})
        self.assertEqual(observed[0]['prompt'], text)
        self.assertEqual(observed[0]['model'], 'fixture-model')
        self.assertEqual(observed[0]['options']['num_ctx'], 1024)
        self.assertEqual(observed[0]['options']['num_predict'], 256)
        self.assertIs(observed[0]['truncate'], False)
        self.assertIs(observed[0]['shift'], False)
        self.assertEqual(result.metadata['context_admission']['prompt_utf8_bytes'], 640)
        self.assertEqual((result.input_tokens, result.output_tokens), (3, 2))

    def test_finite_stage_and_mission_budget_cap_the_single_ollama_call(self):
        observed = []
        def request(req, timeout):
            if req.full_url.endswith('/api/show'):
                return Response(MODEL_METADATA)
            observed.append(json.loads(req.data))
            return Response({'response': '{"summary":"fixture","writes":[]}', 'done': True,
                             'done_reason': 'stop', 'prompt_eval_count': 3, 'eval_count': 2})
        with patch.dict(os.environ, {'OLLAMA_MIN_OUTPUT_RESERVE': '64'}), patch('engine.providers.urlopen', request):
            result = OllamaProvider().generate('x' * 100, context={
                'stage_tokens_remaining': 400, 'mission_tokens_remaining': 350})
        self.assertEqual(observed[0]['options']['num_predict'], 122)
        self.assertEqual(result.metadata['context_admission']['num_predict'], 122)
        self.assertTrue(result.metadata['context_admission']['budget_output_cap_reduced'])

    def test_exhausted_or_unknown_finite_budget_refuses_before_http(self):
        for remaining in (200, 0, None, True, -1):
            with self.subTest(remaining=remaining), patch('engine.providers.urlopen') as request:
                with self.assertRaisesRegex(ProviderContextError, 'BUDGET_ADMISSION_BLOCKED'):
                    OllamaProvider().generate('x' * 100, context={'stage_tokens_remaining': remaining})
                request.assert_not_called()

    def test_finite_limit_without_remaining_count_refuses_before_http(self):
        for finite_key in ('stage_token_limit_finite', 'mission_token_budget_finite'):
            for flag in (True, 1, 'true', None):
                with self.subTest(finite_key=finite_key, flag=flag), patch('engine.providers.urlopen') as request:
                    with self.assertRaisesRegex(ProviderContextError, 'BUDGET_ADMISSION_BLOCKED'):
                        OllamaProvider().generate('short', context={finite_key: flag})
                    request.assert_not_called()

    def test_unlimited_engine_budget_does_not_masquerade_as_unknown_usage(self):
        observed = []
        def request(req, timeout):
            if req.full_url.endswith('/api/show'):
                return Response(MODEL_METADATA)
            observed.append(json.loads(req.data))
            return Response({'response': '{}', 'done': True, 'done_reason': 'stop',
                             'prompt_eval_count': 3, 'eval_count': 2})
        context = {'stage_token_limit_finite': False, 'stage_tokens_remaining': None,
                   'mission_token_budget_finite': False, 'mission_tokens_remaining': None}
        with patch('engine.providers.urlopen', request):
            OllamaProvider().generate('short', context=context)
        self.assertEqual(observed[0]['options']['num_predict'], 256)

    def test_eleven_thousand_token_qa_budget_refuses_exhausted_round(self):
        with patch.dict(os.environ, {'OLLAMA_NUM_CTX': '8192', 'OLLAMA_NUM_PREDICT': '4096',
                                     'OLLAMA_CONTEXT_OVERHEAD': '256', 'OLLAMA_MIN_OUTPUT_RESERVE': '1024'}):
            with patch('engine.providers.urlopen') as request:
                with self.assertRaisesRegex(ProviderContextError, 'BUDGET_ADMISSION_BLOCKED'):
                    OllamaProvider().generate('x' * 6000, context={
                        'stage_token_limit_finite': True, 'stage_tokens_remaining': 6200,
                        'mission_token_budget_finite': True, 'mission_tokens_remaining': 50000})
                request.assert_not_called()

    def test_eleven_thousand_token_qa_budget_fails_engine_before_host_action(self):
        fixture = self.fixture()
        with patch.dict(os.environ, {'OLLAMA_NUM_CTX': '8192', 'OLLAMA_NUM_PREDICT': '4096',
                                     'OLLAMA_CONTEXT_OVERHEAD': '256', 'OLLAMA_MIN_OUTPUT_RESERVE': '1024'}):
            mission = fixture.engine.create_mission('QA budget fixture', 'No external actions.',
                'core_handoff', 'manual', stage_token_limit=11000)
            # Reproduce a QA stage with prior observed QA proposal usage. The
            # original failed mission is never loaded or changed by this fixture.
            mission['next_stage_id'] = 'qa'
            mission['policy_proposal_usage'] = {'input_tokens': 10500, 'output_tokens': 0}
            mission['tokens_used'] = 10500
            fixture.store.save()
            fixture.engine.provider = OllamaProvider()
            with patch('engine.providers.urlopen') as request:
                fixture.engine.step(mission['id'])
                request.assert_not_called()
        saved = next(row for row in StateStore(fixture.store.path, test_engine.default_state).state['missions']
                     if row['id'] == mission['id'])
        self.assertEqual(saved['status'], 'FAILED')
        self.assertIn('BUDGET_ADMISSION_BLOCKED', saved['error'])
        self.assertEqual(saved['steps'][-1]['stage_id'], 'qa')
        self.assertFalse(saved['steps'][-1].get('provider_calls'))
        self.assertEqual(saved['approval']['status'], 'NOT_REQUESTED')
        self.assertEqual(fixture.store.state['metrics']['budget_failures'], 1)

    def test_repair_and_commander_calls_cannot_bypass_admission(self):
        for context in ({'compact_json_repair': True}, {'agent': 'COMMANDER'}, {'model': 'other-model'}):
            with self.subTest(context=context), patch('engine.providers.urlopen') as request:
                with self.assertRaises(ProviderContextError):
                    OllamaProvider().generate('x' * 641, context=context)
                request.assert_not_called()

    def test_effective_output_cap_reduces_only_when_needed_and_never_below_minimum(self):
        with patch.dict(os.environ, {'OLLAMA_MIN_OUTPUT_RESERVE': '64'}):
            receipt = admit_ollama_prompt('x' * 800, 'fixture')
            self.assertEqual(receipt['requested_num_predict'], 256)
            self.assertEqual(receipt['num_predict'], 96)
            self.assertEqual(receipt['minimum_output_reserve'], 64)
            self.assertTrue(receipt['output_cap_reduced'])
            self.assertEqual(receipt['max_prompt_utf8_bytes'], 832)
            edge = admit_ollama_prompt('é' * 416, 'fixture')
            self.assertEqual(edge['num_predict'], 64)
            with self.assertRaises(ProviderContextError):
                admit_ollama_prompt('é' * 417, 'fixture')

    def test_requested_output_below_configured_minimum_is_not_increased(self):
        with patch.dict(os.environ, {'OLLAMA_NUM_PREDICT': '32'}):
            receipt = admit_ollama_prompt('x' * 100, 'fixture')
        self.assertEqual(receipt['minimum_output_reserve'], 32)
        self.assertEqual(receipt['num_predict'], 32)
        self.assertFalse(receipt['output_cap_reduced'])

    def test_oversized_real_engine_request_has_no_provider_usage_or_effects_after_restart(self):
        fixture = self.fixture()
        fixture.engine.provider = OllamaProvider()
        # Fitting known customer/stage context at creation does not survive
        # a later reduction in the configured allocation. Full requests still
        # require admission at execution, including after restart.
        with patch.dict(os.environ, {'OLLAMA_NUM_CTX': '8192'}):
            mission = fixture.engine.create_mission('Oversized context fixture', 'x' * 4000, run_mode='manual')
        with patch('engine.providers.urlopen') as request:
            outcome = fixture.engine.step(mission['id'])
            request.assert_not_called()
        self.assertIn('CONTEXT_ADMISSION_BLOCKED', outcome.get('error', ''))
        self.assertEqual(mission['status'], 'FAILED')
        self.assertEqual(mission['tokens_used'], 0)
        self.assertFalse(mission['steps'][-1].get('provider_calls'))
        self.assertEqual(fixture.store.state['metrics']['tool_writes'], 0)
        self.assertEqual(mission['approval']['status'], 'NOT_REQUESTED')
        recovered = StateStore(fixture.store.path, test_engine.default_state)
        saved = next(x for x in recovered.state['missions'] if x['id'] == mission['id'])
        self.assertEqual(saved['tokens_used'], 0)
        self.assertIn('CONTEXT_ADMISSION_BLOCKED', saved['error'])
        receipt = saved['steps'][-1]['context_admission_block']
        self.assertGreater(receipt['prompt_utf8_bytes'], receipt['max_prompt_utf8_bytes'])
        self.assertFalse(receipt['provider_input_retention_verified'])
        self.assertFalse(saved['steps'][-1].get('provider_calls'))

    def test_default_config_admits_all_current_empty_role_prompts_with_bounded_output(self):
        fixture = self.fixture()
        mission = fixture.engine.create_mission('Default context probe', 'Local fixture only.', run_mode='manual')
        probes = {}
        defaults = {'OLLAMA_NUM_CTX': '8192', 'OLLAMA_NUM_PREDICT': '4096', 'OLLAMA_CONTEXT_OVERHEAD': '256', 'OLLAMA_MIN_OUTPUT_RESERVE': '1024'}
        for role in ('oracle', 'vector', 'forge', 'watchdog', 'shipper'):
            stage = {'id': 'probe', 'label': 'PROBE'}
            prompt = fixture.engine._build_prompt(role, mission, stage, '(no workspace files)')
            with patch.dict(os.environ, defaults), patch('engine.providers.urlopen') as request:
                receipt = admit_ollama_prompt(prompt, 'qwen3:8b')
                self.assertGreaterEqual(receipt['num_predict'], 1024)
                self.assertLessEqual(receipt['num_predict'], 4096)
                self.assertLessEqual(receipt['prompt_utf8_bytes'] + receipt['num_predict'] + receipt['template_token_reserve'], 8192)
                request.assert_not_called()
            probes[role] = receipt
        self.assertEqual(len(probes), 5)
        self.assertTrue(any(p['output_cap_reduced'] for p in probes.values()))

    def test_actual_engine_default_request_reaches_provider_with_explicit_bounded_cap(self):
        fixture = self.fixture()
        fixture.engine.provider = OllamaProvider()
        requests = []
        def request(req, timeout):
            if req.full_url.endswith('/api/show'):
                return Response(MODEL_METADATA)
            body = json.loads(req.data)
            requests.append(body)
            return Response({'response': json.dumps({'summary': 'Fixture result', 'writes': [{'path': 'intelligence/admitted.md', 'content': 'Physical fixture result'}]}), 'done': True, 'done_reason': 'stop', 'prompt_eval_count': 37, 'eval_count': 11})
        with patch.dict(os.environ, {'OLLAMA_NUM_CTX': '8192', 'OLLAMA_NUM_PREDICT': '4096', 'OLLAMA_CONTEXT_OVERHEAD': '256', 'OLLAMA_MIN_OUTPUT_RESERVE': '1024'}), patch('engine.providers.urlopen', request):
            mission = fixture.engine.create_mission('Ordinary default context', 'Local fixture only.', run_mode='manual')
            outcome = fixture.engine.step(mission['id'])
        self.assertNotIn('error', outcome, outcome)
        self.assertEqual(len(requests), 1)
        self.assertEqual(requests[0]['options']['num_ctx'], 8192)
        self.assertGreaterEqual(requests[0]['options']['num_predict'], 1024)
        self.assertLessEqual(requests[0]['options']['num_predict'], 4096)
        self.assertTrue((fixture.workspace.root(mission['id']) / 'intelligence/admitted.md').is_file())
        receipt = mission['steps'][-1]['provider_metadata']['context_admission']
        self.assertEqual(receipt['requested_num_predict'], 4096)
        self.assertTrue(receipt['output_cap_reduced'])
        self.assertEqual(mission['tokens_used'], 48)
        recovered = StateStore(fixture.store.path, test_engine.default_state)
        saved = next(x for x in recovered.state['missions'] if x['id'] == mission['id'])
        durable = saved['steps'][-1]['provider_calls'][-1]['context_admission']
        self.assertTrue(durable['output_cap_reduced'])
        self.assertEqual(durable['num_ctx'], 8192)
        self.assertNotIn('model', durable)

    def test_rejected_generation_retains_admission_receipt_and_observed_usage(self):
        with patch('engine.providers.urlopen', side_effect=[Response(MODEL_METADATA), Response({'response': '{}', 'done': True, 'done_reason': 'length', 'prompt_eval_count': 37, 'eval_count': 11})]):
            with self.assertRaises(ProviderResultRejected) as caught:
                OllamaProvider().generate('admitted short fixture')
        result = caught.exception.observed_result
        self.assertEqual(result.metadata['context_admission']['policy'], 'conservative_utf8_byte_budget_v1')
        self.assertEqual((result.input_tokens, result.output_tokens), (37, 11))
