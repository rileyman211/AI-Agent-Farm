"""Private scoped support preparation using fictional projects only."""
from pathlib import Path
import sqlite3
import tempfile
import threading
import unittest
from unittest.mock import patch

from engine.price_marketing_review import create_server
import test_price_marketing_qualification_http as qualification_http
from test_price_marketing_support import setup_support,case_values,case_sample,review_values,review_sample,metric_sample


class SupportHttpTests(unittest.TestCase):
    request=qualification_http.QualificationHttpTests.request
    def setUp(self):
        temporary=tempfile.TemporaryDirectory(prefix='price support http ');self.addCleanup(temporary.cleanup)
        self.db=Path(temporary.name)/'fictional.sqlite3'
        self.source,self.opps,self.discovery,self.ready,self.projects,self.ready_values,self.support=setup_support(self.db)
        self.server=create_server(self.db,0);self.worker=threading.Thread(target=self.server.serve_forever,kwargs={'poll_interval':.05},daemon=True);self.worker.start();self.addCleanup(self.stop)
    def stop(self):self.server.shutdown();self.server.server_close();self.worker.join(timeout=3)

    def test_private_bundle_asset_and_missing_cases_do_not_create_support_or_live_service(self):
        status,data=self.request('/api/enquiries/1');self.assertEqual(status,200)
        self.assertEqual(data['support']['cases'],[]);self.assertFalse(data['support']['live_support_enabled'])
        self.assertEqual(self.request('/support.js')[0],200)
        self.assertEqual(self.request('/api/support-cases/1',auth=False)[0],401)
        self.assertEqual(self.request('/api/support-cases/99')[0],404)
        self.assertEqual(self.request('/api/opportunities/1')[1]['support']['cases'],[])

    def test_case_save_replay_history_preserves_scope_and_no_verified_resolution(self):
        values=case_values(self.support);status,data=self.request('/api/opportunities/1/support-cases',values)
        self.assertEqual(status,200);self.assertEqual(data['external_actions'],0);row=data['record']
        self.assertEqual(row['case']['title'],values['case']['title']);self.assertFalse(row['resolution_verified'])
        self.assertIn('project_scope',row);self.assertTrue(self.request('/api/opportunities/1/support-cases',values)[1]['duplicate'])
        status,data=self.request('/api/support-cases/'+str(row['case_id']));self.assertEqual(status,200)
        self.assertEqual(len(data['support_case']['history']),1);self.assertFalse(self.projects.revision(row['project_revision_id'])['can_start_delivery'])

    def test_auth_origin_and_exact_fields_reject_live_action_flags(self):
        values=case_values(self.support)
        self.assertEqual(self.request('/api/opportunities/1/support-cases',values,auth=False)[0],401)
        self.assertEqual(self.request('/api/opportunities/1/support-cases',values,origin=False)[0],403)
        self.assertEqual(self.request('/api/opportunities/1/support-cases',{**values,'can_control_system':True})[0],400)
        values['case']['resolution_verified']=True
        self.assertEqual(self.request('/api/opportunities/1/support-cases',values)[0],400)
        self.assertEqual(self.support.bundle(1)['cases'],[])

    def test_stale_scope_rejects_progress_but_keeps_on_hold_report_and_replay(self):
        values=case_values(self.support);row=self.request('/api/opportunities/1/support-cases',values)[1]['record']
        self.source.review(1,expected_version=2,disposition='CLOSED',owner='Riley',note='Fictional withdrawal')
        changed=case_values(self.support,case_key=values['case_key'],expected_revision=1)
        self.assertEqual(self.request('/api/opportunities/1/support-cases',changed)[0],409)
        changed['case']['state']='ON_HOLD'
        self.assertEqual(self.request('/api/opportunities/1/support-cases',changed)[0],200)
        replay=self.request('/api/opportunities/1/support-cases',values)[1]
        self.assertTrue(replay['duplicate']);self.assertTrue(replay['record']['project_stale']);self.assertEqual(replay['record']['revision'],1)

    def test_uncertain_action_cannot_report_resolution_without_reconciliation(self):
        values=case_values(self.support,case=case_sample(uncertain_action='UNCERTAIN',uncertain_action_reference='Fictional receipt check pending.',state='RESOLUTION_REPORTED',resolution_summary='Fixture correction.',verification_reference='Fixture QA.'))
        self.assertEqual(self.request('/api/opportunities/1/support-cases',values)[0],400)
        values['case'].update(uncertain_action='RECONCILED_REPORTED',reconciliation_reference='Fixture receipt compared; no live check.')
        status,data=self.request('/api/opportunities/1/support-cases',values);self.assertEqual(status,200);self.assertFalse(data['record']['resolution_verified'])

    def test_database_outage_never_returns_false_saved_or_private_account_details(self):
        with patch('engine.price_marketing_review.SupportStore.save_case',side_effect=sqlite3.OperationalError('private account path')):
            status,data=self.request('/api/opportunities/1/support-cases',case_values(self.support))
        self.assertEqual(status,503);self.assertNotIn('private account path',data['error']);self.assertEqual(self.support.bundle(1)['cases'],[])

    def test_review_unknowns_and_proposed_offboarding_remain_internal_without_actions(self):
        values=review_values(self.support);status,data=self.request('/api/opportunities/1/support-reviews',values)
        self.assertEqual(status,200);row=data['record'];self.assertEqual(row['review']['metrics'],[])
        self.assertFalse(row['measured_outcomes_verified']);self.assertFalse(row['renewal_executed'])
        self.assertTrue(self.request('/api/opportunities/1/support-reviews',values)[1]['duplicate'])
        saved=self.request('/api/support-reviews/'+str(row['id']))[1]['support_review'];self.assertEqual(saved['project_scope']['deliverables'],['One agreed page.'])
        review=review_sample(renewal_preparation='PROPOSE_OFFBOARDING',renewal_owner='Fictional owner',renewal_decision_due_date=values['review']['period_end'],offboarding_plan='Proposed export, retention and access review; no removal authorized.')
        status,data=self.request('/api/opportunities/1/support-reviews',review_values(self.support,review=review))
        self.assertEqual(status,200);self.assertFalse(data['record']['cancellation_verified']);self.assertEqual(data['external_actions'],0)

    def test_review_hash_conflict_preserves_original_incident_snapshot(self):
        case=self.request('/api/opportunities/1/support-cases',case_values(self.support))[1]['record']
        values=review_values(self.support);original=self.request('/api/opportunities/1/support-reviews',values)[1]['record']
        changed=case_values(self.support,case_key=case['case_key'],expected_revision=1,case=case_sample(state='ON_HOLD'))
        self.request('/api/opportunities/1/support-cases',changed)
        self.assertEqual(self.request('/api/opportunities/1/support-reviews',{**values,'expected_revision':1})[0],409)
        old=self.request('/api/support-reviews/'+str(original['id']))[1]['support_review']
        self.assertTrue(old['stale']);self.assertEqual(old['case_snapshot'][0]['revision'],1)
        self.assertTrue(self.request('/api/opportunities/1/support-reviews',values)[1]['duplicate'])

    def test_review_metrics_zero_denominator_is_not_a_measured_success_rate(self):
        review=review_sample(metrics=[metric_sample(kind='RATE',current_numerator=0,current_denominator=0)])
        status,data=self.request('/api/opportunities/1/support-reviews',review_values(self.support,review=review))
        self.assertEqual(status,200);self.assertEqual(data['record']['metric_values'][0]['current']['status'],'NO_ELIGIBLE_EVENTS')
        self.assertFalse(data['record']['measured_outcomes_verified'])

    def test_review_auth_strict_fields_and_unsubstantiated_metrics_are_rejected(self):
        values=review_values(self.support)
        self.assertEqual(self.request('/api/opportunities/1/support-reviews',values,auth=False)[0],401)
        self.assertEqual(self.request('/api/support-reviews/1',auth=False)[0],401)
        self.assertEqual(self.request('/api/opportunities/1/support-reviews',values,origin=False)[0],403)
        self.assertEqual(self.request('/api/opportunities/1/support-reviews',{**values,'renewal_executed':True})[0],400)
        values['review']['metrics']=[metric_sample(current_numerator=4,limits='')]
        self.assertEqual(self.request('/api/opportunities/1/support-reviews',values)[0],400)
        self.assertEqual(self.support.bundle(1)['review_history'],[])

    def test_review_outage_has_no_false_success_or_sensitive_error(self):
        with patch('engine.price_marketing_review.SupportStore.save_review',side_effect=sqlite3.OperationalError('private account path')):
            status,data=self.request('/api/opportunities/1/support-reviews',review_values(self.support))
        self.assertEqual(status,503);self.assertNotIn('private account path',data['error']);self.assertIsNone(self.support.bundle(1)['latest_review'])


if __name__=='__main__':unittest.main()
