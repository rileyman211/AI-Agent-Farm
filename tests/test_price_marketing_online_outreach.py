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
    def test_policy_config_is_guarded_and_gmail_draft_first(self):
        cfg = json.loads((ROOT / 'config' / 'price_marketing_online_outreach.json').read_text(encoding='utf-8'))
        self.assertFalse(cfg['gmail_handoff']['auto_send'])
        self.assertTrue(cfg['gmail_handoff']['send_requires_operator_batch_approval'])
        self.assertTrue(cfg['gmail_handoff']['exact_draft_approval_required'])
        self.assertTrue(cfg['gmail_handoff']['approval_binds_request_sha256'])
        self.assertTrue(cfg['gmail_handoff']['approval_binds_gmail_draft_id'])
        self.assertFalse(cfg['gmail_handoff']['approval_reused_for_modified_draft'])
        self.assertEqual(cfg['sender']['account'], 'pricemarketing727@gmail.com')
        self.assertEqual(cfg['outreach']['follow_up_days_after_observed_send'], [3, 7])
        self.assertIn('guessed email patterns', cfg['contact_discovery']['forbidden'])
        self.assertEqual(cfg['daily_targets']['gmail_drafts_ready'], 8)

    def test_workflow_pack_compiles(self):
        packs = WorkflowPackRegistry(ROOT / 'config' / 'workflow_packs.json')
        compiled = packs.compile('price_marketing_online_outreach', {
            'area': 'St. Petersburg / Pinellas County, FL',
            'quantity': '30',
            'draft_count': '8',
            'categories': 'restaurants, salons',
            'notes': 'skip polished businesses',
        })
        self.assertEqual(compiled['workflow_id'], 'price_client_acquisition')
        self.assertIn('online_outreach_queue.json', compiled['brief'])
        self.assertIn('public professional', compiled['brief'].lower())

    def test_commander_routes_online_email_prompt_to_new_pack(self):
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
        self.assertEqual(plan['jobs'][0]['pack_id'], 'price_marketing_online_outreach')
        self.assertEqual(plan['jobs'][0]['params']['quantity'], '30')
        self.assertEqual(plan['jobs'][0]['params']['draft_count'], '8')

    def test_new_pack_is_exposed_as_safe_build_work(self):
        self.assertIn('price_marketing_online_outreach', SAFE_BUILD_PACKS)


    def test_current_master_and_riley_email_template(self):
        cfg = json.loads((ROOT / 'config' / 'price_marketing_online_outreach.json').read_text(encoding='utf-8'))
        master = cfg['master_prompt']
        self.assertEqual(master['assets_per_approved_prospect'], 3)
        self.assertEqual(master['cold_email_attachments'], ['A', 'B'])
        self.assertEqual(master['keep_internal'], ['C'])
        template = cfg['outreach']['email_template']['first_contact']
        self.assertIn('two quick concepts', template)
        self.assertIn('one growth idea and one customer-facing design', template)
        self.assertIn('pricemarketing727.wixsite.com/my-site-1', template)
        self.assertLessEqual(len(template.split()), 135)
        doc = (ROOT / 'docs' / 'PRICE_MARKETING_CURRENT_MASTER_STANDARD.md').read_text(encoding='utf-8')
        self.assertIn('Revised October 2, 2026', doc)
        self.assertIn('exactly three separate pdfs', doc.lower())

    def test_online_pack_requires_all_three_assets_but_attaches_a_b_only(self):
        packs = WorkflowPackRegistry(ROOT / 'config' / 'workflow_packs.json')
        compiled = packs.compile('price_marketing_online_outreach', {
            'area': 'St. Petersburg / Pinellas County, FL',
            'quantity': '30',
            'draft_count': '8',
            'categories': 'restaurants',
            'notes': '',
        })
        brief = compiled['brief']
        self.assertIn('Business_Name_Asset_A_Sales_Growth_Plan.pdf', brief)
        self.assertIn('Business_Name_Asset_B_Media_Piece.pdf', brief)
        self.assertIn('Business_Name_Asset_C_Personalized_Pitch_INTERNAL.pdf', brief)
        self.assertIn('Default cold email sends Asset A + Asset B only', brief)
        self.assertIn('Asset C stays internal', brief)


    def test_windows_launcher_uses_live_revenue_scout_not_generic_pack(self):
        launcher = (ROOT / 'ULTRON_PRICE_MARKETING_ONLINE_WINDOWS.py').read_text(encoding='utf-8')
        self.assertIn('PACK_ID = "price_marketing_scout"', launcher)
        self.assertIn('"/api/revenue/scout"', launcher)
        self.assertIn('"/api/revenue/scout/schedule"', launcher)
        self.assertIn('pause_legacy_online_schedule', launcher)
        self.assertNotIn('PACK_ID = "price_marketing_online_outreach"', launcher)


if __name__ == '__main__':
    unittest.main()
