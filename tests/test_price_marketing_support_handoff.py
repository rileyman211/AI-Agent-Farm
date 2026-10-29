"""Project-bound technical handover into support; all inputs are fictional."""
import copy
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch
import uuid

from engine.price_marketing_client_site import build_site
from engine.price_marketing_discovery import _hash
from engine.price_marketing_enquiries import EnquiryConflict, EnquiryError, EnquiryStore
from engine.price_marketing_opportunities import OpportunityStore
from engine.price_marketing_discovery import DiscoveryStore
from engine.price_marketing_readiness import ReadinessStore
from engine.price_marketing_onboarding import OnboardingStore
from engine.price_marketing_support import SupportStore, HANDOFF_KEY, _technical_evidence
from engine.price_marketing_website_qa import attach, artifact, project_hash
from test_price_marketing_support import setup_support, case_values, case_sample, review_values
from test_price_marketing_website_qa import simulated_checks
from test_price_marketing_ai_delivery import setup_ai_project, configuration, fixture_checks
from engine.price_marketing_ai_delivery import attach as attach_ai, project_hash as ai_hash

ROOT = Path(__file__).resolve().parents[1]


def setup_handoff(root):
    path = root/'fictional.sqlite3'
    source, opps, discovery, ready, projects, ready_values, support = setup_support(path)
    config = root/'fictional-site.json'; site = root/'fictional-site'
    value = json.loads((ROOT/'business_setup/client_website/fictional-config.json').read_text())
    value['pages'] = []; config.write_text(json.dumps(value)); build_site(config, site)
    parent = projects.bundle(1)['latest']; identity, _ = artifact(site)
    # Injected outcomes are SIMULATED_FIXTURE, never fresh browser QA passes.
    attach(projects, 1, project_revision_id=parent['id'], project_sha256=project_hash(parent),
        site=site, manifest_sha256=identity['manifest_sha256'], pages=identity['pages'], deliverable_index=1,
        owner='Fictional QA operator', run_key=str(uuid.uuid4()), _runner=lambda _:simulated_checks())
    return path, site, source, opps, projects, support


class SupportHandoffTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='price support handoff '); self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.path, self.site, self.source, self.opps, self.projects, self.support = setup_handoff(self.root)

    def changed_artifact(self):
        p = self.site/'public/index.html'; p.write_bytes(p.read_bytes()+b'\n<!-- fixture change -->')

    def test_current_read_only_projection_keeps_pending_scope_and_client_holds(self):
        basis = self.support.bundle(1)['basis']; snapshot = basis['delivery_handoff']
        self.assertEqual(basis['binding_version'], 2)
        self.assertEqual(snapshot['website']['state'], 'RECORDED_LOCAL_PASS')
        self.assertEqual(snapshot['ai']['state'], 'NOT_RECORDED')
        self.assertEqual(snapshot['pending_checks'], ['scope-1'])
        self.assertIn('scripted fixtures', snapshot['limits'])
        for key in ('client_acceptance_verified','training_verified','coverage_verified','measured_outcomes_verified','release_authorized'):
            self.assertFalse(snapshot[key])
        self.assertEqual(self.support.bundle(1)['cases'], [])
        self.assertIsNone(self.support.bundle(1)['latest_review'])
        self.assertEqual(len(self.source.queue()), 1)

    def test_original_case_and_review_snapshots_survive_artifact_change_with_same_project_row(self):
        basis = self.support.bundle(1)['basis']
        case = self.support.save_case(1, **case_values(self.support))['record']
        review_input = review_values(self.support); review = self.support.save_review(1, **review_input)['record']
        with self.support.store._db() as db:
            raw_before = dict(db.execute('SELECT * FROM price_delivery_revisions WHERE id=?',(basis['project_revision_id'],)).fetchone())
        self.changed_artifact(); current = self.support.bundle(1)
        with self.support.store._db() as db:
            self.assertEqual(raw_before, dict(db.execute('SELECT * FROM price_delivery_revisions WHERE id=?',(basis['project_revision_id'],)).fetchone()))
        self.assertNotEqual(current['basis']['project_sha256'], basis['project_sha256'])
        self.assertFalse(current['basis']['stale']); self.assertTrue(current['basis']['technical_hold'])
        self.assertTrue(current['cases'][0]['project_stale']); self.assertTrue(current['latest_review']['stale'])
        self.assertEqual(current['cases'][0]['delivery_handoff'], case['delivery_handoff'])
        self.assertEqual(current['latest_review']['delivery_handoff'], review['delivery_handoff'])
        self.assertEqual(current['basis']['delivery_handoff']['website']['state'], 'STALE_OR_UNAVAILABLE')
        with self.assertRaises(EnquiryConflict): self.support.save_review(1, **{**review_input,'expected_revision':1})
        self.assertTrue(self.support.save_review(1, **review_input)['duplicate'])
        current_review = self.support.save_review(1, **review_values(self.support))['record']
        self.assertFalse(current_review['stale']); self.assertTrue(current_review['delivery_handoff']['technical_hold'])
        self.assertEqual(current_review['review']['metrics'], []); self.assertFalse(current_review['measured_outcomes_verified'])

    def test_old_binding_allows_only_on_hold_and_preserves_earlier_snapshot(self):
        values = case_values(self.support); old = self.support.save_case(1, **values)['record']
        self.changed_artifact()
        with self.assertRaises(EnquiryConflict): self.support.save_case(1, **{**values,'expected_revision':1})
        held = self.support.save_case(1, **{**values,'expected_revision':1,'case':case_sample(state='ON_HOLD')})['record']
        self.assertTrue(held['project_stale']); self.assertTrue(held['handoff_changed'])
        self.assertEqual(held['delivery_handoff'], old['delivery_handoff'])
        self.assertEqual(held['project_sha256'], old['project_sha256'])
        self.assertTrue(self.support.save_case(1, **values)['duplicate'])
        with self.assertRaises(EnquiryConflict): self.support.save_case(1, **case_values(self.support))
        new = self.support.save_case(1, **case_values(self.support, case_key=old['case_key'],expected_revision=2,case=case_sample(state='ON_HOLD')))['record']
        self.assertFalse(new['project_stale']); self.assertTrue(new['delivery_handoff']['technical_hold'])
        self.assertEqual(new['delivery_handoff']['website']['state'], 'STALE_OR_UNAVAILABLE')

    def test_missing_artifact_is_visible_without_running_qa_or_repair(self):
        with patch('engine.price_marketing_website_qa.run_checks',side_effect=AssertionError('No automatic QA')):
            (self.site/'public/index.html').unlink()
            basis = self.support.bundle(1)['basis']
            self.assertTrue(basis['technical_hold'])
            self.assertEqual(basis['delivery_handoff']['website']['state'], 'STALE_OR_UNAVAILABLE')

    def test_failure_and_unsupported_reports_cannot_be_promoted_or_copy_arbitrary_prose(self):
        qa = copy.deepcopy(self.projects.bundle(1)['latest']['website_qa'])
        qa['report']['private']='PRIVATE_INTERNAL_TOKEN@example.invalid'
        projected = _technical_evidence(qa,'website')
        self.assertNotIn('PRIVATE_INTERNAL', json.dumps(projected))
        qa['report']['checks'][0]['result']='FAIL_REPORTED'
        self.assertEqual(_technical_evidence(qa,'website')['state'], 'RECORDED_LOCAL_FAILURE')
        for value in ([], {'report':[]}, {**qa,'report':{**qa['report'],'real_model_calls':True}},
                      {**qa,'report':{**qa['report'],'checks':[{'case_id':'made-up','result':'PASS_REPORTED'}]}}):
            self.assertEqual(_technical_evidence(value,'website')['state'], 'UNSUPPORTED')

    def test_clients_cannot_inject_saved_handoff_through_case_or_review(self):
        values = case_values(self.support); values['case'][HANDOFF_KEY]={'client_acceptance_verified':True}
        with self.assertRaises(EnquiryError): self.support.save_case(1, **values)
        values = review_values(self.support); values['review'][HANDOFF_KEY]={'release_authorized':True}
        with self.assertRaises(EnquiryError): self.support.save_review(1, **values)
        self.assertEqual(self.support.bundle(1)['cases'], [])
        self.assertIsNone(self.support.bundle(1)['latest_review'])

    def test_pre_handoff_records_remain_readable_stale_and_not_rewritten(self):
        case = self.support.save_case(1, **case_values(self.support))['record']
        review = self.support.save_review(1, **review_values(self.support))['record']
        with self.support.store._db() as db:
            project = dict(db.execute('SELECT * FROM price_delivery_revisions WHERE id=?',(case['project_revision_id'],)).fetchone())
            for table, record, key in [('price_support_revisions',case,'case'),('price_support_reviews',review,'review')]:
                db.execute('UPDATE '+table+' SET payload_json=?,project_sha256=? WHERE id=?', (json.dumps(record[key]),_hash(project),record['id']))
        old_case = self.support.case_history(case['case_id'])['latest']; old_review = self.support.review_revision(review['id'])
        self.assertTrue(old_case['legacy_binding']); self.assertIsNone(old_case['delivery_handoff']); self.assertTrue(old_case['project_stale'])
        self.assertTrue(old_review['legacy_binding']); self.assertIsNone(old_review['delivery_handoff']); self.assertTrue(old_review['stale'])
        self.assertEqual(old_case['case'],case['case']); self.assertEqual(old_review['review'],review['review'])

    def test_concurrent_replay_and_restart_keep_one_snapshot_and_audit(self):
        values = case_values(self.support)
        with ThreadPoolExecutor(max_workers=4) as pool: rows = list(pool.map(lambda _:self.support.save_case(1,**values), range(4)))
        self.assertEqual(sum(not row['duplicate'] for row in rows),1)
        values = review_values(self.support)
        with ThreadPoolExecutor(max_workers=4) as pool: rows = list(pool.map(lambda _:self.support.save_review(1,**values), range(4)))
        self.assertEqual(sum(not row['duplicate'] for row in rows),1)
        restored = SupportStore(OnboardingStore(ReadinessStore(DiscoveryStore(OpportunityStore(EnquiryStore(self.path))))))
        self.assertEqual(restored.bundle(1)['latest_review']['delivery_handoff'], rows[0]['record']['delivery_handoff'])
        self.assertTrue(restored.save_review(1, **values)['duplicate'])
        self.assertEqual(sum(e['event']=='SUPPORT_REVIEW_REVISION_SAVED' for e in self.opps.history(1)),1)

    def test_audit_failure_rolls_back_handoff_with_case_and_review(self):
        with patch.object(self.opps,'_event',side_effect=sqlite3.OperationalError('Fixture outage')):
            with self.assertRaises(sqlite3.OperationalError): self.support.save_case(1, **case_values(self.support))
            with self.assertRaises(sqlite3.OperationalError): self.support.save_review(1, **review_values(self.support))
        self.assertEqual(self.support.bundle(1)['cases'], []); self.assertIsNone(self.support.bundle(1)['latest_review'])

    def test_ai_projection_uses_scripted_report_and_new_project_invalidates_original_support(self):
        other = self.root/'ai.sqlite3'
        store,opps,discovery,ready,projects,_ready_values = setup_ai_project(other)
        parent = projects.bundle(1)['latest']; cfg = configuration()
        attach_ai(projects,1,project_revision_id=parent['id'],project_sha256=ai_hash(parent),
            deliverable_index=1,configuration=cfg,configuration_sha256=_hash(cfg),owner='Fictional operator',run_key=str(uuid.uuid4()),_runner=lambda _:fixture_checks())
        support = SupportStore(projects); basis = support.bundle(1)['basis']
        self.assertEqual(basis['delivery_handoff']['ai']['state'], 'RECORDED_LOCAL_PASS')
        self.assertEqual(len(basis['delivery_handoff']['ai']['checks']),9)
        old = support.save_review(1, **review_values(support))['record']
        from test_price_marketing_onboarding import save_values
        projects.save(1, **save_values(projects))
        self.assertTrue(support.review_revision(old['id'])['stale'])
        self.assertEqual(support.review_revision(old['id'])['delivery_handoff'], old['delivery_handoff'])
        self.assertEqual(support.bundle(1)['basis']['delivery_handoff']['ai']['state'], 'NOT_RECORDED')


if __name__=='__main__': unittest.main()
