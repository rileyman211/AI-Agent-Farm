"""Actual local readiness persistence with strictly simulated evidence sources."""
import tempfile
import unittest
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from engine.price_marketing_enquiries import EnquiryStore, EnquiryError, EnquiryConflict
from engine.price_marketing_opportunities import OpportunityStore
from engine.price_marketing_discovery import DiscoveryStore, TEXT_FIELDS
from engine.price_marketing_readiness import ReadinessStore, EvidenceObservation, COMMERCIAL_TEXT, MONEY_FIELDS, INTAKE_TEXT


def readiness_sample(complete=False):
    commercial={key:'' for key in COMMERCIAL_TEXT};commercial.update({key:None for key in MONEY_FIELDS});commercial['currency']='USD'
    intake={key:'' for key in INTAKE_TEXT};intake.update(allowed_data_categories=[],excluded_data_categories=[])
    if complete:
        commercial.update({key:'Fixture reference: '+key for key in COMMERCIAL_TEXT})
        commercial.update(setup_fee_cents=12345,monthly_support_cents=0,amount_due_cents=12345)
        intake.update({key:'Fixture intake: '+key for key in INTAKE_TEXT})
    return dict(commercial=commercial,intake=intake,unresolved_items='')


def setup_proposal(path):
    store=EnquiryStore(path)
    store.ingest(dict(source='synthetic_readiness',event_id='one',business_name='Fictional Readiness Buyer',contact_name='Alex Demo',
        email='alex@example.com',message='Please review our website handoff.',contact_permission=True,sensitive_data=False,data_kind='SYNTHETIC'))
    store.review(1,expected_version=1,disposition='READY_FOR_DISCOVERY',owner='Riley',note='Fictional review.')
    opportunities=OpportunityStore(store);opportunities.create(1,expected_enquiry_version=2,owner='Riley',next_action='Review readiness.',
        next_action_due_date='2026-10-28',note='Fictional internal action.')
    discovery=DiscoveryStore(opportunities)
    value={key:'' for key in TEXT_FIELDS};value.update(service_kind='WEBSITE',evidence_kind='PREPARATION',evidence_reference='Fixture source; no buyer conversation.',
        participant='',conversation_date='',deliverables=['One agreed page.'],exclusions=[],acceptance=['Enquiries reach owner.'],
        client_inputs=['Approved content.'],support_handoff='Walkthrough; scope to agree.')
    discovery.save(1,expected_revision=0,expected_opportunity_version=1,expected_enquiry_version=2,owner='Riley',discovery=value)
    draft=discovery.prepare(1,expected_discovery_revision=1,expected_opportunity_version=1,expected_enquiry_version=2,owner='Riley')['record']
    return store,opportunities,discovery,draft


class FixtureEvidence:
    """Explicitly synthetic observations; never proof of production money."""
    def __init__(self, **changes):self.changes=changes;self.calls=[]
    def observe(self,gate,reference,binding_sha256):
        self.calls.append(gate)
        values=dict(gate=gate,reference=reference,binding_sha256=binding_sha256,status={'agreement':'ACCEPTED','payment':'RECEIVED','intake':'COMPLETE'}[gate],
                    mode='SIMULATED_FIXTURE',source='fixture:local-acceptance',amount_cents=12345 if gate=='payment' else None,currency='USD' if gate=='payment' else '')
        if gate=='payment':values.update(self.changes)
        return EvidenceObservation(**values)


