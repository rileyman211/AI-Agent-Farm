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
        self.assertGreaterEqual(changed, 1)
        body = json.loads(out['writes'][0]['content'])
        # An opened arbitrary website is not proof of a current employer-owned
        # ATS application. Both entries must be quarantined under current policy.
        self.assertEqual(body['candidates'], [])
        self.assertEqual(
            {x['buyer_name'] for x in body['host_rejections']},
            {'Verified Bio', 'Invented Bio'},
        )

    def test_direct_ats_identity_rehydrates_from_host_receipt(self):
        url = 'https://job-boards.greenhouse.io/example/jobs/789'
        mission = {
            'id': 'm1',
            'workflow_id': 'active_cash_buyer_scout',
            'host_tool_audit': [
                {
                    'tool': 'ats.search',
                    'ok': True,
                    'jobs': [{
                        'company': 'Host Receipt Biotech',
                        'title': 'Research Operations Coordinator',
                        'url': url,
                        'application_url': url,
                        'location': 'Remote, United States',
                        'sector': 'biotech',
                        'published_at': '2026-10-07T10:00:00-04:00',
                    }],
                },
                {'tool': 'web.fetch', 'ok': True, 'url': url},
            ],
        }
        payload = {
            'writes': [{
                'path': 'intelligence/buyer_discovery.json',
                'content': json.dumps({
                    'candidates': [{
                        'buyer_type': 'direct_employer_role',
                        'offer_id': 'direct_employer_application',
                        'title': 'Research Operations Coordinator',
                        'source_url': url,
                        'application_url': url,
                        'source_open,opened': True,
                    }],
                }),
            }],
        }
        out, changed = self.engine._sanitize_cash_discovery_payload(mission, 'discover', payload)
        body = json.loads(out['writes'][0]['content'])
        self.assertEqual(len(body['candidates']), 1)
        row = body['candidates'][0]
        self.assertEqual(row['buyer_name'], 'Host Receipt Biotech')
        self.assertEqual(row['role_title'], 'Research Operations Coordinator')
        self.assertEqual(row['location'], 'Remote, United States')
        self.assertEqual(row['sector'], 'biotech')
        self.assertEqual(row['published_at'], '2026-10-07T10:00:00-04:00')
        self.assertTrue(row['source_opened'])
        self.assertNotIn('source_open,opened', row)
        self.assertGreaterEqual(changed, 1)

    def test_direct_ats_compact_aliases_are_canonicalized(self):
        url = 'https://job-boards.greenhouse.io/example/jobs/456'
        mission = {
            'id': 'm1',
            'workflow_id': 'active_cash_buyer_scout',
            'host_tool_audit': [
                {'tool': 'web.fetch', 'ok': True, 'url': url},
            ],
        }
        payload = {
            'writes': [{
                'path': 'intelligence/buyer_discovery.json',
                'content': json.dumps({
                    'candidates': [{
                        'company': 'Example Therapeutics',
                        'title': 'Marketing Operations Analyst',
                        'url': url,
                        'application_url': url,
                        'location': 'Remote, United States',
                        'buyer_type': 'direct_employer_role',
                        'offer_id': 'direct_employer_application',
                        'source_opened': True,
                        'evidence': 'Valid direct ATS application page',
                    }],
                }),
            }],
        }
        out, changed = self.engine._sanitize_cash_discovery_payload(mission, 'discover', payload)
        body = json.loads(out['writes'][0]['content'])
        self.assertEqual(len(body['candidates']), 1)
        row = body['candidates'][0]
        self.assertEqual(row['buyer_name'], 'Example Therapeutics')
        self.assertEqual(row['role_title'], 'Marketing Operations Analyst')
        self.assertEqual(row['public_contact']['url'], url)
        self.assertEqual(row['application_url'], url)
        self.assertEqual(row['role_url'], url)
        self.assertTrue(any(
            (x.get('url') if isinstance(x, dict) else x) == url
            for x in row['sources']
        ))
        self.assertGreaterEqual(changed, 1)

    def test_direct_ats_application_page_can_be_authoritative_source(self):
        url = 'https://job-boards.greenhouse.io/example/jobs/123'
        mission = {
            'id': 'm1',
            'workflow_id': 'active_cash_buyer_scout',
            'host_tool_audit': [
                {'tool': 'web.fetch', 'ok': True, 'url': url},
            ],
        }
        payload = {
            'writes': [{
                'path': 'intelligence/buyer_discovery.json',
                'content': json.dumps({
                    'candidates': [{
                        'buyer_name': 'Example Bio',
                        'buyer_type': 'direct_employer_role',
                        'offer_id': 'direct_employer_application',
                        'role_title': 'Research Analyst',
                        'sources': [{'url': 'https://search.example.com/result', 'label': 'discovery hint'}],
                        'public_contact': {'channel': 'ats', 'url': url},
                        'application_url': url,
                        'role_url': url,
                    }],
                }),
            }],
        }
        out, changed = self.engine._sanitize_cash_discovery_payload(mission, 'discover', payload)
        body = json.loads(out['writes'][0]['content'])
        self.assertEqual(len(body['candidates']), 1)
        row = body['candidates'][0]
        self.assertTrue(row['source_opened'])
        self.assertTrue(any(
            (x.get('url') if isinstance(x, dict) else x) == url
            for x in row['sources']
        ))
        self.assertGreaterEqual(changed, 1)

    def test_honest_zero_requires_empty_upstream_evidence(self):
        (self.root / 'output').mkdir(exist_ok=True)
        (self.root / 'intelligence' / 'buyer_discovery.json').write_text(
            json.dumps({'candidates': [], 'host_rejections': []}), encoding='utf-8'
        )
        (self.root / 'plans' / 'buyer_qualification.json').write_text(
            json.dumps({'qualified': [], 'watchlist': [], 'skips': []}), encoding='utf-8'
        )
        (self.root / 'intelligence' / 'buyer_verification.json').write_text(
            json.dumps({'verifications': []}), encoding='utf-8'
        )
        shortlist = {'qualified': [], 'watchlist': [], 'skips': []}
        (self.root / 'output' / 'buyer_shortlist.json').write_text(
            json.dumps(shortlist), encoding='utf-8'
        )
        self.assertTrue(self.engine._buyer_scout_honest_zero_result('m1', shortlist))

        (self.root / 'intelligence' / 'buyer_verification.json').write_text(
            json.dumps({'verifications': [{
                'buyer_name': 'Real Employer',
                'application_url': 'https://jobs.example.com/1',
                'final_verdict': 'verified',
            }]}), encoding='utf-8'
        )
        self.assertFalse(self.engine._buyer_scout_honest_zero_result('m1', shortlist))

    def test_honest_zero_rejects_partial_open_host_rejection(self):
        (self.root / 'output').mkdir(exist_ok=True)
        (self.root / 'intelligence' / 'buyer_discovery.json').write_text(
            json.dumps({
                'candidates': [],
                'host_rejections': [{
                    'buyer_name': 'Maybe Real',
                    'source_opened': False,
                    'application_opened': True,
                }],
            }), encoding='utf-8'
        )
        (self.root / 'plans' / 'buyer_qualification.json').write_text(
            json.dumps({'qualified': [], 'watchlist': [], 'skips': []}), encoding='utf-8'
        )
        (self.root / 'intelligence' / 'buyer_verification.json').write_text(
            json.dumps({'verifications': []}), encoding='utf-8'
        )
        shortlist = {'qualified': [], 'watchlist': [], 'skips': []}
        self.assertFalse(self.engine._buyer_scout_honest_zero_result('m1', shortlist))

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


    def test_qualify_distinguishes_roles_at_same_employer_by_application_url(self):
        discovery = {
            'candidates': [
                {
                    'buyer_name': 'Same Employer',
                    'buyer_type': 'direct_employer_role',
                    'offer_id': 'direct_employer_application',
                    'role_title': 'Role One',
                    'application_url': 'https://jobs.example.com/role-1',
                },
                {
                    'buyer_name': 'Same Employer',
                    'buyer_type': 'direct_employer_role',
                    'offer_id': 'direct_employer_application',
                    'role_title': 'Role Two',
                    'application_url': 'https://jobs.example.com/role-2',
                },
            ]
        }
        (self.root / 'intelligence' / 'buyer_discovery.json').write_text(
            json.dumps(discovery), encoding='utf-8'
        )
        payload = {
            'writes': [{
                'path': 'plans/buyer_qualification.json',
                'content': json.dumps({
                    'qualified': [
                        {
                            'buyer_name': 'Same Employer',
                            'buyer_type': 'direct_employer_role',
                            'offer_id': 'direct_employer_application',
                            'role_title': 'Role One',
                            'application_url': 'https://jobs.example.com/role-1',
                        },
                        {
                            'buyer_name': 'Same Employer',
                            'buyer_type': 'direct_employer_role',
                            'offer_id': 'direct_employer_application',
                            'role_title': 'Invented Role',
                            'application_url': 'https://jobs.example.com/role-999',
                        },
                    ],
                    'watchlist': [],
                    'skips': [],
                }),
            }]
        }
        out, changed = self.engine._sanitize_cash_lineage_payload(
            self.mission, 'qualify', payload
        )
        self.assertEqual(changed, 1)
        body = json.loads(out['writes'][0]['content'])
        self.assertEqual(
            [x['application_url'] for x in body['qualified']],
            ['https://jobs.example.com/role-1'],
        )
        self.assertEqual(
            body['skips'][0]['host_lineage_reason'],
            'opportunity identity absent from discovery',
        )

    def test_verify_does_not_cross_authorize_different_role_same_employer(self):
        discovery = {
            'candidates': [
                {
                    'buyer_name': 'Same Employer',
                    'buyer_type': 'direct_employer_role',
                    'offer_id': 'direct_employer_application',
                    'role_title': 'Role One',
                    'application_url': 'https://jobs.example.com/role-1',
                },
                {
                    'buyer_name': 'Same Employer',
                    'buyer_type': 'direct_employer_role',
                    'offer_id': 'direct_employer_application',
                    'role_title': 'Role Two',
                    'application_url': 'https://jobs.example.com/role-2',
                },
            ]
        }
        qualification = {
            'qualified': [{
                'buyer_name': 'Same Employer',
                'buyer_type': 'direct_employer_role',
                'offer_id': 'direct_employer_application',
                'role_title': 'Role One',
                'application_url': 'https://jobs.example.com/role-1',
            }],
            'watchlist': [],
            'skips': [],
        }
        (self.root / 'intelligence' / 'buyer_discovery.json').write_text(
            json.dumps(discovery), encoding='utf-8'
        )
        (self.root / 'plans' / 'buyer_qualification.json').write_text(
            json.dumps(qualification), encoding='utf-8'
        )
        payload = {
            'writes': [{
                'path': 'intelligence/buyer_verification.json',
                'content': json.dumps({
                    'verifications': [
                        {
                            'buyer_name': 'Same Employer',
                            'buyer_type': 'direct_employer_role',
                            'offer_id': 'direct_employer_application',
                            'role_title': 'Role One',
                            'application_url': 'https://jobs.example.com/role-1',
                        },
                        {
                            'buyer_name': 'Same Employer',
                            'buyer_type': 'direct_employer_role',
                            'offer_id': 'direct_employer_application',
                            'role_title': 'Role Two',
                            'application_url': 'https://jobs.example.com/role-2',
                        },
                    ]
                }),
            }]
        }
        out, changed = self.engine._sanitize_cash_lineage_payload(
            self.mission, 'verify', payload
        )
        self.assertEqual(changed, 1)
        body = json.loads(out['writes'][0]['content'])
        self.assertEqual(
            [x['application_url'] for x in body['verifications']],
            ['https://jobs.example.com/role-1'],
        )


    def test_qualify_rehydrates_canonical_discovery_fields_by_role_url(self):
        url = 'https://jobs.example.com/rehydrate-1'
        discovery = {
            'candidates': [{
                'buyer_name': 'Canonical Employer',
                'buyer_type': 'direct_employer_role',
                'offer_id': 'direct_employer_application',
                'role_title': 'Automation Analyst',
                'application_url': url,
                'role_url': url,
                'location': 'Remote, United States',
                'sources': [{'url': url, 'label': 'ATS'}],
                'public_contact': {'channel': 'ats', 'url': url},
                'source_opened': True,
            }]
        }
        (self.root / 'intelligence' / 'buyer_discovery.json').write_text(json.dumps(discovery), encoding='utf-8')
        payload = {'writes': [{'path': 'plans/buyer_qualification.json', 'content': json.dumps({
            'qualified': [{
                'buyer_type': 'direct_employer_role',
                'offer_id': 'direct_employer_application',
                'role_title': 'Automation Analyst',
                'application_url': url,
            }],
            'watchlist': [],
            'skips': [],
        })}]}
        out, changed = self.engine._sanitize_cash_lineage_payload(self.mission, 'qualify', payload)
        body = json.loads(out['writes'][0]['content'])
        self.assertEqual(len(body['qualified']), 1)
        row = body['qualified'][0]
        self.assertEqual(row['buyer_name'], 'Canonical Employer')
        self.assertEqual(row['location'], 'Remote, United States')
        self.assertTrue(row['source_opened'])
        self.assertEqual(row['public_contact']['url'], url)
        self.assertGreaterEqual(changed, 1)

    def test_verify_rehydrates_qualification_fields_by_role_url(self):
        url = 'https://jobs.example.com/rehydrate-2'
        discovery = {'candidates': [{
            'buyer_name': 'Canonical Employer',
            'buyer_type': 'direct_employer_role',
            'offer_id': 'direct_employer_application',
            'role_title': 'Research Coordinator',
            'application_url': url,
            'role_url': url,
            'sources': [{'url': url, 'label': 'ATS'}],
            'public_contact': {'channel': 'ats', 'url': url},
        }]}
        qualification = {'qualified': [{
            **discovery['candidates'][0],
            'component_scores': {'need_evidence': 3},
            'fit_notes': ['source-backed role'],
        }], 'watchlist': [], 'skips': []}
        (self.root / 'intelligence' / 'buyer_discovery.json').write_text(json.dumps(discovery), encoding='utf-8')
        (self.root / 'plans' / 'buyer_qualification.json').write_text(json.dumps(qualification), encoding='utf-8')
        payload = {'writes': [{'path': 'intelligence/buyer_verification.json', 'content': json.dumps({
            'verifications': [{
                'role_title': 'Research Coordinator',
                'application_url': url,
                'final_verdict': 'qualified',
            }]
        })}]}
        out, changed = self.engine._sanitize_cash_lineage_payload(self.mission, 'verify', payload)
        body = json.loads(out['writes'][0]['content'])
        self.assertEqual(len(body['verifications']), 1)
        row = body['verifications'][0]
        self.assertEqual(row['buyer_name'], 'Canonical Employer')
        self.assertEqual(row['public_contact']['url'], url)
        self.assertEqual(row['final_verdict'], 'qualified')
        self.assertGreaterEqual(changed, 1)


if __name__ == '__main__':
    unittest.main()
