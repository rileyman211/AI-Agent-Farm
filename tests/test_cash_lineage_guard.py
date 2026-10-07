import json
import tempfile
import unittest
from pathlib import Path

from engine.runner import WorkflowEngine


class _Workspace:
    def __init__(self, root):
        self._root = Path(root)

    def root(self, mission_id):
        return self._root


class CashLineageGuardTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / 'intelligence').mkdir()
        (self.root / 'plans').mkdir()
        self.engine = WorkflowEngine.__new__(WorkflowEngine)
        self.engine.workspace = _Workspace(self.root)
        self.mission = {'id': 'm1', 'workflow_id': 'active_cash_buyer_scout'}

    def tearDown(self):
        self.tmp.cleanup()

    def test_discovery_requires_opened_source_and_application_urls(self):
        mission = {
            'id': 'm1',
            'workflow_id': 'active_cash_buyer_scout',
            'host_tool_audit': [
                {'tool': 'web.fetch', 'ok': True, 'url': 'https://example.com/jobs/123'},
                {'tool': 'web.fetch', 'ok': True, 'url': 'https://apply.example.com/123'},
            ],
        }
        payload = {'writes': [{'path': 'intelligence/buyer_discovery.json', 'content': json.dumps({'candidates': [
            {'buyer_name': 'Verified Bio', 'sources': ['https://example.com/jobs/123'], 'public_contact': {'url': 'https://apply.example.com/123'}},
            {'buyer_name': 'Invented Bio', 'sources': ['https://invented.invalid/jobs/9'], 'public_contact': {'url': 'https://invented.invalid/apply/9'}},
        ]})}]}
        out, changed = self.engine._sanitize_cash_discovery_payload(mission, 'discover', payload)
        self.assertEqual(changed, 1)
        body = json.loads(out['writes'][0]['content'])
        self.assertEqual([x['buyer_name'] for x in body['candidates']], ['Verified Bio'])
        self.assertEqual(body['host_rejections'][0]['buyer_name'], 'Invented Bio')

    def test_verify_cannot_invent_when_upstream_empty(self):
        (self.root / 'intelligence' / 'buyer_discovery.json').write_text(json.dumps({'candidates': []}), encoding='utf-8')
        (self.root / 'plans' / 'buyer_qualification.json').write_text(json.dumps({'qualified': [], 'watchlist': [], 'skips': []}), encoding='utf-8')
        payload = {'writes': [{'path': 'intelligence/buyer_verification.json', 'content': json.dumps({'verifications': [{'buyer_name': 'Invented Bio', 'current_status': 'open'}]})}]}
        out, changed = self.engine._sanitize_cash_lineage_payload(self.mission, 'verify', payload)
        self.assertGreater(changed, 0)
        body = json.loads(out['writes'][0]['content'])
        self.assertEqual(body['verifications'], [])

    def test_qualify_keeps_only_discovered_buyer(self):
        (self.root / 'intelligence' / 'buyer_discovery.json').write_text(json.dumps({'candidates': [{'buyer_name': 'Real Bio'}]}), encoding='utf-8')
        payload = {'writes': [{'path': 'plans/buyer_qualification.json', 'content': json.dumps({'qualified': [{'buyer_name': 'Real Bio'}, {'buyer_name': 'Fake Bio'}], 'watchlist': [], 'skips': []})}]}
        out, changed = self.engine._sanitize_cash_lineage_payload(self.mission, 'qualify', payload)
        self.assertGreater(changed, 0)
        body = json.loads(out['writes'][0]['content'])
        self.assertEqual([x['buyer_name'] for x in body['qualified']], ['Real Bio'])
        self.assertEqual(body['skips'][0]['buyer_name'], 'Fake Bio')

    def test_verify_requires_discovery_and_qualification(self):
        (self.root / 'intelligence' / 'buyer_discovery.json').write_text(json.dumps({'candidates': [{'buyer_name': 'Real Bio'}, {'buyer_name': 'Discovery Only'}]}), encoding='utf-8')
        (self.root / 'plans' / 'buyer_qualification.json').write_text(json.dumps({'qualified': [{'buyer_name': 'Real Bio'}], 'watchlist': [], 'skips': []}), encoding='utf-8')
        payload = {'writes': [{'path': 'intelligence/buyer_verification.json', 'content': json.dumps({'verifications': [{'buyer_name': 'Real Bio'}, {'buyer_name': 'Discovery Only'}, {'buyer_name': 'Invented'}]})}]}
        out, changed = self.engine._sanitize_cash_lineage_payload(self.mission, 'verify', payload)
        self.assertEqual(changed, 2)
        body = json.loads(out['writes'][0]['content'])
        self.assertEqual([x['buyer_name'] for x in body['verifications']], ['Real Bio'])


if __name__ == '__main__':
    unittest.main()
