"""Durable support preparation with fictional projects and fixture reports only."""
import copy
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import uuid

from engine.price_marketing_enquiries import EnquiryConflict, EnquiryError, EnquiryStore
from engine.price_marketing_opportunities import OpportunityStore, _today
from engine.price_marketing_discovery import DiscoveryStore
from engine.price_marketing_readiness import ReadinessStore
from engine.price_marketing_onboarding import OnboardingStore
from engine.price_marketing_support import SupportStore, CASE_TEXT, REVIEW_TEXT, validate_case, validate_review, metric_values
from test_price_marketing_onboarding import setup_project, save_values


def setup_support(path):
    source,opps,discovery,ready,projects,ready_values=setup_project(path)
    values=save_values(projects);values['plan']['project_title']='Fictional support preparation'
    projects.save(1,**values)
    return source,opps,discovery,ready,projects,ready_values,SupportStore(projects)


def case_sample(**changes):
    value={key:'' for key in CASE_TEXT}
    value.update(title='Fictional enquiry capture outage',affected_system='Fictional website form',
        impact='Fixture enquiry was held for manual review; no real outage established.',owner='Fictional support owner',
        next_action='Inspect the fixture receipt and original input before any correction.',
        manual_fallback='Owner records the original fixture enquiry manually; no external system is controlled.',
        report_reference='Fixture report only; not a live client incident.',reported_date=_today().isoformat(),
        next_action_due_date=_today().isoformat(),severity='HIGH',state='OPEN',scope_relation='UNKNOWN',
        uncertain_action='NONE_REPORTED',evidence_mode='SIMULATED_FIXTURE')
    value.update(changes);return value


def case_values(support,case_key=None,expected_revision=0,case=None):
    basis=support.bundle(1)['basis']
    return dict(case_key=case_key or str(uuid.uuid4()),expected_revision=expected_revision,
        project_revision_id=basis['project_revision_id'],project_sha256=basis['project_sha256'],
        owner='Fictional fixture preparer',case=case if case is not None else case_sample())


def metric_sample(kind='COUNT',**changes):
    today=_today()
    value=dict(label='Fictional enquiry count' if kind=='COUNT' else 'Fictional owner-review rate',kind=kind,
        baseline_numerator=None,baseline_denominator=None,current_numerator=None,current_denominator=None,
        baseline_start='',baseline_end='',baseline_reference='',current_reference='',
        limits='Fictional fixture counts only; no client result, causal improvement or independent observation.',evidence_mode='NOT_MEASURED')
    value.update(changes)
    if any(value[key] is not None for key in ('baseline_numerator','baseline_denominator','current_numerator','current_denominator')) and 'evidence_mode' not in changes:
        value['evidence_mode']='SIMULATED_FIXTURE'
    for prefix in ('baseline','current'):
        if value[prefix+'_numerator'] is not None and prefix+'_reference' not in changes:
            value[prefix+'_reference']='Fictional '+prefix+' count source; not an actual measurement.'
    if value['baseline_numerator'] is not None:
        if 'baseline_start' not in changes:value['baseline_start']=(today-timedelta(days=14)).isoformat()
        if 'baseline_end' not in changes:value['baseline_end']=(today-timedelta(days=8)).isoformat()
    return value


def review_sample(**changes):
    today=_today();value={key:'' for key in REVIEW_TEXT}
    value.update(outcome_goal='Fictional agreed-outcome hypothesis; no actual agreement verified.',
        interpretation_limits='Fictional review preparation only. Source counts and reports remain unverified; no measured business outcome is established.',
        period_start=(today-timedelta(days=7)).isoformat(),period_end=today.isoformat(),
        renewal_decision_due_date='',renewal_preparation='UNDECIDED',metrics=[])
    value.update(changes);return value


