"""Catalog facts must survive the physical demand-ranking to offer queue handoff."""

import json
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path

from engine.packs import WorkflowPackRegistry
from engine.queueing import AutomationQueue
from engine.state import StateStore
from tests.test_service_demand_factory import FakeEngine, default_state


ROOT = Path(__file__).resolve().parents[1]
MISSING = object()


class ServiceOfferAuthorityTests(unittest.TestCase):
    def catalog(self):
        return json.loads((ROOT / 'config' / 'service_demand_monitor.json').read_text(encoding='utf-8'))

    def candidate(self, service_id='local_promo_copy', score=88):
        return {
            'service_id': service_id,
            'service_name': 'Invented premium concierge service',
            'score_0_100': score,
            'decision': 'OPTIMIZE_NOW',
            'evidence_urls': ['https://example.com/category', 'https://example.org/comparable'],
            'evidence_summary': 'Synthetic public supply comparison; no observed sales.',
            'visible_competition': 'high',
            'visible_price_band': '$1-$500',
            'current_price_usd': 1,
            'premium_price_usd': 2,
            'channels': ['Unapproved model-suggested channel'],
            'optimization_brief': 'Proposed headline test; owner review required before any live change.',
        }

    @contextmanager
    def fixture(self, catalog=None, candidates=None):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            policy = self.catalog() if catalog is None else catalog
            (base / 'config').mkdir()
            (base / 'config' / 'service_demand_monitor.json').write_text(json.dumps(policy), encoding='utf-8')
            store = StateStore(base / 'state.json', default_state)
            engine = FakeEngine(store)
            packs = WorkflowPackRegistry(ROOT / 'config' / 'workflow_packs.json')
            queue = AutomationQueue(base / 'data' / 'automation.sqlite3', packs, engine, store)
            mission = {'id': 'authority-monitor', 'status': 'COMPLETE',
                       'workflow_pack': {'pack_id': 'service_demand_monitor'}, 'steps': []}
            with store.lock:
                store.state['missions'].append(mission)
                store.save()
            rows = candidates if candidates is not None else [self.candidate()]
            output = engine.workspace.root(mission['id']) / 'output'
            output.mkdir()
            (output / 'service_demand_rankings.json').write_text(json.dumps({
                'candidates': rows,
                'recommendation': {'top_service_id': rows[0]['service_id']} if rows else {},
            }), encoding='utf-8')
            try:
                yield queue, store, packs, engine, mission['id']
            finally:
                queue.stop()

    def test_candidate_cannot_override_catalog_facts_in_compiled_offer(self):
        for service_id in ('local_promo_copy', 'local_seo_gbp_audit'):
            with self.subTest(service_id=service_id), self.fixture(candidates=[self.candidate(service_id)]) as (queue, _, packs, _, mid):
                policy = next(row for row in self.catalog()['services'] if row['id'] == service_id)
                job = queue._queue_service_offer_followup(mid)
                self.assertIsNotNone(job)
                params = json.loads(job['params_json'])
                self.assertEqual(params['service_id'], service_id)
                self.assertEqual(params['service_name'], policy['name'])
                self.assertEqual(params['current_price'], str(policy['current_public_price_usd']))
                self.assertEqual(params['premium_price'], str(policy['premium_custom_price_usd']))
                self.assertEqual(params['channels'], ', '.join(policy['channels']))
                self.assertEqual(params['hard_limits'], '\n'.join('- ' + item for item in policy['hard_limits']))
                compiled = json.loads(job['compiled_json'])
                self.assertEqual(compiled, packs.compile('service_offer_factory', params))
                self.assertIn('CURRENT PRICE: ' + params['current_price'], compiled['brief'])
                self.assertNotIn('Invented premium concierge', compiled['brief'])
                self.assertNotIn('Unapproved model-suggested channel', compiled['brief'])

    def test_research_and_owner_review_proposal_remain_distinct_from_price_facts(self):
        candidate = self.candidate()
        candidate['optimization_brief'] = 'PROPOSAL ONLY: owner-reviewed alternative-price test at $79.'
        with self.fixture(candidates=[candidate]) as (queue, _, _, _, mid):
            job = queue._queue_service_offer_followup(mid)
            params = json.loads(job['params_json'])
            brief = json.loads(job['compiled_json'])['brief']
            self.assertEqual(params['optimization_brief'],
                             'PROPOSED OPTIMIZATION; OWNER REVIEW REQUIRED.\n' + candidate['optimization_brief'])
            self.assertIn(candidate['evidence_summary'], params['evidence'])
            self.assertIn('NOT SALES OR CONVERSION COUNTS', params['evidence'])
            self.assertIn('MODEL-REPORTED SIGNALS; SOURCES NOT INDEPENDENTLY VERIFIED BY THIS HANDOFF.',
                          params['evidence'])
            self.assertIn('LIVE LISTINGS AND CHANNEL APPROVAL ARE NOT VERIFIED HERE.', params['evidence'])
            self.assertIn('SOURCE: https://example.com/category', params['evidence'])
            self.assertIn('SOURCE: https://example.org/comparable', params['evidence'])
            self.assertIn('any alternate price is a proposed owner-reviewed test only', brief)
            self.assertEqual(params['current_price'], '49')
            self.assertEqual(params['premium_price'], '129')

    def test_zero_prices_and_absent_optional_premium_are_preserved(self):
        for current, premium, expected in ((0, 0, '0'), (0.0, 0.0, '0.0'), (49, None, 'none'), (49, MISSING, 'none')):
            catalog = self.catalog()
            policy = next(row for row in catalog['services'] if row['id'] == 'local_promo_copy')
            policy['current_public_price_usd'] = current
            if premium is MISSING:
                policy.pop('premium_custom_price_usd', None)
            else:
                policy['premium_custom_price_usd'] = premium
            with self.subTest(current=current, premium=expected), self.fixture(catalog) as (queue, _, _, _, mid):
                params = json.loads(queue._queue_service_offer_followup(mid)['params_json'])
                self.assertEqual(params['current_price'], str(current))
                self.assertEqual(params['premium_price'], expected)

    def test_invalid_catalog_identity_or_channels_refuse_despite_candidate_fallbacks(self):
        invalid = [
            ('name', MISSING), ('name', ''), ('name', '  '), ('name', 123), ('name', 'x' * 241),
            ('channels', MISSING), ('channels', []), ('channels', 'Fiverr'),
            ('channels', ['']), ('channels', ['  ']), ('channels', [123]),
            ('channels', ['Fiverr', None]), ('channels', ['x' * 501]),
        ]
        for field, value in invalid:
            catalog = self.catalog()
            policy = next(row for row in catalog['services'] if row['id'] == 'local_promo_copy')
            if value is MISSING:
                policy.pop(field, None)
            else:
                policy[field] = value
            with self.subTest(field=field, value=value), self.fixture(catalog) as (queue, store, _, _, mid):
                self.assertIsNone(queue._queue_service_offer_followup(mid))
                self.assertEqual(queue.snapshot()['jobs'], [])
                self.assertTrue(any(event['kind'] == 'SERVICE_DEMAND' for event in store.state['events']))

    def test_invalid_catalog_prices_refuse_without_promoting_candidate_prices(self):
        invalid = [True, False, -1, '49', '', float('nan'), float('inf'), float('-inf'), [], {}, 10 ** 41]
        for field in ('current_public_price_usd', 'premium_custom_price_usd'):
            values = invalid + ([None, MISSING] if field == 'current_public_price_usd' else [])
            for value in values:
                catalog = self.catalog()
                policy = next(row for row in catalog['services'] if row['id'] == 'local_promo_copy')
                if value is MISSING:
                    policy.pop(field, None)
                else:
                    policy[field] = value
                with self.subTest(field=field, value=value), self.fixture(catalog) as (queue, _, _, _, mid):
                    self.assertIsNone(queue._queue_service_offer_followup(mid))
                    self.assertEqual(queue.snapshot()['jobs'], [])

    def test_invalid_preferred_service_is_skipped_for_valid_catalog_service(self):
        catalog = self.catalog()
        policy = next(row for row in catalog['services'] if row['id'] == 'local_promo_copy')
        policy.pop('current_public_price_usd')
        candidates = [self.candidate(), self.candidate('local_seo_gbp_audit', score=82)]
        with self.fixture(catalog, candidates) as (queue, _, _, _, mid):
            job = queue._queue_service_offer_followup(mid)
            self.assertIsNotNone(job)
            params = json.loads(job['params_json'])
            self.assertEqual(params['service_id'], 'local_seo_gbp_audit')
            self.assertEqual(params['current_price'], '100')
            self.assertEqual(len(queue.snapshot()['jobs']), 1)

    def test_queued_catalog_facts_and_compiled_brief_survive_queue_restart(self):
        with self.fixture() as (queue, store, packs, engine, mid):
            job = queue._queue_service_offer_followup(mid)
            original = {key: job[key] for key in ('params_json', 'compiled_json', 'idempotency_key')}
            queue.stop()
            restarted = AutomationQueue(queue.path, packs, engine, store)
            try:
                persisted = restarted.get_job(job['id'])
                self.assertEqual({key: persisted[key] for key in original}, original)
                params = json.loads(persisted['params_json'])
                self.assertEqual(params['current_price'], '49')
                self.assertEqual(params['premium_price'], '129')
                self.assertEqual(params['service_name'], 'Local Business Promo Copy')
                self.assertEqual(json.loads(persisted['compiled_json'])['params'], params)
                self.assertEqual(len(restarted.snapshot()['jobs']), 1)
            finally:
                restarted.stop()


if __name__ == '__main__':
    unittest.main()
