"""Local backup/restore acceptance. Every person, record and provider is fictional."""
from __future__ import annotations

import copy
import json
import os
from pathlib import Path
import sqlite3
import stat
import tempfile
import time
import unittest
from unittest.mock import patch

from engine.price_marketing_enquiries import EnquiryConflict, EnquiryStore
from engine.price_marketing_enquiry_model import EnquiryModelProcessor
from engine.price_marketing_economics import EconomicsStore, assumptions_for
from engine.price_marketing_messages import SalesMessageStore
from engine.price_marketing_qualification import QualificationStore, empty_assessment
from engine.price_marketing_review import create_server
from engine.price_marketing_workspace_recovery import (
    RecoveryError, backup_workspace, restore_workspace, verify_backup,
)
import engine.price_marketing_workspace_recovery as recovery_module
from test_price_marketing_messages import prepare_values, review_values as message_review_values
from test_price_marketing_onboarding import save_values
from test_price_marketing_support import setup_support, case_values, case_sample, review_values


ROOT = Path(__file__).resolve().parents[1]
CONTROL_TABLES = {'price_enquiry_processing_control', 'price_enquiry_control_events'}


class CrashFixture:
    """Simulate an interrupted worker after a durable claim, without a provider."""
    name, model, timeout = 'fixture', 'SIMULATED_INTERRUPTED_WORKER', 1
    def __init__(self): self.calls = 0
    def generate(self, *_args, **_kwargs):
        self.calls += 1
        raise KeyboardInterrupt('Fictional process interruption; no inference or network.')


class NeverCalledFixture:
    name, model, timeout = 'fixture', 'SIMULATED_INTERRUPTED_WORKER', 1
    def __init__(self): self.calls = 0
    def generate(self, *_args, **_kwargs):
        self.calls += 1
        raise AssertionError('A restored held workspace must never dispatch a fixture.')


def logical_rows(path):
    """Independent row comparison, separate from recovery's inventory algorithm."""
    with sqlite3.connect(path) as db:
        names = [row[0] for row in db.execute("SELECT name FROM sqlite_schema WHERE type='table' ORDER BY name")]
        return {name: sorted(db.execute('SELECT * FROM "' + name.replace('"', '""') + '"').fetchall(), key=repr)
                for name in names}


def setup_recovery(path):
    """Build the full current schema and linked fictional lifecycle histories."""
    server = create_server(path, 0); server.server_close()
    source, opps, discovery, readiness, projects, ready_values, support = setup_support(path)
    project = save_values(projects); project['plan']['open_items'] = 'Fictional maintenance test dependency.'
    projects.save(1, **project)
    qualification = QualificationStore(discovery)
    basis = qualification.bundle(1)
    qualification.save(1, expected_revision=0, expected_opportunity_version=1,
        expected_enquiry_version=2, expected_discovery_revision=1,
        expected_proof_sha256=basis['proof_sha256'], owner='Fictional fixture preparer',
        assessment=empty_assessment('WEBSITE'))
    messages = SalesMessageStore(qualification)
    first_message = messages.prepare(1, **prepare_values(messages))['record']
    messages.review(1, **message_review_values(first_message, disposition='REVISE_REQUIRED',
        owner='Fictional fixture reviewer', note='Fictional wording needs actual owner review; no send authorized.'))
    second = prepare_values(messages); second['options']['kind'] = 'DISCOVERY_INVITATION'
    messages.prepare(1, **second)
    economics = EconomicsStore(discovery); values = economics.bundle(1); scope = values['basis']
    economics.save(1, expected_revision=0, expected_opportunity_version=scope['opportunity_version'],
        expected_enquiry_version=scope['enquiry_version'], expected_discovery_revision=scope['discovery_revision'],
        expected_catalog_sha256=values['catalog_sha256'], owner='Fictional fixture preparer',
        assumptions=assumptions_for(values['catalog'], 'website_starter'))
    first_case = support.save_case(1, **case_values(support))['record']
    support.save_case(1, **case_values(support, case_key=first_case['case_key'], expected_revision=1,
        case=case_sample(state='ON_HOLD')))
    support.save_review(1, **review_values(support))
    second_review = review_values(support); second_review['review']['unresolved_items'] = 'Fictional pending acceptance only.'
    support.save_review(1, **second_review)
    for event in ('crashed-worker', 'fresh-held-work'):
        source.ingest(dict(source='synthetic_backup', event_id=event, business_name='Fictional Recovery Example',
            contact_name='Alex Fixture', email='alex@example.com', message='Please organize enquiries.',
            contact_permission=True, sensitive_data=False, data_kind='SYNTHETIC'))
    processor = EnquiryModelProcessor(source); crashed = CrashFixture()
    try:
        processor.process(2, crashed)
    except KeyboardInterrupt:
        pass
    else:
        raise AssertionError('Crash fixture did not leave its durable in-flight claim.')
    assert crashed.calls == 1 and processor.runs(2)[0]['status'] == 'RUNNING'
    return source, processor, support


class WorkspaceRecoveryTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='price workspace recovery ')
        self.addCleanup(temporary.cleanup); self.root = Path(temporary.name)
        self.path = self.root / 'fictional.sqlite3'
        self.source, self.processor, self.support = setup_recovery(self.path)
        self.backup = self.root / 'private-backup'
        self.restored = self.root / 'restored.sqlite3'

    def make_backup(self):
        backup_workspace(self.path, self.backup)
        self.assertEqual({path.name for path in self.backup.iterdir()}, {'workspace.sqlite3', 'manifest.json'})
        return self.backup

    def assert_restore_preserves_records_and_adds_pause(self, before):
        after = logical_rows(self.restored)
        self.assertEqual(set(before), set(after))
        for name, rows in before.items():
            if name not in CONTROL_TABLES:
                self.assertEqual(rows, after[name], name)
        original_control = before['price_enquiry_processing_control'][0]
        restored_control = after['price_enquiry_processing_control'][0]
        self.assertEqual(restored_control[0], original_control[0])
        self.assertEqual(restored_control[1], 1)
        self.assertEqual(restored_control[2], original_control[2] + 1)
        original_events = before['price_enquiry_control_events']
        restored_events = after['price_enquiry_control_events']
        self.assertEqual(len(restored_events), len(original_events) + 1)
        self.assertTrue(all(row in restored_events for row in original_events))

    def test_backup_is_a_consistent_exact_private_snapshot_without_source_mutation(self):
        before = logical_rows(self.path); self.make_backup()
        self.assertEqual(logical_rows(self.backup/'workspace.sqlite3'), before)
        self.assertEqual(logical_rows(self.path), before)
        self.assertTrue(verify_backup(self.backup))
        manifest = (self.backup/'manifest.json').read_text()
        for private_value in ('alex@example.com', 'Alex Fixture', 'Fictional Readiness Buyer', 'Fictional support owner'):
            self.assertNotIn(private_value, manifest)
        for name in ('price_discovery_revisions', 'price_proposal_drafts', 'price_offer_estimates',
                     'price_service_qualifications', 'price_sales_messages', 'price_sales_message_reviews',
                     'price_delivery_revisions', 'price_support_revisions', 'price_support_reviews',
                     'price_enquiry_model_runs', 'price_enquiry_model_attempts'):
            self.assertTrue(before[name], name)

    def test_new_copy_restoration_preserves_all_histories_and_adds_only_a_pause_event(self):
        before = logical_rows(self.path); self.make_backup()
        backup_bytes = (self.backup/'workspace.sqlite3').read_bytes()
        restore_workspace(self.backup, self.restored)
        self.assert_restore_preserves_records_and_adds_pause(before)
        self.assertEqual(logical_rows(self.path), before)
        self.assertEqual((self.backup/'workspace.sqlite3').read_bytes(), backup_bytes)
        self.assertTrue(Path(str(self.restored)+'.restore.json').is_file())
        restored = EnquiryModelProcessor(EnquiryStore(self.restored)); self.assertTrue(restored.processing_control()['paused'])
        spy = NeverCalledFixture(); self.assertEqual(restored.process(2, spy)['status'], 'RUNNING')
        with self.assertRaises(EnquiryConflict): restored.process(3, spy)
        self.assertEqual(spy.calls, 0)
        self.assertEqual(self.source.get(1)['status'], 'READY_FOR_DISCOVERY')

    def test_previously_paused_source_and_control_history_survive_new_restore_hold(self):
        control = self.processor.processing_control()
        self.processor.set_processing_paused(paused=True, expected_version=control['version'],
            owner='Fictional operator', note='Preserve this existing pause and its reason.')
        before = logical_rows(self.path); self.make_backup(); restore_workspace(self.backup, self.restored)
        self.assert_restore_preserves_records_and_adds_pause(before)
        self.assertTrue(EnquiryModelProcessor(EnquiryStore(self.path)).processing_control()['paused'])

    def test_committed_wal_rows_are_included_while_the_writer_remains_open(self):
        writer = sqlite3.connect(self.path); self.addCleanup(writer.close)
        writer.execute('PRAGMA journal_mode=WAL'); writer.execute('PRAGMA wal_autocheckpoint=0')
        writer.execute("UPDATE price_support_revisions SET owner='Fictional WAL commit retained' WHERE id=1")
        writer.commit()
        self.assertTrue(Path(str(self.path)+'-wal').is_file())
        self.make_backup()
        with sqlite3.connect(self.backup/'workspace.sqlite3') as db:
            self.assertEqual(db.execute('SELECT owner FROM price_support_revisions WHERE id=1').fetchone()[0], 'Fictional WAL commit retained')

    def test_missing_corrupt_or_partial_database_is_rejected_without_creating_output(self):
        corrupt = self.root/'corrupt.sqlite3'; corrupt.write_bytes(b'not a SQLite database')
        partial = self.root/'partial.sqlite3'; EnquiryStore(partial)
        for path in (self.root/'missing.sqlite3', corrupt, partial):
            with self.subTest(path=path.name), self.assertRaises(RecoveryError):backup_workspace(path, self.backup)
            self.assertFalse(self.backup.exists())

    def test_unrelated_extra_table_modified_schema_and_trigger_are_rejected(self):
        for sql in ('CREATE TABLE farm_secrets(token TEXT)', 'ALTER TABLE price_support_cases ADD COLUMN injected TEXT',
                    'CREATE VIEW copied_data AS SELECT * FROM price_enquiries',
                    'CREATE TRIGGER unwanted AFTER INSERT ON price_support_cases BEGIN SELECT 1; END'):
            with self.subTest(sql=sql):
                copy_path=self.root/'modified.sqlite3'
                with sqlite3.connect(self.path) as source, sqlite3.connect(copy_path) as target:source.backup(target)
                with sqlite3.connect(copy_path) as db:db.execute(sql)
                with self.assertRaises(RecoveryError):backup_workspace(copy_path,self.backup)
                self.assertFalse(self.backup.exists());copy_path.unlink()

    def test_existing_backup_or_restore_destinations_remain_unchanged(self):
        self.backup.mkdir(); marker=self.backup/'owner-file.txt';marker.write_text('Preserve existing owner work.')
        with self.assertRaises(RecoveryError):backup_workspace(self.path,self.backup)
        self.assertEqual(marker.read_text(),'Preserve existing owner work.')
        marker.unlink();self.backup.rmdir();self.make_backup()
        self.restored.write_bytes(b'Existing destination must not change')
        with self.assertRaises(RecoveryError):restore_workspace(self.backup,self.restored)
        self.assertEqual(self.restored.read_bytes(),b'Existing destination must not change')

    def test_existing_restore_receipt_blocks_new_database_without_overwriting_either(self):
        self.make_backup();receipt=Path(str(self.restored)+'.restore.json');receipt.write_text('Existing receipt')
        with self.assertRaises(RecoveryError):restore_workspace(self.backup,self.restored)
        self.assertFalse(self.restored.exists());self.assertEqual(receipt.read_text(),'Existing receipt')

    def test_source_alias_hardlink_and_sidecar_alias_are_rejected(self):
        alias=self.root/'aliased.sqlite3';alias.symlink_to(self.path)
        with self.assertRaises(RecoveryError):backup_workspace(alias,self.backup)
        alias.unlink();os.link(self.path,alias)
        with self.assertRaises(RecoveryError):backup_workspace(alias,self.backup)
        alias.unlink()
        sidecar=Path(str(self.path)+'-wal');other=self.root/'other-file';other.write_text('Do not inspect or change this file.')
        self.assertFalse(sidecar.exists());sidecar.symlink_to(other)
        with self.assertRaises(RecoveryError):backup_workspace(self.path,self.backup)
        self.assertEqual(other.read_text(),'Do not inspect or change this file.');sidecar.unlink()

    def test_destination_parent_alias_missing_parent_and_public_paths_are_rejected(self):
        normal=self.root/'private';normal.mkdir();aliased=self.root/'alias';aliased.symlink_to(normal,target_is_directory=True)
        paths=[aliased/'backup',self.root/'missing-parent'/'backup',ROOT/'business_setup/website/recovery-test-backup',ROOT/'frontend/price-marketing-review/recovery-test-backup']
        for path in paths:
            with self.subTest(path=str(path)),self.assertRaises(RecoveryError):backup_workspace(self.path,path)
            self.assertFalse(path.exists())
        self.make_backup()
        for path in (aliased/'restored.sqlite3',self.root/'absent'/'restored.sqlite3',ROOT/'business_setup/website/recovery-test.sqlite3'):
            with self.subTest(path=str(path)),self.assertRaises(RecoveryError):restore_workspace(self.backup,path)
            self.assertFalse(path.exists())

    def test_corrupt_backup_bytes_and_modified_records_fail_verification_and_restore(self):
        self.make_backup();db_path=self.backup/'workspace.sqlite3';original=db_path.read_bytes()
        db_path.write_bytes(b'not sqlite')
        with self.assertRaises(RecoveryError):verify_backup(self.backup)
        with self.assertRaises(RecoveryError):restore_workspace(self.backup,self.restored)
        self.assertFalse(self.restored.exists())
        db_path.write_bytes(original)
        with sqlite3.connect(db_path) as db:db.execute("UPDATE price_sales_messages SET subject='Tampered fictional subject'")
        with self.assertRaises(RecoveryError):verify_backup(self.backup)
        with self.assertRaises(RecoveryError):restore_workspace(self.backup,self.restored)

    def test_manifest_path_override_missing_file_and_extra_files_fail_closed(self):
        self.make_backup();manifest_path=self.backup/'manifest.json';original=manifest_path.read_text();value=json.loads(original)
        value['database']['filename']='../../unrelated.sqlite3';manifest_path.write_text(json.dumps(value))
        with self.assertRaises(RecoveryError):verify_backup(self.backup)
        manifest_path.write_text(original);extra=self.backup/'unexpected.txt';extra.write_text('Not part of a recovery artifact')
        with self.assertRaises(RecoveryError):verify_backup(self.backup)
        extra.unlink();manifest_path.unlink()
        with self.assertRaises(RecoveryError):verify_backup(self.backup)

    def test_backup_file_aliases_and_hardlinks_fail_closed(self):
        self.make_backup();path=self.backup/'workspace.sqlite3';saved=self.root/'saved-copy.sqlite3';path.rename(saved);path.symlink_to(saved)
        with self.assertRaises(RecoveryError):verify_backup(self.backup)
        path.unlink();os.link(saved,path)
        with self.assertRaises(RecoveryError):verify_backup(self.backup)

    def test_foreign_key_corruption_is_rejected_even_with_the_recognized_schema(self):
        with sqlite3.connect(self.path) as db:
            db.execute('PRAGMA foreign_keys=OFF')
            db.execute('UPDATE price_opportunities SET enquiry_id=99999 WHERE id=1')
        with self.assertRaises(RecoveryError):backup_workspace(self.path,self.backup)
        self.assertFalse(self.backup.exists())

    def test_ambiguous_manifest_and_manifest_alias_are_rejected_without_following_paths(self):
        self.make_backup();path=self.backup/'manifest.json';original=path.read_text()
        path.write_text('{"format":"ambiguous-preceding-value",'+original.lstrip()[1:])
        with self.assertRaises(RecoveryError):verify_backup(self.backup)
        path.write_text(original);saved=self.root/'original-manifest.json';path.rename(saved);path.symlink_to(saved)
        with self.assertRaises(RecoveryError):verify_backup(self.backup)

    def test_copy_failure_cleans_its_partial_backup_without_mutating_source(self):
        before=logical_rows(self.path)
        with patch('engine.price_marketing_workspace_recovery._copy_snapshot',side_effect=sqlite3.OperationalError('injected copy failure')):
            with self.assertRaises(RecoveryError):backup_workspace(self.path,self.backup)
        self.assertFalse(self.backup.exists());self.assertEqual(logical_rows(self.path),before)

    def test_late_restore_receipt_failure_removes_only_new_output_and_keeps_backup(self):
        self.make_backup();before=logical_rows(self.path)
        saved={path.name:path.read_bytes() for path in self.backup.iterdir()}
        with patch('engine.price_marketing_workspace_recovery._write_reserved',side_effect=OSError('injected write failure')):
            with self.assertRaises(RecoveryError):restore_workspace(self.backup,self.restored)
        self.assertFalse(self.restored.exists());self.assertFalse(Path(str(self.restored)+'.restore.json').exists())
        self.assertEqual({path.name:path.read_bytes() for path in self.backup.iterdir()},saved)
        self.assertEqual(logical_rows(self.path),before)
        self.assertTrue(verify_backup(self.backup))

    def test_replaced_manifest_is_not_truncated_or_falsely_accepted_as_a_backup(self):
        before=logical_rows(self.path);marker=b'New owner manifest content must remain exact.'
        original_writer=recovery_module._write_reserved
        def replace_before_write(path,value,identity):
            replacement=self.root/'new-owner-manifest';replacement.write_bytes(marker)
            os.replace(replacement,path)
            return original_writer(path,value,identity)
        with patch('engine.price_marketing_workspace_recovery._write_reserved',side_effect=replace_before_write):
            with self.assertRaises(RecoveryError):backup_workspace(self.path,self.backup)
        self.assertEqual((self.backup/'manifest.json').read_bytes(),marker)
        self.assertFalse((self.backup/'workspace.sqlite3').exists())
        self.assertEqual(logical_rows(self.path),before)
        with self.assertRaises(RecoveryError):verify_backup(self.backup)

    def test_replaced_restore_receipt_is_preserved_before_truncate_and_restore_fails(self):
        self.make_backup();before=logical_rows(self.path)
        backup_bytes={path.name:path.read_bytes() for path in self.backup.iterdir()}
        marker=b'New owner restore receipt must remain exact.';original_writer=recovery_module._write_reserved
        def replace_before_write(path,value,identity):
            replacement=self.root/'new-owner-receipt';replacement.write_bytes(marker)
            os.replace(replacement,path)
            return original_writer(path,value,identity)
        with patch('engine.price_marketing_workspace_recovery._write_reserved',side_effect=replace_before_write):
            with self.assertRaises(RecoveryError):restore_workspace(self.backup,self.restored)
        self.assertEqual(Path(str(self.restored)+'.restore.json').read_bytes(),marker)
        self.assertFalse(self.restored.exists())
        self.assertEqual(logical_rows(self.path),before)
        self.assertEqual({path.name:path.read_bytes() for path in self.backup.iterdir()},backup_bytes)

    @unittest.skipIf(os.name=='nt','POSIX replacement of an open descriptor; native Windows is separate.')
    def test_receipt_replaced_after_fsync_is_not_accepted_and_replacement_survives(self):
        self.make_backup();receipt=Path(str(self.restored)+'.restore.json')
        marker=b'Replacement owner file after flush must survive.';original_fsync=os.fsync
        def replace_after_fsync(descriptor):
            original_fsync(descriptor)
            replacement=self.root/'replacement-after-fsync';replacement.write_bytes(marker)
            os.replace(replacement,receipt)
        with patch('engine.price_marketing_workspace_recovery.os.fsync',side_effect=replace_after_fsync):
            with self.assertRaises(RecoveryError):restore_workspace(self.backup,self.restored)
        self.assertEqual(receipt.read_bytes(),marker);self.assertFalse(self.restored.exists())
        self.assertTrue(verify_backup(self.backup))

    @unittest.skipIf(os.name=='nt','POSIX replacement of an open file; native Windows is separate.')
    def test_cleanup_does_not_remove_a_file_replaced_by_a_different_owner(self):
        marker=b'Unrelated owner work must survive failure cleanup.'
        def replace_then_fail(_source,_target):
            replacement=self.root/'different-owner-file';replacement.write_bytes(marker)
            os.replace(replacement,self.backup/'workspace.sqlite3')
            raise sqlite3.OperationalError('injected failure after path replacement')
        with patch('engine.price_marketing_workspace_recovery._copy_snapshot',side_effect=replace_then_fail):
            with self.assertRaises(RecoveryError):backup_workspace(self.path,self.backup)
        self.assertEqual((self.backup/'workspace.sqlite3').read_bytes(),marker)
        self.assertEqual({path.name for path in self.backup.iterdir()},{'workspace.sqlite3'})

    def test_restore_inside_backup_is_rejected_before_artifact_changes(self):
        self.make_backup();saved={path.name:path.read_bytes() for path in self.backup.iterdir()}
        with self.assertRaises(RecoveryError):restore_workspace(self.backup,self.backup/'restored.sqlite3')
        self.assertEqual({path.name:path.read_bytes() for path in self.backup.iterdir()},saved)
        self.assertTrue(verify_backup(self.backup))

    def test_timestamp_and_typed_inventory_metadata_cannot_be_forged_by_json_equivalence(self):
        self.make_backup();path=self.backup/'manifest.json';original=json.loads(path.read_text())
        variants=[]
        for timestamp in (None,'not-a-date','2026-10-28T12:00:00','2026-10-28T12:00:00+05:00'):
            value=copy.deepcopy(original);value['created_at_utc']=timestamp;variants.append(value)
        value=copy.deepcopy(original);value['inventory']['processing_paused']=0;variants.append(value)
        value=copy.deepcopy(original)
        row=next(row for row in value['inventory']['tables'] if row['row_count']==0)
        row['row_count']=False;variants.append(value)
        for value in variants:
            with self.subTest(value=value.get('created_at_utc')):
                path.write_text(json.dumps(value))
                with self.assertRaises(RecoveryError):verify_backup(self.backup)
        path.write_text(json.dumps(original));self.assertTrue(verify_backup(self.backup))

    @unittest.skipIf(os.name=='nt','POSIX special-file check; native Windows acceptance is separate.')
    def test_named_pipe_is_rejected_before_a_database_open_can_block(self):
        path=self.root/'not-a-database.sqlite3';os.mkfifo(path)
        with self.assertRaises(RecoveryError):backup_workspace(path,self.backup)
        self.assertFalse(self.backup.exists())

    def test_exclusive_source_lock_has_a_bounded_failure_then_explicit_recovery(self):
        with sqlite3.connect(self.path,timeout=2) as blocker:
            blocker.execute('PRAGMA journal_mode=DELETE')
            blocker.execute('BEGIN EXCLUSIVE')
            started=time.monotonic()
            with self.assertRaises(RecoveryError):backup_workspace(self.path,self.backup)
            self.assertLess(time.monotonic()-started,6)
            self.assertFalse(self.backup.exists())
            blocker.rollback()
        self.make_backup();self.assertTrue(verify_backup(self.backup))

    def test_snapshot_deadline_never_accepts_a_partial_copy_or_changes_source(self):
        before=logical_rows(self.path);started=time.monotonic()
        with patch('engine.price_marketing_workspace_recovery.TIMEOUT_SECONDS',0):
            with self.assertRaises(RecoveryError):backup_workspace(self.path,self.backup)
        self.assertLess(time.monotonic()-started,3)
        self.assertFalse(self.backup.exists());self.assertEqual(logical_rows(self.path),before)

    @unittest.skipIf(os.name=='nt','Native Windows ACL acceptance is separate.')
    def test_private_posix_permissions_for_backup_and_restored_artifacts(self):
        self.make_backup();restore_workspace(self.backup,self.restored)
        for path in (self.backup,self.backup/'workspace.sqlite3',self.backup/'manifest.json',self.restored,Path(str(self.restored)+'.restore.json')):
            self.assertEqual(stat.S_IMODE(path.stat().st_mode)&0o077,0,str(path))


if __name__=='__main__':unittest.main()
