import tempfile
import unittest
from pathlib import Path

from engine.passive_launch import PassiveLaunchDesk, PACKAGE_FILES, RENDERED_FILES, SOURCE_FILES


class PassiveLaunchDeskTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.runs = Path(self.tmp.name) / 'runs'
        self.desk = PassiveLaunchDesk(self.runs)

    def tearDown(self):
        self.tmp.cleanup()

    def mission(self, status='AWAITING_APPROVAL'):
        return {
            'id': 'm-passive',
            'title': 'Passive factory',
            'workflow_id': 'passive_income_factory',
            'workflow_pack': {'pack_id': 'passive_income_factory'},
            'status': status,
            'approval': {'status': 'PENDING' if status == 'AWAITING_APPROVAL' else 'APPROVED'},
            'host_quality': {'decision': 'PASS'},
            'steps': [],
            'revision_count': 0,
            'max_revisions': 2,
            'external_action_receipts': [],
        }

    def materialize(self):
        root = self.runs / 'm-passive' / 'workspace'
        for rel in list(SOURCE_FILES) + list(RENDERED_FILES) + [x[1] for x in PACKAGE_FILES]:
            path = root / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes((rel + '\n').encode('utf-8'))

    def test_not_started_is_truth_bounded(self):
        snap = self.desk.snapshot([], {'jobs': []})
        self.assertFalse(snap['available'])
        self.assertEqual(snap['next_action'], 'RUN_PASSIVE_COMMANDER')
        self.assertFalse(snap['external_publication_verified'])

    def test_awaiting_approval_surfaces_real_packages(self):
        self.materialize()
        snap = self.desk.snapshot([self.mission()], {'jobs': []})
        self.assertEqual(snap['state'], 'READY_FOR_REVIEW')
        self.assertTrue(snap['operator_required'])
        self.assertTrue(snap['packages_ready'])
        self.assertTrue(snap['rendered_ready'])
        self.assertTrue(snap['sources_ready'])
        self.assertTrue(snap['qa_pass'])
        self.assertEqual(len(snap['packages']), 4)
        self.assertTrue(all(x['sha256'] for x in snap['packages']))
        self.assertFalse(snap['external_publication_verified'])

    def test_complete_approved_shipping_reports_content_handoff(self):
        self.materialize()
        mission = self.mission('COMPLETE')
        mission['steps'] = [{'agent_id': 'shipper', 'status': 'COMPLETE'}]
        jobs = [
            {
                'id': 'j0', 'state': 'QUEUED', 'mission_id': None,
                'pack_id': 'passive_distribution_prep',
                'idempotency_key': 'passive-distribution-followup:m-passive', 'error': None,
            },
            {
                'id': 'j1', 'state': 'QUEUED', 'mission_id': None,
                'pack_id': 'content_affiliate_pilot',
                'idempotency_key': 'passive-content-followup:m-passive', 'error': None,
            },
        ]
        snap = self.desk.snapshot([mission], {'jobs': jobs})
        self.assertEqual(snap['next_action'], 'DISTRIBUTION_AND_CONTENT_QUEUED')
        self.assertFalse(snap['operator_required'])
        self.assertEqual(snap['distribution_followup']['state'], 'QUEUED')
        self.assertEqual(snap['content_followup']['state'], 'QUEUED')


if __name__ == '__main__':
    unittest.main()
