import json
import tempfile
import unittest
from pathlib import Path

from engine.commander import CommanderBatchRouter, SAFE_BUILD_PACKS
from engine.packs import WorkflowPackRegistry


ROOT = Path(__file__).resolve().parents[1]


class FakeAutomation:
    def __init__(self):
        self.jobs = []

    def enqueue(self, pack_id, params, inputs, priority=50):
        row = {
            'id': f'job-{len(self.jobs)+1}',
            'pack_id': pack_id,
            'params': dict(params),
            'state': 'QUEUED',
            'mission_id': None,
            'error': None,
        }
        self.jobs.append(row)
        return row

    def snapshot(self, **kwargs):
        return {'jobs': list(self.jobs), 'events': [], 'counts': {'QUEUED': len(self.jobs)}}


class FakeProvider:
    name = 'simulation'


class FakeStore:
    def __init__(self):
        self.events = []

    def event(self, kind, message, **kwargs):
        self.events.append((kind, message, kwargs))


class PriceMarketingOnlineOutreachTests(unittest.TestCase):
    def test_policy_uses_current_masters_and_riley_email(self):
        cfg = json.loads((ROOT / 'config' / 'price_marketing_online_outreach.json').read_text(encoding='utf-8'))
        self.assertFalse(cfg['gmail_handoff']['auto_send'])
        self.assertTrue(cfg['gmail_handoff']['send_requires_operator_batch_approval'])
        self.assertEqual(cfg['outreach']['follow_up_days_after_observed_send'], [3, 7])
        self.assertEqual(cfg['daily_targets']['research_candidates'], 30)
        self.assertEqual(cfg['daily_targets']['gmail_drafts_ready'], 8)
        self.assertIn('CURRENT_MASTER_LOCAL_PROSPECT_FINDER.md', cfg['master_prompt_dependencies']['prospect_finder'])
        self.assertIn('CURRENT_MASTER_3_ASSET_PRODUCTION.md', cfg['master_prompt_dependencies']['asset_production'])
        body = cfg['outreach']['email_template']['body']
        self.assertIn('Hey, this is Riley with Price Marketing', body)
        self.assertIn('https://rileyfinnprice.wixsite.com/price-marketing', body)
        self.assertIn('https://hihello.com/p/f3ef5729-fc83-4418-b4cf-d8431e12e6b0', body)
        attachment = cfg['outreach']['asset_attachment_policy']['cold_email_default']
        self.assertIn('Asset A + Asset B', attachment)
        self.assertIn('Asset C internal', attachment)

    def test_prospect_pack_compiles_with_current_master_contract(self):
        packs = WorkflowPackRegistry(ROOT / 'config' / 'workflow_packs.json')
        compiled = packs.compile('price_marketing_prospect', {
            'business_name': 'Test Shop',
            'category': 'repair',
            'city': 'St. Petersburg, FL',
            'website_status': 'dated',
            'logo_status': 'unknown',
            'google_presence': 'okay',
            'review_count': '70',
            'rating': '4.7',
            'current_photos': 'stale',
            'average_ticket': 'unknown',
            'notes': 'verified gap',
        })
        brief = compiled['brief']
        self.assertIn('CURRENT_MASTER_3_ASSET_PRODUCTION.md', brief)
        self.assertIn('asset_source_manifest.json', brief)
        self.assertIn('Asset_A_Sales_Growth_Plan.pdf', brief)
        self.assertIn('Save my contact:', brief)

    def test_commander_routes_online_email_prompt_to_scout_then_top_8_packs(self):
        packs = WorkflowPackRegistry(ROOT / 'config' / 'workflow_packs.json')
        with tempfile.TemporaryDirectory() as td:
            router = CommanderBatchRouter(
                Path(td) / 'commander.json',
                packs,
                FakeAutomation(),
                FakeProvider(),
                FakeStore(),
            )
            plan = router.plan(
                'Transition Price Marketing to online prospecting: find businesses and email prospects automatically, but keep sends approval-gated.',
                mode='live_money',
            )
        self.assertEqual(len(plan['jobs']), 1)
        job = plan['jobs'][0]
        self.assertEqual(job['pack_id'], 'price_marketing_scout')
        self.assertEqual(job['params']['quantity'], '30')
        self.assertEqual(job['params']['auto_prepare_count'], '8')
        self.assertEqual(job['params']['outreach_mode'], 'online_email')
        self.assertEqual(job['params']['require_public_contact'], 'true')

    def test_coordination_pack_remains_safe_but_is_not_the_discovery_router(self):
        self.assertIn('price_marketing_online_outreach', SAFE_BUILD_PACKS)
        packs = WorkflowPackRegistry(ROOT / 'config' / 'workflow_packs.json')
        compiled = packs.compile('price_marketing_online_outreach', {
            'area': 'St. Petersburg / Pinellas County, FL',
            'quantity': '30',
            'draft_count': '8',
            'categories': 'restaurants',
            'notes': '',
        })
        self.assertIn('does NOT replace', compiled['brief'])
        self.assertIn('Asset A and Asset B', compiled['brief'])


if __name__ == '__main__':
    unittest.main()
