"""Durable sales handoff acceptance with fictional source enquiries only."""
import json
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path
from unittest.mock import patch

from engine.price_marketing_enquiries import EnquiryConflict, EnquiryError, EnquiryStore
from engine.price_marketing_opportunities import OpportunityStore


def sample(event_id='sales-1', **changes):
    value=dict(source='synthetic_sales_acceptance',event_id=event_id,business_name='Fictional Workshop',
               contact_name='Alex Demo',email='alex@example.com',message='Please review our website enquiry handoff.',
               contact_permission=True,sensitive_data=False,data_kind='SYNTHETIC')
    value.update(changes);return value


class OpportunityTests(unittest.TestCase):
    def setUp(self):
        temporary=tempfile.TemporaryDirectory(prefix='price sales ');self.addCleanup(temporary.cleanup)
        self.path=Path(temporary.name)/'local.sqlite3'
        self.store=EnquiryStore(self.path);self.opps=OpportunityStore(self.store)
        record=self.store.ingest(sample())['record']
        self.store.review(record['id'],expected_version=1,disposition='READY_FOR_DISCOVERY',owner='Riley',note='Fictional review only.')

    def values(self, **changes):
        values=dict(expected_enquiry_version=2,owner='Riley',next_action='Prepare questions for the owner to review.',
                    next_action_due_date='2026-10-25',note='Fictional internal next action. No contact made.')
        values.update(changes);return values

    def update_values(self, **changes):
        values=dict(**self.values(),expected_version=1,stage='DISCOVERY_TO_ARRANGE')
        values.update(changes);return values

    def test_create_is_linked_persistent_audited_and_does_not_invent_evidence(self):
        result=self.opps.create(1,**self.values());self.assertFalse(result['duplicate'])
        record=OpportunityStore(EnquiryStore(self.path)).get(result['record']['id'])
        self.assertEqual(record['enquiry_id'],1);self.assertEqual(record['source_enquiry_version'],2)
        self.assertEqual(record['source_enquiry']['data_kind'],'SYNTHETIC')
        self.assertEqual(record['next_action_due_timezone'],'America/New_York')
        self.assertEqual(record['stage'],'DISCOVERY_TO_ARRANGE')
        self.assertFalse(record['sale_verified']);self.assertFalse(record['can_send'])
        self.assertNotIn('creation_sha256',record)
        self.assertEqual(self.opps.history(1)[0]['event'],'OPPORTUNITY_CREATED')
        self.assertEqual(self.store.history(1)[-1]['event'],'OPPORTUNITY_LINKED')
        self.assertEqual(self.store.get(1)['version'],2)
        self.assertEqual(self.store.get(1)['model_status'],'NOT_RUN')

    def test_unreviewed_closed_missing_permission_and_sensitive_sources_stay_held(self):
        cases=[({},'AWAITING_REVIEW'),({},'NEEDS_INFORMATION'),({},'CLOSED'),
               ({'contact_permission':False},'READY_FOR_DISCOVERY'),({'sensitive_data':True},'READY_FOR_DISCOVERY'),
               ({'email':'invalid'},'READY_FOR_DISCOVERY'),({'business_name':''},'READY_FOR_DISCOVERY')]
        for index,(changes,status) in enumerate(cases):
            record=self.store.ingest(sample(str(index),**changes))['record']
            if status!='AWAITING_REVIEW':
                record=self.store.review(record['id'],expected_version=1,disposition=status,owner='Riley',note='Fixture gate check.')
            with self.assertRaises(EnquiryError):
                self.opps.create(record['id'],**self.values(expected_enquiry_version=record['version']))
        self.assertEqual(self.opps.queue(),[])

    def test_creation_replay_after_restart_never_overwrites_newer_action_or_reopens(self):
        self.opps.create(1,**self.values())
        self.opps.update(1,**self.update_values(stage='CLOSED_NO_FIT',next_action='Keep the closure record.'))
        self.store.review(1,expected_version=2,disposition='CLOSED',owner='Riley',note='Source closed too.')
        replay=OpportunityStore(EnquiryStore(self.path)).create(1,**self.values())
        self.assertTrue(replay['duplicate']);self.assertEqual(replay['record']['stage'],'CLOSED_NO_FIT')
        self.assertEqual(replay['record']['next_action'],'Keep the closure record.')
        self.assertEqual(len(self.opps.history(1)),2)
        self.assertEqual(len([e for e in self.store.history(1) if e['event']=='OPPORTUNITY_LINKED']),1)

    def test_conflicting_duplicate_is_not_an_update(self):
        self.opps.create(1,**self.values())
        for changes in ({'owner':'Other owner'},{'next_action_due_date':'2026-10-26'},{'expected_enquiry_version':3}):
            with self.assertRaises(EnquiryConflict):self.opps.create(1,**self.values(**changes))
        self.assertEqual(self.opps.get(1)['version'],1)

    def test_stale_source_review_prevents_creation(self):
        self.store.review(1,expected_version=2,disposition='READY_FOR_DISCOVERY',owner='Other owner',note='Newer review.')
        with self.assertRaises(EnquiryConflict):self.opps.create(1,**self.values())
        self.assertEqual(self.opps.queue(),[])

    def test_stale_opportunity_or_source_cannot_overwrite_history(self):
        self.opps.create(1,**self.values());self.opps.update(1,**self.update_values(owner='Taylor'))
        with self.assertRaises(EnquiryConflict):self.opps.update(1,**self.update_values(owner='Old owner'))
        self.store.review(1,expected_version=2,disposition='NEEDS_INFORMATION',owner='Riley',note='Recheck the source.')
        with self.assertRaises(EnquiryConflict):self.opps.update(1,**self.update_values(expected_version=2))
        self.assertEqual(self.opps.get(1)['owner'],'Taylor');self.assertEqual(len(self.opps.history(1)),2)

    def test_source_revocation_is_visible_and_only_hold_or_close_is_allowed(self):
        self.opps.create(1,**self.values())
        self.store.review(1,expected_version=2,disposition='CLOSED',owner='Riley',note='Do not arrange contact.')
        record=self.opps.queue()[0];self.assertFalse(record['source_ready']);self.assertFalse(record['overdue'])
        with self.assertRaises(EnquiryError):self.opps.update(1,**self.update_values(expected_enquiry_version=3))
        self.opps.update(1,**self.update_values(expected_enquiry_version=3,stage='ON_HOLD'))
        self.opps.update(1,**self.update_values(expected_version=2,expected_enquiry_version=3,stage='CLOSED_NO_FIT'))
        self.assertEqual(self.opps.queue(),[]);self.assertEqual(len(self.opps.queue(include_closed=True)),1)

    def test_due_dates_are_calendar_dates_with_explicit_timezone_and_overdue_state(self):
        self.opps.create(1,**self.values(next_action_due_date='2026-10-25'))
        with patch('engine.price_marketing_opportunities._today',return_value=date(2026,10,25)):
            self.assertFalse(self.opps.get(1)['overdue'])
        with patch('engine.price_marketing_opportunities._today',return_value=date(2026,10,26)):
            self.assertTrue(self.opps.get(1)['overdue'])
        for invalid in ('2026-02-30','20261025','2026-10-25T10:00:00Z','',None,True):
            with self.assertRaises(EnquiryError):self.opps.update(1,**self.update_values(next_action_due_date=invalid))
        self.assertEqual(self.opps.get(1)['version'],1)

    def test_invalid_fields_and_commercial_stages_are_rejected(self):
        for changes in ({'expected_enquiry_version':True},{'owner':''},{'next_action':''},{'note':''},{'owner':'x\x00'}):
            with self.assertRaises(EnquiryError):self.opps.create(1,**self.values(**changes))
        self.opps.create(1,**self.values())
        for stage in ('WON','PAID','DISCOVERY_COMPLETED',None):
            with self.assertRaises(EnquiryError):self.opps.update(1,**self.update_values(stage=stage))
        self.assertEqual(len(self.opps.history(1)),1)

    def test_independent_enquiries_from_same_contact_and_due_order_are_preserved(self):
        self.opps.create(1,**self.values(next_action_due_date='2026-10-28'))
        second=self.store.ingest(sample('second'))['record']
        self.store.review(second['id'],expected_version=1,disposition='READY_FOR_DISCOVERY',owner='Riley',note='Separate request.')
        self.opps.create(second['id'],**self.values(next_action_due_date='2026-10-24'))
        self.assertEqual([item['enquiry_id'] for item in self.opps.queue()],[second['id'],1])

    def test_concurrent_creation_produces_one_opportunity_and_one_event(self):
        with ThreadPoolExecutor(max_workers=6) as pool:
            results=list(pool.map(lambda _:self.opps.create(1,**self.values()),range(6)))
        self.assertEqual(sum(not value['duplicate'] for value in results),1)
        self.assertEqual(len(self.opps.queue()),1);self.assertEqual(len(self.opps.history(1)),1)

    def test_creation_rolls_back_both_records_and_events_when_source_audit_fails(self):
        with patch.object(self.store,'_event',side_effect=RuntimeError('Fixture audit failure')):
            with self.assertRaises(RuntimeError):self.opps.create(1,**self.values())
        self.assertEqual(self.opps.queue(),[])
        with self.store._db() as db:
            self.assertEqual(db.execute('SELECT count(*) FROM price_opportunity_events').fetchone()[0],0)
        self.assertEqual(self.store.history(1)[-1]['event'],'REVIEW_RECORDED')

    def test_update_rolls_back_if_audit_cannot_be_saved(self):
        self.opps.create(1,**self.values())
        with patch.object(self.opps,'_event',side_effect=RuntimeError('Fixture audit failure')):
            with self.assertRaises(RuntimeError):self.opps.update(1,**self.update_values(owner='Unsaved owner'))
        self.assertEqual(self.opps.get(1)['owner'],'Riley');self.assertEqual(self.opps.get(1)['version'],1)

    def test_bounded_queue_and_missing_records(self):
        self.assertIsNone(self.opps.for_enquiry(1))
        for method in (self.opps.get,self.opps.history):
            with self.assertRaises(EnquiryError):method(99)
        for kwargs in ({'limit':501},{'limit':True},{'include_closed':'false'}):
            with self.assertRaises(EnquiryError):self.opps.queue(**kwargs)


if __name__=='__main__':
    unittest.main()
