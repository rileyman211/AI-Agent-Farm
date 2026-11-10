"""Offline unit checks, no network/GitHub/Windows actions."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import bridge


class BridgeTests(unittest.TestCase):
    def setUp(self):
        self.item = {
            'number': 122, 'title': '[ULTRON task] Probe',
            'state': 'OPEN', 'author': {'login': 'rileyman211'},
            'labels': [{'name': bridge.APPROVAL_LABEL}, {'name': bridge.AUTO_LABEL}],
            'body': 'Read-only probe', 'url': 'https://github.com/rileyman211/AI-Agent-Farm/issues/122',
            'comments': []
        }

    def test_approval_and_author(self):
        self.assertEqual(bridge.validate_task(self.item, require_auto=True), 'Read-only probe')
        for change in ({'state':'CLOSED'}, {'author':{'login':'other'}}, {'body':''}, {'title':'Run this'}):
            item = {**self.item, **change}
            with self.assertRaises(bridge.BridgeError):
                bridge.validate_task(item, require_auto=True)
        item = {**self.item, 'labels':[{'name':bridge.APPROVAL_LABEL}]}
        with self.assertRaises(bridge.BridgeError):
            bridge.validate_task(item, require_auto=True)
        self.assertEqual(bridge.validate_task(item, require_auto=False), 'Read-only probe')

    def test_safe_report_excludes_agent_reply(self):
        raw = json.dumps({'status':'ok', 'result': {
            'meta': {'agentMeta': {'provider':'ollama','model':'qwen3:14b',
                'terminalReceipt': {'successfulToolNames':['exec','unsafe_unknown']}}},
            'toolSummary': {'calls':2,'failures':1},
            'replayInvalid':True,
            'finalAssistantVisibleText':'PRIVATE SECRET PASSWORD 123'
        }})
        meta = bridge.report_metadata(raw + '\n=== STDERR ===\nsecret token', 0)
        self.assertEqual(meta['tool_calls'], 2)
        self.assertEqual(meta['tool_failures'], 1)
        self.assertEqual(meta['successful_tool_names'], ['exec'])
        self.assertTrue(meta['replay_invalid'])
        report = bridge.safe_comment(122, {'state':'RETURNED_REQUIRES_REVIEW',
                    'task_sha256':'ab'*32, 'safe_metadata':meta})
        self.assertNotIn('PRIVATE SECRET', report)
        self.assertNotIn('password', report.lower())
        self.assertNotIn('unknown', ','.join(meta['successful_tool_names']))
        self.assertIn('REVIEW_REQUIRED', report)
        self.assertIn('ultron', report.lower())

    def test_transport_uncertain_never_success(self):
        meta = bridge.report_metadata('not json', 1)
        self.assertEqual(meta['verdict'], 'UNKNOWN_TRANSPORT_RECONCILE_REQUIRED')
        meta = bridge.report_metadata('not json', 0)
        self.assertEqual(meta['verdict'], 'UNPARSEABLE_RESPONSE_REVIEW_REQUIRED')

    def test_exclusive_claim_and_skip_existing_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            state_path, _, _ = bridge.state_paths(root, 122)
            bridge.make_state_exclusive(state_path, {'issue':122, 'state':'IN_FLIGHT_OR_UNKNOWN'})
            with self.assertRaises(bridge.BridgeError):
                bridge.make_state_exclusive(state_path, {'issue':122})
            with patch.object(bridge, 'issue', return_value=self.item), patch.object(bridge, 'gateway_status') as gw:
                self.assertEqual(bridge.dispatch(122, root, automatic=True), 'EXISTS')
                gw.assert_not_called()

    def test_poll_only_labeled_and_unclaimed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            state_path, _, _ = bridge.state_paths(root, 120)
            bridge.make_state_exclusive(state_path, {'issue':120,'state':'IN_FLIGHT_OR_UNKNOWN'})
            with patch.object(bridge,'preflight'), patch.object(bridge,'list_auto_candidates',return_value=[120,122]), \
                 patch.object(bridge,'dispatch',return_value='RETURNED_REQUIRES_REVIEW') as dispatch:
                result = bridge.poll_once(root)
                self.assertEqual(result['dispatch_attempts'],1)
                dispatch.assert_called_once_with(122,root,automatic=True)

    def test_rest_discovery_ignores_search_index_and_pull_requests(self):
        # Using REST /issues avoids eventually indexed gh issue list results.
        pages = [[{'number': 122}, {'number': 120},
                  {'number': 124, 'pull_request': {'url': 'https://example.invalid'}}]]
        with patch.object(bridge, 'gh_json', side_effect=pages) as mocked:
            self.assertEqual(bridge.list_auto_candidates(), [120, 122])
            args = mocked.call_args.args
            self.assertEqual(args[:2], ('api', f'repos/{bridge.REPO}/issues'))
            self.assertIn(f'labels={bridge.APPROVAL_LABEL},{bridge.AUTO_LABEL}', args)
            self.assertIn('GET', args)

    def test_background_pythonw_logging_without_stdout(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            with patch.object(bridge.sys, 'stdout', None):
                bridge.emit('BACKGROUND_READY', root=root)
            self.assertIn('BACKGROUND_READY', (root/'logs'/'poller.log').read_text())

    def test_metadata_comment_idempotence(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path, _, _ = bridge.state_paths(root, 122)
            dat = {'issue':122, 'state':'RETURNED_REQUIRES_REVIEW',
                   'task_sha256':'ab'*32, 'safe_metadata': {'verdict':'REVIEW_REQUIRED'}}
            bridge.make_state_exclusive(path, dat)
            marker=bridge.report_marker(122,dat['task_sha256'])
            remote={**self.item,'comments':[{'body':f'{marker}\nposted'}]}
            with patch.object(bridge, 'issue', return_value=remote), patch.object(bridge,'checked') as checked:
                self.assertTrue(bridge.post_safe_report(122, root))
                checked.assert_not_called()


if __name__ == '__main__':
    unittest.main(verbosity=2)
