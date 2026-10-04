import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch

from engine.providers import ProviderResult, StarNetProvider

KEY = '0123456789abcdef0123456789abcdef'


class FakeStarNet(BaseHTTPRequestHandler):
    calls = []

    def log_message(self, *args):
        return

    def _json(self, code, payload):
        raw = json.dumps(payload).encode('utf-8')
        self.send_response(code)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        if self.path == '/health':
            return self._json(200, {'status': 'ok', 'name': 'fake-starnet'})
        if self.path == '/v1/models':
            if self.headers.get('Authorization') != f'Bearer {KEY}':
                return self._json(401, {'error': {'message': 'bad key'}})
            return self._json(200, {'object': 'list', 'data': [{'id': 'starnet-agent'}, {'id': 'Oracle Prime'}]})
        if self.path == '/v1/capabilities':
            return self._json(200, {'endpoints': {'chat_completions': '/v1/chat/completions'}})
        return self._json(404, {'error': 'not found'})

    def do_POST(self):
        if self.path == '/v1/runs':
            return self._json(404, {'error': {'message': 'older build'}})
        if self.path != '/v1/chat/completions':
            return self._json(404, {'error': 'not found'})
        n = int(self.headers.get('Content-Length', '0'))
        body = json.loads(self.rfile.read(n) or b'{}')
        self.__class__.calls.append({
            'authorization': self.headers.get('Authorization'),
            'session': self.headers.get('X-StarNet-Session-Id'),
            'body': body,
        })
        if self.headers.get('Authorization') != f'Bearer {KEY}':
            return self._json(401, {'error': {'message': 'bad key'}})
        content = json.dumps({'summary': 'real bridge response', 'writes': []})
        return self._json(200, {
            'id': 'chatcmpl-test',
            'object': 'chat.completion',
            'choices': [{'index': 0, 'message': {'role': 'assistant', 'content': content}, 'finish_reason': 'stop'}],
            'usage': {'prompt_tokens': 123, 'completion_tokens': 45, 'total_tokens': 168},
            'starnet': {'status': 'completed', 'completed': True, 'reason': 'done'},
        })


