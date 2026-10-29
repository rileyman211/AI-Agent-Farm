"""Exact local customer drafts and reviews. All people/businesses are fictional."""
import copy
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from engine.price_marketing_enquiries import EnquiryConflict, EnquiryError, EnquiryStore
from engine.price_marketing_messages import SalesMessageStore, _recipient_valid, validate_options
from engine.price_marketing_qualification import QualificationStore, PROOF_SOURCES, empty_assessment
from test_price_marketing_qualification import copy_proofs
from test_price_marketing_readiness import setup_proposal


def setup_messages(path, proof_root=None):
    store,opps,discovery,proposal = setup_proposal(path)
    qual = QualificationStore(discovery, proof_root) if proof_root else QualificationStore(discovery)
    basis = qual.bundle(1)
    qual.save(1,expected_revision=0,expected_opportunity_version=1,expected_enquiry_version=2,
        expected_discovery_revision=1,expected_proof_sha256=basis['proof_sha256'],owner='Riley',assessment=empty_assessment('WEBSITE'))
    return store,opps,discovery,proposal,qual,SalesMessageStore(qual)


def prepare_values(messages,**changes):
    bundle=messages.bundle(1)
    value=dict(expected_revision=bundle['latest']['revision'] if bundle['latest'] else 0,
        expected_binding_sha256=bundle['basis']['binding_sha256'],owner='Riley',
        options=dict(kind='ENQUIRY_REPLY',question_ids=['problem','owner','systems'],include_local_proof=False))
    value.update(changes);return value


def review_values(row,**changes):
    value=dict(expected_message_revision=row['revision'],expected_review_revision=row['reviews'][0]['revision'] if row['reviews'] else 0,
        expected_body_sha256=row['body_sha256'],disposition='REVIEWED_UNSENT',owner='Riley',note='Fictional internal review only; no external action authorized.')
    value.update(changes);return value


