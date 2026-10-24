"""Loopback-only acceptance for incomplete local-model generation receipts."""
import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import threading
import unittest
from unittest.mock import patch

from engine.providers import OllamaProvider, ProviderResultRejected
from engine.state import StateStore
from tests import test_engine
from tests.ollama_fixture import MODEL_METADATA


class OllamaCompletionAcceptanceTests(unittest.TestCase):
    def setUp(self):
        self.requests = []
        self.payload = {
            'response': json.dumps({'summary': 'Fixture output', 'writes': [
                {'path': 'intelligence/rejected.md', 'content': 'Never apply incomplete generation.'}
            ]}),
            'prompt_eval_count': 37, 'eval_count': 11, 'done': True, 'done_reason': 'stop',
        }
        fixture = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                request = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                if self.path == '/api/show':
                    payload = MODEL_METADATA
                else:
                    fixture.requests.append(request)
                    payload = fixture.payload
                body = json.dumps(payload).encode('utf-8')
                self.send_response(200)
                self.send_header('Content-Type', 'application/json')
                self.send_header('Content-Length', str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, kwargs={'poll_interval': 0.01})
        self.thread.start()
        self.env = patch.dict(os.environ, {
            'OLLAMA_URL': 'http://127.0.0.1:%d/api/generate' % self.server.server_port,
            'OLLAMA_MODEL': 'qwen3:8b', 'OLLAMA_NUM_CTX': '8192', 'OLLAMA_NUM_PREDICT': '4096',
            'OLLAMA_CONTEXT_OVERHEAD': '256',
            'OLLAMA_MIN_OUTPUT_RESERVE': '1024',
        })
        self.env.start()

    def tearDown(self):
        self.env.stop()
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=3)
        self.assertFalse(self.thread.is_alive(), 'Owned loopback provider fixture did not stop')

    def generate(self):
        return OllamaProvider().generate('Return the truthful fixture envelope.')

    def rejected(self):
        with self.assertRaises(ProviderResultRejected) as caught:
            self.generate()
        observed = caught.exception.observed_result
        self.assertEqual(observed.text, self.payload['response'])
        self.assertEqual((observed.input_tokens, observed.output_tokens), (37, 11))
        self.assertEqual(observed.metadata.get('done'), self.payload.get('done'))
        self.assertEqual(observed.metadata.get('done_reason'), self.payload.get('done_reason'))
        return caught.exception

    def test_length_finish_rejects_even_valid_action_json_and_retains_usage(self):
        self.payload['done_reason'] = 'length'
        self.rejected()
        self.assertEqual(len(self.requests), 1)

    def test_explicit_incomplete_rejects_with_or_without_stop_reason(self):
        self.payload['done'] = False
        for reason in ('stop', None):
            with self.subTest(reason=reason):
                if reason is None:
                    self.payload.pop('done_reason', None)
                else:
                    self.payload['done_reason'] = reason
                self.rejected()

    def test_malformed_completion_flag_cannot_claim_true(self):
        for value in (0, 1, None, 'true'):
            with self.subTest(value=value):
                self.payload['done'] = value
                self.rejected()

    def test_unknown_or_non_generation_finish_reason_cannot_claim_success(self):
        for value in ('load', 'unload', 'unknown', None, 3):
            with self.subTest(reason=value):
                self.payload['done_reason'] = value
                self.rejected()

    def test_known_complete_generation_is_accepted_with_completion_metadata(self):
        result = self.generate()
        self.assertEqual(result.text, self.payload['response'])
        self.assertTrue(result.metadata['done'])
        self.assertEqual(result.metadata['done_reason'], 'stop')
        self.assertEqual((result.input_tokens, result.output_tokens), (37, 11))

    def test_legacy_omitted_completion_fields_remain_compatible(self):
        self.payload.pop('done')
        self.payload.pop('done_reason')
        result = self.generate()
        self.assertEqual(result.text, self.payload['response'])
        self.assertNotIn('done', result.metadata)
        self.assertNotIn('done_reason', result.metadata)

    def fixture_engine(self):
        fixture = test_engine.EngineTests(methodName='runTest')
        fixture.setUp()
        self.addCleanup(fixture.tearDown)
        return fixture

    def test_engine_rejects_writes_without_repair_and_persists_usage_across_restart(self):
        fixture = self.fixture_engine()
        fixture.engine.provider = OllamaProvider()
        self.payload['done_reason'] = 'length'
        mission = fixture.engine.create_mission('Incomplete local generation', 'Use only local fixture data.', run_mode='manual')

        result = fixture.engine.step(mission['id'])

        self.assertIn('error', result)
        self.assertEqual(mission['status'], 'FAILED')
        self.assertEqual(len(self.requests), 1, 'Known incomplete generation must not enter syntax repair')
        self.assertFalse((fixture.workspace.root(mission['id']) / 'intelligence/rejected.md').exists())
        self.assertEqual(mission['tokens_used'], 48)
        self.assertEqual(fixture.store.state['metrics']['tool_writes'], 0)
        saved = StateStore(fixture.store.path, test_engine.default_state)
        recovered = next(row for row in saved.state['missions'] if row['id'] == mission['id'])
        self.assertEqual(recovered['tokens_used'], 48)
        self.assertEqual(recovered['steps'][-1]['raw_output'], self.payload['response'])
        self.assertFalse(recovered['steps'][-1]['provider_calls'][0]['provider_returned_normally'])
        self.assertEqual((saved.state['metrics']['input_tokens'], saved.state['metrics']['output_tokens']), (37, 11))

    def test_valid_qa_pass_cannot_create_approval_after_length_finish(self):
        fixture = self.fixture_engine()
        mission = fixture.engine.create_mission('Incomplete QA fixture', 'Build an ordinary local artifact.', run_mode='manual')
        fixture.run_manual_to_approval(mission['id'])
        approval_requests = fixture.store.state['metrics'].get('approval_requests', 0)
        mission.update(next_stage_id='qa', status='PAUSED', approval={'status': 'NOT_REQUESTED'})
        fixture.engine.provider = OllamaProvider()
        self.payload.update(done=True, done_reason='length', response=json.dumps({
            'decision': 'PASS', 'reasons': [], 'instructions': '',
            'inspected_paths': ['output/deliverable.md'], 'writes': [],
        }))

        # This test's multi-stage fixture has substantial QA history. Allocate
        # enough context explicitly so completion rejection remains its subject;
        # default real role prompts and bounded ordinary calls are covered by
        # test_provider_context_admission instead of bypassing that guard.
        with patch.dict(os.environ, {'OLLAMA_NUM_CTX': '32768'}):
            result = fixture.engine.step(mission['id'])

        self.assertIn('error', result)
        self.assertEqual(mission['status'], 'FAILED')
        self.assertEqual(mission['approval']['status'], 'NOT_REQUESTED')
        self.assertEqual(fixture.store.state['metrics'].get('approval_requests', 0), approval_requests)
        self.assertEqual(len(self.requests), 1)

    def test_empty_completed_response_preserves_engine_usage_across_restart(self):
        fixture = self.fixture_engine()
        fixture.engine.provider = OllamaProvider()
        self.payload['response'] = '   '
        mission = fixture.engine.create_mission('Empty local generation', 'Use only local fixture data.', run_mode='manual')

        result = fixture.engine.step(mission['id'])

        self.assertIn('Ollama response was empty', result.get('error', ''))
        self.assertEqual(mission['status'], 'FAILED')
        self.assertEqual(len(self.requests), 1)
        self.assertEqual(fixture.store.state['metrics']['tool_writes'], 0)
        self.assertFalse((fixture.workspace.root(mission['id']) / 'intelligence/rejected.md').exists())
        saved = StateStore(fixture.store.path, test_engine.default_state)
        recovered = next(row for row in saved.state['missions'] if row['id'] == mission['id'])
        self.assertEqual(recovered['tokens_used'], 48)
        self.assertEqual(recovered['steps'][-1]['raw_output'], '')
        self.assertFalse(recovered['steps'][-1]['provider_calls'][0]['provider_returned_normally'])
        self.assertEqual((saved.state['metrics']['input_tokens'], saved.state['metrics']['output_tokens']), (37, 11))