def review_values(support,expected_revision=None,review=None,**changes):
    bundle=support.bundle(1);basis=bundle['basis']
    value=dict(expected_revision=expected_revision if expected_revision is not None else (bundle['latest_review']['revision'] if bundle['latest_review'] else 0),
        project_revision_id=basis['project_revision_id'],project_sha256=basis['project_sha256'],support_sha256=bundle['support_sha256'],
        owner='Fictional fixture preparer',review=review if review is not None else review_sample())
    value.update(changes);return value


class IncidentValidationTests(unittest.TestCase):
    def test_required_fields_finite_choices_and_extra_live_flags_reject(self):
        mutations=[{key:''} for key in ('title','affected_system','impact','owner','next_action','manual_fallback','report_reference')]
        mutations += [{'severity':[]},{'state':{}},{'scope_relation':True},{'uncertain_action':'RETRY_NOW'},
            {'evidence_mode':[]},{'can_control_system':True},{'resolution_verified':True},
            {'title':'Too long '+('x'*240)},{'owner':'Someone\nElse'},{'affected_system':None}]
        for changes in mutations:
            with self.subTest(changes=changes),self.assertRaises(EnquiryError):validate_case(case_sample(**changes),'SYNTHETIC')
        with self.assertRaises(EnquiryError):validate_case([], 'SYNTHETIC')

    def test_incident_dates_must_be_calendar_coherent_and_not_future_reports(self):
        today=_today();yesterday=(today-timedelta(days=1)).isoformat();tomorrow=(today+timedelta(days=1)).isoformat()
        for changes in ({'reported_date':tomorrow},{'reported_date':'2026-02-30'},
                        {'reported_date':True},{'next_action_due_date':[]},{'next_action_due_date':yesterday}):
            with self.subTest(changes=changes),self.assertRaises(EnquiryError):validate_case(case_sample(**changes),'SYNTHETIC')
        value=validate_case(case_sample(reported_date=yesterday,next_action_due_date=yesterday),'SYNTHETIC')
        self.assertEqual(value['next_action_due_date'],yesterday)

    def test_uncertainty_requires_outcome_reference_and_reconciliation_before_reported_resolution(self):
        uncertain=case_sample(uncertain_action='UNCERTAIN')
        with self.assertRaises(EnquiryError):validate_case(uncertain,'SYNTHETIC')
        uncertain['uncertain_action_reference']='Fixture provider receipt outcome needs a manual check.'
        self.assertEqual(validate_case(uncertain,'SYNTHETIC')['uncertain_action'],'UNCERTAIN')
        uncertain.update(state='RESOLUTION_REPORTED',resolution_summary='A fixture correction was reported.',verification_reference='Scoped fixture QA reference.')
        with self.assertRaises(EnquiryError):validate_case(uncertain,'SYNTHETIC')
        uncertain['uncertain_action']='RECONCILED_REPORTED'
        with self.assertRaises(EnquiryError):validate_case(uncertain,'SYNTHETIC')
        uncertain['reconciliation_reference']='Fixture receipt compared with original input; no real provider checked.'
        self.assertEqual(validate_case(uncertain,'SYNTHETIC')['state'],'RESOLUTION_REPORTED')

    def test_resolution_report_requires_scoped_qa_but_not_invented_client_confirmation(self):
        value=case_sample(state='RESOLUTION_REPORTED')
        with self.assertRaises(EnquiryError):validate_case(value,'SYNTHETIC')
        value['resolution_summary']='Fixture correction only.'
        with self.assertRaises(EnquiryError):validate_case(value,'SYNTHETIC')
        value['verification_reference']='Fictional normal/duplicate/outage fixture QA.'
        self.assertEqual(validate_case(value,'SYNTHETIC')['client_confirmation_reference'],'')

    def test_change_requests_require_remaining_authorization_instead_of_implicit_scope_approval(self):
        for changes in ({'severity':'CHANGE_REQUEST'},{'scope_relation':'CHANGE_REQUEST'}):
            value=case_sample(**changes)
            with self.assertRaises(EnquiryError):validate_case(value,'SYNTHETIC')
            value['actions_needing_authorization']='Extra integration requires separately agreed scope, price and access.'
            self.assertIn('separately agreed',validate_case(value,'SYNTHETIC')['actions_needing_authorization'])

    def test_attribution_and_total_utf8_bound_cannot_be_bypassed(self):
        with self.assertRaises(EnquiryError):validate_case(case_sample(evidence_mode='OPERATOR_RECORDED_UNVERIFIED'),'SYNTHETIC')
        self.assertEqual(validate_case(case_sample(evidence_mode='OPERATOR_RECORDED_UNVERIFIED'),'LOCAL_UNVERIFIED')['evidence_mode'],'OPERATOR_RECORDED_UNVERIFIED')
        value=case_sample()
        for key in ('impact','manual_fallback','next_action','report_reference','actions_needing_authorization','reconciliation_reference'):
            value[key]='é'*CASE_TEXT[key]
        with self.assertRaises(EnquiryError):validate_case(value,'SYNTHETIC')


