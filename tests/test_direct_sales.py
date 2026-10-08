import json
import tempfile
import unittest
from pathlib import Path

from engine.direct_sales import DirectSaleIntakeRouter, DirectSaleError


class FakeAutomation:
    def __init__(self):
        self.jobs=[]

    def enqueue(self, pack_id, params, inputs, priority=50, idempotency_key=None):
        row={'id':f'job-{len(self.jobs)+1}','pack_id':pack_id,'params':params,'priority':priority,'idempotency_key':idempotency_key}
        self.jobs.append(row)
        return row


class FakeStore:
    def __init__(self):
        self.events=[]

    def event(self, kind, message, **kwargs):
        self.events.append((kind,message))


class DirectSaleTests(unittest.TestCase):
    def make(self):
        td=tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        root=Path(td.name)
        cfg={
            'currency':'USD',
            'offers':[
                {
                    'offer_id':'audit',
                    'label':'Audit',
                    'stripe_payment_link_id':'plink_audit',
                    'expected_amount_cents':3500,
                    'fulfillment_pack_id':'active_cash_paid_fulfillment',
                    'required_intake_keys':['website'],
                    'scope':'Do paid audit.'
                },
                {
                    'offer_id':'kit',
                    'label':'Kit',
                    'stripe_payment_link_id':'plink_kit',
                    'expected_amount_cents':1900,
                    'fulfillment_pack_id':'',
                    'required_intake_keys':[],
                    'external_delivery_configured':True,
                    'scope':'Digital kit.'
                }
            ],
            'truth_boundary':'test'
        }
        cfg_path=root/'direct_sales.json'
        cfg_path.write_text(json.dumps(cfg),encoding='utf-8')
        automation=FakeAutomation()
        router=DirectSaleIntakeRouter(root/'direct_sales.sqlite3',cfg_path,automation,FakeStore())
        return router,automation

    def test_paid_service_queues_exactly_one_fulfillment_job(self):
        router,automation=self.make()
        payload={
            'confirm':'RECORD VERIFIED LIVE DIRECT SALE',
            'livemode':True,
            'payment_status':'paid',
            'payment_link_id':'plink_audit',
            'payment_reference':'pi_123',
            'checkout_session_id':'cs_123',
            'amount_cents':3500,
            'currency':'USD',
            'buyer':'Acme',
            'customer_email':'owner@example.com',
            'provider_event_at':'2026-10-08T16:00:00+00:00',
            'provider_event_kind':'stripe_checkout_session_created',
            'intake':{'website':'https://example.com'}
        }
        first=router.record(payload)
        second=router.record(payload)
        self.assertEqual(first['status'],'FULFILLMENT_QUEUED')
        self.assertEqual(second['fulfillment_job_id'],first['fulfillment_job_id'])
        self.assertEqual(len(automation.jobs),1)
        self.assertEqual(automation.jobs[0]['idempotency_key'],'direct-sale:pi_123')
        self.assertEqual(first['provider_event_at'],'2026-10-08T16:00:00+00:00')
        self.assertEqual(first['provider_event_kind'],'stripe_checkout_session_created')

    def test_same_payment_reference_rejects_conflicting_provider_event(self):
        router,_=self.make()
        base={
            'confirm':'RECORD VERIFIED LIVE DIRECT SALE',
            'livemode':True,
            'payment_status':'paid',
            'payment_link_id':'plink_kit',
            'payment_reference':'pi_event',
            'amount_cents':1900,
            'currency':'USD',
            'customer_email':'buyer@example.com',
            'provider_event_at':'2026-10-08T16:00:00+00:00',
            'provider_event_kind':'stripe_checkout_session_created',
            'intake':{}
        }
        router.record(base)
        changed=dict(base)
        changed['provider_event_at']='2026-10-08T16:01:00+00:00'
        with self.assertRaises(DirectSaleError):
            router.record(changed)

    def test_legacy_sale_can_be_enriched_once_with_provider_event(self):
        router,_=self.make()
        base={
            'confirm':'RECORD VERIFIED LIVE DIRECT SALE',
            'livemode':True,
            'payment_status':'paid',
            'payment_link_id':'plink_kit',
            'payment_reference':'pi_enrich',
            'amount_cents':1900,
            'currency':'USD',
            'customer_email':'buyer@example.com',
            'intake':{}
        }
        first=router.record(base)
        self.assertEqual(first['provider_event_at'],'')
        enriched=dict(base)
        enriched['provider_event_at']='2026-10-08T16:00:00+00:00'
        enriched['provider_event_kind']='stripe_checkout_session_created'
        second=router.record(enriched)
        self.assertEqual(second['provider_event_at'],'2026-10-08T16:00:00+00:00')
        self.assertEqual(second['provider_event_kind'],'stripe_checkout_session_created')

    def test_provider_event_metadata_must_be_complete_and_supported(self):
        router,_=self.make()
        base={
            'confirm':'RECORD VERIFIED LIVE DIRECT SALE',
            'livemode':True,
            'payment_status':'paid',
            'payment_link_id':'plink_kit',
            'payment_reference':'pi_metadata',
            'amount_cents':1900,
            'currency':'USD',
            'customer_email':'buyer@example.com',
            'intake':{}
        }
        for patch in [
            {'provider_event_at':'2026-10-08T16:00:00+00:00'},
            {'provider_event_kind':'stripe_checkout_session_created'},
            {'provider_event_at':'not-a-time','provider_event_kind':'stripe_checkout_session_created'},
            {'provider_event_at':'2026-10-08T16:00:00+00:00','provider_event_kind':'unknown'},
        ]:
            data=dict(base)
            data.update(patch)
            with self.assertRaises(DirectSaleError):
                router.record(data)

    def test_digital_sale_records_without_service_job(self):
        router,automation=self.make()
        out=router.record({
            'confirm':'RECORD VERIFIED LIVE DIRECT SALE',
            'livemode':True,
            'payment_status':'paid',
            'payment_link_id':'plink_kit',
            'payment_reference':'pi_kit',
            'amount_cents':1900,
            'currency':'USD',
            'customer_email':'buyer@example.com',
            'intake':{}
        })
        self.assertEqual(out['status'],'PAYMENT_RECORDED_AUTO_DELIVERY_CONFIGURED')
        self.assertEqual(len(automation.jobs),0)

    def test_rejects_testmode_wrong_amount_and_unknown_link(self):
        router,_=self.make()
        base={
            'confirm':'RECORD VERIFIED LIVE DIRECT SALE',
            'livemode':True,
            'payment_status':'paid',
            'payment_link_id':'plink_audit',
            'payment_reference':'pi_bad',
            'amount_cents':3500,
            'currency':'USD',
            'intake':{'website':'https://example.com'}
        }
        for patch in [
            {'livemode':False},
            {'amount_cents':3400},
            {'payment_link_id':'plink_unknown'}
        ]:
            data=dict(base);data.update(patch)
            with self.assertRaises(DirectSaleError):
                router.record(data)

    def test_required_checkout_intake_is_enforced(self):
        router,_=self.make()
        with self.assertRaises(DirectSaleError):
            router.record({
                'confirm':'RECORD VERIFIED LIVE DIRECT SALE',
                'livemode':True,
                'payment_status':'paid',
                'payment_link_id':'plink_audit',
                'payment_reference':'pi_missing',
                'amount_cents':3500,
                'currency':'USD',
                'intake':{}
            })


if __name__ == '__main__':
    unittest.main()
