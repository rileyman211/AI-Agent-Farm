import tempfile
import unittest
from pathlib import Path

from engine.price_marketing_outreach import PriceMarketingOutreachQueue


ROOT = Path(__file__).resolve().parents[1]


class FakeRevenue:
    def __init__(self, prospect):
        self.prospect = dict(prospect)
        self.stage_calls = []
        self.followup_calls = []

    def list(self):
        return [dict(self.prospect)]

    def set_stage(self, prospect_id, stage, note=''):
        self.stage_calls.append((prospect_id, stage, note))
        self.prospect['crm_stage'] = stage
        return dict(self.prospect)

    def set_follow_up(self, prospect_id, when_iso, note=''):
        self.followup_calls.append((prospect_id, when_iso, note))
        self.prospect['crm_stage'] = 'FOLLOW_UP'
        self.prospect['follow_up_at'] = when_iso
        return dict(self.prospect)


class FakeStore:
    def __init__(self):
        self.events = []

    def event(self, kind, message, **kwargs):
        self.events.append((kind, message, kwargs))


class PriceMarketingOutreachQueueTests(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.addCleanup(self.td.cleanup)
        self.root = Path(self.td.name)
        self.runs = self.root / 'runs'
        self.mission_id = 'mission-1'
        out = self.runs / self.mission_id / 'workspace' / 'output'
        out.mkdir(parents=True)
        business = 'Test_Business'
        for name in (
            f'{business}_Asset_A_Sales_Growth_Plan.pdf',
            f'{business}_Asset_B_Customer_Media.pdf',
            f'{business}_Asset_C_Personalized_Pitch.pdf',
        ):
            (out / name).write_bytes(b'%PDF-1.4\n' + b'x' * 800)
        self.prospect = {
            'id': 'p1',
            'mission_id': self.mission_id,
            'business_name': 'Test Business',
            'public_email': 'hello@testbusiness.example',
            'public_email_source_url': 'https://testbusiness.example/contact',
            'contact_email': 'hello@testbusiness.example',
            'crm_stage': 'REVIEW',
        }
        self.revenue = FakeRevenue(self.prospect)
        self.store = FakeStore()
        self.queue = PriceMarketingOutreachQueue(
            self.root / 'outreach.sqlite3',
            ROOT / 'config' / 'price_marketing_online_outreach.json',
            self.revenue,
            self.runs,
            self.store,
        )

    def test_qa_pass_creates_riley_template_draft_with_a_b_only(self):
        mission = {'id': self.mission_id, 'host_quality': {'decision': 'PASS'}}
        out = self.queue.reconcile([mission])
        self.assertEqual(out['prepared_or_existing'], 1)
        snap = self.queue.snapshot()
        self.assertEqual(len(snap['draft_ready']), 1)
        row = snap['draft_ready'][0]
        self.assertEqual(row['recipient'], 'hello@testbusiness.example')
        self.assertEqual(len(row['attachment_paths']), 2)
        self.assertTrue(row['attachment_paths'][0].endswith('_Asset_A_Sales_Growth_Plan.pdf'))
        self.assertTrue(row['attachment_paths'][1].endswith('_Asset_B_Customer_Media.pdf'))
        self.assertTrue(row['internal_asset_c_path'].endswith('_Asset_C_Personalized_Pitch.pdf'))
        self.assertIn('Hey, this is Riley with Price Marketing', row['body'])
        self.assertIn('I put together a couple marketing pieces for Test Business', row['body'])
        self.assertIn('https://rileyfinnprice.wixsite.com/price-marketing', row['body'])
        self.assertIn('https://hihello.com/p/f3ef5729-fc83-4418-b4cf-d8431e12e6b0', row['body'])
        self.assertEqual(row['status'], 'DRAFT_READY')

    def test_no_verified_email_source_means_no_online_queue(self):
        self.revenue.prospect['public_email_source_url'] = ''
        mission = {'id': self.mission_id, 'host_quality': {'decision': 'PASS'}}
        self.queue.reconcile([mission])
        self.assertEqual(self.queue.snapshot()['summary']['total'], 0)

    def test_host_qa_must_pass_before_draft_is_ready(self):
        mission = {'id': self.mission_id, 'host_quality': {'decision': 'REVISE'}}
        self.queue.reconcile([mission])
        self.assertEqual(self.queue.snapshot()['summary']['total'], 0)

    def test_observed_send_updates_crm_and_schedules_first_followup(self):
        mission = {'id': self.mission_id, 'host_quality': {'decision': 'PASS'}}
        self.queue.reconcile([mission])
        row = self.queue.snapshot()['draft_ready'][0]
        self.queue.record_send_observed({
            'id': row['id'],
            'sent_message_id': 'gmail-msg-1',
            'sent_thread_id': 'gmail-thread-1',
            'confirm': 'RECORD PRICE MARKETING GMAIL SEND OBSERVED',
        })
        self.assertEqual(self.queue.get(row['id'])['status'], 'SEND_OBSERVED')
        self.assertEqual(self.revenue.stage_calls[-1][1], 'CONTACTED')
        self.assertEqual(len(self.revenue.followup_calls), 1)


if __name__ == '__main__':
    unittest.main()