class IncidentPersistenceTests(unittest.TestCase):
    def setUp(self):
        temporary=tempfile.TemporaryDirectory(prefix='price support core ');self.addCleanup(temporary.cleanup)
        self.path=Path(temporary.name)/'fictional.sqlite3'
        self.source,self.opps,self.discovery,self.ready,self.projects,self.ready_values,self.support=setup_support(self.path)

    def test_reads_do_not_create_cases_and_missing_project_stays_missing(self):
        bundle=self.support.bundle(1);self.assertEqual(bundle['cases'],[]);self.assertEqual(bundle['case_count'],0)
        self.assertIsNone(bundle['latest_review']);self.assertFalse(bundle['live_support_enabled']);self.assertFalse(bundle['coverage_verified'])
        self.assertEqual(bundle['basis']['service_kind'],'WEBSITE')
        with self.assertRaises(EnquiryError):self.support.bundle(99)
        other=Path(self.path.parent)/'no-project.sqlite3'
        _,_,_,_,projects,_=setup_project(other);empty=SupportStore(projects)
        self.assertIsNone(empty.bundle(1)['basis'])
        with self.assertRaises(EnquiryConflict):empty.save_case(1,**case_values(self.support))

    def test_case_saves_original_scope_binding_and_never_verifies_live_resolution_or_actions(self):
        values=case_values(self.support);row=self.support.save_case(1,**values)['record']
        self.assertEqual(row['case'],values['case']);self.assertEqual(row['owner'],'Fictional fixture preparer')
        self.assertEqual(row['project_sha256'],values['project_sha256']);self.assertEqual(row['project_scope']['deliverables'],['One agreed page.'])
        self.assertFalse(row['project_stale']);self.assertFalse(row['superseded'])
        for field in ('sla_verified','resolution_verified','client_confirmation_verified','can_send','can_control_system'):
            self.assertFalse(row[field])
        self.assertEqual(row['external_actions'],0);self.assertFalse(self.projects.bundle(1)['latest']['can_start_delivery'])
        self.assertFalse(self.opps.get(1)['sale_verified'])

    def test_concurrent_identical_replay_produces_one_case_revision_and_audit(self):
        values=case_values(self.support)
        with ThreadPoolExecutor(max_workers=4) as pool:rows=list(pool.map(lambda _:self.support.save_case(1,**values),range(4)))
        self.assertEqual(sum(not row['duplicate'] for row in rows),1)
        bundle=self.support.bundle(1);self.assertEqual(bundle['case_count'],1)
        history=self.support.case_history(bundle['cases'][0]['case_id'])['history'];self.assertEqual(len(history),1)
        self.assertEqual(sum(event['event']=='SUPPORT_CASE_REVISION_SAVED' for event in self.opps.history(1)),1)
        with self.assertRaises(EnquiryConflict):self.support.save_case(1,**{**values,'owner':'Another preparer'})

    def test_restart_and_revision_history_keep_original_report_and_scope(self):
        values=case_values(self.support);first=self.support.save_case(1,**values)['record']
        next_values=copy.deepcopy(values);next_values['expected_revision']=1;next_values['case']['impact']='An updated fictional impact report.'
        second=self.support.save_case(1,**next_values)['record']
        restored=SupportStore(OnboardingStore(ReadinessStore(DiscoveryStore(OpportunityStore(EnquiryStore(self.path))))))
        history=restored.case_history(first['case_id']);self.assertEqual(history['latest']['revision'],2)
        self.assertEqual(history['history'][1]['case'],first['case']);self.assertTrue(history['history'][1]['superseded'])
        self.assertEqual(second['case_key'],first['case_key']);self.assertTrue(restored.save_case(1,**values)['duplicate'])

    def test_stale_source_allows_only_on_hold_record_and_exact_replay(self):
        values=case_values(self.support);row=self.support.save_case(1,**values)['record']
        self.source.review(1,expected_version=2,disposition='CLOSED',owner='Riley',note='Fictional source closure.')
        self.assertTrue(self.support.save_case(1,**values)['record']['project_stale'])
        values['expected_revision']=1
        with self.assertRaises(EnquiryConflict):self.support.save_case(1,**values)
        values['case']['state']='ON_HOLD';values['case']['next_action']='Confirm source withdrawal and agreed support scope before further work.'
        held=self.support.save_case(1,**values)['record'];self.assertTrue(held['project_stale']);self.assertEqual(held['case']['state'],'ON_HOLD')
        self.assertEqual(self.support.case_history(row['case_id'])['history'][1]['case'],row['case'])

    def test_new_project_requires_explicit_case_rebinding_and_old_scope_is_preserved(self):
        values=case_values(self.support);first=self.support.save_case(1,**values)['record']
        fresh=save_values(self.projects);fresh['plan']['support_plan']='Revised fictional handover plan.'
        self.projects.save(1,**fresh)
        old_update=copy.deepcopy(values);old_update['expected_revision']=1
        with self.assertRaises(EnquiryConflict):self.support.save_case(1,**old_update)
        new_values=case_values(self.support,case_key=first['case_key'],expected_revision=1,case=case_sample())
        second=self.support.save_case(1,**new_values)['record']
        self.assertNotEqual(first['project_revision_id'],second['project_revision_id'])
        self.assertTrue(self.support.case_history(first['case_id'])['history'][1]['project_stale'])
        self.assertEqual(first['project_scope'],second['project_scope'])

    def test_project_hash_wrong_id_and_revision_conflicts_do_not_mutate(self):
        for changes,error in (({'project_sha256':'x'},EnquiryError),({'project_sha256':[]},EnquiryError),
            ({'project_sha256':'0'*64},EnquiryConflict),({'project_revision_id':99},EnquiryConflict),
            ({'project_revision_id':True},EnquiryError),({'expected_revision':True},EnquiryError),
            ({'expected_revision':1},EnquiryConflict),({'expected_revision':1000001},EnquiryError),
            ({'case_key':'not-a-uuid'},EnquiryError)):
            values=case_values(self.support);values.update(changes)
            with self.subTest(changes=changes),self.assertRaises(error):self.support.save_case(1,**values)
        self.assertEqual(self.support.bundle(1)['cases'],[])

    def test_case_key_cannot_move_between_opportunities_or_projects(self):
        values=case_values(self.support);self.support.save_case(1,**values)
        with self.assertRaises(EnquiryConflict):self.support.save_case(99,**values)
        with self.assertRaises(EnquiryConflict):self.support.save_case(99,**case_values(self.support))
        self.assertEqual(self.support.bundle(1)['case_count'],1)

    def test_audit_failure_rolls_back_case_header_and_revision(self):
        values=case_values(self.support)
        with patch.object(self.opps,'_event',side_effect=RuntimeError('fixture audit unavailable')):
            with self.assertRaises(RuntimeError):self.support.save_case(1,**values)
        with self.support.store._db() as db:
            self.assertEqual(db.execute('SELECT count(*) FROM price_support_cases').fetchone()[0],0)
            self.assertEqual(db.execute('SELECT count(*) FROM price_support_revisions').fetchone()[0],0)
        self.assertFalse(self.support.save_case(1,**values)['duplicate'])

    def test_due_queue_resolution_and_uncertainty_are_reports_not_external_execution(self):
        yesterday=(_today()-timedelta(days=1)).isoformat()
        late=self.support.save_case(1,**case_values(self.support,case=case_sample(reported_date=yesterday,next_action_due_date=yesterday)))['record']
        self.assertTrue(late['overdue'])
        value=case_sample(state='RESOLUTION_REPORTED',resolution_summary='Fictional correction reported.',verification_reference='Scoped fixture QA reference.')
        resolved=self.support.save_case(1,**case_values(self.support,case=value))['record']
        self.assertFalse(resolved['overdue']);self.assertFalse(resolved['resolution_verified'])
        self.assertEqual(self.support.bundle(1)['cases'][0]['case_id'],late['case_id'])
        self.assertEqual(self.support.bundle(1)['cases'][-1]['case_id'],resolved['case_id'])

    def test_non_json_values_are_rejected_without_private_trace_or_mutation(self):
        values=case_values(self.support);values['case']['impact']={'unsupported'}
        with self.assertRaises(EnquiryError):self.support.save_case(1,**values)
        self.assertEqual(self.support.bundle(1)['cases'],[])
        with self.assertRaises(EnquiryError):self.support.case_history(99)


