"""No-network deadline, cancellation and post-creation retry acceptance."""
import io
import json
import unittest
from urllib.error import HTTPError
from unittest.mock import patch

from engine.providers import ProviderResult, ProviderResultRejected, StarNetProvider


class Stream:
    def __init__(self, lines):
        self.lines = lines
        self.closed = False

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.closed = True

    def __iter__(self):
        return iter(self.lines())


def event(name='run.completed', **fields):
    return ('data: ' + json.dumps({'event': name, 'run_id': 'fixture-run',
                                   'output': '{}', 'usage': {}, **fields}) + '\n').encode()


class StarNetDeadlineTests(unittest.TestCase):
    def setUp(self):
        self.clock = 0.0
        self.cancelled = False
        self.events = []
        self.requests = []
        self.stops = []
        self.provider = StarNetProvider.__new__(StarNetProvider)
        self.provider.base_url = 'http://fixture.invalid'
        self.provider.key = 'fixture-only-no-network-key'
        self.provider.max_run_seconds = 30
        self.provider.sse_read_timeout = 5
        self.provider.prefer_async = True
        self.provider.model = 'FIXTURE'
        self.provider.agent_map = {'oracle': 'FIXTURE'}
        self.provider._last_models = []
        self.provider._headers = lambda extra=None: extra or {}
        self.provider._request_json = self.request
        self.provider._stop_run = self.stop
        self.context = {'agent_id': 'oracle', 'mission_id': 'fixture',
                        'cancel_check': lambda: self.cancelled,
                        'event_sink': self.events.append}
        self.addCleanup(patch.stopall)
        patch('engine.providers.time.monotonic', side_effect=lambda: self.clock).start()
        patch('engine.providers.time.sleep', side_effect=self.advance).start()
        patch('engine.providers.urlopen', side_effect=AssertionError('unmocked fixture network call')).start()

    def advance(self, seconds):
        self.clock += seconds

    def request(self, path, **kwargs):
        self.requests.append((path, kwargs))
        if path == '/v1/runs':
            return {'run_id': 'fixture-run', 'status': 'started'}
        return {'status': 'completed', 'output': '{}', 'usage': {}}

    def stop(self, run_id):
        self.stops.append(run_id)
        return {'status': 'stopping'}

    def run_stream(self, lines):
        stream = Stream(lines)
        with patch('engine.providers.urlopen', return_value=stream):
            try:
                return self.provider.generate('fixture', context=self.context)
            finally:
                self.assertTrue(stream.closed)

    def assert_one_stop(self):
        self.assertEqual(self.stops, ['fixture-run'])
        stop_events = [e for e in self.events if e.get('event') == 'ultron.provider.stop_result']
        self.assertEqual(len(stop_events), 1)
        self.assertFalse(stop_events[0]['remote_terminal_verified'])

    def test_active_heartbeat_event_malformed_duplicate_and_done_lines_cannot_extend_deadline(self):
        for line in [b': heartbeat\n', event('message.delta'), b'data: broken\n',
                     b'data: []\n', b'data: [DONE]\n', b'data:\n', b'\n']:
            with self.subTest(line=line):
                self.clock = 0
                self.stops.clear()
                self.events.clear()
                def lines():
                    for _ in range(5):
                        self.advance(10)
                        yield line
                    yield event()
                with self.assertRaisesRegex(RuntimeError, 'timed out'):
                    self.run_stream(lines)
                self.assertEqual(self.clock, 30)
                self.assert_one_stop()
                self.assertNotIn('run.completed', [e.get('event') for e in self.events])

    def test_terminal_at_deadline_is_rejected_and_stream_closed(self):
        def lines():
            self.advance(30)
            yield event()
        with self.assertRaisesRegex(RuntimeError, 'timed out'):
            self.run_stream(lines)
        self.assert_one_stop()

    def test_cancellation_arriving_with_terminal_does_not_accept_success(self):
        def lines():
            self.cancelled = True
            yield event()
        with self.assertRaisesRegex(RuntimeError, 'cancelled'):
            self.run_stream(lines)
        self.assert_one_stop()
        self.assertNotIn('run.completed', [e.get('event') for e in self.events])

    def test_event_sink_cancellation_is_checked_before_terminal_acceptance(self):
        def sink(row):
            self.events.append(row)
            if row.get('event') == 'run.completed':
                self.cancelled = True
        self.context['event_sink'] = sink
        with self.assertRaisesRegex(RuntimeError, 'cancelled'):
            self.run_stream(lambda: [event()])
        self.assert_one_stop()

    def test_cancel_before_discovery_performs_no_request(self):
        self.cancelled = True
        self.provider.agent_map = {}
        with self.assertRaisesRegex(RuntimeError, 'cancelled'):
            self.provider.generate('fixture', context=self.context)
        self.assertEqual(self.requests, [])
        self.assertEqual(self.stops, [])

    def test_creation_latency_is_part_of_deadline(self):
        def slow_create(path, **kwargs):
            self.advance(35)
            return self.request(path, **kwargs)
        self.provider._request_json = slow_create
        with patch('engine.providers.urlopen') as network:
            with self.assertRaisesRegex(RuntimeError, 'timed out'):
                self.provider.generate('fixture', context=self.context)
        network.assert_not_called()
        self.assert_one_stop()

    def test_late_status_completion_is_not_accepted_or_swallowed(self):
        def status(path, **kwargs):
            if path != '/v1/runs':
                self.advance(31)
            return self.request(path, **kwargs)
        self.provider._request_json = status
        with self.assertRaisesRegex(RuntimeError, 'timed out'):
            self.run_stream(lambda: [])
        self.assert_one_stop()
        self.assertEqual(len(self.requests), 2)

    def test_reconnect_and_status_timeouts_use_remaining_budget(self):
        def lines():
            self.advance(29.5)
            return iter([])
        result = self.run_stream(lines)
        self.assertEqual(result.text, '{}')
        self.assertAlmostEqual(self.requests[-1][1]['timeout'], 0.5)

    def test_uncertain_stop_is_recorded_once_without_sync_retry(self):
        def unknown(run_id):
            self.stops.append(run_id)
            raise TimeoutError('fixture stop response lost')
        self.provider._stop_run = unknown
        def lines():
            self.advance(31)
            yield event()
        with patch.object(self.provider, '_sync_completion') as sync:
            with self.assertRaisesRegex(RuntimeError, 'requires reconciliation'):
                self.run_stream(lines)
        sync.assert_not_called()
        self.assert_one_stop()
        self.assertEqual(self.events[-1]['outcome'], 'uncertain')

    def test_sse_404_after_created_run_never_starts_sync_fallback(self):
        error = HTTPError('http://fixture.invalid/events', 404, 'fixture', {}, io.BytesIO(b'missing stream'))
        with patch('engine.providers.urlopen', side_effect=error), \
             patch.object(self.provider, '_sync_completion') as sync:
            with self.assertRaisesRegex(RuntimeError, 'SSE HTTP 404'):
                self.provider.generate('fixture', context=self.context)
        sync.assert_not_called()
        self.assertEqual([path for path, _ in self.requests], ['/v1/runs'])

    def test_compatibility_fallback_cannot_start_after_cancel(self):
        def refuse(path, **kwargs):
            self.cancelled = True
            error = RuntimeError('fixture creation HTTP 404')
            error.http_code = 404
            raise error
        self.provider._request_json = refuse
        with patch.object(self.provider, '_sync_completion') as sync:
            with self.assertRaisesRegex(RuntimeError, 'cancelled'):
                self.provider.generate('fixture', context=self.context)
        sync.assert_not_called()

    def test_cancelled_or_late_sync_response_rejects_content_but_retains_observed_usage(self):
        for reason in ['cancel', 'deadline']:
            with self.subTest(reason=reason):
                self.cancelled = False
                self.clock = 0
                def response(path, **kwargs):
                    if reason == 'cancel':
                        self.cancelled = True
                    else:
                        self.advance(31)
                    return {'id': 'fixture-sync', 'choices': [{'message': {'content': '{}'}}],
                            'usage': {'prompt_tokens': 12, 'completion_tokens': 8}}
                self.provider._request_json = response
                with self.assertRaises(ProviderResultRejected) as caught:
                    self.provider._sync_completion('fixture', context=self.context,
                                                   target_model='FIXTURE', session_id='fixture')
                result = caught.exception.observed_result
                self.assertEqual((result.input_tokens, result.output_tokens), (12, 8))

    def test_known_interrupted_usage_is_included_in_successful_retry(self):
        interrupted = ProviderResultRejected('StarNet run ended interrupted: fixture',
                                            ProviderResult(text='', input_tokens=9, output_tokens=4))
        with patch.object(self.provider, '_async_completion', side_effect=interrupted), \
             patch.object(self.provider, '_sync_completion', return_value=ProviderResult('{}', 7, 3)):
            result = self.provider.generate('fixture', context=self.context)
        self.assertEqual((result.input_tokens, result.output_tokens), (16, 7))

    def test_known_interrupted_usage_at_budget_limit_prevents_retry(self):
        interrupted = ProviderResultRejected('StarNet run ended interrupted: fixture',
                                            ProviderResult(text='', input_tokens=9, output_tokens=4))
        self.context['stage_tokens_remaining'] = 13
        with patch.object(self.provider, '_async_completion', side_effect=interrupted), \
             patch.object(self.provider, '_sync_completion') as sync:
            with self.assertRaisesRegex(ProviderResultRejected, 'stage token limit') as caught:
                self.provider.generate('fixture', context=self.context)
        sync.assert_not_called()
        self.assertEqual(caught.exception.observed_result.input_tokens, 9)

    def test_failed_retry_preserves_usage_from_both_observed_results(self):
        first = ProviderResultRejected('StarNet run ended interrupted: fixture', ProviderResult('', 9, 4))
        second = ProviderResultRejected('fixture sync failure', ProviderResult('', 7, 3))
        with patch.object(self.provider, '_async_completion', side_effect=first), \
             patch.object(self.provider, '_sync_completion', side_effect=second):
            with self.assertRaises(ProviderResultRejected) as caught:
                self.provider.generate('fixture', context=self.context)
        observed = caught.exception.observed_result
        self.assertEqual((observed.input_tokens, observed.output_tokens), (16, 7))

    def test_other_run_terminal_event_cannot_complete_this_request(self):
        with self.assertRaisesRegex(RuntimeError, 'run_id mismatch'):
            self.run_stream(lambda: [event(run_id='different-run')])
        self.assert_one_stop()

    def test_other_run_status_cannot_complete_this_request(self):
        def request(path, **kwargs):
            if path == '/v1/runs':
                return {'run_id': 'fixture-run'}
            return {'run_id': 'different-run', 'status': 'completed', 'output': '{}'}
        self.provider._request_json = request
        with self.assertRaisesRegex(RuntimeError, 'run_id mismatch'):
            self.run_stream(lambda: [])
        self.assert_one_stop()

    def test_noncompleted_sync_lifecycle_cannot_produce_accepted_content(self):
        for status in ['failed', 'cancelled', 'interrupted', 'limited', 'awaiting_input', 'refused']:
            with self.subTest(status=status):
                self.provider._request_json = lambda *a, **k: {
                    'choices': [{'message': {'content': '{}'}}], 'starnet': {'status': status},
                    'usage': {'prompt_tokens': 7, 'completion_tokens': 3}}
                with self.assertRaises(ProviderResultRejected) as caught:
                    self.provider._sync_completion('fixture', context=self.context,
                                                   target_model='FIXTURE', session_id='fixture')
                self.assertEqual(caught.exception.observed_result.input_tokens, 7)

    def test_failed_durable_request_admission_does_not_create_remote_work(self):
        def unavailable(event):
            if event.get('event') == 'ultron.provider.request_started':
                raise OSError('fixture checkpoint unavailable')
        self.context['event_sink'] = unavailable
        with self.assertRaisesRegex(OSError, 'checkpoint unavailable'):
            self.provider.generate('fixture', context=self.context)
        self.assertEqual(self.requests, [])
        self.assertEqual(self.stops, [])


if __name__ == '__main__':
    unittest.main()
