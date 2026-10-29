"""Real local SQLite handoff acceptance with synthetic records and a fake destination.

No provider, real CRM, customer communication or production service is called.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch
import uuid

from engine.price_marketing_destination import DestinationHandoff, LocalFakeDestination, SimulatedCrash
import engine.price_marketing_destination as destination_module
from engine.price_marketing_enquiries import EnquiryConflict, EnquiryError, EnquiryStore
from engine.price_marketing_enquiry_model import EnquiryModelProcessor
from engine.price_marketing_review import create_server
from engine.price_marketing_workspace_recovery import RecoveryError, backup_workspace, restore_workspace


ROOT = Path(__file__).resolve().parents[1]


def sample(**changes):
    value = dict(source='synthetic_destination',event_id=str(uuid.uuid4()),business_name='Fictional Website Buyer',
        contact_name='Alex Fixture',email='alex@example.com',message='Please route our fictional website enquiries.',
        contact_permission=True,sensitive_data=False,data_kind='SYNTHETIC')
    value.update(changes)
    return value


class DestinationTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='price fake handoff ')
        self.addCleanup(temporary.cleanup); self.root = Path(temporary.name)
        self.path = self.root/'owner.sqlite3'
        server = create_server(self.path,0); server.server_close()
        self.store = EnquiryStore(self.path)
        self.record = self.store.ingest(sample())['record']
        self.store.review(1,expected_version=1,disposition='READY_FOR_DISCOVERY',owner='Fictional owner',note='Reviewed synthetic local acceptance; no real contact.')
        self.service = DestinationHandoff(self.store)
        self.fake = LocalFakeDestination.create(self.root/'fake.sqlite3')

    def prepare_values(self, **changes):
        value = dict(expected_version=2,run_key=str(uuid.uuid4()),destination=self.fake,
                     owner='Fictional operator',note='Explicit synthetic handoff preparation.')
        value.update(changes); return value

    def prepare(self, **changes):
        return self.service.prepare(1,**self.prepare_values(**changes))

    def bound_values(self, row, **changes):
        value = dict(expected_revision=row['revision'],action_sha256=row['action_sha256'],destination=self.fake,
                     owner='Fictional operator',note='Explicit synthetic operation.')
        value.update(changes); return value

    def dispatch(self, row, **changes):
        return self.service.dispatch(row['intent_id'],**self.bound_values(row,**changes))

    def reconcile(self, row, **changes):
        return self.service.reconcile(row['intent_id'],**self.bound_values(row,**changes))

    def resolve(self, row, **changes):
        value = self.bound_values(row); value.pop('destination')
        value.update(disposition='AUTHORIZE_RETRY',evidence_reference='fixture: previous synchronous fake invocation terminated',prior_worker_stopped=True)
        value.update(changes)
        return self.service.resolve(row['intent_id'],**value)

    def fake_rows(self):
        with sqlite3.connect(self.fake.path) as db:
            return db.execute('SELECT run_key,action_sha256,payload_json,receipt_json FROM fake_records ORDER BY run_key').fetchall()

    def pause(self, paused):
        processor = EnquiryModelProcessor(self.store); current = processor.processing_control()
        return processor.set_processing_paused(paused=paused,expected_version=current['version'],owner='Fictional owner',note='Synthetic pause control.')

    def revise_source(self, disposition='READY_FOR_DISCOVERY'):
        current = self.store.get(1)
        return self.store.review(1,expected_version=current['version'],disposition=disposition,owner='Fictional owner',note='Changed synthetic owner decision.')

    def test_preparation_is_exact_durable_source_bound_and_never_writes_destination(self):
        row = self.prepare()
        self.assertEqual(row['status'],'PREPARED'); self.assertEqual(row['attempt_count'],0)
        self.assertEqual(row['source']['version'],2); self.assertEqual(row['action']['payload']['email'],'alex@example.com')
        self.assertEqual(row['action']['payload']['source_reference'],'PM-000001')
        self.assertNotIn('review_note',row['action']['payload']); self.assertNotIn('model_proposal',row['action']['payload'])
        self.assertEqual(self.fake_rows(),[])
        restarted = DestinationHandoff(EnquiryStore(self.path))
        self.assertEqual(restarted.get(row['intent_id']),row)
        self.assertFalse(row['can_send']); self.assertFalse(row['real_destination_connected'])
        self.assertEqual(row['evidence_mode'],'SIMULATED_FIXTURE')

    def test_exact_prepare_replay_returns_original_and_conflicting_key_is_held(self):
        values = self.prepare_values(); row = self.service.prepare(1,**values)
        before = self.store.history(1)
        self.assertEqual(self.service.prepare(1,**values),row)
        for changed in ({'note':'Different intent'},{'owner':'Another operator'},{'expected_version':3}):
            with self.subTest(changed=changed),self.assertRaises(EnquiryConflict):
                self.service.prepare(1,**dict(values,**changed))
        self.assertEqual(self.store.history(1),before); self.assertEqual(self.fake_rows(),[])

    def test_run_key_cannot_be_reused_for_another_enquiry(self):
        values = self.prepare_values(); self.service.prepare(1,**values)
        self.store.ingest(sample()); self.store.review(2,expected_version=1,disposition='READY_FOR_DISCOVERY',owner='Fictional owner',note='Second synthetic record.')
        with self.assertRaises(EnquiryConflict): self.service.prepare(2,**values)
        self.assertEqual(self.service.list(2),[])

    def test_second_key_cannot_bypass_existing_same_source_or_applied_handoff(self):
        row = self.prepare()
        with self.assertRaises(EnquiryConflict): self.prepare()
        applied = self.dispatch(row); self.revise_source()
        with self.assertRaises(EnquiryConflict): self.prepare(expected_version=3)
        self.assertTrue(self.service.get(applied['intent_id'])['source_stale'])
        self.assertEqual(len(self.fake_rows()),1)

    def test_only_complete_reviewed_non_sensitive_synthetic_reserved_contacts_qualify(self):
        variations = [dict(data_kind='LOCAL_UNVERIFIED'),dict(email='alex@real-company.com'),dict(contact_permission=False),
            dict(sensitive_data=True),dict(message=''),dict(business_name=''),dict(email='invalid-email')]
        for changes in variations:
            with self.subTest(changes=changes):
                record = self.store.ingest(sample(**changes))['record']
                reviewed = self.store.review(record['id'],expected_version=1,disposition='READY_FOR_DISCOVERY',owner='Fictional owner',note='Review alone cannot override source holds.')
                with self.assertRaises(EnquiryConflict): self.service.prepare(record['id'],**self.prepare_values(expected_version=reviewed['version']))
        for disposition in ('AWAITING_REVIEW','NEEDS_INFORMATION','CLOSED'):
            self.revise_source(disposition)
            with self.subTest(disposition=disposition),self.assertRaises(EnquiryConflict):
                self.prepare(expected_version=self.store.get(1)['version'])
        self.assertEqual(self.fake_rows(),[]); self.assertEqual(self.service.list(1),[])

    def test_invalid_ids_keys_hashes_operators_and_scenarios_do_not_create_work(self):
        for values in ({'expected_version':True},{'run_key':'not-a-uuid'},{'run_key':str(uuid.uuid1())},{'owner':''},{'note':''}):
            with self.subTest(values=values),self.assertRaises(EnquiryError): self.prepare(**values)
        self.assertEqual(self.service.list(1),[])
        row = self.prepare()
        for changes in ({'action_sha256':'0'*64},{'action_sha256':'invalid'},{'expected_revision':True},{'scenario':'real-crm'}):
            with self.subTest(changes=changes),self.assertRaises(EnquiryError): self.dispatch(row,**changes)
        self.assertEqual(self.service.get(row['intent_id'])['attempt_count'],0)

    def test_source_and_pause_changes_hold_prepare_and_dispatch_without_fake_write(self):
        with self.assertRaises(EnquiryConflict): self.prepare(expected_version=1)
        self.pause(True)
        with self.assertRaises(EnquiryConflict): self.prepare()
        self.pause(False); row = self.prepare(); self.pause(True)
        with self.assertRaises(EnquiryConflict): self.dispatch(row)
        self.pause(False); self.revise_source('CLOSED')
        with self.assertRaises(EnquiryConflict): self.dispatch(row)
        self.assertEqual(self.fake_rows(),[]); self.assertTrue(self.service.get(row['intent_id'])['source_stale'])

    def test_closed_adapter_contract_and_wrong_destination_identity_hold_dispatch(self):
        row = self.prepare(); other = LocalFakeDestination.create(self.root/'other.sqlite3')
        for destination in (None,object(),other):
            with self.subTest(destination=type(destination).__name__),self.assertRaises(EnquiryError):
                self.dispatch(row,destination=destination)
        self.assertEqual(self.fake_rows(),[]); self.assertEqual(self.service.get(row['intent_id'])['status'],'PREPARED')

    def test_invalid_lookup_adapter_or_receipt_cannot_change_uncertain_history(self):
        row = self.dispatch(self.prepare(),scenario='lost-ack'); before = self.store.history(1)
        with self.assertRaises(EnquiryError): self.reconcile(row,destination=None)
        with patch.object(LocalFakeDestination,'lookup',return_value={'fake':'unbound acknowledgement'}):
            with self.assertRaises(EnquiryConflict): self.reconcile(row)
        self.assertEqual(self.store.history(1),before); self.assertEqual(len(self.fake_rows()),1)

    def test_preexisting_matching_fake_receipt_is_not_erased_by_prewrite_outage_scenario(self):
        row = self.prepare()
        # Models an earlier destination commit absent from this workspace snapshot.
        receipt = self.fake.write(row['run_key'],row['action_sha256'],row['action']['payload'])
        result = self.dispatch(row,scenario='outage')
        self.assertEqual(result['status'],'APPLIED'); self.assertEqual(result['receipt'],receipt)
        self.assertEqual(len(self.fake_rows()),1)

    def test_changed_saved_action_bytes_do_not_dispatch_under_original_hash(self):
        row = self.prepare()
        with self.store._db() as db:
            saved = json.loads(db.execute('SELECT detail_json FROM price_enquiry_events WHERE id=?',(row['intent_id'],)).fetchone()[0])
            saved['action']['payload']['message']='Changed after preparation'
            db.execute('UPDATE price_enquiry_events SET detail_json=? WHERE id=?',(json.dumps(saved),row['intent_id']))
        with self.assertRaises(EnquiryConflict): self.dispatch(row)
        self.assertEqual(self.fake_rows(),[])

    def test_successful_write_completed_replay_and_restart_have_one_fake_record(self):
        row = self.prepare(); result = self.dispatch(row)
        self.assertEqual(result['status'],'APPLIED'); self.assertEqual(result['attempt_count'],1)
        self.assertEqual(result['receipt']['action_sha256'],row['action_sha256'])
        self.assertEqual(result['receipt']['evidence_mode'],'SIMULATED_FIXTURE')
        before = self.store.history(1)
        with patch.object(LocalFakeDestination,'write',side_effect=AssertionError('Completed readback must not redispatch')):
            self.assertEqual(self.dispatch(result),result)
        restarted = DestinationHandoff(EnquiryStore(self.path))
        self.assertEqual(restarted.get(result['intent_id']),result)
        self.assertEqual(self.store.history(1),before); self.assertEqual(len(self.fake_rows()),1)
        self.assertEqual([a['status'] for a in result['attempts']],['APPLIED'])

    def test_lost_ack_requires_lookup_then_reconciles_without_second_write(self):
        uncertain = self.dispatch(self.prepare(),scenario='lost-ack')
        self.assertEqual(uncertain['status'],'UNCERTAIN'); self.assertTrue(uncertain['unresolved_write'])
        self.assertIsNone(uncertain['receipt']); self.assertEqual(len(self.fake_rows()),1)
        with self.assertRaises(EnquiryConflict): self.dispatch(uncertain)
        with self.assertRaises(EnquiryConflict): self.resolve(uncertain)
        with patch.object(LocalFakeDestination,'write',side_effect=AssertionError('Lookup is not a write')):
            result = self.reconcile(uncertain)
        self.assertEqual(result['status'],'APPLIED'); self.assertEqual(result['attempt_count'],1)
        self.assertEqual(result['reconciliation']['observation'],'MATCHED_FAKE_RECEIPT')
        self.assertEqual(len(self.fake_rows()),1); self.assertFalse(result['unresolved_write'])

    def test_crash_claim_is_durable_active_lease_holds_and_expired_lookup_recovers(self):
        row = self.prepare()
        with self.assertRaises(SimulatedCrash): self.dispatch(row,scenario='crash-after-write')
        restarted = DestinationHandoff(EnquiryStore(self.path)); running = restarted.get(row['intent_id'])
        self.assertEqual(running['status'],'RUNNING'); self.assertEqual(len(self.fake_rows()),1)
        with self.assertRaises(EnquiryConflict): self.dispatch(running)
        with self.assertRaises(EnquiryConflict): self.reconcile(running)
        future = datetime.now(timezone.utc)+timedelta(seconds=120)
        before = self.store.history(1)
        with patch.object(destination_module,'_now',return_value=future):
            self.assertTrue(restarted.get(row['intent_id'])['requires_reconciliation'])
            self.assertEqual(self.store.history(1),before)
            result = self.reconcile(running)
        self.assertEqual(result['status'],'APPLIED'); self.assertEqual(result['attempt_count'],1)

    def test_prewrite_outage_has_three_explicit_bounded_attempts_then_manual_fallback(self):
        row = self.prepare()
        for attempt in range(1,4):
            result = self.dispatch(row,scenario='outage')
            self.assertEqual(result['status'],'FAILED_NOT_WRITTEN'); self.assertEqual(result['attempt_count'],attempt)
            self.assertEqual(self.fake_rows(),[])
            with self.assertRaises(EnquiryConflict): self.dispatch(result)
            if attempt<3:
                with patch.object(LocalFakeDestination,'write',side_effect=AssertionError('Authorization does not dispatch')):
                    row = self.resolve(result)
                self.assertEqual(row['status'],'RETRY_AUTHORIZED')
        with self.assertRaises(EnquiryConflict): self.resolve(result)
        manual = self.resolve(result,disposition='CONTINUE_MANUALLY',prior_worker_stopped=False)
        self.assertEqual(manual['status'],'MANUAL_REQUIRED'); self.assertEqual(len(manual['attempts']),3)
        self.assertFalse(manual['unresolved_write']); self.assertIn('Operator attestation',manual['resolution']['evidence_boundary'])

    def test_missing_receipt_is_not_automatic_retry_and_needs_worker_stop_attestation(self):
        row = self.prepare()
        with patch.object(LocalFakeDestination,'write',side_effect=TimeoutError('Fixture failed before any known write')):
            uncertain = self.dispatch(row)
        with self.assertRaises(EnquiryConflict): self.resolve(uncertain)
        observed = self.reconcile(uncertain)
        self.assertEqual(observed['status'],'UNCERTAIN')
        self.assertEqual(observed['reconciliation']['observation'],'NOT_FOUND_IS_NOT_PROOF_OF_NO_WRITE')
        self.assertEqual(self.fake_rows(),[])
        for changes in ({'prior_worker_stopped':False},{'prior_worker_stopped':'true'},{'evidence_reference':''}):
            with self.subTest(changes=changes),self.assertRaises(EnquiryError): self.resolve(observed,**changes)
        permitted = self.resolve(observed)
        self.assertEqual(permitted['status'],'RETRY_AUTHORIZED'); self.assertEqual(permitted['attempt_count'],1)
        self.assertEqual(self.dispatch(permitted)['status'],'APPLIED')

    def test_reconciliation_from_previous_attempt_cannot_authorize_retry_after_new_lost_ack(self):
        row = self.prepare()
        with patch.object(LocalFakeDestination,'write',side_effect=TimeoutError('First fixture had no receipt')):
            first = self.dispatch(row)
        not_found = self.reconcile(first); permitted = self.resolve(not_found)
        second = self.dispatch(permitted,scenario='lost-ack')
        self.assertEqual(second['status'],'UNCERTAIN'); self.assertEqual(second['attempt_count'],2)
        with self.assertRaises(EnquiryConflict): self.resolve(second)
        result = self.reconcile(second)
        self.assertEqual(result['status'],'APPLIED'); self.assertEqual(result['reconciliation']['after_attempt'],2)
        self.assertEqual(len(self.fake_rows()),1)

    def test_concurrent_dispatch_uses_one_durable_claim_and_one_fake_write(self):
        row = self.prepare(); entered,release = threading.Event(),threading.Event(); original = LocalFakeDestination.write
        def wait_then_write(adapter,*args,**kwargs):
            entered.set()
            if not release.wait(5): raise TimeoutError('Fixture coordination timeout')
            return original(adapter,*args,**kwargs)
        with patch.object(LocalFakeDestination,'write',new=wait_then_write),ThreadPoolExecutor(max_workers=1) as pool:
            pending = pool.submit(self.dispatch,row); self.assertTrue(entered.wait(5))
            try:
                current = self.service.get(row['intent_id']); self.assertEqual(current['status'],'RUNNING')
                with self.assertRaises(EnquiryConflict): self.dispatch(current)
                self.assertEqual(current['attempt_count'],1)
            finally: release.set()
            result = pending.result(timeout=5)
        self.assertEqual(result['status'],'APPLIED'); self.assertEqual(len(self.fake_rows()),1)

    def test_late_previous_ack_cannot_overwrite_reconciled_retry_result(self):
        row = self.prepare(); entered,release = threading.Event(),threading.Event(); original = LocalFakeDestination.write
        calls = []
        def first_waits(adapter,*args,**kwargs):
            calls.append(1)
            if len(calls)==1:
                entered.set()
                if not release.wait(5): raise TimeoutError('Fixture coordination timeout')
            return original(adapter,*args,**kwargs)
        with patch.object(LocalFakeDestination,'write',new=first_waits),ThreadPoolExecutor(max_workers=1) as pool:
            pending = pool.submit(self.dispatch,row); self.assertTrue(entered.wait(5))
            try:
                running = self.service.get(row['intent_id'])
                with patch.object(destination_module,'_now',return_value=datetime.now(timezone.utc)+timedelta(seconds=120)):
                    uncertain = self.reconcile(running)
                permitted = self.resolve(uncertain,evidence_reference='fixture controller deliberately retains old invocation to test late receipt fencing')
                applied = self.dispatch(permitted)
            finally: release.set()
            with self.assertRaises(EnquiryConflict): pending.result(timeout=5)
        self.assertEqual(self.service.get(row['intent_id']),applied)
        self.assertEqual([a['status'] for a in applied['attempts']],['UNCERTAIN','APPLIED'])
        self.assertEqual(len(self.fake_rows()),1)

    def test_later_prewrite_outage_cannot_erase_prior_uncertain_logical_write(self):
        row = self.prepare(); entered,release = threading.Event(),threading.Event(); original = LocalFakeDestination.write
        calls = []
        def old_worker_waits(adapter,*args,**kwargs):
            calls.append(1)
            if len(calls)==1:
                entered.set()
                if not release.wait(5): raise TimeoutError('Fixture coordination timeout')
            return original(adapter,*args,**kwargs)
        with patch.object(LocalFakeDestination,'write',new=old_worker_waits),ThreadPoolExecutor(max_workers=1) as pool:
            pending = pool.submit(self.dispatch,row); self.assertTrue(entered.wait(5))
            try:
                running = self.service.get(row['intent_id'])
                with patch.object(destination_module,'_now',return_value=datetime.now(timezone.utc)+timedelta(seconds=120)):
                    observed = self.reconcile(running)
                permitted = self.resolve(observed,evidence_reference='fixture controller deliberately keeps first worker alive to test retained logical uncertainty')
                second = self.dispatch(permitted,scenario='outage')
                self.assertEqual(second['status'],'UNCERTAIN'); self.assertTrue(second['unresolved_write'])
                self.assertEqual(second['attempts'][-1]['error_code'],'PRIOR_DESTINATION_OUTCOME_UNCERTAIN')
            finally: release.set()
            with self.assertRaises(EnquiryConflict): pending.result(timeout=5)
        self.assertEqual(len(self.fake_rows()),1)
        self.revise_source()
        with self.assertRaises(EnquiryConflict): self.prepare(expected_version=3)
        manual = self.resolve(second,disposition='CONTINUE_MANUALLY',prior_worker_stopped=False)
        self.assertTrue(manual['unresolved_write']); self.assertEqual(manual['status'],'MANUAL_REQUIRED')
        with self.assertRaises(EnquiryConflict): self.prepare(expected_version=3)
        reconciled = self.reconcile(manual)
        self.assertEqual(reconciled['status'],'APPLIED_HELD'); self.assertEqual(len(self.fake_rows()),1)

    def test_pause_or_source_change_during_write_keeps_receipt_but_holds_result(self):
        row = self.prepare(); original = LocalFakeDestination.write
        def pause_then_write(adapter,*args,**kwargs):
            self.pause(True)
            return original(adapter,*args,**kwargs)
        with patch.object(LocalFakeDestination,'write',new=pause_then_write): result = self.dispatch(row)
        self.assertEqual(result['status'],'APPLIED_HELD'); self.assertIsNotNone(result['receipt'])
        self.assertTrue(result['processing_paused']); self.pause(False); self.revise_source('CLOSED')
        readback = self.service.get(row['intent_id'])
        self.assertTrue(readback['source_stale']); self.assertEqual(readback['status'],'APPLIED_HELD')
        self.assertEqual(len(self.fake_rows()),1)

    def test_source_change_during_write_holds_receipt_without_reversing_fake_write(self):
        row = self.prepare(); original = LocalFakeDestination.write
        def close_then_write(adapter,*args,**kwargs):
            self.revise_source('CLOSED')
            return original(adapter,*args,**kwargs)
        with patch.object(LocalFakeDestination,'write',new=close_then_write): result = self.dispatch(row)
        self.assertEqual(result['status'],'APPLIED_HELD'); self.assertTrue(result['source_stale'])
        self.assertIsNotNone(result['receipt']); self.assertEqual(len(self.fake_rows()),1)

    def test_pause_and_stale_source_block_retry_but_allow_manual_resolution(self):
        failed = self.dispatch(self.prepare(),scenario='outage'); self.pause(True)
        with self.assertRaises(EnquiryConflict): self.resolve(failed)
        self.pause(False); self.revise_source('CLOSED')
        with self.assertRaises(EnquiryConflict): self.resolve(failed)
        manual = self.resolve(failed,disposition='CONTINUE_MANUALLY',prior_worker_stopped=False)
        self.assertEqual(manual['status'],'MANUAL_REQUIRED'); self.assertTrue(manual['source_stale'])

    def test_conflicting_or_corrupt_destination_record_never_overwrites_or_claims_success(self):
        row = self.prepare(); self.fake.write(row['run_key'],'0'*64,row['action']['payload'])
        prior = self.fake_rows(); result = self.dispatch(row)
        self.assertEqual(result['status'],'UNCERTAIN'); self.assertIsNone(result['receipt'])
        with self.assertRaises(EnquiryConflict): self.reconcile(result)
        self.assertEqual(self.fake_rows(),prior)
        self.assertEqual(self.service.get(row['intent_id'])['revision'],result['revision'])

    def test_invalid_acknowledgement_is_uncertain_and_lookup_can_recover_actual_receipt(self):
        row = self.prepare(); original = LocalFakeDestination.write
        def bad_ack(adapter,*args,**kwargs):
            receipt = original(adapter,*args,**kwargs); return dict(receipt,action_sha256='0'*64)
        with patch.object(LocalFakeDestination,'write',new=bad_ack): result = self.dispatch(row)
        self.assertEqual(result['status'],'UNCERTAIN')
        self.assertEqual(self.reconcile(result)['status'],'APPLIED'); self.assertEqual(len(self.fake_rows()),1)

    def test_lookup_failure_preserves_uncertain_state_and_does_not_dispatch(self):
        row = self.dispatch(self.prepare(),scenario='lost-ack'); before = self.store.history(1)
        with patch.object(LocalFakeDestination,'lookup',side_effect=OSError('Synthetic destination unavailable')):
            with self.assertRaises(OSError): self.reconcile(row)
        self.assertEqual(self.service.get(row['intent_id']),row); self.assertEqual(self.store.history(1),before)
        self.assertEqual(len(self.fake_rows()),1)

    def test_prepare_audit_failure_rolls_back_without_partial_intent_or_fake_write(self):
        before = self.store.history(1)
        with patch.object(self.store,'_event',side_effect=RuntimeError('Synthetic audit failure')):
            with self.assertRaises(RuntimeError): self.prepare()
        self.assertEqual(self.store.history(1),before); self.assertEqual(self.service.list(1),[]); self.assertEqual(self.fake_rows(),[])

    def test_completion_audit_failure_retains_running_claim_for_receipt_reconciliation(self):
        row = self.prepare(); original = self.store._event
        def fail_completion(db,enquiry_id,event,actor,detail,now):
            if detail.get('status')=='APPLIED': raise RuntimeError('Synthetic completion audit failure')
            return original(db,enquiry_id,event,actor,detail,now)
        with patch.object(self.store,'_event',side_effect=fail_completion):
            with self.assertRaises(RuntimeError): self.dispatch(row)
        running = self.service.get(row['intent_id']); self.assertEqual(running['status'],'RUNNING'); self.assertEqual(len(self.fake_rows()),1)
        with patch.object(destination_module,'_now',return_value=datetime.now(timezone.utc)+timedelta(seconds=120)):
            result = self.reconcile(running)
        self.assertEqual(result['status'],'APPLIED'); self.assertEqual(result['attempt_count'],1)

    def test_backup_restore_retains_ledger_and_pauses_copy_without_dispatching_fake_work(self):
        uncertain = self.dispatch(self.prepare(),scenario='lost-ack'); before = self.store.history(1); fake_before = self.fake_rows()
        backup_workspace(self.path,self.root/'backup')
        restored = self.root/'restored.sqlite3'; result = restore_workspace(self.root/'backup',restored)
        self.assertTrue(result['processing_paused']); restored_store = EnquiryStore(restored)
        self.assertEqual(restored_store.history(1),before)
        held = DestinationHandoff(restored_store).get(uncertain['intent_id'])
        self.assertEqual(held['status'],'UNCERTAIN'); self.assertTrue(held['processing_paused'])
        self.assertEqual(self.fake_rows(),fake_before)
        values = self.bound_values(held)
        reconciled = DestinationHandoff(restored_store).reconcile(held['intent_id'],**values)
        self.assertEqual(reconciled['status'],'APPLIED_HELD'); self.assertEqual(self.fake_rows(),fake_before)

    def test_fake_existing_files_unrelated_schema_alias_and_hardlink_are_preserved(self):
        unrelated = self.root/'unrelated.sqlite3'
        with sqlite3.connect(unrelated) as db: db.execute('CREATE TABLE user_work(value TEXT)'); db.execute("INSERT INTO user_work VALUES('keep')")
        original = unrelated.read_bytes()
        for operation in (lambda:LocalFakeDestination.create(unrelated),lambda:LocalFakeDestination(unrelated)):
            with self.assertRaises((EnquiryError,OSError,RecoveryError)): operation()
            self.assertEqual(unrelated.read_bytes(),original)
        link = self.root/'alias.sqlite3'; link.symlink_to(self.fake.path)
        with self.assertRaises(RecoveryError): LocalFakeDestination(link)
        hardlink = self.root/'hardlink.sqlite3'; os.link(self.fake.path,hardlink)
        with self.assertRaises(RecoveryError): LocalFakeDestination(hardlink)
        with self.assertRaises(RecoveryError): LocalFakeDestination(self.fake.path)
        hardlink.unlink()
        self.assertEqual(LocalFakeDestination(self.fake.path).identity,self.fake.identity)

    def test_fake_extra_schema_sidecar_and_changed_identity_are_rejected_without_overwrite(self):
        with sqlite3.connect(self.fake.path) as db: db.execute('CREATE TABLE unexpected(value TEXT)')
        before = self.fake.path.read_bytes()
        with self.assertRaises(EnquiryError): LocalFakeDestination(self.fake.path)
        self.assertEqual(self.fake.path.read_bytes(),before)
        candidate = self.root/'sidecar.sqlite3'; sidecar = Path(str(candidate)+'-wal'); sidecar.write_bytes(b'keep sidecar')
        with self.assertRaises(RecoveryError): LocalFakeDestination.create(candidate)
        self.assertFalse(candidate.exists()); self.assertEqual(sidecar.read_bytes(),b'keep sidecar')
        other = LocalFakeDestination.create(self.root/'identity.sqlite3'); old = other.identity
        with sqlite3.connect(other.path) as db: db.execute('UPDATE fake_destination SET identity=?',(str(uuid.uuid4()),))
        with self.assertRaises(EnquiryConflict): other.lookup(str(uuid.uuid4()),'0'*64,{})
        self.assertNotEqual(LocalFakeDestination(other.path).identity,old)

    def test_atomic_fake_publication_never_initializes_a_replacement_destination(self):
        candidate = self.root/'publication.sqlite3'; original_link = os.link; replacement = []
        def replace_before_publish(source,target,*args,**kwargs):
            if Path(target)==candidate:
                with sqlite3.connect(candidate) as db: db.execute('CREATE TABLE unrelated_keep(value TEXT)')
                replacement.append(candidate.read_bytes())
            return original_link(source,target,*args,**kwargs)
        with patch.object(destination_module.os,'link',side_effect=replace_before_publish):
            with self.assertRaises(FileExistsError): LocalFakeDestination.create(candidate)
        self.assertEqual(candidate.read_bytes(),replacement[0])
        self.assertEqual(list(self.root.glob('.price-fake-*')),[])

    def cli(self,*args):
        return subprocess.run([sys.executable,'-I',str(ROOT/'tools/price_marketing_destination.py'),*map(str,args)],cwd=self.root,capture_output=True,text=True,timeout=10)

    def test_cli_unknown_database_is_not_initialized_or_modified(self):
        path = self.root/'unknown.sqlite3'
        with sqlite3.connect(path) as db: db.execute('CREATE TABLE unrelated_keep(value TEXT)')
        before = path.read_bytes(); result = self.cli('inspect','--db',path,'--enquiry',1)
        self.assertEqual(result.returncode,2,result.stderr); self.assertEqual(path.read_bytes(),before)
        self.assertIn('No automatic retry',json.loads(result.stderr)['instruction'])

    def test_cli_inspect_is_read_only_and_explicit_prepare_dispatch_replay_persist(self):
        before = self.store.history(1); inspected = self.cli('inspect','--db',self.path,'--enquiry',1)
        self.assertEqual(inspected.returncode,0,inspected.stderr)
        self.assertFalse(json.loads(inspected.stdout)['actions_run']); self.assertEqual(self.store.history(1),before)
        key = str(uuid.uuid4())
        prepared = self.cli('prepare','--db',self.path,'--enquiry',1,'--version',2,'--run-key',key,'--fake-db',self.fake.path,'--owner','Fictional operator','--note','Explicit fake CLI preparation.')
        self.assertEqual(prepared.returncode,0,prepared.stderr); row = json.loads(prepared.stdout)
        self.assertEqual(row['status'],'PREPARED'); self.assertEqual(self.fake_rows(),[])
        replay = self.cli('prepare','--db',self.path,'--enquiry',1,'--version',2,'--run-key',key,'--fake-db',self.fake.path,'--owner','Fictional operator','--note','Explicit fake CLI preparation.')
        self.assertEqual(json.loads(replay.stdout)['intent_id'],row['intent_id'])
        result = self.cli('dispatch','--db',self.path,'--intent',row['intent_id'],'--revision',row['revision'],'--action-sha256',row['action_sha256'],'--fake-db',self.fake.path,'--owner','Fictional operator','--note','Explicit fake CLI write.')
        self.assertEqual(result.returncode,0,result.stderr); applied = json.loads(result.stdout)
        self.assertEqual(applied['status'],'APPLIED'); self.assertEqual(len(self.fake_rows()),1)
        inspect_again = self.cli('inspect','--db',self.path,'--enquiry',1)
        self.assertEqual(json.loads(inspect_again.stdout)['handoffs'][0]['receipt'],applied['receipt'])


if __name__=='__main__':
    unittest.main()
