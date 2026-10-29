"""Actual local project persistence; fictional scope and simulated test reports."""
import copy
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from engine.price_marketing_enquiries import EnquiryConflict, EnquiryError, EnquiryStore
from engine.price_marketing_opportunities import OpportunityStore
from engine.price_marketing_discovery import DiscoveryStore
from engine.price_marketing_readiness import ReadinessStore
from engine.price_marketing_onboarding import OnboardingStore
from test_price_marketing_readiness import setup_proposal, readiness_sample, FixtureEvidence


def setup_project(path):
    store, opportunities, discovery, draft = setup_proposal(path)
    readiness = ReadinessStore(discovery)
    ready_values = dict(expected_revision=0, expected_opportunity_version=1, expected_enquiry_version=2,
        proposal_id=draft['id'], proposal_sha256=draft['body_sha256'], owner='Riley', readiness=readiness_sample(True))
    readiness.save(1, **ready_values)
    return store, opportunities, discovery, readiness, OnboardingStore(readiness), ready_values


def save_values(projects):
    bundle = projects.bundle(1); basis = bundle['basis']
    return dict(expected_revision=bundle['latest']['revision'] if bundle['latest'] else 0,
        expected_opportunity_version=basis['opportunity_version'], expected_enquiry_version=basis['source_enquiry_version'],
        readiness_id=basis['readiness_id'], readiness_sha256=basis['readiness_sha256'],
        proposal_id=basis['proposal_id'], proposal_sha256=basis['proposal_sha256'], owner='Riley',
        plan=copy.deepcopy(bundle['latest']['plan'] if bundle['latest'] else bundle['template']))


class OnboardingTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='price onboarding '); self.addCleanup(temporary.cleanup)
        self.path = Path(temporary.name)/'draft.sqlite3'
        self.source,self.opps,self.discovery,self.ready,self.projects,self.ready_values = setup_project(self.path)

    def test_template_read_is_side_effect_free_and_uses_exact_scope(self):
        bundle = self.projects.bundle(1)
        self.assertIsNone(bundle['latest']); self.assertEqual(bundle['history'], [])
        self.assertEqual(bundle['scope']['deliverables'], ['One agreed page.'])
        self.assertEqual(bundle['template']['client_owner'], 'Fixture intake: client_owner')
        self.assertEqual(bundle['template']['checks'][0]['result'], 'NOT_RUN')
        self.assertFalse(bundle['live_start_enabled'])

    def test_partial_draft_restart_keeps_owners_missing_fields_and_unverified_start(self):
        values = save_values(self.projects); values['plan']['project_title'] = 'Fictional website preparation'
        result = self.projects.save(1, **values)['record']
        restored = OnboardingStore(ReadinessStore(DiscoveryStore(OpportunityStore(EnquiryStore(self.path))))).bundle(1)['latest']
        self.assertEqual(restored['id'], result['id']); self.assertEqual(restored['plan'], values['plan'])
        self.assertIn('training_plan', restored['missing_plan_fields'])
        self.assertIn('deliverable-1.owner', restored['missing_plan_fields'])
        self.assertEqual(restored['status'], 'DRAFT_BLOCKED'); self.assertFalse(restored['can_start_delivery'])
        self.assertEqual(restored['evidence_mode'], 'SIMULATED_RECORD')

    def test_exact_request_replay_and_changed_revision_do_not_duplicate_project(self):
        values = save_values(self.projects); first = self.projects.save(1, **values)['record']
        self.assertTrue(self.projects.save(1, **values)['duplicate'])
        with self.assertRaises(EnquiryConflict): self.projects.save(1, **{**values, 'owner':'Another preparer'})
        self.assertEqual(len(self.projects.bundle(1)['history']),1)
        second = save_values(self.projects); second['plan']['open_items'] = 'One dependency still unknown.'
        self.projects.save(1, **second)
        self.assertTrue(self.projects.revision(first['id'])['stale'])
        self.assertEqual(self.projects.revision(first['id'])['plan']['open_items'], '')

    def test_source_change_holds_new_write_but_replay_returns_stale_original(self):
        values = save_values(self.projects); self.projects.save(1, **values)
        self.source.review(1, expected_version=2, disposition='CLOSED', owner='Riley', note='Fictional withdrawal.')
        self.assertTrue(self.projects.save(1, **values)['record']['stale'])
        self.assertTrue(self.projects.bundle(1)['latest']['stale'])
        with self.assertRaises(EnquiryConflict): self.projects.save(1, **save_values(self.projects))
        self.assertEqual(len(self.projects.bundle(1)['history']),1)

    def test_readiness_changes_require_explicit_new_binding_and_preserve_original_scope(self):
        values = save_values(self.projects); first = self.projects.save(1, **values)['record']
        ready = copy.deepcopy(self.ready_values); ready['expected_revision']=1; ready['readiness']['intake']['baseline']='Not measured; revised dependency.'
        self.ready.save(1, **ready)
        self.assertTrue(self.projects.bundle(1)['latest']['stale'])
        with self.assertRaises(EnquiryConflict): self.projects.save(1, **{**values,'expected_revision':1})
        fresh = save_values(self.projects); fresh['plan']['training_plan']='Review exact revised intake with owner.'
        second = self.projects.save(1, **fresh)['record']
        self.assertEqual(first['project_id'],second['project_id']); self.assertNotEqual(first['readiness_id'],second['readiness_id'])
        self.assertFalse(second['stale']); self.assertFalse(second['can_start_delivery'])

    def test_mismatched_proposal_readiness_hashes_versions_and_ids_are_rejected(self):
        for change in ({'proposal_id':99},{'proposal_sha256':'0'*64},{'readiness_id':99},{'readiness_sha256':'0'*64},
                       {'expected_opportunity_version':2},{'expected_enquiry_version':3}):
            with self.assertRaises(EnquiryConflict): self.projects.save(1, **{**save_values(self.projects),**change})
        self.assertIsNone(self.projects.bundle(1)['latest'])

    def test_scope_cannot_expand_or_remove_deliverables_acceptance_checks(self):
        for mutate in (lambda p:p.update(scope=['Extra page']),lambda p:p['deliverables'].append(copy.deepcopy(p['deliverables'][0])),
                       lambda p:p['deliverables'][0].update(scope_index=2),lambda p:p['checks'].pop(),
                       lambda p:p['checks'][0].update(case_id='unrelated-test')):
            values=save_values(self.projects); mutate(values['plan'])
            with self.assertRaises(EnquiryError): self.projects.save(1, **values)

    def test_test_evidence_needs_attribution_actual_result_and_reference(self):
        values=save_values(self.projects); row=values['plan']['checks'][0]
        row.update(result='PASS_REPORTED')
        with self.assertRaises(EnquiryError): self.projects.save(1, **values)
        row.update(evidence_mode='SIMULATED_FIXTURE', owner='Riley', actual_result='Fictional capture scenario passed.')
        with self.assertRaises(EnquiryError): self.projects.save(1, **values)
        row.update(evidence_reference='fixture:scoped-acceptance')
        result=self.projects.save(1, **values)['record']
        self.assertEqual(result['plan']['checks'][0]['evidence_mode'],'SIMULATED_FIXTURE')
        self.assertFalse(result['client_acceptance_verified'])

    def test_fictional_inputs_cannot_masquerade_as_live_operator_or_verified_tests(self):
        for mode in ('LIVE','INDEPENDENTLY_VERIFIED','OPERATOR_RECORDED_UNVERIFIED'):
            values=save_values(self.projects)
            values['plan']['checks'][0].update(evidence_mode=mode,result='PASS_REPORTED',owner='Riley',actual_result='Reported',evidence_reference='fixture:one')
            with self.assertRaises(EnquiryError): self.projects.save(1, **values)

    def test_passing_fixtures_and_typed_acceptance_training_refs_never_release_work(self):
        import uuid
        self.ready.check(1, expected_revision=1, owner='Riley', check_key=str(uuid.uuid4()), observer=FixtureEvidence())
        values=save_values(self.projects)
        for row in values['plan']['checks']:
            row.update(evidence_mode='SIMULATED_FIXTURE',result='PASS_REPORTED',owner='Riley',actual_result='Synthetic case matched.',evidence_reference='fixture:'+row['case_id'])
        values['plan'].update(client_acceptance_ref='fixture:acceptance',training_record_ref='fixture:training',support_agreement_ref='fixture:support',release_authorization_ref='fixture:release')
        record=self.projects.save(1, **values)['record']
        self.assertEqual(record['pending_checks'],[])
        for key in ('can_start_delivery','client_acceptance_verified','training_verified','support_agreed','release_authorized'):
            self.assertFalse(record[key])
        self.assertEqual(self.opps.get(1)['stage'],'DISCOVERY_TO_ARRANGE')
        self.assertEqual(self.source.get(1)['model_status'],'NOT_RUN')

    def test_reported_failure_supersedes_pass_in_new_revision_without_mutating_history(self):
        values=save_values(self.projects); row=values['plan']['checks'][0]
        row.update(evidence_mode='SIMULATED_FIXTURE',result='PASS_REPORTED',owner='Riley',actual_result='Simulated pass.',evidence_reference='fixture:pass')
        first=self.projects.save(1, **values)['record']
        values=save_values(self.projects); values['plan']['checks'][0].update(result='FAIL_REPORTED',actual_result='Simulated destination outage.',evidence_reference='fixture:outage')
        second=self.projects.save(1, **values)['record']
        self.assertIn('scope-1',second['pending_checks']); self.assertEqual(self.projects.revision(first['id'])['plan']['checks'][0]['result'],'PASS_REPORTED')

    def test_invalid_dates_boolean_revisions_control_chars_and_oversize_rejected(self):
        for day in ('2026-02-30','tomorrow'):
            values=save_values(self.projects); values['plan']['deliverables'][0]['proposed_due_date']=day
            with self.assertRaises(EnquiryError): self.projects.save(1, **values)
        for change in ({'expected_revision':True},{'readiness_id':True}):
            with self.assertRaises(EnquiryError): self.projects.save(1, **{**save_values(self.projects),**change})
        values=save_values(self.projects);values['plan']['training_plan']='bad\x00text'
        with self.assertRaises(EnquiryError): self.projects.save(1, **values)
        values=save_values(self.projects);values['plan']['training_plan']='x'*1001
        with self.assertRaises(EnquiryError): self.projects.save(1, **values)

    def test_audit_failure_rolls_back_project_and_revision_together(self):
        with patch.object(self.opps,'_event',side_effect=RuntimeError('Simulated history outage')):
            with self.assertRaises(RuntimeError): self.projects.save(1, **save_values(self.projects))
        self.assertIsNone(self.projects.bundle(1)['latest'])
        with self.source._db() as db:
            self.assertEqual(db.execute('SELECT count(*) FROM price_delivery_projects').fetchone()[0],0)

    def test_concurrent_exact_saves_create_one_project_revision_and_event(self):
        values=save_values(self.projects)
        with ThreadPoolExecutor(max_workers=5) as pool:
            results=list(pool.map(lambda _:self.projects.save(1, **values),range(5)))
        self.assertEqual(sum(not row['duplicate'] for row in results),1)
        events=[row for row in self.opps.history(1) if row['event']=='DELIVERY_DRAFT_REVISION_SAVED']
        self.assertEqual(len(events),1)

    def test_service_template_uses_website_ai_or_combined_checks_without_fabricated_evidence(self):
        for service,website,ai in [('WEBSITE',True,False),('AI_WORKFLOW',False,True),('WEBSITE_AND_AI',True,True)]:
            with self.subTest(service=service):
                from engine.price_marketing_onboarding import case_catalog,draft_plan
                scope=self.projects.bundle(1)['scope'];scope['service_kind']=service
                catalog=case_catalog(scope)
                self.assertEqual('website-enquiry' in catalog,website);self.assertEqual('ai-restart' in catalog,ai)
                template=draft_plan(scope,readiness_sample(True)['intake'])
                self.assertTrue(all(row['evidence_mode']=='UNTESTED' for row in template['checks']))

    def test_new_combined_scope_requires_new_sales_basis_and_preserves_old_website_snapshot(self):
        first=self.projects.save(1, **save_values(self.projects))['record']
        scope=self.discovery.bundle(1)['latest_discovery']['discovery']
        scope.update(service_kind='WEBSITE_AND_AI',deliverables=['One agreed page.','One bounded enquiry-review workflow.'])
        self.discovery.save(1,expected_revision=1,expected_opportunity_version=1,expected_enquiry_version=2,owner='Riley',discovery=scope)
        draft=self.discovery.prepare(1,expected_discovery_revision=2,expected_opportunity_version=1,expected_enquiry_version=2,owner='Riley')['record']
        self.assertTrue(self.projects.bundle(1)['latest']['stale'])
        self.ready.save(1,**{**self.ready_values,'expected_revision':1,'proposal_id':draft['id'],'proposal_sha256':draft['body_sha256']})
        values=save_values(self.projects);values['plan']=self.projects.bundle(1)['template']
        record=self.projects.save(1,**values)['record']
        self.assertIn('ai-outage',record['case_catalog']);self.assertIn('website-enquiry',record['case_catalog'])
        self.assertEqual(len(record['plan']['deliverables']),2);self.assertFalse(record['stale'])
        old=self.projects.revision(first['id']);self.assertEqual(old['scope']['service_kind'],'WEBSITE');self.assertTrue(old['stale'])


if __name__=='__main__': unittest.main()
