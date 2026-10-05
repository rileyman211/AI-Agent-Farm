import tempfile
import unittest
from pathlib import Path

from engine.passive_launch import PassiveLaunchDesk, DISTRIBUTION_FILES, PACKAGE_FILES, RENDERED_FILES, SOURCE_FILES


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

    def distribution_mission(self, status='AWAITING_APPROVAL'):
        return {
            'id': 'm-dist',
            'title': 'Distribution prep',
            'workflow_id': 'passive_distribution_prep',
            'workflow_pack': {'pack_id': 'passive_distribution_prep'},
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

    def materialize_distribution(self):
        root = self.runs / 'm-dist' / 'workspace'
        for rel in DISTRIBUTION_FILES:
            path = root / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text('PROVENANCE: test\nstorefront prep', encoding='utf-8')

    def materialize_publish_packet(self, status='READY_FOR_OPERATOR_SETUP'):
        root = self.runs / 'm-dist' / 'workspace' / 'meta'
        root.mkdir(parents=True, exist_ok=True)
        payload = {
            'status': status,
            'provider': {'id': 'payhip', 'label': 'Payhip', 'verified_marker_match': True},
            'packet_hash': 'a' * 64,
            'operator_blockers': [{'id':'provider_account_access','status':'HUMAN_ACTION_REQUIRED','description':'Login/create account'}],
            'catalog_actions': [],
            'receipt_contract': {'required_for_verified_publication':['provider','public_url_or_provider_receipt_reference'],'publication_rule':'receipt required'},
            'truth_boundary': 'local packet only',
        }
        import json
        (root / 'passive_publish_packet.json').write_text(json.dumps(payload), encoding='utf-8')

    def test_building_progress_reports_current_stage_and_artifacts(self):
        self.materialize()
        mission = self.mission('RUNNING')
        mission['next_stage_id'] = 'production'
        mission['active_agent'] = 'forge'
        mission['steps'] = [
            {'stage_id':'research','status':'COMPLETE','agent_id':'oracle','label':'NICHE + DEMAND RESEARCH'},
            {'stage_id':'research_qa','status':'COMPLETE','agent_id':'watchdog','label':'NICHE RESEARCH QA'},
            {'stage_id':'strategy','status':'COMPLETE','agent_id':'vector','label':'AUDIENCE + PRODUCT LADDER'},
            {'stage_id':'scope_qa','status':'COMPLETE','agent_id':'watchdog','label':'CATALOG STRATEGY QA'},
            {'stage_id':'production','status':'RUNNING','agent_id':'forge','label':'BUILD TWO-PRODUCT FLYWHEEL','attempt':1},
        ]
        snap = self.desk.snapshot([mission], {'jobs': []})
        progress = snap['progress']
        self.assertEqual(progress['current_stage_id'], 'production')
        self.assertEqual(progress['active_agent'], 'forge')
        self.assertEqual(progress['completed_stage_count'], 4)
        self.assertGreaterEqual(progress['stage_progress_percent'], 57)
        self.assertEqual(progress['source_files_ready'], len(SOURCE_FILES))
        self.assertEqual(progress['packages_ready_count'], len(PACKAGE_FILES))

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

    def test_distribution_review_surfaces_exact_mission_and_files(self):
        self.materialize()
        self.materialize_distribution()
        passive = self.mission('COMPLETE')
        passive['steps'] = [{'agent_id': 'shipper', 'status': 'COMPLETE'}]
        dist = self.distribution_mission('AWAITING_APPROVAL')
        jobs = [{
            'id': 'j0', 'state': 'WAITING_HUMAN', 'mission_id': 'm-dist',
            'pack_id': 'passive_distribution_prep',
            'idempotency_key': 'passive-distribution-followup:m-passive', 'error': None,
        }]
        snap = self.desk.snapshot([dist, passive], {'jobs': jobs})
        self.assertEqual(snap['next_action'], 'REVIEW_DISTRIBUTION_PREP')
        self.assertTrue(snap['operator_required'])
        self.assertEqual(snap['distribution_mission']['id'], 'm-dist')
        self.assertEqual(snap['distribution_mission']['status'], 'AWAITING_APPROVAL')
        self.assertEqual(len(snap['distribution_files']), 8)
        self.assertTrue(all(x['exists'] for x in snap['distribution_files']))

    def test_completed_distribution_surfaces_operator_storefront_setup(self):
        self.materialize()
        self.materialize_distribution()
        self.materialize_publish_packet()
        passive = self.mission('COMPLETE')
        passive['steps'] = [{'agent_id': 'shipper', 'status': 'COMPLETE'}]
        dist = self.distribution_mission('COMPLETE')
        dist['steps'] = [{'agent_id': 'shipper', 'status': 'COMPLETE'}]
        jobs = [{
            'id': 'j0', 'state': 'COMPLETE', 'mission_id': 'm-dist',
            'pack_id': 'passive_distribution_prep',
            'idempotency_key': 'passive-distribution-followup:m-passive', 'error': None,
        }]
        snap = self.desk.snapshot([dist, passive], {'jobs': jobs})
        self.assertEqual(snap['state'], 'STOREFRONT_SETUP_REQUIRED')
        self.assertEqual(snap['next_action'], 'COMPLETE_SELECTED_STOREFRONT_SETUP')
        self.assertTrue(snap['operator_required'])
        self.assertEqual(snap['publish_packet']['provider']['id'], 'payhip')
        self.assertTrue(snap['publish_packet_url'].endswith('/meta/passive_publish_packet.json'))
        self.assertFalse(snap['external_publication_verified'])

    def test_reported_listing_never_counts_as_verified_publication(self):
        self.materialize()
        self.materialize_distribution()
        self.materialize_publish_packet()
        passive = self.mission('COMPLETE')
        passive['steps'] = [{'agent_id': 'shipper', 'status': 'COMPLETE'}]
        dist = self.distribution_mission('COMPLETE')
        dist['steps'] = [{'agent_id': 'shipper', 'status': 'COMPLETE'}]
        jobs = [{
            'id': 'j0', 'state': 'COMPLETE', 'mission_id': 'm-dist',
            'pack_id': 'passive_distribution_prep',
            'idempotency_key': 'passive-distribution-followup:m-passive', 'error': None,
        }]
        publication = {
            'publications': [{
                'id':'ppub-1','distribution_mission_id':'m-dist','factory_mission_id':'m-passive',
                'provider':'payhip','product_key':'product_1',
                'state':'OPERATOR_REPORTED_UNVERIFIED','public_url':'https://payhip.com/b/example',
                'artifact_verified':False,
            }],
            'counts': {'OPERATOR_REPORTED_UNVERIFIED':1},
            'verified_bound_artifact_publications':0,
            'truth_boundary':'operator report only',
        }
        snap = self.desk.snapshot([dist, passive], {'jobs': jobs}, publication)
        self.assertEqual(snap['state'], 'PUBLICATION_REPORTED_UNVERIFIED')
        self.assertEqual(snap['next_action'], 'VERIFY_REPORTED_STOREFRONT_STATE')
        self.assertTrue(snap['operator_required'])
        self.assertFalse(snap['external_publication_verified'])
        self.assertEqual(len(snap['publication_ledger']['publications']), 1)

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
