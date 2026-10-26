"""Loopback-only eligibility checks for advertised local-model context bounds."""
import copy
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from engine.provider_context import ProviderContextError
from engine.providers import OllamaProvider
from engine.state import StateStore
from engine.state import utcnow
from engine.readiness import ReadinessError
from tests import test_engine
from tests import test_readiness


PRIVATE_MARKER = 'PRIVATE_MODEL_TEMPLATE_SYSTEM_DO_NOT_EXPORT'


class OllamaModelCapacityTests(unittest.TestCase):
    def setUp(self):
        self.requests = []
        self.models = ['qwen3:8b']
        self.metadata = {
            'model_info': {'general.architecture': 'llama', 'llama.context_length': 8192},
            'capabilities': ['completion'],
            'system': PRIVATE_MARKER, 'template': PRIVATE_MARKER,
            'modelfile': PRIVATE_MARKER, 'license': PRIVATE_MARKER,
        }
        self.raw_metadata = None
        self.raw_tags = None
        self.generation = {'response': '{"summary":"capacity fixture","writes":[]}',
                           'done': True, 'done_reason': 'stop',
                           'prompt_eval_count': 3, 'eval_count': 2}
        fixture = self

        class Handler(BaseHTTPRequestHandler):
            def reply(self, value):
                data = value if isinstance(value, bytes) else json.dumps(value).encode('utf-8')
                self.send_response(200)
                self.send_header('Content-Type', 'application/json')
                self.send_header('Content-Length', str(len(data)))
                self.end_headers()
                try:
                    self.wfile.write(data)
                except (BrokenPipeError, ConnectionResetError):
                    pass  # A bounded client can stop reading an oversized response.

            def do_GET(self):
                fixture.requests.append((self.path, None))
                if self.path == '/api/tags':
                    self.reply(fixture.raw_tags if fixture.raw_tags is not None else
                               {'models': [{'name': name} for name in fixture.models]})
                else:
                    self.send_error(404)

            def do_POST(self):
                size = int(self.headers.get('Content-Length', '0'))
                if size > 65536:
                    self.send_error(413)
                    return
                body = json.loads(self.rfile.read(size))
                fixture.requests.append((self.path, body))
                if self.path == '/api/show':
                    self.reply(fixture.raw_metadata if fixture.raw_metadata is not None else fixture.metadata)
                elif self.path == '/api/generate':
                    self.reply(fixture.generation)
                else:
                    self.send_error(404)

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, kwargs={'poll_interval': 0.01})
        self.thread.start()
        self.env = patch.dict(os.environ, {
            'OLLAMA_URL': f'http://127.0.0.1:{self.server.server_port}/api/generate',
            'OLLAMA_MODEL': 'qwen3:8b', 'OLLAMA_NUM_CTX': '8192',
            'OLLAMA_NUM_PREDICT': '4096', 'OLLAMA_MIN_OUTPUT_RESERVE': '1024',
            'OLLAMA_CONTEXT_OVERHEAD': '256',
        })
        self.env.start()

    def tearDown(self):
        self.env.stop()
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=3)
        self.assertFalse(self.thread.is_alive(), 'Owned provider fixture was not reaped')

    def calls(self, path):
        return [body for route, body in self.requests if route == path]

    def test_declared_allocation_cannot_exceed_selected_models_advertised_capacity(self):
        with patch.dict(os.environ, {'OLLAMA_NUM_CTX': '65536'}):
            before = dict(os.environ)
            with self.assertRaises(ProviderContextError) as caught:
                OllamaProvider().generate('A short prompt cannot justify an unsupported allocation.')
            self.assertEqual(dict(os.environ), before)
        self.assertEqual(self.calls('/api/show'), [{'model': 'qwen3:8b', 'verbose': False}])
        self.assertEqual(self.calls('/api/generate'), [])
        facts = caught.exception.admission
        self.assertEqual(facts['advertised_model_context'], 8192)
        self.assertTrue(facts['model_metadata_checked'])
        self.assertTrue(facts['completion_capability_advertised'])

    def test_matching_capacity_keeps_declared_limits_and_records_only_sanitized_facts(self):
        before = dict(os.environ)
        result = OllamaProvider().generate('Use the unchanged allocation.')
        self.assertEqual(dict(os.environ), before)
        self.assertEqual([route for route, _ in self.requests], ['/api/show', '/api/generate'])
        body = self.calls('/api/generate')[0]
        self.assertEqual(body['options']['num_ctx'], 8192)
        self.assertEqual(body['options']['num_predict'], 4096)
        self.assertFalse(body['truncate'])
        self.assertFalse(body['shift'])
        facts = result.metadata['context_admission']
        self.assertEqual(facts['advertised_model_context'], 8192)
        self.assertTrue(facts['model_metadata_checked'])
        self.assertTrue(facts['completion_capability_advertised'])
        self.assertNotIn(PRIVATE_MARKER, json.dumps(result.metadata))

    def test_invalid_or_oversized_prompt_is_refused_before_even_metadata_http(self):
        for changes, prompt in [({'OLLAMA_NUM_CTX': 'nan'}, 'small'), ({}, 'x' * 7000)]:
            with self.subTest(changes=changes), patch.dict(os.environ, changes):
                with self.assertRaises(ProviderContextError):
                    OllamaProvider().generate(prompt)
        self.assertEqual(self.requests, [])

    def test_missing_malformed_or_noncompletion_metadata_never_generates(self):
        invalid = [
            {},
            {'model_info': {'general.architecture': 'llama', 'llama.context_length': True}, 'capabilities': ['completion']},
            {'model_info': {'general.architecture': 'llama', 'llama.context_length': 0}, 'capabilities': ['completion']},
            {'model_info': {'general.architecture': 'llama', 'llama.context_length': 1048577}, 'capabilities': ['completion']},
            {'model_info': {'general.architecture': '../unsafe', '../unsafe.context_length': 8192}, 'capabilities': ['completion']},
            {'model_info': {'general.architecture': 'llama', 'llama.context_length': 8192}, 'capabilities': ['embedding']},
            {'model_info': {'general.architecture': 'llama', 'llama.context_length': 8192}, 'capabilities': 'completion'},
        ]
        for metadata in invalid:
            with self.subTest(metadata=metadata):
                self.metadata = metadata
                with self.assertRaises(ProviderContextError):
                    OllamaProvider().generate('A missing capability is not a capacity proof.')
        self.raw_metadata = b'{malformed-json'
        with self.assertRaises(ProviderContextError):
            OllamaProvider().generate('Malformed metadata must fail closed.')
        self.assertEqual(self.calls('/api/generate'), [])

    def test_metadata_response_is_bounded_instead_of_becoming_prompt_or_log_content(self):
        oversized = copy.deepcopy(self.metadata)
        oversized['template'] = PRIVATE_MARKER * 40000
        self.raw_metadata = json.dumps(oversized).encode()
        with self.assertRaises(ProviderContextError) as caught:
            OllamaProvider().generate('Do not process an unbounded metadata response.')
        self.assertNotIn(PRIVATE_MARKER, str(caught.exception))
        self.assertNotIn(PRIVATE_MARKER, json.dumps(caught.exception.admission))
        self.assertEqual(self.calls('/api/generate'), [])

    def test_ambiguous_capacity_or_capability_metadata_never_dispatches_generation(self):
        valid_info = '"model_info":{"general.architecture":"llama","llama.context_length":8192}'
        invalid = [
            '{"model_info":{"general.architecture":"llama","llama.context_length":4096,"llama.context_length":8192},"capabilities":["completion"]}',
            '{' + valid_info + ',"capabilities":["embedding"],"capabilities":["completion"]}',
            '{"model_info":{},' + valid_info + ',"capabilities":["completion"]}',
            '{' + valid_info + ',"capabilities":["completion"],"private":NaN}',
            '{' + valid_info + ',"capabilities":["completion"],"private":Infinity}',
            '{' + valid_info + ',"capabilities":["completion"],"private":-Infinity}',
            '{' + valid_info + ',"capabilities":["completion"],"private":{"a":0,"\\u0061":1}}',
            '[]', 'null',
        ]
        for metadata in invalid:
            with self.subTest(metadata=metadata):
                self.raw_metadata = metadata.encode()
                with self.assertRaises(ProviderContextError) as caught:
                    OllamaProvider().generate('Conflicting server facts are not eligibility evidence.')
                self.assertFalse(caught.exception.admission['model_metadata_checked'])
        self.assertEqual(self.calls('/api/generate'), [])

    def test_ambiguous_tag_inventory_cannot_advertise_provider_health(self):
        self.raw_tags = b'{"models":[],"models":[{"name":"qwen3:8b"}]}'
        status = OllamaProvider().status()
        self.assertFalse(status['ok'])
        self.assertEqual(self.calls('/api/show'), [])
        self.assertEqual(self.calls('/api/generate'), [])

    def test_ambiguous_model_metadata_cannot_advertise_provider_health(self):
        self.raw_metadata = b'{"model_info":{"general.architecture":"llama","llama.context_length":4096,"llama.context_length":8192},"capabilities":["completion"]}'
        status = OllamaProvider().status()
        self.assertFalse(status['ok'])
        self.assertNotIn('llama.context_length', json.dumps(status))
        self.assertEqual(self.calls('/api/generate'), [])

    def test_engine_ambiguous_metadata_refusal_is_durable_and_has_no_output(self):
        fixture = test_engine.EngineTests(methodName='runTest')
        fixture.setUp()
        self.addCleanup(fixture.tearDown)
        fixture.engine.provider = OllamaProvider()
        mission = fixture.engine.create_mission('Unambiguous eligibility', 'Fixture only.', run_mode='manual')
        self.raw_metadata = b'{"model_info":{"general.architecture":"llama","llama.context_length":4096,"llama.context_length":8192},"capabilities":["completion"],"system":"PRIVATE_MODEL_TEMPLATE_SYSTEM_DO_NOT_EXPORT"}'
        fixture.engine.step(mission['id'])
        recovered = StateStore(fixture.store.path, test_engine.default_state)
        saved = next(row for row in recovered.state['missions'] if row['id'] == mission['id'])
        self.assertEqual(saved['status'], 'FAILED')
        self.assertEqual(saved['tokens_used'], 0)
        self.assertFalse(saved['steps'][-1].get('provider_calls'))
        self.assertFalse(saved['steps'][-1]['context_admission_block']['model_metadata_checked'])
        self.assertEqual(self.calls('/api/generate'), [])
        self.assertEqual(fixture.store.state['metrics']['tool_writes'], 0)
        self.assertFalse(list((fixture.workspace.root(mission['id']) / 'intelligence').glob('*')))
        self.assertNotIn(PRIVATE_MARKER, json.dumps(saved))

    def test_trickled_metadata_obeys_deadline_before_any_generation_dispatch(self):
        class Trickle:
            def __enter__(self):
                return self
            def __exit__(self, *args):
                return False
            def read(self, size):
                return b'{'
            read1 = read

        clock = SimpleNamespace(monotonic=Mock(side_effect=[0.0, 1.0, 4.0]))
        with patch('engine.providers.time', clock), patch('engine.providers.urlopen', return_value=Trickle()) as request:
            with self.assertRaises(ProviderContextError) as caught:
                OllamaProvider().generate('Refuse a metadata stream beyond its deadline.')
        self.assertEqual(clock.monotonic.call_count, 3)
        self.assertEqual(request.call_count, 1)
        self.assertTrue(request.call_args.args[0].full_url.endswith('/api/show'))
        self.assertFalse(caught.exception.admission['model_metadata_checked'])
        self.assertEqual(self.calls('/api/generate'), [])

    def test_role_override_queries_and_generates_with_that_exact_selected_model(self):
        result = OllamaProvider().generate('Role-local model selection.', context={'model': 'role/model:small'})
        self.assertEqual(self.calls('/api/show')[0]['model'], 'role/model:small')
        self.assertEqual(self.calls('/api/generate')[0]['model'], 'role/model:small')
        self.assertEqual(result.metadata['model'], 'role/model:small')

    def test_reused_provider_does_not_cache_a_mutable_tags_positive_capacity(self):
        provider = OllamaProvider()
        provider.generate('The first observation fits.')
        self.metadata['model_info']['llama.context_length'] = 4096
        with self.assertRaises(ProviderContextError):
            provider.generate('The same tag now advertises a smaller model.')
        self.assertEqual(len(self.calls('/api/show')), 2)
        self.assertEqual(len(self.calls('/api/generate')), 1)

    def test_status_requires_exact_latest_or_explicit_tag_instead_of_any_size_variant(self):
        cases = [
            ('qwen3', ['qwen3:8b'], False),
            ('qwen3', ['qwen3:latest'], True),
            ('namespace/qwen3', ['namespace/qwen3:latest'], True),
            ('registry.example:5000/namespace/qwen3', ['registry.example:5000/namespace/qwen3:latest'], True),
            ('qwen3:8b', ['qwen3:1.7b'], False),
            ('qwen3:8b', ['qwen3:8b'], True),
        ]
        for selected, installed, expected in cases:
            with self.subTest(selected=selected, installed=installed), patch.dict(os.environ, {'OLLAMA_MODEL': selected}):
                self.models = installed
                self.assertEqual(OllamaProvider().status()['ok'], expected)

    def test_status_cannot_advertise_ready_when_exact_models_capacity_is_unknown(self):
        self.metadata = {}
        status = OllamaProvider().status()
        self.assertFalse(status['ok'])
        self.assertNotIn(PRIVATE_MARKER, json.dumps(status))
        self.assertEqual(self.calls('/api/generate'), [])

    def test_workflow_floor_cannot_mask_ineligible_model_when_arming_recurring_work(self):
        case = test_readiness.RevenueReadinessTests(methodName='runTest')
        case.setUp()
        self.addCleanup(case.tearDown)
        doctor = case.doctor(OllamaProvider(), host_tools=test_readiness.FakeHostWeb())
        doctor._state['web_probe'] = {'ok': True, 'ts': utcnow(), 'detail': 'fixture-only web receipt'}
        with patch.dict(os.environ, {'OLLAMA_NUM_CTX': '65536'}):
            snapshot = doctor.snapshot()
            self.assertTrue(snapshot['local_context']['ok'])
            self.assertFalse(snapshot['ready_to_arm'])
            health = next(row for row in snapshot['checks'] if row['id'] == 'provider_health')
            self.assertFalse(health['ok'])
            with self.assertRaises(ReadinessError):
                doctor.arm_revenue()
        self.assertFalse(case.automation.schedules)
        self.assertEqual(doctor.revenue.calls, 0)
        self.assertEqual(self.calls('/api/generate'), [])

    def test_actual_engine_capacity_refusal_survives_restart_without_output_or_token_claims(self):
        fixture = test_engine.EngineTests(methodName='runTest')
        fixture.setUp()
        self.addCleanup(fixture.tearDown)
        fixture.engine.provider = OllamaProvider()
        mission = fixture.engine.create_mission('Capacity refusal fixture', 'No live model call.', run_mode='manual')
        self.metadata['model_info']['llama.context_length'] = 4096
        result = fixture.engine.step(mission['id'])
        self.assertIn('CONTEXT_ADMISSION_BLOCKED', result.get('error', ''))
        self.assertEqual(mission['status'], 'FAILED')
        self.assertEqual(mission['tokens_used'], 0)
        self.assertEqual(fixture.store.state['metrics']['tool_writes'], 0)
        self.assertEqual(self.calls('/api/generate'), [])
        self.assertFalse(list((fixture.workspace.root(mission['id']) / 'intelligence').glob('*')))
        recovered = StateStore(fixture.store.path, test_engine.default_state)
        saved = next(row for row in recovered.state['missions'] if row['id'] == mission['id'])
        self.assertEqual(saved['tokens_used'], 0)
        self.assertFalse(saved['steps'][-1].get('provider_calls'))
        facts = saved['steps'][-1]['context_admission_block']
        self.assertEqual(facts['advertised_model_context'], 4096)
        self.assertTrue(facts['model_metadata_checked'])
        self.assertTrue(facts['completion_capability_advertised'])
        self.assertNotIn(PRIVATE_MARKER, json.dumps(saved))


if __name__ == '__main__':
    unittest.main()