class MessageTests(unittest.TestCase):
    def setUp(self):
        temporary=tempfile.TemporaryDirectory(prefix='price messages ');self.addCleanup(temporary.cleanup)
        self.root=Path(temporary.name);self.proofs=self.root/'proofs';self.proofs.mkdir();copy_proofs(self.proofs)
        self.path=self.root/'fictional.sqlite3'
        self.store,self.opps,self.discovery,self.proposal,self.qual,self.messages=setup_messages(self.path,self.proofs)

    def qualify(self,value=None):
        bundle=self.qual.bundle(1);basis=bundle['basis']
        return self.qual.save(1,expected_revision=bundle['latest']['revision'],expected_opportunity_version=basis['opportunity_version'],
            expected_enquiry_version=basis['enquiry_version'],expected_discovery_revision=basis['discovery_revision'],
            expected_proof_sha256=bundle['proof_sha256'],owner='Riley',assessment=value or empty_assessment(basis['service_kind']))['record']

    def test_read_creates_no_drafts_and_keeps_unknowns_and_next_action(self):
        bundle=self.messages.bundle(1);self.assertIsNone(bundle['latest']);self.assertEqual(bundle['history'],[])
        self.assertEqual(bundle['basis']['holds'],[])
        self.assertEqual(bundle['basis']['recipient'],'alex@example.com')
        self.assertFalse(self.opps.get(1)['sale_verified'])
        self.assertEqual(self.discovery.draft(self.proposal['id'])['price_status'],'NOT_QUOTED')
        with self.assertRaises(EnquiryError):self.messages.bundle(99)
        with self.assertRaises(EnquiryError):self.messages.snapshot(1,1)

    def test_exact_tailored_reply_keeps_operator_notes_prices_and_assumptions_out(self):
        scope=self.discovery.bundle(1)['latest_discovery']['discovery']
        scope.update(problem='GUARANTEED 80% SAVINGS $1750 APPROVED',decision_budget_timing='Secret internal estimate $700 per month')
        self.discovery.save(1,expected_revision=1,expected_opportunity_version=1,expected_enquiry_version=2,owner='Riley',discovery=scope)
        self.qualify()
        row=self.messages.prepare(1,**prepare_values(self.messages))['record']
        self.assertIn('Fictional Readiness Buyer',row['subject']);self.assertIn('Hi Alex Demo,',row['body_text'])
        self.assertIn('What would you like to improve',row['body_text'])
        for text in ('GUARANTEED','80%','$1750','$700','Secret internal','booked for','delivered by'):
            self.assertNotIn(text,row['body_text'])
        self.assertEqual(row['review_status'],'AWAITING_OWNER_REVIEW');self.assertEqual(row['status'],'DRAFT_NOT_SENT')
        self.assertEqual(row['basis']['discovery_revision'],2);self.assertEqual(row['basis']['qualification_revision'],2)
        self.assertEqual(row['evidence_mode'],'SIMULATED_RECORD');self.assertFalse(row['can_send'])
        self.assertEqual(row['recipient'],'alex@example.com');self.assertEqual(row['model_calls'],0)

    def test_invitation_requests_time_without_inventing_meeting_agreement_or_price(self):
        values=prepare_values(self.messages);values['options']['kind']='DISCOVERY_INVITATION'
        row=self.messages.prepare(1,**values)['record']
        self.assertIn('please suggest a time and your time zone',row['body_text']);self.assertIn('No meeting has been booked',row['body_text'])
        self.assertIn('confirm the scope, access, responsibilities and price',row['body_text'])
        self.assertEqual(self.opps.get(1)['next_action'],'Review readiness.')

    def test_only_selected_local_proof_is_described_and_limitations_persist(self):
        value=empty_assessment('WEBSITE');value['proof_ids']=['client_site_starter','website_capture'];self.qualify(value)
        values=prepare_values(self.messages);values['options']['include_local_proof']=True
        row=self.messages.prepare(1,**values)['record']
        self.assertIn('fictional website starter',row['body_text']);self.assertIn('fictional inputs',row['body_text'])
        self.assertIn('do not establish live model behavior',row['body_text'])
        self.assertNotIn('internal delivery-cost calculations',row['body_text'])
        self.assertEqual(len(row['qualification']['proof_snapshots']),2)

    def test_unselected_proof_cannot_be_implied_by_message_options(self):
        values=prepare_values(self.messages);values['options']['include_local_proof']=True
        with self.assertRaises(EnquiryError):self.messages.prepare(1,**values)
        self.assertEqual(self.messages.bundle(1)['history'],[])

    def test_concurrent_replay_is_one_draft_and_audit_even_after_restart(self):
        values=prepare_values(self.messages)
        with ThreadPoolExecutor(max_workers=4) as pool:rows=list(pool.map(lambda _:self.messages.prepare(1,**values),range(4)))
        self.assertEqual(sum(not row['duplicate'] for row in rows),1)
        self.assertEqual(sum(event['event']=='SALES_MESSAGE_PREPARED' for event in self.opps.history(1)),1)
        restored=SalesMessageStore(QualificationStore(self.discovery,self.proofs))
        self.assertTrue(restored.prepare(1,**values)['duplicate']);self.assertEqual(len(restored.bundle(1)['history']),1)
        with self.assertRaises(EnquiryConflict):self.messages.prepare(1,**{**values,'owner':'Another owner'})
        self.assertEqual(restored.snapshot(1,1)['body_sha256'],rows[0]['record']['body_sha256'])

    def test_changed_qualification_and_proof_hold_new_writes_and_review_without_changing_old_text(self):
        values=prepare_values(self.messages);row=self.messages.prepare(1,**values)['record']
        self.qualify();self.assertTrue(self.messages.snapshot(1,1)['stale'])
        with self.assertRaises(EnquiryConflict):self.messages.prepare(1,**{**values,'expected_revision':1})
        with self.assertRaises(EnquiryConflict):self.messages.review(1,**review_values(row))
        self.assertTrue(self.messages.prepare(1,**values)['duplicate'])
        second=self.messages.prepare(1,**prepare_values(self.messages))['record']
        path=self.proofs/PROOF_SOURCES['website_capture']['path'];path.write_bytes(path.read_bytes()+b'\n')
        self.assertTrue(self.messages.snapshot(1,2)['stale']);self.assertTrue(self.messages.bundle(1)['basis']['holds'])
        with self.assertRaises(EnquiryConflict):self.messages.prepare(1,**prepare_values(self.messages))
        with self.assertRaises(EnquiryConflict):self.messages.review(1,**review_values(second))
        self.assertEqual(self.messages.snapshot(1,1)['body_text'],row['body_text'])

    def test_changed_discovery_source_and_closed_opportunity_hold_preparation(self):
        values=prepare_values(self.messages);row=self.messages.prepare(1,**values)['record']
        scope=self.discovery.bundle(1)['latest_discovery']['discovery'];scope['problem']='Changed fictional scope'
        self.discovery.save(1,expected_revision=1,expected_opportunity_version=1,expected_enquiry_version=2,owner='Riley',discovery=scope)
        with self.assertRaises(EnquiryConflict):self.messages.prepare(1,**prepare_values(self.messages))
        self.qualify();self.assertEqual(self.messages.bundle(1)['basis']['holds'],[])
        self.store.review(1,expected_version=2,disposition='CLOSED',owner='Riley',note='Fictional source closed')
        with self.assertRaises(EnquiryConflict):self.messages.prepare(1,**prepare_values(self.messages))
        self.assertTrue(self.messages.snapshot(1,1)['stale']);self.assertTrue(self.messages.prepare(1,**values)['duplicate'])
        self.assertEqual(self.messages.snapshot(1,1)['body_text'],row['body_text'])

    def test_opt_out_invalid_recipient_and_sensitive_source_hold_even_if_ready_status_is_left(self):
        for change in ({'contact_permission':False},{'sensitive_data':True},{'email':'alex..demo@example.com'},{'email':'alex@example.com,other@example.com'}):
            with self.subTest(change=change),self.store._db() as db:
                original=db.execute('SELECT payload_json FROM price_enquiries WHERE id=1').fetchone()[0]
                value=json.loads(original);value.update(change)
                db.execute('UPDATE price_enquiries SET payload_json=? WHERE id=1',(json.dumps(value),))
            with self.assertRaises(EnquiryConflict):self.messages.prepare(1,**prepare_values(self.messages))
            with self.store._db() as db:db.execute('UPDATE price_enquiries SET payload_json=? WHERE id=1',(original,))
        self.assertEqual(self.messages.bundle(1)['history'],[])

    def test_paused_declined_and_restricted_qualification_hold(self):
        for decision in ('PAUSED','NOT_A_FIT','WEBSITE_ONLY'):
            value=empty_assessment('WEBSITE');value['decision']=decision
            if decision=='WEBSITE_ONLY':value['restricted_actions']=['BULK_OUTREACH']
            self.qualify(value)
            with self.assertRaises(EnquiryConflict):self.messages.prepare(1,**prepare_values(self.messages))

    def test_reviewed_unsent_has_immutable_notes_and_concurrent_replay_one_event(self):
        row=self.messages.prepare(1,**prepare_values(self.messages))['record'];values=review_values(row)
        with ThreadPoolExecutor(max_workers=4) as pool:results=list(pool.map(lambda _:self.messages.review(1,**values),range(4)))
        self.assertEqual(sum(not item['duplicate'] for item in results),1)
        row=self.messages.snapshot(1,1);self.assertEqual(row['review_status'],'REVIEWED_UNSENT')
        self.assertFalse(row['can_send']);self.assertEqual(row['authorization_status'],'NOT_AUTHORIZED')
        self.assertEqual(len(row['reviews']),1);self.assertEqual(sum(e['event']=='SALES_MESSAGE_REVIEWED' for e in self.opps.history(1)),1)
        with self.assertRaises(EnquiryConflict):self.messages.review(1,**{**values,'note':'Different review'})
        self.assertTrue(self.messages.review(1,**values)['duplicate'])

    def test_stale_review_can_request_revision_or_discard_but_discard_is_terminal(self):
        row=self.messages.prepare(1,**prepare_values(self.messages))['record'];self.qualify()
        row=self.messages.review(1,**review_values(row,disposition='REVISE_REQUIRED'))['record']
        values=review_values(row,disposition='DISCARDED');row=self.messages.review(1,**values)['record']
        self.assertEqual(row['review_status'],'DISCARDED');self.assertTrue(self.messages.review(1,**values)['duplicate'])
        with self.assertRaises(EnquiryConflict):self.messages.review(1,**review_values(row,disposition='REVISE_REQUIRED'))
        self.assertEqual(len(self.messages.snapshot(1,1)['reviews']),2)

    def test_superseded_draft_and_body_hash_mismatch_cannot_be_reviewed_unsent(self):
        first=self.messages.prepare(1,**prepare_values(self.messages))['record']
        second=self.messages.prepare(1,**prepare_values(self.messages))['record']
        self.assertTrue(self.messages.snapshot(1,1)['superseded'])
        with self.assertRaises(EnquiryConflict):self.messages.review(1,**review_values(first))
        with self.assertRaises(EnquiryConflict):self.messages.review(1,**review_values(second,expected_body_sha256='0'*64))

    def test_audit_failure_rolls_back_draft_and_review(self):
        values=prepare_values(self.messages)
        with patch.object(self.opps,'_event',side_effect=RuntimeError('audit unavailable')):
            with self.assertRaises(RuntimeError):self.messages.prepare(1,**values)
        self.assertEqual(self.messages.bundle(1)['history'],[])
        row=self.messages.prepare(1,**values)['record']
        with patch.object(self.opps,'_event',side_effect=RuntimeError('audit unavailable')):
            with self.assertRaises(RuntimeError):self.messages.review(1,**review_values(row))
        self.assertEqual(self.messages.snapshot(1,1)['reviews'],[])

    def test_strict_options_and_review_fields_reject_send_or_recipient_override(self):
        mutations=[{'kind':[]},{'question_ids':[]},{'question_ids':['owner']*2},{'question_ids':[['owner']]},
            {'question_ids':['workflow']},{'question_ids':['unknown']},{'include_local_proof':1},{'recipient':'other@example.com'},{'body_text':'Pretend approved'},{'can_send':True}]
        for change in mutations:
            values=prepare_values(self.messages);values['options'].update(change)
            with self.subTest(change=change),self.assertRaises(EnquiryError):self.messages.prepare(1,**values)
        for change in ({'expected_revision':True},{'expected_binding_sha256':'x'},{'owner':'\nInjected'}):
            with self.assertRaises(EnquiryError):self.messages.prepare(1,**prepare_values(self.messages,**change))
        row=self.messages.prepare(1,**prepare_values(self.messages))['record']
        for change in ({'disposition':'SEND_APPROVED'},{'disposition':[]},{'expected_review_revision':True},{'note':''}):
            with self.assertRaises(EnquiryError):self.messages.review(1,**review_values(row,**change))

    def test_ai_and_combined_wording_requires_human_review_not_live_provider_claim(self):
        for service in ('AI_WORKFLOW','WEBSITE_AND_AI'):
            scope=self.discovery.bundle(1)['latest_discovery'];value=copy.deepcopy(scope['discovery']);value['service_kind']=service
            self.discovery.save(1,expected_revision=scope['revision'],expected_opportunity_version=1,expected_enquiry_version=2,owner='Riley',discovery=value)
            self.qualify(empty_assessment(service))
            values=prepare_values(self.messages);values['options']['question_ids']=['problem','workflow','permissions']
            row=self.messages.prepare(1,**values)['record']
            self.assertIn('chosen provider and permitted data checked first',row['body_text'])
            self.assertIn('manual fallback',row['body_text']);self.assertEqual(row['model_calls'],0)

    def test_missing_qualification_and_discovery_are_visible_holds_not_default_approval(self):
        with self.store._db() as db:db.execute('DELETE FROM price_service_qualifications')
        self.assertTrue(any('qualification' in text for text in self.messages.bundle(1)['basis']['holds']))
        with self.assertRaises(EnquiryConflict):self.messages.prepare(1,**prepare_values(self.messages))


class RecipientTests(unittest.TestCase):
    def test_plain_mailbox_policy_holds_invalid_dot_labels_headers_lists_and_lengths(self):
        for value in ('.alex@example.com','alex.@example.com','alex..demo@example.com','alex@bad-.example.com','alex@bad..example.com',
            'a'*65+'@example.com','Alex <alex@example.com>','alex@example.com,other@example.com','alex@example.com\r\nBcc:a@example.com','alex@'+'a'*64+'.com','alex@localhost'):
            self.assertFalse(_recipient_valid(value),value)
        for value in ('alex@example.com','alex.demo+review@sub.example.org','a@b.co'):
            self.assertTrue(_recipient_valid(value),value)


if __name__=='__main__':unittest.main()