class FakeStarNetAsync(BaseHTTPRequestHandler):
    calls = []
    run_id = 'run_native_projection_001'

    def log_message(self, *args):
        return

    def _json(self, code, payload):
        raw = json.dumps(payload).encode('utf-8')
        self.send_response(code)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _auth(self):
        return self.headers.get('Authorization') == f'Bearer {KEY}'

    def do_GET(self):
        if self.path == '/health':
            return self._json(200, {'status': 'ok', 'platform': 'starnet-agent'})
        if self.path == '/v1/models':
            return self._json(200, {'object': 'list', 'data': [
                {'id': 'starnet-agent'}, {'id': 'ORACLE'}, {'id': 'VECTOR'}, {'id': 'FORGE'}, {'id': 'WATCHDOG'}, {'id': 'SHIPPING'},
            ]})
        if self.path == '/v1/capabilities':
            return self._json(200, {'endpoints': {'runs': '/v1/runs', 'run_events': '/v1/runs/{run_id}/events'}})
        if self.path == f'/v1/runs/{self.run_id}':
            return self._json(200, {
                'object': 'starnet.run', 'run_id': self.run_id, 'status': 'completed',
                'output': json.dumps({'summary': 'native async bridge', 'writes': []}),
                'usage': {'prompt_tokens': 50, 'completion_tokens': 20, 'total_tokens': 70},
                'starnet': {'status': 'completed', 'completed': True, 'reason': 'done'},
            })
        if self.path == f'/v1/runs/{self.run_id}/events':
            if not self._auth():
                return self._json(401, {'error': {'message': 'bad key'}})
            events = [
                {'event': 'run.started', 'run_id': self.run_id, 'timestamp': 1},
                {'event': 'tool.started', 'run_id': self.run_id, 'timestamp': 2, 'tool': 'web.search', 'call_id': 'c1'},
                {'event': 'tool.completed', 'run_id': self.run_id, 'timestamp': 3, 'tool': 'web.search', 'call_id': 'c1', 'duration_ms': 12, 'error': False},
                {'event': 'message.delta', 'run_id': self.run_id, 'timestamp': 4, 'delta': '{"summary":'},
                {
                    'event': 'run.completed', 'run_id': self.run_id, 'timestamp': 5,
                    'output': json.dumps({'summary': 'native async bridge', 'writes': []}),
                    'usage': {'prompt_tokens': 50, 'completion_tokens': 20, 'total_tokens': 70},
                    'starnet': {'status': 'completed', 'completed': True, 'reason': 'done'},
                },
            ]
            raw = ''.join('data: ' + json.dumps(ev) + '\n\n' for ev in events).encode('utf-8')
            self.send_response(200)
            self.send_header('Content-Type', 'text/event-stream')
            self.send_header('Content-Length', str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
            return
        return self._json(404, {'error': 'not found'})

    def do_POST(self):
        if self.path == '/v1/runs':
            n = int(self.headers.get('Content-Length', '0'))
            body = json.loads(self.rfile.read(n) or b'{}')
            self.__class__.calls.append({
                'authorization': self.headers.get('Authorization'),
                'session': self.headers.get('X-StarNet-Session-Id'),
                'body': body,
            })
            if not self._auth():
                return self._json(401, {'error': {'message': 'bad key'}})
            return self._json(202, {'run_id': self.run_id, 'status': 'started'})
        if self.path == f'/v1/runs/{self.run_id}/stop':
            return self._json(200, {'run_id': self.run_id, 'status': 'stopping'})
        return self._json(404, {'error': 'not found'})


class StarNetProviderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        FakeStarNet.calls = []
        cls.server = ThreadingHTTPServer(('127.0.0.1', 0), FakeStarNet)
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

        FakeStarNetAsync.calls = []
        cls.async_server = ThreadingHTTPServer(('127.0.0.1', 0), FakeStarNetAsync)
        cls.async_port = cls.async_server.server_address[1]
        cls.async_thread = threading.Thread(target=cls.async_server.serve_forever, daemon=True)
        cls.async_thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown(); cls.server.server_close()
        cls.async_server.shutdown(); cls.async_server.server_close()

    def test_sync_fallback_bridge_auth_session_roster_mapping_and_usage(self):
        env = {
            'STARNET_BASE_URL': f'http://127.0.0.1:{self.port}',
            'STARNET_API_KEY': KEY,
            'STARNET_MODEL': 'starnet-agent',
            'STARNET_AGENT_ORACLE': 'Oracle Prime',
            'STARNET_ASYNC_RUNS': '1',
        }
        with patch.dict('os.environ', env, clear=False):
            provider = StarNetProvider()
            status = provider.status()
            self.assertTrue(status['ok'])
            self.assertIn('Oracle Prime', status['models'])
            result = provider.generate('Return structured JSON.', context={
                'agent_id': 'oracle', 'mission_id': 'mission-1234567890',
            })
        self.assertEqual(result.input_tokens, 123)
        self.assertEqual(result.output_tokens, 45)
        self.assertEqual(result.metadata['model'], 'Oracle Prime')
        self.assertEqual(result.metadata['transport'], 'chat_completions')
        call = FakeStarNet.calls[-1]
        self.assertEqual(call['authorization'], f'Bearer {KEY}')
        self.assertTrue(call['session'].startswith('ultron-mission-1234567890-oracle'))
        self.assertEqual(call['body']['model'], 'Oracle Prime')

    def test_native_async_runs_stream_tool_events_and_auto_map_named_agents(self):
        env = {
            'STARNET_BASE_URL': f'http://127.0.0.1:{self.async_port}',
            'STARNET_API_KEY': KEY,
            'STARNET_MODEL': 'starnet-agent',
            'STARNET_ASYNC_RUNS': '1',
        }
        events = []
        with patch.dict('os.environ', env, clear=False):
            provider = StarNetProvider()
            # Deliberately execute before status(): first-run roster discovery must auto-map ORACLE.
            result = provider.generate('Return structured JSON.', context={
                'agent_id': 'oracle', 'mission_id': 'native-123', 'event_sink': events.append,
            })
        self.assertEqual(result.input_tokens, 50)
        self.assertEqual(result.output_tokens, 20)
        self.assertEqual(result.metadata['transport'], 'async_runs')
        self.assertEqual(result.metadata['run_id'], FakeStarNetAsync.run_id)
        self.assertEqual(result.metadata['model'], 'ORACLE')
        status = provider.status()
        self.assertTrue(status['ok'])
        self.assertTrue(status['floor_roles_ready'])
        self.assertEqual(status['agent_map']['oracle'], 'ORACLE')
        self.assertEqual(status['agent_map']['shipper'], 'SHIPPING')
        self.assertEqual([x['event'] for x in result.metadata['tool_events']], ['tool.started', 'tool.completed'])
        names = [e.get('event') for e in events]
        self.assertIn('ultron.provider.run_created', names)
        self.assertIn('run.started', names)
        self.assertIn('tool.started', names)
        self.assertIn('tool.completed', names)
        self.assertIn('run.completed', names)
        call = FakeStarNetAsync.calls[-1]
        self.assertEqual(call['body']['model'], 'ORACLE')
        self.assertTrue(call['session'].startswith('ultron-native-123-oracle'))


    def test_interrupted_async_run_gets_one_safe_sync_retry(self):
        env = {
            'STARNET_BASE_URL': 'http://127.0.0.1:8787',
            'STARNET_API_KEY': KEY,
            'STARNET_MODEL': 'starnet-agent',
            'STARNET_AGENT_ORACLE': 'ORACLE',
            'STARNET_ASYNC_RUNS': '1',
            'STARNET_RETRY_INTERRUPTED': '1',
        }
        events = []
        with patch.dict('os.environ', env, clear=False):
            provider = StarNetProvider()
            recovered = ProviderResult(
                text=json.dumps({'summary': 'recovered', 'writes': []}),
                input_tokens=7,
                output_tokens=5,
                metadata={'provider': 'starnet', 'model': 'ORACLE', 'transport': 'chat_completions'},
            )
            with patch.object(
                provider,
                '_async_completion',
                side_effect=RuntimeError('StarNet run ended interrupted: local harness reset'),
            ) as async_call, patch.object(
                provider,
                '_sync_completion',
                return_value=recovered,
            ) as sync_call:
                result = provider.generate(
                    'Return structured JSON.',
                    context={'agent_id': 'oracle', 'mission_id': 'recover-123', 'event_sink': events.append},
                )
        self.assertEqual(async_call.call_count, 1)
        self.assertEqual(sync_call.call_count, 1)
        self.assertTrue(result.metadata['recovered_from_async_failure'])
        self.assertIn('interrupted', result.metadata['async_failure'])
        self.assertEqual(result.metadata['transport'], 'chat_completions')
        self.assertIn('ultron.provider.retry', [e.get('event') for e in events])

    def test_interrupted_async_run_does_not_retry_after_user_cancel(self):
        env = {
            'STARNET_BASE_URL': 'http://127.0.0.1:8787',
            'STARNET_API_KEY': KEY,
            'STARNET_MODEL': 'starnet-agent',
            'STARNET_AGENT_ORACLE': 'ORACLE',
            'STARNET_ASYNC_RUNS': '1',
            'STARNET_RETRY_INTERRUPTED': '1',
        }
        with patch.dict('os.environ', env, clear=False):
            provider = StarNetProvider()
            with patch.object(
                provider,
                '_async_completion',
                side_effect=RuntimeError('StarNet run ended interrupted: cancelled'),
            ), patch.object(provider, '_sync_completion') as sync_call:
                with self.assertRaises(RuntimeError):
                    provider.generate(
                        'Return structured JSON.',
                        context={'agent_id': 'oracle', 'mission_id': 'cancel-123', 'cancel_check': lambda: True},
                    )
        sync_call.assert_not_called()

    def test_commander_agent_context_routes_to_vector_instead_of_generic_openrouter_fallback(self):
        env = {
            'STARNET_BASE_URL': f'http://127.0.0.1:{self.async_port}',
            'STARNET_API_KEY': KEY,
            'STARNET_MODEL': 'starnet-agent',
            'STARNET_AGENT_VECTOR': 'VECTOR',
            'STARNET_AGENT_COMMANDER': 'VECTOR',
            'STARNET_ASYNC_RUNS': '1',
        }
        FakeStarNetAsync.calls = []
        with patch.dict('os.environ', env, clear=False):
            provider = StarNetProvider()
            result = provider.generate('Plan this Commander batch.', context={
                'agent': 'COMMANDER', 'workflow_id': 'commander_batch',
            })
        self.assertEqual(result.metadata['model'], 'VECTOR')
        call = FakeStarNetAsync.calls[-1]
        self.assertEqual(call['body']['model'], 'VECTOR')
        self.assertTrue(call['session'].endswith('-commander'))



if __name__ == '__main__':
    unittest.main()