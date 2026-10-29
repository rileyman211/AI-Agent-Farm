"""Internal qualification decisions and durable evidence, with fictional data only."""
import copy
from concurrent.futures import ThreadPoolExecutor
from datetime import date
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from engine.price_marketing_enquiries import EnquiryConflict, EnquiryError, EnquiryStore
from engine.price_marketing_discovery import DiscoveryStore
from engine.price_marketing_opportunities import OpportunityStore
from engine.price_marketing_qualification import (DETAILS, PROOF_SOURCES, ROOT, SIGNALS,
    QualificationStore, assess_fit, empty_assessment, load_proofs, validate_assessment)
from test_price_marketing_readiness import setup_proposal


def copy_proofs(root):
    for definition in PROOF_SOURCES.values():
        target = root / definition['path']
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes((ROOT / definition['path']).read_bytes())


def candidate(service='WEBSITE'):
    value = empty_assessment(service)
    value['decision'] = {'WEBSITE': 'WEBSITE_ONLY', 'AI_WORKFLOW': 'AI_CANDIDATE',
                         'WEBSITE_AND_AI': 'WEBSITE_AND_AI_CANDIDATE'}[service]
    value['signals'] = {key: 'REPORTED_YES' for key in SIGNALS}
    value['details'] = {key: 'Fictional report: ' + key for key in DETAILS}
    value.update(page_count=4 if service != 'AI_WORKFLOW' else None,
                 integration_count=2 if service != 'WEBSITE' else None,
                 proof_ids=['website_capture'])
    return value


def fixture_baseline():
    return dict(mode='SIMULATED_FIXTURE', start_date='2026-10-01', end_date='2026-10-07',
                enquiry_count=10, median_human_response_minutes=30, unowned_count=2,
                reference='Fictional fixture count and period; not actual measurement.')


class QualificationDecisionTests(unittest.TestCase):
    def setUp(self):
        self.scope = dict(problem='Fictional buyer needs an accountable enquiry handoff.', service_kind='WEBSITE')

    def result(self, value, service=None):
        scope = {**self.scope, **({'service_kind': service} if service else {})}
        return assess_fit(scope, validate_assessment(value, 'SYNTHETIC'))

    def test_unknowns_remain_gaps_without_invented_volume_roi_or_readiness(self):
        value = empty_assessment('WEBSITE')
        result = self.result(value)
        self.assertEqual(result['status'], 'NEEDS_DISCOVERY')
        self.assertTrue(any('decision contact' in text for text in result['gaps']))
        self.assertTrue(any('Baseline is unknown' in text for text in result['warnings']))
        for key in ('buyer_verified', 'live_readiness_verified', 'price_approved', 'can_send', 'can_start_delivery'):
            self.assertFalse(result[key])
        self.assertIsNone(value['baseline']['enquiry_count'])

    def test_website_candidate_does_not_require_or_infer_an_ai_provider(self):
        value = candidate()
        value['signals'].update(provider_permission='REPORTED_NO', repeatable_task='REPORTED_NO', commercial_interest='UNKNOWN')
        value['details']['provider'] = ''
        result = self.result(value)
        self.assertEqual(result['status'], 'CANDIDATE_UNVERIFIED')
        self.assertEqual(result['gaps'], [])
        self.assertTrue(any('Buyer interest is unknown' in text for text in result['warnings']))
        self.assertFalse(result['buyer_verified'])

    def test_ai_and_combined_candidates_remain_unverified_with_explicit_fixture_baseline(self):
        for service in ('AI_WORKFLOW', 'WEBSITE_AND_AI'):
            value = candidate(service)
            value['baseline'] = fixture_baseline()
            result = self.result(value, service)
            self.assertEqual(result['status'], 'CANDIDATE_UNVERIFIED')
            self.assertTrue(any('SIMULATED_FIXTURE' in text for text in result['warnings']))
            self.assertFalse(result['live_readiness_verified'])
            self.assertFalse(result['price_approved'])

    def test_denied_permissions_restricted_work_excess_scope_and_wrong_service_hold(self):
        changes = [lambda v: v['signals'].update(data_permission='REPORTED_NO'),
                   lambda v: v['signals'].update(commercial_interest='REPORTED_NO'),
                   lambda v: v.update(restricted_actions=['AUTONOMOUS_QUOTES_BOOKINGS']),
                   lambda v: v.update(page_count=5)]
        for change in changes:
            value = candidate();change(value)
            self.assertEqual(self.result(value)['status'], 'HOLD_FOR_REVIEW')
        value = candidate('AI_WORKFLOW');value['integration_count'] = 3
        self.assertEqual(self.result(value, 'AI_WORKFLOW')['status'], 'HOLD_FOR_REVIEW')
        value = candidate('AI_WORKFLOW')
        self.assertEqual(self.result(value, 'WEBSITE')['status'], 'HOLD_FOR_REVIEW')
        value['signals']['source_access'] = 'UNKNOWN'
        self.assertEqual(self.result(value, 'AI_WORKFLOW')['status'], 'NEEDS_DISCOVERY')
        for decision in ('PAUSED', 'NOT_A_FIT'):
            value['decision'] = decision
            self.assertEqual(self.result(value, 'AI_WORKFLOW')['status'], decision)

    def test_baseline_requires_coherent_dates_counts_and_simulation_attribution(self):
        baseline = fixture_baseline()
        changes = [dict(mode='OPERATOR_RECORDED_UNVERIFIED'), dict(end_date='2026-09-30'),
                   dict(end_date='2999-01-01'), dict(start_date='2026-02-30'), dict(enquiry_count=True),
                   dict(enquiry_count=0), dict(unowned_count=11), dict(reference=''),
                   dict(mode='UNKNOWN'), dict(median_human_response_minutes=1.5), dict(enquiry_count=None)]
        with patch('engine.price_marketing_qualification._today', return_value=date(2026, 10, 27)):
            for change in changes:
                value = candidate();value['baseline'] = {**baseline, **change}
                with self.subTest(change=change), self.assertRaises(EnquiryError):validate_assessment(value, 'SYNTHETIC')
            value = candidate();value['baseline'] = {**baseline, 'enquiry_count': 0, 'unowned_count': 0, 'median_human_response_minutes': None}
            self.assertEqual(validate_assessment(value, 'SYNTHETIC')['baseline']['enquiry_count'], 0)
            value['baseline'] = {**baseline, 'mode': 'OPERATOR_RECORDED_UNVERIFIED'}
            self.assertEqual(validate_assessment(value, 'LOCAL_UNVERIFIED')['baseline']['mode'], 'OPERATOR_RECORDED_UNVERIFIED')

    def test_strict_fields_and_unhashable_or_typed_verified_flags_are_rejected(self):
        for service in ([], {}, True, None, 'OTHER'):
            with self.assertRaises(EnquiryError):empty_assessment(service)
        mutations = [lambda v: v.update(buyer_verified=True), lambda v: v.update(decision=[]),
            lambda v: v.update(page_count=True), lambda v: v.update(integration_count=11),
            lambda v: v.update(page_count=0), lambda v: v['signals'].update(source_access=[]),
            lambda v: v['details'].update(review_owner='x' * 241),
            lambda v: v.update(proof_ids=['../../private']), lambda v: v.update(proof_ids=[[]]),
            lambda v: v.update(proof_ids=['website_capture', 'website_capture']),
            lambda v: v.update(restricted_actions=['UNKNOWN']),
            lambda v: v['baseline'].update(measured=True)]
        for mutate in mutations:
            value = candidate();mutate(value)
            with self.assertRaises(EnquiryError):validate_assessment(value, 'SYNTHETIC')


class QualificationProofTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='price qualification proof ')
        self.addCleanup(temporary.cleanup);self.root = Path(temporary.name)
        copy_proofs(self.root)

    def test_reviewed_reports_return_finite_metadata_not_report_contents(self):
        proofs, fingerprint = load_proofs(self.root)
        self.assertEqual({row['id'] for row in proofs}, set(PROOF_SOURCES))
        self.assertTrue(all(row['status'] == 'AVAILABLE_LOCAL_RECORD' for row in proofs))
        self.assertEqual(len(fingerprint), 64)
        for row in proofs:
            self.assertEqual(set(row), {'id', 'title', 'path', 'establishes', 'limits', 'sha256', 'status'})
            self.assertIn('Does not establish real model behavior', row['limits'])

    def test_empty_unrelated_failed_or_inconsistent_reports_cannot_be_selected_as_proof(self):
        for proof_id, definition in PROOF_SOURCES.items():
            path = self.root / definition['path'];original = path.read_bytes()
            for raw in (b'{}', b'[]', b'{"checks":{"fake":true}}', b'{"scope":"x","scope":"y"}'):
                path.write_bytes(raw)
                rows, _ = load_proofs(self.root)
                self.assertEqual(next(row for row in rows if row['id'] == proof_id)['status'], 'UNAVAILABLE')
            data = json.loads(original)
            if proof_id == 'enquiry_review':data['checks'][0]['passed'] = False
            elif proof_id == 'website_capture':data['python']['failures'] = 1
            elif proof_id in {'client_site_starter','website_delivery_qa','scoped_ai_delivery'}:data['verification']['python_tests'] += 1
            else:data['browser_checks']['passed'] += 1
            path.write_text(json.dumps(data))
            self.assertEqual(next(row for row in load_proofs(self.root)[0] if row['id'] == proof_id)['status'], 'UNAVAILABLE')
            path.write_bytes(original)

    def test_missing_alias_and_oversized_sources_are_unavailable_without_arbitrary_reads(self):
        path = self.root / PROOF_SOURCES['website_capture']['path'];original = path.read_bytes()
        target = self.root / 'outside.json';target.write_bytes(original)
        path.unlink();path.symlink_to(target)
        self.assertEqual(next(row for row in load_proofs(self.root)[0] if row['id'] == 'website_capture')['status'], 'UNAVAILABLE')
        path.unlink();os.link(target, path)
        self.assertEqual(next(row for row in load_proofs(self.root)[0] if row['id'] == 'website_capture')['status'], 'UNAVAILABLE')
        path.unlink();path.write_bytes(b' ' * 262145)
        self.assertEqual(next(row for row in load_proofs(self.root)[0] if row['id'] == 'website_capture')['status'], 'UNAVAILABLE')
        path.unlink()
        self.assertEqual(next(row for row in load_proofs(self.root)[0] if row['id'] == 'website_capture')['status'], 'UNAVAILABLE')


class QualificationPersistenceTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='price qualification ')
        self.addCleanup(temporary.cleanup);self.root = Path(temporary.name)
        self.proofs = self.root / 'proofs';self.proofs.mkdir();copy_proofs(self.proofs)
        self.path = self.root / 'fictional.sqlite3'
        self.store,self.opps,self.discovery,self.draft = setup_proposal(self.path)
        self.revise_scope(problem='Fictional website needs an accountable enquiry handoff.')
        self.qual = QualificationStore(self.discovery, self.proofs)

    def revise_scope(self, **changes):
        latest = self.discovery.bundle(1)['latest_discovery'];value = copy.deepcopy(latest['discovery']);value.update(changes)
        return self.discovery.save(1, expected_revision=latest['revision'], expected_opportunity_version=1,
            expected_enquiry_version=2, owner='Riley', discovery=value)

    def values(self, **changes):
        bundle = self.qual.bundle(1);basis = bundle['basis']
        value = dict(expected_revision=bundle['latest']['revision'] if bundle['latest'] else 0,
            expected_opportunity_version=basis['opportunity_version'], expected_enquiry_version=basis['enquiry_version'],
            expected_discovery_revision=basis['discovery_revision'], expected_proof_sha256=bundle['proof_sha256'],
            owner='Riley', assessment=candidate())
        value.update(changes);return value

    def test_reads_do_not_create_qualification_or_verify_commercial_facts(self):
        self.assertIsNone(self.qual.bundle(1)['latest']);self.assertEqual(self.qual.bundle(1)['history'], [])
        with self.assertRaises(EnquiryError):self.qual.bundle(99)
        self.assertEqual(self.discovery.draft(self.draft['id'])['price_status'], 'NOT_QUOTED')
        self.assertFalse(self.opps.get(1)['sale_verified'])

    def test_save_snapshots_exact_scope_selected_proof_and_inherited_action_only(self):
        record = self.qual.save(1, **self.values())['record']
        self.assertEqual(record['result']['status'], 'CANDIDATE_UNVERIFIED')
        self.assertEqual(record['evidence_mode'], 'SIMULATED_RECORD')
        self.assertEqual(record['discovery']['problem'], 'Fictional website needs an accountable enquiry handoff.')
        self.assertEqual(record['discovery_sha256'], self.qual.bundle(1)['basis']['discovery_sha256'])
        self.assertEqual([proof['id'] for proof in record['proof_snapshots']], ['website_capture'])
        self.assertIn('NO VERIFIED BUYER DEMAND / NO LIVE AI OR SALE', record['brief_text'])
        self.assertIn(self.opps.get(1)['next_action'], record['brief_text'])
        self.assertIn('2026-10-28', record['brief_text'])
        self.assertNotIn(PROOF_SOURCES['delivery_costing']['title'], record['brief_text'])
        self.assertIn(PROOF_SOURCES['website_capture']['limits'], record['brief_text'])
        for key in ('can_send', 'buyer_verified', 'price_approved', 'can_start_delivery'):self.assertFalse(record[key])
        self.assertEqual(self.discovery.draft(self.draft['id'])['body_sha256'], self.draft['body_sha256'])

    def test_partial_unknown_save_with_unavailable_unselected_proof_does_not_invent_brief(self):
        for definition in PROOF_SOURCES.values():(self.proofs / definition['path']).unlink()
        values = self.values(assessment=empty_assessment('WEBSITE'))
        record = self.qual.save(1, **values)['record']
        self.assertEqual(record['result']['status'], 'NEEDS_DISCOVERY')
        self.assertEqual(record['proof_snapshots'], [])
        self.assertIn('No local proof selected', record['brief_text'])
        values = self.values();values['expected_revision'] = 1
        with self.assertRaises(EnquiryError):self.qual.save(1, **values)
        self.assertEqual(len(self.qual.bundle(1)['history']), 1)

    def test_replay_concurrency_restart_and_conflict_produce_one_revision_and_audit(self):
        values = self.values()
        with ThreadPoolExecutor(max_workers=4) as pool:results = list(pool.map(lambda _: self.qual.save(1, **values), range(4)))
        self.assertEqual(sum(not row['duplicate'] for row in results), 1)
        self.assertEqual(len(self.qual.bundle(1)['history']), 1)
        self.assertEqual(sum(row['event'] == 'SERVICE_QUALIFICATION_SAVED' for row in self.opps.history(1)), 1)
        restored = QualificationStore(DiscoveryStore(OpportunityStore(EnquiryStore(self.path))), self.proofs)
        self.assertEqual(restored.snapshot(1, 1)['brief_text'], results[0]['record']['brief_text'])
        self.assertTrue(restored.save(1, **values)['duplicate'])
        with self.assertRaises(EnquiryConflict):self.qual.save(1, **{**values, 'owner': 'Another preparer'})
        self.assertEqual(len(self.qual.bundle(1)['history']), 1)

    def test_changed_discovery_and_proof_keep_original_snapshots_and_reconcile_old_request(self):
        values = self.values();first = self.qual.save(1, **values)['record']
        self.revise_scope(problem='A revised fictional problem.')
        changed = self.values(expected_discovery_revision=2)
        with self.assertRaises(EnquiryConflict):self.qual.save(1, **changed)
        proof_path = self.proofs / PROOF_SOURCES['website_capture']['path']
        proof_path.write_bytes(proof_path.read_bytes() + b'\n')
        snapshot = self.qual.snapshot(1, 1)
        self.assertTrue(snapshot['stale']);self.assertEqual(snapshot['brief_text'], first['brief_text'])
        self.assertEqual(snapshot['proof_snapshots'], first['proof_snapshots'])
        self.assertTrue(self.qual.save(1, **values)['duplicate'])
        with self.assertRaises(EnquiryConflict):self.qual.save(1, **self.values(expected_proof_sha256=first['proof_sha256']))
        second = self.qual.save(1, **self.values())['record']
        self.assertEqual(second['revision'], 2);self.assertFalse(second['stale'])
        self.assertNotEqual(second['proof_snapshots'][0]['sha256'], first['proof_snapshots'][0]['sha256'])

    def test_closed_and_optout_sources_hold_new_saves_and_preserve_old_replay(self):
        values = self.values();self.qual.save(1, **values)
        self.store.review(1, expected_version=2, disposition='CLOSED', owner='Riley', note='Fictional source closed.')
        self.assertTrue(self.qual.bundle(1)['latest']['stale'])
        with self.assertRaises(EnquiryConflict):self.qual.save(1, **self.values())
        self.assertTrue(self.qual.save(1, **values)['duplicate'])
        # Simulate a durable incoming source opt-out; it stays held even if the
        # visible disposition label is READY_FOR_DISCOVERY.
        with self.store._db() as db:
            row = db.execute('SELECT payload_json FROM price_enquiries WHERE id=1').fetchone()
            payload = json.loads(row['payload_json']);payload['contact_permission'] = False
            db.execute("UPDATE price_enquiries SET payload_json=?,status='READY_FOR_DISCOVERY',version=version+1 WHERE id=1", (json.dumps(payload),))
        self.assertFalse(self.opps.get(1)['source_ready'])
        with self.assertRaises(EnquiryConflict):self.qual.save(1, **self.values())
        self.assertTrue(self.qual.save(1, **values)['duplicate'])
        self.assertEqual(len(self.qual.bundle(1)['history']), 1)

    def test_missing_discovery_and_stale_versions_proofs_reject_new_save(self):
        values = self.values()
        for changes in ({'expected_opportunity_version': 9}, {'expected_enquiry_version': 9},
                        {'expected_discovery_revision': 9}, {'expected_proof_sha256': '0' * 64}):
            with self.assertRaises(EnquiryConflict):self.qual.save(1, **{**values, **changes})
        with self.store._db() as db:db.execute('DELETE FROM price_discovery_revisions WHERE opportunity_id=1')
        self.assertIsNone(self.qual.bundle(1)['basis'])
        with self.assertRaises(EnquiryConflict):self.qual.save(1, **values)
        self.assertEqual(self.qual.bundle(1)['history'], [])

    def test_audit_failure_rolls_back_the_revision_and_brief(self):
        with patch.object(self.opps, '_event', side_effect=sqlite3.OperationalError('fixture failure')):
            with self.assertRaises(sqlite3.OperationalError):self.qual.save(1, **self.values())
        self.assertEqual(self.qual.bundle(1)['history'], [])
        self.assertEqual(self.qual.save(1, **self.values())['record']['revision'], 1)


if __name__ == '__main__':unittest.main()
