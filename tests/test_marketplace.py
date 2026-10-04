import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from engine.marketplace import DigitalMarketplaceDesk, MarketplaceError

ROOT=Path(__file__).resolve().parents[1]

class MarketplaceTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.desk=DigitalMarketplaceDesk(ROOT,Path(self.tmp.name)/'market.sqlite3')
        self.listing=self.desk.prepare({'marketplace':'etsy','price':'19.00'})
    def tearDown(self): self.tmp.cleanup()
    def publish(self):
        return self.desk.publish({'listing_id':self.listing['id'],'listing_url':'https://www.etsy.com/listing/123/example','marketplace_ref':'123','evidence':'Observed seller listing page','confirm':'LISTING PUBLISHED'})
    def test_prepare_is_file_bound_and_price_conflict_rejected(self):
        self.assertEqual(self.listing['state'],'DRAFT_READY'); self.assertEqual(self.listing['price'],19.0)
        self.assertEqual(self.desk.prepare({'marketplace':'etsy','price':19})['id'],self.listing['id'])
        with self.assertRaises(MarketplaceError): self.desk.prepare({'marketplace':'etsy','price':20})
    def test_publication_requires_exact_confirmation_and_etsy_url(self):
        with self.assertRaises(MarketplaceError): self.desk.publish({'listing_id':self.listing['id'],'listing_url':'https://evil.example/x','marketplace_ref':'123','evidence':'seen','confirm':'LISTING PUBLISHED'})
        with self.assertRaises(MarketplaceError): self.desk.publish({'listing_id':self.listing['id'],'listing_url':'https://www.etsy.com/listing/123/x','marketplace_ref':'123','evidence':'seen','confirm':'yes'})
        self.assertEqual(self.publish()['state'],'PUBLISHED_REPORTED')
    def test_sales_and_refunds_are_observed_only_and_totals_truthful(self):
        p=self.publish(); at=p['published_at']
        sale=self.desk.sale({'listing_id':p['id'],'sale_ref':'sale_1','observed_at':at,'quantity':2,'gross':'38.00','fees':'5.50','evidence':'Seller order ledger','confirm':'SALE OBSERVED'})
        self.assertEqual(sale['gross'],38.0)
        self.desk.refund({'sale_ref':'sale_1','refund_ref':'refund_1','observed_at':at,'amount':'10.00','evidence':'Seller refund ledger','confirm':'REFUND OBSERVED'})
        snap=self.desk.snapshot(); self.assertEqual(snap['observed']['gross'],38.0); self.assertEqual(snap['observed']['net_cash_before_taxes_and_costs'],22.5)
        self.assertFalse(snap['sales'][0]['verified'])
    def test_sale_before_publication_or_bad_amounts_are_rejected(self):
        base={'listing_id':self.listing['id'],'sale_ref':'s','observed_at':'2026-01-01T00:00:00Z','quantity':1,'gross':'19','fees':'1','evidence':'Observed','confirm':'SALE OBSERVED'}
        with self.assertRaises(MarketplaceError): self.desk.sale(base)
        p=self.publish(); base.update(listing_id=p['id'],observed_at=p['published_at'])
        for change in ({'gross':0},{'fees':20},{'quantity':True},{'confirm':'sale'}):
            d=dict(base,**change)
            with self.assertRaises(MarketplaceError): self.desk.sale(d)
    def test_refund_cannot_exceed_gross(self):
        p=self.publish(); self.desk.sale({'listing_id':p['id'],'sale_ref':'s1','observed_at':p['published_at'],'quantity':1,'gross':19,'fees':1,'evidence':'Observed','confirm':'SALE OBSERVED'})
        with self.assertRaises(MarketplaceError): self.desk.refund({'sale_ref':'s1','refund_ref':'r1','observed_at':p['published_at'],'amount':20,'evidence':'Observed','confirm':'REFUND OBSERVED'})