class ReviewValidationTests(unittest.TestCase):
    def test_unmeasured_defaults_and_zero_counts_never_become_inferred_results(self):
        unknown=validate_review(review_sample(metrics=[metric_sample()]),'SYNTHETIC')
        self.assertEqual(unknown['metrics'][0]['evidence_mode'],'NOT_MEASURED')
        self.assertEqual(metric_values(unknown['metrics'][0]),{'baseline':{'display':'Not measured','status':'NOT_MEASURED'},'current':{'display':'Not measured','status':'NOT_MEASURED'}})
        zero=validate_review(review_sample(metrics=[metric_sample(current_numerator=0)]),'SYNTHETIC')['metrics'][0]
        self.assertEqual(zero['evidence_mode'],'SIMULATED_FIXTURE')
        self.assertEqual(metric_values(zero)['current'],{'display':'0','status':'REPORTED','count':0})

    def test_rates_use_exact_counts_and_zero_denominators_are_unavailable(self):
        metrics=[metric_sample(kind='RATE',baseline_numerator=1,baseline_denominator=3,current_numerator=0,current_denominator=0)]
        value=validate_review(review_sample(metrics=metrics),'SYNTHETIC')['metrics'][0]
        result=metric_values(value)
        self.assertEqual(result['baseline']['display'],'33.33%');self.assertEqual(result['baseline']['numerator'],1)
        self.assertEqual(result['baseline']['denominator'],3);self.assertEqual(result['current']['status'],'NO_ELIGIBLE_EVENTS')
        self.assertEqual(result['current']['display'],'No eligible events; rate unavailable')
        self.assertEqual(value['baseline_reference'],metrics[0]['baseline_reference'])

    def test_counts_reject_bool_float_negative_oversized_and_invalid_rate_pairs(self):
        for value in (True,1.5,-1,1000000001,'10',[],{}):
            with self.subTest(value=value),self.assertRaises(EnquiryError):validate_review(review_sample(metrics=[metric_sample(current_numerator=value)]),'SYNTHETIC')
        for changes in ({'current_numerator':1,'current_denominator':None},{'current_numerator':None,'current_denominator':2},
                        {'current_numerator':3,'current_denominator':2},{'current_numerator':1,'current_denominator':0}):
            with self.subTest(changes=changes),self.assertRaises(EnquiryError):validate_review(review_sample(metrics=[metric_sample(kind='RATE',**changes)]),'SYNTHETIC')
        with self.assertRaises(EnquiryError):validate_review(review_sample(metrics=[metric_sample(current_numerator=1,current_denominator=3)]),'SYNTHETIC')

    def test_measured_rows_require_period_source_and_interpretation_limits(self):
        valid=metric_sample(baseline_numerator=5,current_numerator=7)
        for change in ({'baseline_start':''},{'baseline_reference':''},{'current_reference':''},{'limits':''},
                       {'baseline_start':'2026-02-30'},{'baseline_end':_today().isoformat()},
                       {'baseline_start':valid['baseline_end'],'baseline_end':valid['baseline_start']}):
            with self.subTest(change=change),self.assertRaises(EnquiryError):validate_review(review_sample(metrics=[{**valid,**change}]),'SYNTHETIC')
        with self.assertRaises(EnquiryError):validate_review(review_sample(metrics=[valid],interpretation_limits=''),'SYNTHETIC')

    def test_unknown_prefixes_cannot_carry_measurement_references_or_dates(self):
        for changes in ({'baseline_reference':'Pretend baseline reference'},{'current_reference':'Pretend current reference'},
                       {'baseline_start':(_today()-timedelta(days=10)).isoformat(),'baseline_end':(_today()-timedelta(days=9)).isoformat()},
                       {'evidence_mode':'SIMULATED_FIXTURE'}):
            with self.subTest(changes=changes),self.assertRaises(EnquiryError):validate_review(review_sample(metrics=[metric_sample(**changes)]),'SYNTHETIC')
        # A partially measured row also keeps its unknown side blank.
        with self.assertRaises(EnquiryError):validate_review(review_sample(metrics=[metric_sample(current_numerator=3,baseline_reference='Unknown but claimed reference')]),'SYNTHETIC')
        with self.assertRaises(EnquiryError):validate_review(review_sample(metrics=[metric_sample(baseline_numerator=3,current_reference='Unknown but claimed reference')]),'SYNTHETIC')

    def test_strict_review_schema_metric_identity_and_attribution(self):
        for changes in ({'metrics':{}},{'metrics':[metric_sample()]*9},{'renewal_preparation':[]},{'period_start':None},
                       {'measured_outcomes_verified':True},{'renewal_executed':True},{'cancellation_verified':True}):
            with self.subTest(changes=changes),self.assertRaises(EnquiryError):validate_review(review_sample(**changes),'SYNTHETIC')
        for changes in ({'kind':[]},{'label':''},{'verified':True},{'evidence_mode':'OPERATOR_RECORDED_UNVERIFIED'}):
            with self.subTest(changes=changes),self.assertRaises(EnquiryError):validate_review(review_sample(metrics=[metric_sample(current_numerator=1,**changes)]),'SYNTHETIC')
        value=metric_sample(current_numerator=1,evidence_mode='OPERATOR_RECORDED_UNVERIFIED')
        self.assertEqual(validate_review(review_sample(metrics=[value]),'LOCAL_UNVERIFIED')['metrics'][0]['evidence_mode'],'OPERATOR_RECORDED_UNVERIFIED')
        with self.assertRaises(EnquiryError):validate_review(review_sample(metrics=[metric_sample(),metric_sample(label='FICTIONAL ENQUIRY COUNT')]),'SYNTHETIC')

    def test_reporting_dates_must_be_ordered_past_and_decision_not_before_period(self):
        today=_today()
        for changes in ({'period_end':(today+timedelta(days=1)).isoformat()},
                        {'period_start':today.isoformat(),'period_end':(today-timedelta(days=1)).isoformat()},
                        {'renewal_decision_due_date':(today-timedelta(days=1)).isoformat()}):
            with self.subTest(changes=changes),self.assertRaises(EnquiryError):validate_review(review_sample(**changes),'SYNTHETIC')

    def test_renewal_change_and_offboarding_are_owned_proposals_with_explicit_scope(self):
        for decision in ('PROPOSE_RENEWAL','PROPOSE_CHANGE','PROPOSE_OFFBOARDING'):
            value=review_sample(renewal_preparation=decision)
            with self.assertRaises(EnquiryError):validate_review(value,'SYNTHETIC')
            value.update(renewal_owner='Fictional scope reviewer',renewal_decision_due_date=_today().isoformat())
            with self.assertRaises(EnquiryError):validate_review(value,'SYNTHETIC')
            if decision=='PROPOSE_OFFBOARDING':value['offboarding_plan']='Proposed fixture handover/export and access removal; actual steps need authorization.'
            else:value['renewal_terms_reference']='Fictional proposed scope and capacity reference; no price approval or agreement.'
            clean=validate_review(value,'SYNTHETIC');self.assertEqual(clean['renewal_preparation'],decision)
            self.assertEqual(clean['decision_reference'],'')

    def test_review_total_utf8_limit_is_bounded_even_with_valid_field_lengths(self):
        value=review_sample()
        for key,limit in REVIEW_TEXT.items():value[key]='é'*limit
        with self.assertRaises(EnquiryError):validate_review(value,'SYNTHETIC')


