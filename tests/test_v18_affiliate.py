import tempfile
import unittest
from pathlib import Path

from engine.affiliate import AffiliateLedger,AffiliateError

class FakeLinks:
    def __init__(self,state='ACTIVE'):self.state=state
    def snapshot(self):return {'campaign_links':[{'id':'link1','state':self.state}]}

class AffiliateTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.path=Path(self.tmp.name)/'db.sqlite3';self.links=FakeLinks();self.d=AffiliateLedger(self.path,self.links)
        self.offer=self.d.offer({'network':'Demo Network','merchant':'Example Merchant','offer_ref':'offer-123','destination':'https://example.com/product','disclosure':'Disclose affiliate relationship clearly.','confirmed_terms_reviewed':True})
    def tearDown(self):self.tmp.cleanup()
    def attach(self):return self.d.attach({'offer_id':self.offer['id'],'campaign_link_id':'link1','confirm':'ATTACH AFFILIATE OFFER'})
    def test_offer_requires_terms_and_public_url(self):
        with self.assertRaises(AffiliateError):self.d.offer({'network':'N','merchant':'M','offer_ref':'x','destination':'http://example.com','disclosure':'d','confirmed_terms_reviewed':True})
        with self.assertRaises(AffiliateError):self.d.offer({'network':'N','merchant':'M','offer_ref':'x','destination':'https://example.com','disclosure':'d','confirmed_terms_reviewed':False})
    def test_attach_is_exact_and_one_offer_per_campaign(self):
        with self.assertRaises(AffiliateError):self.d.attach({'offer_id':self.offer['id'],'campaign_link_id':'link1','confirm':'yes'})
        self.assertEqual(self.attach()['offer_id'],self.offer['id'])
        other=self.d.offer({'network':'Other','merchant':'M','offer_ref':'o2','destination':'https://example.org','disclosure':'d','confirmed_terms_reviewed':True})
        with self.assertRaises(AffiliateError):self.d.attach({'offer_id':other['id'],'campaign_link_id':'link1','confirm':'ATTACH AFFILIATE OFFER'})
    def test_commission_and_reversal_totals(self):
        self.attach();at='2026-01-01T00:00:00Z'
        self.d.commission({'offer_id':self.offer['id'],'campaign_link_id':'link1','commission_ref':'c1','observed_at':at,'amount':'12.50','status':'PAID','evidence':'Affiliate dashboard','confirm':'COMMISSION OBSERVED'})
        self.d.commission({'offer_id':self.offer['id'],'campaign_link_id':'link1','commission_ref':'c2','observed_at':at,'amount':'5','status':'PENDING','evidence':'Affiliate dashboard','confirm':'COMMISSION OBSERVED'})
        self.d.reversal({'commission_ref':'c1','reversal_ref':'r1','observed_at':at,'amount':'2.50','evidence':'Affiliate dashboard reversal','confirm':'REVERSAL OBSERVED'})
        s=self.d.snapshot();self.assertEqual(s['observed']['paid_commissions'],12.5);self.assertEqual(s['observed']['pending_commissions'],5.0);self.assertEqual(s['observed']['net_paid_after_reversals'],10.0);self.assertFalse(s['commissions'][0]['verified'])
    def test_unattached_or_over_reversal_rejected(self):
        with self.assertRaises(AffiliateError):self.d.commission({'offer_id':self.offer['id'],'campaign_link_id':'link1','commission_ref':'c1','observed_at':'2026-01-01T00:00:00Z','amount':5,'status':'PAID','evidence':'dash','confirm':'COMMISSION OBSERVED'})
        self.attach();self.d.commission({'offer_id':self.offer['id'],'campaign_link_id':'link1','commission_ref':'c1','observed_at':'2026-01-01T00:00:00Z','amount':5,'status':'PAID','evidence':'dash','confirm':'COMMISSION OBSERVED'})
        with self.assertRaises(AffiliateError):self.d.reversal({'commission_ref':'c1','reversal_ref':'r','observed_at':'2026-01-01T00:00:00Z','amount':6,'evidence':'dash','confirm':'REVERSAL OBSERVED'})