class ReadinessTests(unittest.TestCase):
    def setUp(self):
        temporary=tempfile.TemporaryDirectory(prefix='price readiness ');self.addCleanup(temporary.cleanup)
        self.path=Path(temporary.name)/'local.sqlite3'
        self.store,self.opps,self.discovery,self.draft=setup_proposal(self.path);self.readiness=ReadinessStore(self.discovery)

    def values(self,**changes):
        value=dict(expected_revision=0,expected_opportunity_version=1,expected_enquiry_version=2,proposal_id=self.draft['id'],
            proposal_sha256=self.draft['body_sha256'],owner='Riley',readiness=readiness_sample())
        value.update(changes);return value

    def check(self,**changes):
        value=dict(expected_revision=1,owner='Riley',check_key=str(uuid.uuid4()));value.update(changes)
        return self.readiness.check(1,**value)

    def test_missing_requirements_persist_and_never_count_as_approval_or_payment(self):
        record=self.readiness.save(1,**self.values())['record']
        self.assertIn('commercial.amount_due_cents',record['missing_fields']);self.assertIn('intake.data_scope_ref',record['missing_fields'])
        self.assertFalse(record['can_start_delivery']);self.assertFalse(record['agreement_verified']);self.assertFalse(record['payment_verified'])
        restored=ReadinessStore(DiscoveryStore(OpportunityStore(EnquiryStore(self.path)))).bundle(1)['latest']
        self.assertEqual(restored['proposal_sha256'],self.draft['body_sha256']);self.assertIsNone(restored['readiness']['commercial']['setup_fee_cents'])

    def test_exact_replay_and_conflicting_revision_protect_saved_evidence(self):
        values=self.values();self.readiness.save(1,**values)
        self.assertTrue(self.readiness.save(1,**values)['duplicate'])
        with self.assertRaises(EnquiryConflict):self.readiness.save(1,**self.values(owner='Other owner'))
        self.assertEqual(len(self.readiness.bundle(1)['history']),1)

    def test_source_versions_draft_hash_and_cross_opportunity_ids_are_checked(self):
        for changes in ({'expected_opportunity_version':2},{'expected_enquiry_version':1},{'proposal_sha256':'0'*64},{'proposal_id':999}):
            with self.assertRaises(EnquiryConflict):self.readiness.save(1,**self.values(**changes))
        self.assertIsNone(self.readiness.bundle(1)['latest'])

    def test_typed_live_flags_booleans_floats_and_invalid_money_are_rejected(self):
        for field,value in [('paid',True),('amount_due_cents',True),('setup_fee_cents',1.5),('amount_due_cents',-1),('currency','usd')]:
            payload=readiness_sample();payload['commercial'][field]=value
            with self.assertRaises(EnquiryError):self.readiness.save(1,**self.values(readiness=payload))
        payload=readiness_sample();payload['intake']['verified']=True
        with self.assertRaises(EnquiryError):self.readiness.save(1,**self.values(readiness=payload))
        with self.assertRaises(EnquiryError):self.readiness.save(1,**self.values(expected_revision=True))

    def test_entered_references_are_not_independent_observations(self):
        self.readiness.save(1,**self.values(readiness=readiness_sample(True)))
        result=self.check()['record']
        self.assertEqual(result['result']['evidence_mode'],'NOT_CONNECTED')
        self.assertFalse(result['simulation_complete']);self.assertFalse(result['can_start_delivery']);self.assertFalse(result['payment_verified'])
        self.assertTrue(all(value.startswith('BLOCKED') for value in result['result']['gates'].values()))

    def test_complete_fixture_can_only_satisfy_simulated_conditions(self):
        self.readiness.save(1,**self.values(readiness=readiness_sample(True)))
        result=self.check(observer=FixtureEvidence())['record']
        self.assertTrue(result['simulation_complete']);self.assertEqual(result['result']['evidence_mode'],'SIMULATED_FIXTURE')
        self.assertFalse(result['can_start_delivery']);self.assertFalse(result['agreement_verified']);self.assertFalse(result['payment_verified'])
        self.assertEqual(self.opps.get(1)['stage'],'DISCOVERY_TO_ARRANGE')
        self.assertEqual(self.discovery.draft(self.draft['id'])['price_status'],'NOT_QUOTED')

    def test_amount_currency_binding_and_refund_mismatch_never_satisfy_readiness(self):
        self.readiness.save(1,**self.values(readiness=readiness_sample(True)))
        for changes in ({'amount_cents':12344},{'amount_cents':True},{'currency':'EUR'},{'binding_sha256':'0'*64},{'status':'REFUNDED'},{'reference':'other-receipt'}):
            result=self.check(observer=FixtureEvidence(**changes))['record']
            self.assertFalse(result['simulation_complete']);self.assertNotEqual(result['result']['gates']['payment'],'SIMULATED_MATCH')

    def test_unsupported_independent_mode_and_source_error_are_held_without_leaking_errors(self):
        self.readiness.save(1,**self.values(readiness=readiness_sample(True)))
        result=self.check(observer=FixtureEvidence(mode='INDEPENDENT_OBSERVATION'))['record']
        self.assertFalse(result['simulation_complete']);self.assertEqual(result['result']['gates']['payment'],'BLOCKED_SOURCE_ERROR')
        class Failure:
            def observe(self,*_args):raise TimeoutError('private credential-like detail')
        result=self.check(observer=Failure())['record']
        self.assertNotIn('private credential-like detail',str(result));self.assertFalse(result['payment_verified'])

    def test_check_idempotency_survives_restart_without_redispatch(self):
        self.readiness.save(1,**self.values(readiness=readiness_sample(True)));key=str(uuid.uuid4());fixture=FixtureEvidence()
        self.check(check_key=key,observer=fixture);self.assertEqual(len(fixture.calls),3)
        restored=ReadinessStore(DiscoveryStore(OpportunityStore(EnquiryStore(self.path))))
        result=restored.check(1,expected_revision=1,owner='Riley',check_key=key,observer=fixture)
        self.assertTrue(result['duplicate']);self.assertEqual(len(fixture.calls),3)
        with self.assertRaises(EnquiryConflict):self.check(check_key=key,owner='Other owner',observer=fixture)

    def test_new_check_supersedes_earlier_fixture_result(self):
        self.readiness.save(1,**self.values(readiness=readiness_sample(True)));key=str(uuid.uuid4())
        self.assertTrue(self.check(check_key=key,observer=FixtureEvidence())['record']['simulation_complete'])
        self.check(observer=FixtureEvidence(status='REFUNDED'))
        replay=self.check(check_key=key,observer=FixtureEvidence())['record']
        self.assertTrue(replay['stale']);self.assertFalse(replay['simulation_complete'])

    def test_changed_source_while_observer_runs_does_not_hold_database_lock_or_release_gate(self):
        self.readiness.save(1,**self.values(readiness=readiness_sample(True)))
        store=self.store
        class ChangeSource(FixtureEvidence):
            def observe(self,*args):
                if not self.calls:store.review(1,expected_version=2,disposition='CLOSED',owner='Riley',note='Fixture source changed during check.')
                return super().observe(*args)
        result=self.check(observer=ChangeSource())['record']
        self.assertTrue(result['stale']);self.assertFalse(result['simulation_complete']);self.assertFalse(result['can_start_delivery'])

    def test_crashed_claim_is_visible_and_never_automatically_redispatched(self):
        self.readiness.save(1,**self.values(readiness=readiness_sample(True)));key=str(uuid.uuid4())
        class Crash(BaseException):pass
        class CrashSource:
            def observe(self,*_args):raise Crash()
        with self.assertRaises(Crash):self.check(check_key=key,observer=CrashSource())
        fixture=FixtureEvidence();result=self.check(check_key=key,observer=fixture)['record']
        self.assertEqual(result['status'],'RUNNING');self.assertEqual(fixture.calls,[])
        self.assertFalse(result['can_start_delivery'])

    def test_atomic_readiness_audit_failure_and_concurrent_save(self):
        with patch.object(self.opps,'_event',side_effect=RuntimeError('Simulated audit failure')):
            with self.assertRaises(RuntimeError):self.readiness.save(1,**self.values())
        self.assertIsNone(self.readiness.bundle(1)['latest'])
        with ThreadPoolExecutor(max_workers=5) as pool:
            results=list(pool.map(lambda _:self.readiness.save(1,**self.values()),range(5)))
        self.assertEqual(sum(not value['duplicate'] for value in results),1)

    def test_commercial_and_intake_hashes_change_only_with_bound_scope(self):
        payload=readiness_sample(True);first=self.readiness.save(1,**self.values(readiness=payload))['record']
        payload['commercial']['amount_due_cents']=13000
        second=self.readiness.save(1,**self.values(expected_revision=1,readiness=payload))['record']
        self.assertNotEqual(first['commercial_sha256'],second['commercial_sha256']);self.assertNotEqual(first['intake_sha256'],second['intake_sha256'])
        self.assertEqual(second['proposal_sha256'],first['proposal_sha256'])


if __name__=='__main__':unittest.main()