class ReviewPersistenceTests(unittest.TestCase):
    def setUp(self):
        temporary=tempfile.TemporaryDirectory(prefix='price support review ');self.addCleanup(temporary.cleanup)
        self.path=Path(temporary.name)/'fictional.sqlite3'
        self.source,self.opps,self.discovery,self.ready,self.projects,self.ready_values,self.support=setup_support(self.path)
        self.case_request=case_values(self.support);self.case=self.support.save_case(1,**self.case_request)['record']

    def test_review_snapshots_exact_project_incident_revision_and_attributed_counts(self):
        review=review_sample(metrics=[metric_sample(baseline_numerator=3,current_numerator=4)])
        values=review_values(self.support,review=review);row=self.support.save_review(1,**values)['record']
        self.assertEqual(row['review'],review);self.assertEqual(row['project_sha256'],values['project_sha256'])
        self.assertEqual(row['project_scope']['deliverables'],['One agreed page.']);self.assertEqual(row['case_snapshot'][0]['case_id'],self.case['case_id'])
        self.assertEqual(row['case_snapshot'][0]['revision'],1);self.assertEqual(row['case_snapshot'][0]['state'],'OPEN')
        self.assertEqual(row['metric_values'][0]['current']['display'],'4');self.assertFalse(row['stale'])
        for key in ('measured_outcomes_verified','renewal_executed','cancellation_verified','can_send','can_control_system'):
            self.assertFalse(row[key])
        self.assertEqual(row['external_actions'],0)

    def test_review_concurrency_restart_and_audit_replay_produce_one_revision(self):
        values=review_values(self.support)
        with ThreadPoolExecutor(max_workers=4) as pool:rows=list(pool.map(lambda _:self.support.save_review(1,**values),range(4)))
        self.assertEqual(sum(not row['duplicate'] for row in rows),1)
        self.assertEqual(sum(e['event']=='SUPPORT_REVIEW_REVISION_SAVED' for e in self.opps.history(1)),1)
        restored=SupportStore(OnboardingStore(ReadinessStore(DiscoveryStore(OpportunityStore(EnquiryStore(self.path))))))
        self.assertTrue(restored.save_review(1,**values)['duplicate']);self.assertEqual(len(restored.bundle(1)['review_history']),1)
        self.assertEqual(restored.review_revision(rows[0]['record']['id'])['case_snapshot'],rows[0]['record']['case_snapshot'])
        with self.assertRaises(EnquiryConflict):self.support.save_review(1,**{**values,'owner':'Another preparer'})

    def test_changed_incident_holds_old_review_and_old_request_reconciles_original_snapshot(self):
        values=review_values(self.support);first=self.support.save_review(1,**values)['record']
        update=copy.deepcopy(self.case_request);update['expected_revision']=1;update['case']['impact']='A changed fixture impact report.'
        self.support.save_case(1,**update)
        old_values=copy.deepcopy(values);old_values['expected_revision']=1
        with self.assertRaises(EnquiryConflict):self.support.save_review(1,**old_values)
        old=self.support.review_revision(first['id']);self.assertTrue(old['stale']);self.assertEqual(old['case_snapshot'][0]['revision'],1)
        self.assertTrue(self.support.save_review(1,**values)['duplicate'])
        current=self.support.save_review(1,**review_values(self.support))['record'];self.assertEqual(current['case_snapshot'][0]['revision'],2)
        self.assertEqual(len(self.support.bundle(1)['review_history']),2)

    def test_changed_project_and_source_hold_review_without_overwriting_history(self):
        values=review_values(self.support);first=self.support.save_review(1,**values)['record']
        project=save_values(self.projects);project['plan']['support_plan']='Revised fixture support plan; not an agreement.'
        self.projects.save(1,**project)
        with self.assertRaises(EnquiryConflict):self.support.save_review(1,**{**values,'expected_revision':1})
        self.assertTrue(self.support.review_revision(first['id'])['stale'])
        second=self.support.save_review(1,**review_values(self.support))['record'];self.assertNotEqual(first['project_revision_id'],second['project_revision_id'])
        self.source.review(1,expected_version=2,disposition='CLOSED',owner='Riley',note='Fictional source closure.')
        with self.assertRaises(EnquiryConflict):self.support.save_review(1,**review_values(self.support))
        self.assertTrue(self.support.save_review(1,**values)['duplicate'])
        self.assertEqual(self.support.review_revision(first['id'])['project_scope'],first['project_scope'])

    def test_invalid_project_incident_hashes_or_revisions_never_create_review(self):
        for changes,error in (({'project_sha256':[]},EnquiryError),({'support_sha256':{}},EnquiryError),
            ({'project_sha256':'0'*64},EnquiryConflict),({'support_sha256':'0'*64},EnquiryConflict),
            ({'project_revision_id':99},EnquiryConflict),({'expected_revision':True},EnquiryError),
            ({'expected_revision':1},EnquiryConflict),({'owner':'\nInjected'},EnquiryError)):
            values=review_values(self.support);values.update(changes)
            with self.subTest(changes=changes),self.assertRaises(error):self.support.save_review(1,**values)
        self.assertIsNone(self.support.bundle(1)['latest_review'])

    def test_review_audit_failure_rolls_back_record_and_can_reconcile_after_recovery(self):
        values=review_values(self.support)
        with patch.object(self.opps,'_event',side_effect=RuntimeError('fixture review audit unavailable')):
            with self.assertRaises(RuntimeError):self.support.save_review(1,**values)
        self.assertIsNone(self.support.bundle(1)['latest_review'])
        self.assertFalse(self.support.save_review(1,**values)['duplicate'])

    def test_offboarding_proposal_never_cancels_and_renewal_never_charges(self):
        for decision in ('PROPOSE_OFFBOARDING','PROPOSE_RENEWAL','PROPOSE_CHANGE'):
            value=review_sample(renewal_preparation=decision,renewal_owner='Fictional review owner',renewal_decision_due_date=_today().isoformat(),
                renewal_terms_reference='Fictional proposed scope, unapproved fee and capacity review.',offboarding_plan='Proposed scoped handover; removal/export actions need separate authorization.')
            row=self.support.save_review(1,**review_values(self.support,review=value))['record']
            self.assertEqual(row['review']['renewal_preparation'],decision)
            self.assertFalse(row['renewal_executed']);self.assertFalse(row['cancellation_verified']);self.assertFalse(row['can_control_system'])
        self.assertFalse(self.opps.get(1)['sale_verified']);self.assertFalse(self.projects.bundle(1)['latest']['can_start_delivery'])

    def test_non_json_review_and_missing_history_are_visible_validation_failures(self):
        values=review_values(self.support);values['review']['metrics']={1,2}
        with self.assertRaises(EnquiryError):self.support.save_review(1,**values)
        with self.assertRaises(EnquiryError):self.support.review_revision(99)
        self.assertIsNone(self.support.bundle(1)['latest_review'])


if __name__=='__main__':unittest.main()
