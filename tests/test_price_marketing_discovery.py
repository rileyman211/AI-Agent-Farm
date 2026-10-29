"""Actual local discovery/draft persistence with fictional operator inputs."""
import hashlib
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from engine.price_marketing_discovery import DiscoveryStore, TEXT_FIELDS
from engine.price_marketing_enquiries import EnquiryConflict, EnquiryError, EnquiryStore
from engine.price_marketing_opportunities import OpportunityStore


def discovery_sample(**changes):
    value={key:'' for key in TEXT_FIELDS}
    value.update(service_kind='AI_WORKFLOW',evidence_kind='PREPARATION',evidence_reference='Fictional source enquiry and internal scope ideas.',
        conversation_date='',participant='',problem='Fictional enquiry handoff needs a named owner.',
        deliverables=['One enquiry intake-to-review workflow across two agreed systems.'],exclusions=['Extra channels.'],
        acceptance=['Duplicates retain one record and an owner.'],client_inputs=['Named reviewer and permitted test data.'],
        support_handoff='Owner walkthrough and bounded support period to agree.')
    value.update(changes);return value


class DiscoveryTests(unittest.TestCase):
    def setUp(self):
        temporary=tempfile.TemporaryDirectory(prefix='price discovery ');self.addCleanup(temporary.cleanup)
        self.path=Path(temporary.name)/'local.sqlite3';self.store=EnquiryStore(self.path)
        self.store.ingest(dict(source='synthetic_discovery',event_id='one',business_name='Fictional Workshop',contact_name='Alex Demo',
            email='alex@example.com',message='Please organize incoming requests.',contact_permission=True,sensitive_data=False,data_kind='SYNTHETIC'))
        self.store.review(1,expected_version=1,disposition='READY_FOR_DISCOVERY',owner='Riley',note='Fictional source reviewed.')
        self.opps=OpportunityStore(self.store);self.opps.create(1,expected_enquiry_version=2,owner='Riley',
            next_action='Review the discovery scope.',next_action_due_date='2026-10-26',note='Fictional internal action.')
        self.discovery=DiscoveryStore(self.opps)

    def values(self,**changes):
        value=dict(expected_revision=0,expected_opportunity_version=1,expected_enquiry_version=2,owner='Riley',discovery=discovery_sample())
        value.update(changes);return value

    def prepare(self,**changes):
        value=dict(expected_discovery_revision=1,expected_opportunity_version=1,expected_enquiry_version=2,owner='Riley')
        value.update(changes);return self.discovery.prepare(1,**value)

    def test_discovery_is_durable_versioned_and_unknowns_are_not_filled(self):
        result=self.discovery.save(1,**self.values())
        self.assertFalse(result['duplicate']);self.assertFalse(result['record']['conversation_verified'])
        latest=DiscoveryStore(OpportunityStore(EnquiryStore(self.path))).bundle(1)['latest_discovery']
        self.assertEqual(latest['revision'],1);self.assertEqual(latest['discovery']['baseline'],'')
        self.assertEqual(latest['evidence_mode'],'SIMULATED_RECORD')
        self.assertEqual(self.opps.get(1)['version'],1)
        self.assertEqual(self.opps.get(1)['stage'],'DISCOVERY_TO_ARRANGE')

    def test_exact_replay_after_newer_revision_returns_original_without_overwriting(self):
        original=self.values();self.discovery.save(1,**original)
        self.discovery.save(1,**self.values(expected_revision=1,discovery=discovery_sample(problem='Newer scope note.')))
        replay=self.discovery.save(1,**original)
        self.assertTrue(replay['duplicate']);self.assertEqual(replay['record']['revision'],1)
        self.assertEqual(self.discovery.bundle(1)['latest_discovery']['revision'],2)
        self.assertEqual(len(self.discovery.bundle(1)['discovery_history']),2)

    def test_stale_revision_or_parent_cannot_overwrite_notes(self):
        self.discovery.save(1,**self.values())
        with self.assertRaises(EnquiryConflict):self.discovery.save(1,**self.values(discovery=discovery_sample(problem='Conflicting edit.')))
        self.opps.update(1,expected_version=1,expected_enquiry_version=2,owner='Taylor',next_action='Recheck scope.',
            next_action_due_date='2026-10-27',note='Changed next action.',stage='DISCOVERY_TO_ARRANGE')
        with self.assertRaises(EnquiryConflict):self.discovery.save(1,**self.values(expected_revision=1))
        self.assertEqual(self.discovery.bundle(1)['latest_discovery']['revision'],1)

    def test_preparation_cannot_claim_conversation_and_recorded_notes_require_provenance(self):
        bad=[discovery_sample(participant='Alex'),discovery_sample(conversation_date='2026-01-01'),
             discovery_sample(evidence_kind='OPERATOR_NOTES'),discovery_sample(evidence_kind='OPERATOR_NOTES',participant='Alex',conversation_date='2999-01-01'),
             discovery_sample(evidence_reference='')]
        for value in bad:
            with self.assertRaises(EnquiryError):self.discovery.save(1,**self.values(discovery=value))
        record=self.discovery.save(1,**self.values(discovery=discovery_sample(evidence_kind='OPERATOR_NOTES',participant='Fictional Alex',conversation_date='2026-01-01')))['record']
        self.assertFalse(record['conversation_verified']);self.assertEqual(record['evidence_mode'],'SIMULATED_RECORD')

    def test_strict_fields_limits_and_types_do_not_accept_price_or_approval_flags(self):
        invalid=[discovery_sample(approved_fee=1750),discovery_sample(deliverables='One thing'),discovery_sample(acceptance=['']),
                 discovery_sample(client_inputs=['x']*9),discovery_sample(problem='x'*2001),discovery_sample(service_kind=True),
                 discovery_sample(problem='😀'*2000,current_process='😀'*1500),discovery_sample(evidence_kind='VERIFIED_CONVERSATION')]
        for value in invalid:
            with self.assertRaises(EnquiryError):self.discovery.save(1,**self.values(discovery=value))
        for expected in (True,-1):
            with self.assertRaises(EnquiryError):self.discovery.save(1,**self.values(expected_revision=expected))
        self.assertIsNone(self.discovery.bundle(1)['latest_discovery'])

    def test_incomplete_scope_can_be_saved_but_cannot_generate_proposal(self):
        self.discovery.save(1,**self.values(discovery=discovery_sample(deliverables=[],support_handoff='')))
        with self.assertRaises(EnquiryError):self.prepare()
        self.assertIsNone(self.discovery.bundle(1)['latest_draft'])

    def test_proposal_is_exact_source_snapshot_unpriced_unapproved_and_not_ai(self):
        self.discovery.save(1,**self.values())
        draft=self.prepare()['record']
        self.assertIn('PREPARATION ONLY',draft['body_text'])
        self.assertIn('Fictional enquiry handoff needs a named owner.',draft['body_text'])
        self.assertIn('Not recorded; confirm during discovery.',draft['body_text'])
        self.assertIn('NOT QUOTED',draft['body_text'])
        self.assertNotIn('$1,750',draft['body_text']);self.assertNotIn('$700',draft['body_text'])
        self.assertEqual(draft['body_sha256'],hashlib.sha256(draft['body_text'].encode()).hexdigest())
        self.assertEqual(draft['generation_mode'],'DETERMINISTIC_SCOPE_TEMPLATE')
        self.assertFalse(draft['stale']);self.assertFalse(draft['can_send'])
        self.assertFalse(draft['payment_verified']);self.assertEqual(draft['approval_status'],'NOT_APPROVED')
        self.assertEqual(DiscoveryStore(OpportunityStore(EnquiryStore(self.path))).draft(draft['id'])['body_text'],draft['body_text'])

    def test_draft_replay_and_owner_conflict_do_not_create_another_snapshot(self):
        self.discovery.save(1,**self.values());first=self.prepare()['record']
        self.assertTrue(self.prepare()['duplicate'])
        with self.assertRaises(EnquiryConflict):self.prepare(owner='Other preparer')
        self.assertEqual(len(self.discovery.bundle(1)['draft_history']),1)
        self.assertEqual(self.discovery.draft(first['id'])['id'],first['id'])

    def test_new_discovery_stales_previous_draft_without_rewriting_it(self):
        self.discovery.save(1,**self.values());first=self.prepare()['record']
        self.discovery.save(1,**self.values(expected_revision=1,discovery=discovery_sample(problem='Newer recorded problem.')))
        self.assertTrue(self.discovery.draft(first['id'])['stale'])
        self.assertEqual(self.discovery.draft(first['id'])['body_sha256'],first['body_sha256'])
        second=self.prepare(expected_discovery_revision=2)['record']
        self.assertFalse(second['stale']);self.assertNotEqual(second['id'],first['id'])
        self.assertTrue(self.prepare()['record']['stale'])

    def test_changed_opportunity_requires_reviewed_discovery_revision_before_new_draft(self):
        self.discovery.save(1,**self.values());first=self.prepare()['record']
        self.opps.update(1,expected_version=1,expected_enquiry_version=2,owner='Taylor',next_action='Review changed scope.',
            next_action_due_date='2026-10-28',note='Changed owner.',stage='DISCOVERY_TO_ARRANGE')
        self.assertTrue(self.discovery.draft(first['id'])['stale'])
        with self.assertRaises(EnquiryConflict):self.prepare(expected_opportunity_version=2)
        self.discovery.save(1,**self.values(expected_revision=1,expected_opportunity_version=2))
        self.assertFalse(self.prepare(expected_discovery_revision=2,expected_opportunity_version=2)['record']['stale'])

    def test_held_source_blocks_proposal_but_allows_internal_note_retention(self):
        self.discovery.save(1,**self.values());first=self.prepare()['record']
        self.store.review(1,expected_version=2,disposition='CLOSED',owner='Riley',note='Hold customer contact.')
        self.assertTrue(self.discovery.draft(first['id'])['stale'])
        self.discovery.save(1,**self.values(expected_revision=1,expected_enquiry_version=3))
        with self.assertRaises(EnquiryError):self.prepare(expected_discovery_revision=2,expected_enquiry_version=3)

    def test_concurrent_saves_create_one_revision_and_one_audit_event(self):
        with ThreadPoolExecutor(max_workers=6) as pool:
            values=list(pool.map(lambda _:self.discovery.save(1,**self.values()),range(6)))
        self.assertEqual(sum(not item['duplicate'] for item in values),1)
        self.assertEqual(sum(event['event']=='DISCOVERY_REVISION_SAVED' for event in self.opps.history(1)),1)

    def test_audit_failure_rolls_back_discovery_and_proposal(self):
        with patch.object(self.opps,'_event',side_effect=RuntimeError('Simulated audit failure')):
            with self.assertRaises(RuntimeError):self.discovery.save(1,**self.values())
        self.assertIsNone(self.discovery.bundle(1)['latest_discovery'])
        self.discovery.save(1,**self.values())
        with patch.object(self.opps,'_event',side_effect=RuntimeError('Simulated audit failure')):
            with self.assertRaises(RuntimeError):self.prepare()
        self.assertIsNone(self.discovery.bundle(1)['latest_draft'])

    def test_missing_records_and_local_notes_never_upgrade_conversation_evidence(self):
        for call in (lambda:self.discovery.bundle(99),lambda:self.discovery.draft(99)):
            with self.assertRaises(EnquiryError):call()
        self.store.ingest(dict(source='local_unverified_test',event_id='two',business_name='Fictional Local Workshop',contact_name='Alex Demo',
            email='alex@example.com',message='Please review this local test.',contact_permission=True,sensitive_data=False,data_kind='LOCAL_UNVERIFIED'))
        self.store.review(2,expected_version=1,disposition='READY_FOR_DISCOVERY',owner='Riley',note='Local test, not independently verified.')
        self.opps.create(2,expected_enquiry_version=2,owner='Riley',next_action='Review local test.',next_action_due_date='2026-10-26',note='Fictional test.')
        result=self.discovery.save(2,**self.values(discovery=discovery_sample(evidence_kind='OPERATOR_NOTES',participant='Operator-recorded person',conversation_date='2026-01-01')))['record']
        self.assertEqual(result['evidence_mode'],'OPERATOR_RECORDED_UNVERIFIED');self.assertFalse(result['conversation_verified'])


if __name__=='__main__':
    unittest.main()
