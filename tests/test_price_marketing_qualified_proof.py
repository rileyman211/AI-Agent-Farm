"""Current local proof -> saved qualification -> exact unsent draft; fictional only."""
import copy
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from engine.price_marketing_enquiries import EnquiryConflict, EnquiryError, EnquiryStore
from engine.price_marketing_discovery import DiscoveryStore
from engine.price_marketing_opportunities import OpportunityStore
from engine.price_marketing_qualification import QualificationStore, PROOF_SOURCES, empty_assessment, load_proofs
from engine.price_marketing_messages import SalesMessageStore
from price_marketing_proof import SOURCES, snapshot
from test_price_marketing_messages import setup_messages, prepare_values, review_values
from test_price_marketing_qualification import copy_proofs

ROOT = Path(__file__).resolve().parents[1]
NEW = ('website_delivery_qa', 'scoped_ai_delivery')
PRIVATE = 'PRIVATE_REPORT_TEXT_token_alex@private.invalid_$1750_GUARANTEED'


class QualifiedProofTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='price selected proof ')
        self.addCleanup(temporary.cleanup); self.root = Path(temporary.name)
        self.proofs = self.root/'proofs'; self.proofs.mkdir(); copy_proofs(self.proofs)
        self.db = self.root/'fictional.sqlite3'
        self.store, self.opps, self.discovery, self.proposal, self.qual, self.messages = setup_messages(self.db, self.proofs)

    def qualify(self, selected=NEW):
        bundle = self.qual.bundle(1); basis = bundle['basis']; value = empty_assessment(basis['service_kind'])
        value['proof_ids'] = list(selected); value['details']['open_questions'] = PRIVATE
        return self.qual.save(1, expected_revision=bundle['latest']['revision'] if bundle['latest'] else 0,
            expected_opportunity_version=basis['opportunity_version'], expected_enquiry_version=basis['enquiry_version'],
            expected_discovery_revision=basis['discovery_revision'], expected_proof_sha256=bundle['proof_sha256'],
            owner='Riley', assessment=value)['record']

    def options(self):
        values = prepare_values(self.messages); values['options']['include_local_proof'] = True
        return values

    def report_path(self, proof_id):
        return self.proofs/PROOF_SOURCES[proof_id]['path']

    def test_public_and_private_use_same_exact_record_recognizer_and_hash(self):
        rows, _ = load_proofs(self.proofs); public = {r['id']: r for r in snapshot(self.proofs)}
        for private_id, public_id in [('website_capture','website-capture'), ('website_delivery_qa','website-checks'), ('scoped_ai_delivery','ai-rehearsal')]:
            row = next(r for r in rows if r['id'] == private_id)
            self.assertEqual(row['status'], 'AVAILABLE_LOCAL_RECORD')
            self.assertEqual(row['sha256'], public[public_id]['record_sha256'])
            self.assertEqual(set(row), {'id','title','path','establishes','limits','sha256','status'})

    def test_private_report_prose_never_enters_catalog_or_customer_text(self):
        for proof_id in NEW:
            path = self.report_path(proof_id); value = json.loads(path.read_bytes())
            value['private'] = {'email':PRIVATE, 'reply':'<script>'+PRIVATE+'</script>'}
            path.write_text(json.dumps(value))
        self.assertNotIn(PRIVATE, json.dumps(load_proofs(self.proofs)[0]))
        self.qualify(); row = self.messages.prepare(1, **self.options())['record']
        self.assertNotIn(PRIVATE, row['body_text']); self.assertNotIn('<script>', row['body_text'])
        self.assertNotIn('business_setup/', row['body_text']); self.assertNotIn('http', row['body_text'])

    def test_selected_new_proof_has_specific_limits_and_local_walkthrough_without_claims(self):
        qualification = self.qualify(); row = self.messages.prepare(1, **self.options())['record']
        self.assertEqual({p['id'] for p in row['qualification']['proof_snapshots']}, set(NEW))
        self.assertEqual(row['qualification']['proof_snapshots'], qualification['proof_snapshots'])
        for text in ('not a complete accessibility audit', 'nine scripted exercises', 'owner decisions were scripted fixtures',
                     'real model quality remains untested', 'local walkthrough', 'No public demonstration link', 'fictional inputs'):
            self.assertIn(text, row['body_text'])
        for key in ('can_send',): self.assertFalse(row[key])
        self.assertEqual(row['messages_sent'], 0); self.assertEqual(row['model_calls'], 0)
        self.assertEqual(row['authorization_status'], 'NOT_AUTHORIZED')
        self.assertFalse(self.opps.get(1)['sale_verified'])
        self.assertEqual(self.discovery.draft(self.proposal['id'])['price_status'], 'NOT_QUOTED')

    def test_unselected_proof_is_not_described_and_proof_off_remains_off(self):
        self.qualify(['website_delivery_qa']); row = self.messages.prepare(1, **self.options())['record']
        self.assertIn('fictional website pages', row['body_text']); self.assertNotIn('nine scripted exercises', row['body_text'])
        values = prepare_values(self.messages); self.assertFalse(values['options']['include_local_proof'])
        row = self.messages.prepare(1, **values)['record']
        self.assertNotIn('fictional website pages', row['body_text']); self.assertNotIn('local walkthrough', row['body_text'])

    def test_failed_primary_unknown_checks_future_timestamp_and_live_claims_hold_both_views(self):
        for proof_id, public_id, primary in [('website_delivery_qa','website-checks','artifact_and_private_project'),
                                            ('scoped_ai_delivery','ai-rehearsal','scoped_ai_delivery')]:
            path = self.report_path(proof_id); original = path.read_bytes()
            for change in ('unknown_checks', 'failed_check', 'future', 'live'):
                value = json.loads(original); report = value['verification']['browser_suites'][primary]
                if change == 'unknown_checks': report['checks'] = {str(i):True for i in range(len(report['checks']))}
                elif change == 'failed_check': report['checks'][next(iter(report['checks']))] = False
                elif change == 'future': value['executed_at_utc'] = '2999-01-01T00:00:00Z'
                else: value['live_and_commercial_evidence']['public_deployment'] = True
                path.write_text(json.dumps(value))
                self.assertEqual(next(r for r in load_proofs(self.proofs)[0] if r['id']==proof_id)['status'], 'UNAVAILABLE')
                self.assertEqual(next(r for r in snapshot(self.proofs) if r['id']==public_id)['state'], 'UNAVAILABLE')
                with self.assertRaises(EnquiryError): self.qualify([proof_id])
            path.write_bytes(original)

    def test_missing_and_aliased_new_reports_cannot_be_selected(self):
        for proof_id in NEW:
            path = self.report_path(proof_id); original = path.read_bytes(); other = self.root/(proof_id+'.json'); other.write_bytes(original)
            for mode in ('missing','symlink','hardlink','oversized','duplicate_json','nonfinite'):
                path.unlink(missing_ok=True)
                if mode == 'symlink': path.symlink_to(other)
                elif mode == 'hardlink': os.link(other, path)
                elif mode == 'oversized': path.write_bytes(b' ' * 262145)
                elif mode == 'duplicate_json': path.write_bytes(b'{"version":1,"version":1}')
                elif mode == 'nonfinite': path.write_bytes(b'{"value":NaN}')
                with self.subTest(proof_id=proof_id, mode=mode), self.assertRaises(EnquiryError): self.qualify([proof_id])
            path.unlink(); path.write_bytes(original)

    def test_changed_selected_source_preserves_snapshot_and_holds_draft_review(self):
        original_qual = self.qualify(); values = self.options(); original = self.messages.prepare(1, **values)['record']
        reviewed = self.messages.review(1, **review_values(original))['record']
        path = self.report_path('scoped_ai_delivery'); path.write_bytes(path.read_bytes()+b'\n')
        self.assertTrue(self.qual.snapshot(1, original_qual['revision'])['stale'])
        current = self.messages.snapshot(1, original['revision']); self.assertTrue(current['stale'])
        self.assertEqual(current['body_text'], original['body_text']); self.assertEqual(current['reviews'], reviewed['reviews'])
        self.assertEqual(current['qualification']['proof_snapshots'], original_qual['proof_snapshots'])
        with self.assertRaises(EnquiryConflict): self.messages.prepare(1, **self.options())
        with self.assertRaises(EnquiryConflict): self.messages.review(1, **review_values(current))
        self.assertTrue(self.messages.prepare(1, **values)['duplicate'])
        self.qualify(); renewed = self.messages.prepare(1, **self.options())['record']
        self.assertFalse(renewed['stale']); self.assertNotEqual(renewed['basis']['proof_sha256'], original['basis']['proof_sha256'])

    def test_withdrawn_record_requires_explicit_selection_change_without_rewriting_old_draft(self):
        self.qualify(); original = self.messages.prepare(1, **self.options())['record']
        self.report_path('scoped_ai_delivery').unlink()
        with self.assertRaises(EnquiryError): self.qualify()
        self.qualify(['website_delivery_qa']); current = self.messages.prepare(1, **self.options())['record']
        self.assertNotIn('nine scripted exercises', current['body_text'])
        self.assertIn('nine scripted exercises', self.messages.snapshot(1, original['revision'])['body_text'])

    def test_old_four_entry_catalog_becomes_stale_but_exact_history_and_review_survive(self):
        old = {key:value for key,value in PROOF_SOURCES.items() if key not in NEW}
        with patch('engine.price_marketing_qualification.PROOF_SOURCES', old):
            qualification = self.qualify(['website_capture'])
            original = self.messages.prepare(1, **self.options())['record']
            reviewed = self.messages.review(1, **review_values(original))['record']
        self.assertTrue(self.qual.snapshot(1, qualification['revision'])['stale'])
        current = self.messages.snapshot(1, original['revision']); self.assertTrue(current['stale'])
        self.assertEqual(current['body_text'], original['body_text']); self.assertEqual(current['reviews'], reviewed['reviews'])
        with self.assertRaises(EnquiryConflict): self.messages.prepare(1, **self.options())
        self.qualify(); self.assertFalse(self.messages.prepare(1, **self.options())['record']['stale'])

    def test_new_selection_concurrent_duplicates_conflicts_restart_and_reviews(self):
        self.qualify(); values = self.options()
        with ThreadPoolExecutor(max_workers=4) as pool:
            saved = list(pool.map(lambda _: self.messages.prepare(1, **values), range(4)))
        self.assertEqual(sum(not r['duplicate'] for r in saved), 1)
        with self.assertRaises(EnquiryConflict): self.messages.prepare(1, **{**values,'owner':'Different operator'})
        row = saved[0]['record']; review = review_values(row)
        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(lambda _: self.messages.review(1, **review), range(4)))
        self.assertEqual(sum(not r['duplicate'] for r in results), 1)
        restored = SalesMessageStore(QualificationStore(DiscoveryStore(OpportunityStore(EnquiryStore(self.db))), self.proofs))
        self.assertTrue(restored.prepare(1, **values)['duplicate'])
        self.assertEqual(restored.snapshot(1, row['revision'])['body_text'], row['body_text'])
        self.assertEqual(len(restored.snapshot(1, row['revision'])['reviews']), 1)
        self.assertEqual(sum(r['event']=='SALES_MESSAGE_PREPARED' for r in self.opps.history(1)), 1)

    def test_optout_blocks_new_drafts_and_approval_but_allows_unsent_discard(self):
        self.qualify(); original = self.messages.prepare(1, **self.options())['record']
        with self.store._db() as db:
            row = db.execute('SELECT payload_json FROM price_enquiries WHERE id=1').fetchone()
            value = json.loads(row['payload_json']); value['contact_permission'] = False
            db.execute('UPDATE price_enquiries SET payload_json=?,version=version+1 WHERE id=1', (json.dumps(value),))
        with self.assertRaises(EnquiryConflict): self.messages.prepare(1, **self.options())
        with self.assertRaises(EnquiryConflict): self.messages.review(1, **review_values(original))
        row = self.messages.review(1, **review_values(original, disposition='DISCARDED'))['record']
        self.assertEqual(row['review_status'], 'DISCARDED'); self.assertEqual(row['messages_sent'], 0)

    def test_clean_extracted_desktop_has_six_records_shared_recognizer_and_no_public_raw_reports(self):
        from tools.build_price_marketing_desktop import build_desktop
        destination = self.root/'desktop'; build_desktop(ROOT, destination)
        code = "import sys,json;sys.path.insert(0,sys.argv[1]);from engine.price_marketing_qualification import load_proofs;rows,_=load_proofs(sys.argv[1]);print(json.dumps(rows))"
        result = subprocess.run([sys.executable,'-I','-c',code,str(destination)],cwd=self.root,capture_output=True,text=True,check=True)
        rows = json.loads(result.stdout); self.assertEqual(len(rows),6)
        self.assertTrue(all(r['status']=='AVAILABLE_LOCAL_RECORD' for r in rows))
        self.assertTrue((destination/'price_marketing_proof.py').is_file())
        self.assertEqual(len(list((destination/'business_setup/website').iterdir())),6)
        self.assertFalse(any(p.suffix in {'.json','.sqlite3','.md'} for p in (destination/'business_setup/website').iterdir()))


if __name__ == '__main__': unittest.main()
