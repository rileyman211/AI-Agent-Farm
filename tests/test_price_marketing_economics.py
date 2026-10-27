"""Meaningful internal-cost math and durable scope-bound estimates; fictional data."""
import copy
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from engine.price_marketing_economics import CATALOG, EconomicsStore, assumptions_for, calculate, load_catalog, validate_catalog
from engine.price_marketing_enquiries import EnquiryError, EnquiryConflict, EnquiryStore
from engine.price_marketing_opportunities import OpportunityStore
from engine.price_marketing_discovery import DiscoveryStore
from test_price_marketing_readiness import setup_proposal


class EconomicsCalculationTests(unittest.TestCase):
    def setUp(self):
        self.catalog = load_catalog()

    def test_bounded_options_reproduce_legacy_ai_models_without_prices_becoming_approved(self):
        expected = {'website_starter': (840, 76000, 190000), 'ai_enquiry_pilot': (720, 70000, 175000),
                    'website_care': (120, 12000, 30000), 'ai_care': (240, 28000, 70000)}
        for key, values in expected.items():
            result = calculate(self.catalog, assumptions_for(self.catalog, key))
            self.assertEqual((result['delivery_minutes'], result['direct_cost_cents'], result['modeled_target_price_cents']), values)
            self.assertFalse(result['price_approved'])
            self.assertFalse(result['can_send'])
            self.assertFalse(result['can_start_delivery'])
            self.assertEqual(result['scope_match_status'], 'OWNER_REVIEW_REQUIRED')
            self.assertEqual(result['price_status'], 'INTERNAL_ESTIMATE_NOT_QUOTED')
            self.assertIsNone(result['review_price_cents'])
            self.assertEqual(result['margin_bp'], 6000)
        ai = self.catalog['offers']['ai_enquiry_pilot']
        self.assertEqual(next(row['minutes'] for row in ai['tasks'] if row['id'] == 'stabilization'), 120)
        self.assertTrue(any('two' in text for text in ai['inclusions']))

    def test_fee_rounding_meets_target_with_first_sufficient_cent(self):
        for margin, fee, fixed in ((6000, 290, 30), (1000, 3000, 1), (9500, 499, 87), (0, 1, 0)):
            a = assumptions_for(self.catalog, 'ai_care')
            a.update(target_margin_bp=margin, processing_fee_bp=fee, fixed_fees_cents=fixed)
            result = calculate(self.catalog, a)
            price = result['modeled_target_price_cents']
            direct = result['direct_cost_cents']
            def contribution(value):return value - direct - ((value * fee + 9999) // 10000) - fixed
            self.assertGreaterEqual(contribution(price) * 10000, price * margin)
            self.assertLess(contribution(price - 1) * 10000, (price - 1) * margin)
            self.assertEqual(result['processing_fees_cents'], ((price * fee + 9999) // 10000) + fixed)

    def test_labor_and_tools_are_integer_cents_with_explicit_client_paid_treatment(self):
        a = assumptions_for(self.catalog, 'website_care')
        a['task_minutes'] = {key: int(index == 0) for index, key in enumerate(a['task_minutes'])}
        a.update(client_pays_tools=True, contractor_cents=123)
        result = calculate(self.catalog, a)
        self.assertEqual(result['labor_cents'], 84)  # one minute at $50/h rounds upward
        self.assertEqual(result['agency_tools_cents'], 0)
        self.assertEqual(result['direct_cost_cents'], 207)
        self.assertTrue(any('client-paid' in text for text in result['warnings']))

    def test_entered_review_price_exposes_low_margin_and_loss_without_creating_quote(self):
        a = assumptions_for(self.catalog, 'ai_enquiry_pilot')
        a['review_price_cents'] = 10000
        result = calculate(self.catalog, a)
        self.assertEqual(result['calculation_price_cents'], 10000)
        self.assertEqual(result['modeled_target_price_cents'], 175000)
        self.assertEqual(result['contribution_cents'], -60000)
        self.assertEqual(result['margin_bp'], -60000)
        self.assertTrue(any('below' in text for text in result['warnings']))
        self.assertEqual(result['price_basis'], 'ENTERED_INTERNAL_REVIEW_PRICE')
        self.assertFalse(result['price_approved'])

    def test_hypothetical_capacity_reproduces_prior_mix_and_exposes_overcommitment(self):
        a = assumptions_for(self.catalog, 'ai_enquiry_pilot')
        a['planned_mix']['ai_care'] = 10
        capacity = calculate(self.catalog, a)['capacity']
        self.assertEqual((capacity['usable_minutes'], capacity['planned_minutes'], capacity['remaining_minutes']), (3840, 3120, 720))
        self.assertFalse(capacity['over_capacity'])
        a['planned_mix']['website_starter'] = 2
        result = calculate(self.catalog, a)
        self.assertTrue(result['capacity']['over_capacity'])
        self.assertTrue(any('exceeds' in text for text in result['warnings']))
        a['task_minutes']['discovery'] += 15
        row = next(row for row in calculate(self.catalog, a)['capacity']['mix'] if row['offer_id'] == 'ai_enquiry_pilot')
        self.assertEqual(row['minutes_per_unit'], 735)
        self.assertEqual(row['basis'], 'SELECTED_ESTIMATE')

    def test_invalid_unbounded_and_claimed_approval_inputs_are_rejected(self):
        base = assumptions_for(self.catalog, 'website_starter')
        changes = [('approved_price', True), ('hourly_cost_cents', True), ('hourly_cost_cents', 1.5),
            ('hourly_cost_cents', 0), ('processing_fee_bp', -1), ('target_margin_bp', 9999),
            ('reserve_bp', 10000), ('review_price_cents', False), ('review_price_cents', 0),
            ('review_price_cents', 1.1), ('client_pays_tools', 1), ('monthly_capacity_minutes', 48001),
            ('offer_id', []), ('fixed_fees_cents', 100000001)]
        for key, value in changes:
            a = copy.deepcopy(base)
            a[key] = value
            with self.subTest(key=key, value=value), self.assertRaises(EnquiryError):
                calculate(self.catalog, a)
        for change in ({'unknown': 5}, {key: 0 for key in base['task_minutes']}, {**base['task_minutes'], 'discovery': True}):
            a = copy.deepcopy(base)
            a['task_minutes'] = change
            with self.assertRaises(EnquiryError):calculate(self.catalog, a)
        a = copy.deepcopy(base)
        a.update(target_margin_bp=8000, processing_fee_bp=2000)
        with self.assertRaises(EnquiryError):calculate(self.catalog, a)
        a = copy.deepcopy(base)
        a['planned_mix']['ai_care'] = 101
        with self.assertRaises(EnquiryError):calculate(self.catalog, a)

    def test_catalog_is_strict_and_bad_local_files_are_rejected(self):
        for mutate in (lambda c: c.update(status='APPROVED'),
                       lambda c: c['defaults'].update(hourly_cost_cents=True),
                       lambda c: c['offers']['ai_care'].update(billing='ONCE'),
                       lambda c: c['offers']['ai_care']['tasks'].append(c['offers']['ai_care']['tasks'][0])):
            c = copy.deepcopy(self.catalog)
            mutate(c)
            with self.assertRaises(EnquiryError):validate_catalog(c)
        with tempfile.TemporaryDirectory(prefix='price catalog ') as temporary:
            root = Path(temporary)
            p = root / 'catalog.json'
            for content in ('{"version":1,"version":1}', '[]', 'x' * 65537):
                p.write_text(content)
                with self.assertRaises(EnquiryError):load_catalog(p)
            p.write_text(CATALOG.read_text())
            linked = root / 'linked.json'
            linked.symlink_to(p)
            with self.assertRaises(EnquiryError):load_catalog(linked)
            linked.unlink()
            os.link(p, linked)
            with self.assertRaises(EnquiryError):load_catalog(p)


class EconomicsPersistenceTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='price offer estimates ')
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.path = self.root / 'fictional.sqlite3'
        self.catalog_path = self.root / 'catalog.json'
        self.catalog_path.write_text(CATALOG.read_text())
        self.store, self.opps, self.discovery, self.draft = setup_proposal(self.path)
        self.economics = EconomicsStore(self.discovery, self.catalog_path)

    def values(self, **changes):
        bundle = self.economics.bundle(1)
        basis = bundle['basis']
        result = dict(expected_revision=bundle['latest']['revision'] if bundle['latest'] else 0,
            expected_opportunity_version=basis['opportunity_version'], expected_enquiry_version=basis['enquiry_version'],
            expected_discovery_revision=basis['discovery_revision'], expected_catalog_sha256=bundle['catalog_sha256'],
            owner='Riley', assumptions=assumptions_for(bundle['catalog'], 'website_starter'))
        result.update(changes)
        return result

    def revise_scope(self, **changes):
        latest = self.discovery.bundle(1)['latest_discovery']
        value = copy.deepcopy(latest['discovery'])
        value.update(changes)
        return self.discovery.save(1, expected_revision=latest['revision'], expected_opportunity_version=1,
            expected_enquiry_version=2, owner='Riley', discovery=value)

    def test_reads_create_no_estimate_and_saved_snapshot_does_not_price_proposal(self):
        self.assertIsNone(self.economics.bundle(1)['latest'])
        self.assertEqual(self.economics.bundle(1)['history'], [])
        value = self.economics.save(1, **self.values())['record']
        self.assertEqual(value['result']['modeled_target_price_cents'], 190000)
        self.assertEqual(value['discovery']['deliverables'], ['One agreed page.'])
        self.assertFalse(value['price_approved'])
        self.assertFalse(value['stale'])
        self.assertEqual(value['evidence_mode'], 'SIMULATED_RECORD')
        self.assertEqual(self.discovery.draft(self.draft['id'])['price_status'], 'NOT_QUOTED')
        self.assertNotIn('1900', self.discovery.draft(self.draft['id'])['body_text'])
        self.assertFalse(self.opps.get(1)['sale_verified'])

    def test_restart_and_exact_replay_preserve_one_record_and_snapshot(self):
        values = self.values()
        first = self.economics.save(1, **values)['record']
        restored = EconomicsStore(DiscoveryStore(OpportunityStore(EnquiryStore(self.path))), self.catalog_path)
        self.assertTrue(restored.save(1, **values)['duplicate'])
        self.assertEqual(restored.snapshot(1, 1), first)
        with self.assertRaises(EnquiryConflict):restored.save(1, **dict(values, owner='Another owner'))
        self.assertEqual(len(restored.bundle(1)['history']), 1)

    def test_concurrent_duplicate_and_audit_failure_are_atomic(self):
        values = self.values()
        with patch.object(self.opps, '_event', side_effect=RuntimeError('Fixture audit failure')):
            with self.assertRaises(RuntimeError):self.economics.save(1, **values)
        self.assertIsNone(self.economics.bundle(1)['latest'])
        with ThreadPoolExecutor(max_workers=5) as pool:
            results = list(pool.map(lambda _: self.economics.save(1, **values), range(5)))
        self.assertEqual(sum(not value['duplicate'] for value in results), 1)
        self.assertEqual(len(self.economics.bundle(1)['history']), 1)

    def test_scope_revision_marks_old_estimate_stale_and_keeps_original_snapshot(self):
        self.economics.save(1, **self.values())
        self.revise_scope(deliverables=['A revised fictional scoped page.'])
        old = self.economics.snapshot(1, 1)
        self.assertTrue(old['stale'])
        self.assertEqual(old['discovery']['deliverables'], ['One agreed page.'])
        newer = self.economics.save(1, **self.values())['record']
        self.assertEqual(newer['revision'], 2)
        self.assertNotEqual(newer['discovery_sha256'], old['discovery_sha256'])
        self.assertFalse(newer['stale'])

    def test_source_and_opportunity_versions_and_holds_block_new_estimates(self):
        for changes in ({'expected_opportunity_version':2}, {'expected_enquiry_version':1},
                        {'expected_discovery_revision':99}, {'expected_catalog_sha256':'0' * 64}):
            with self.assertRaises(EnquiryConflict):self.economics.save(1, **self.values(**changes))
        self.economics.save(1, **self.values())
        self.store.review(1, expected_version=2, disposition='CLOSED', owner='Riley', note='Fictional hold.')
        self.assertTrue(self.economics.bundle(1)['latest']['stale'])
        with self.assertRaises(EnquiryConflict):self.economics.save(1, **self.values())

    def test_service_mismatch_and_incomplete_discovery_are_not_accepted_as_scope_fit(self):
        values = self.values()
        values['assumptions'] = assumptions_for(self.economics.bundle(1)['catalog'], 'ai_care')
        with self.assertRaises(EnquiryError):self.economics.save(1, **values)
        self.revise_scope(service_kind='WEBSITE_AND_AI')
        row = self.economics.save(1, **self.values(assumptions=values['assumptions']))['record']
        self.assertEqual(row['scope_match_status'], 'OWNER_REVIEW_REQUIRED')
        self.revise_scope(client_inputs=[])
        with self.assertRaises(EnquiryError):self.economics.save(1, **self.values())

    def test_catalog_changes_mark_old_rows_stale_but_preserve_original_costs(self):
        values = self.values()
        first = self.economics.save(1, **values)['record']
        catalog = load_catalog(self.catalog_path)
        catalog['defaults']['hourly_cost_cents'] = 6000
        self.catalog_path.write_text(json.dumps(catalog))
        latest = self.economics.bundle(1)['latest']
        self.assertTrue(latest['stale'])
        self.assertEqual(latest['catalog']['defaults']['hourly_cost_cents'], 5000)
        self.assertEqual(latest['result']['direct_cost_cents'], first['result']['direct_cost_cents'])
        with self.assertRaises(EnquiryConflict):self.economics.save(1, **dict(values, expected_revision=1))
        updated = self.economics.save(1, **self.values())['record']
        self.assertEqual(updated['result']['direct_cost_cents'], 90000)
        self.assertFalse(updated['stale'])

    def test_exact_old_replay_survives_catalog_task_change_without_new_estimate(self):
        values = self.values()
        self.economics.save(1, **values)
        catalog = load_catalog(self.catalog_path)
        catalog['offers']['website_starter']['tasks'][0]['id'] = 'new_discovery'
        self.catalog_path.write_text(json.dumps(catalog))
        replay = self.economics.save(1, **values)
        self.assertTrue(replay['duplicate'])
        self.assertTrue(replay['record']['stale'])
        self.assertEqual(len(self.economics.bundle(1)['history']), 1)
        new_request = dict(values, assumptions=assumptions_for(catalog, 'website_starter'))
        with self.assertRaises(EnquiryConflict):self.economics.save(1, **new_request)

    def test_missing_scope_invalid_owner_and_snapshot_lookup_do_not_create_record(self):
        with self.assertRaises(EnquiryError):self.economics.save(1, **self.values(owner=' '))
        with self.assertRaises(EnquiryError):self.economics.snapshot(1, 1)
        with self.assertRaises(EnquiryError):self.economics.snapshot(2, 1)
        with self.store._db() as db:
            db.execute('DELETE FROM price_proposal_drafts')
            db.execute('DELETE FROM price_discovery_revisions')
        self.assertIsNone(self.economics.bundle(1)['basis'])
        with self.assertRaises(EnquiryConflict):self.economics.save(1, expected_revision=0,
            expected_opportunity_version=1, expected_enquiry_version=2, expected_discovery_revision=1,
            expected_catalog_sha256=self.economics.bundle(1)['catalog_sha256'], owner='Riley',
            assumptions=assumptions_for(self.economics.bundle(1)['catalog'], 'website_starter'))


if __name__ == '__main__':
    unittest.main()
