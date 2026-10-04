import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from engine.farm_control import FarmControlPlane,FarmControlError

ROOT=Path(__file__).resolve().parents[1]

class Lock:
 def __enter__(self):return self
 def __exit__(self,*a):pass
class Store:
 def __init__(self):self.lock=Lock();self.state={'missions':[]}
class Revenue:
 def __init__(self):self.prospects=[]
 def snapshot(self,missions):return {'prospects':self.prospects}
class Conversion:
 def __init__(self):self.cases=[]
 def snapshot(self):return {'cases':self.cases,'cash_collected_recorded':0}
class Readiness:
 def __init__(self,ready=False):self.ready=ready
 def snapshot(self):return {'ready_to_arm':self.ready,'recommendation':'FIX REQUIRED CHECKS','checks':[] if self.ready else [{'label':'StarNet provider selected','required':True,'ok':False}]}
class Packs:
 def __init__(self,enabled=True):self.enabled=enabled
 def list(self):return [{'id':'content_affiliate_pilot','enabled':self.enabled}]
class Market:
 def __init__(self):self.data={'listings':[],'sales':[],'observed':{}}
 def snapshot(self):return self.data

class FarmControlTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.rev=Revenue();self.conv=Conversion();self.ready=Readiness();self.market=Market()
  self.d=FarmControlPlane(ROOT,Path(self.tmp.name)/'farm.sqlite3',Store(),self.rev,self.conv,self.ready,Packs(),self.market)
 def tearDown(self):self.tmp.cleanup()
 def checkpoint(self,key,reference,confirm):return self.d.record_checkpoint({'key':key,'reference':reference,'note':'Operator checked account setup','confirm':confirm})
 def test_default_snapshot_truthfully_blocks_external_dependencies(self):
  s=self.d.snapshot();states={x['id']:x['state'] for x in s['lanes']}
  self.assertEqual(states['price_marketing_acquisition'],'BLOCKED_DEPENDENCY')
  self.assertEqual(states['digital_product_etsy'],'BLOCKED_EXTERNAL_ACCOUNT')
  self.assertEqual(states['content_affiliate'],'BLOCKED_EXTERNAL_ACCOUNT')
  self.assertEqual(s['global_dependencies'][0]['id'],'github_repository_ready')
 def test_checkpoints_are_exact_unverified_and_persistent(self):
  with self.assertRaises(FarmControlError):self.checkpoint('etsy_seller_ready','https://www.etsy.com/shop/demo','yes')
  c=self.checkpoint('etsy_seller_ready','https://www.etsy.com/shop/demo','ETSY SELLER READY');self.assertFalse(c['verified'])
  self.checkpoint('content_channel_ready','Instagram business profile ready','CONTENT CHANNEL READY')
  self.checkpoint('affiliate_program_ready','Demo affiliate network account','AFFILIATE PROGRAM READY')
  s=self.d.snapshot();states={x['id']:x['state'] for x in s['lanes']};self.assertEqual(states['digital_product_etsy'],'BLOCKED_EXTERNAL_EVIDENCE');self.assertEqual(states['content_affiliate'],'BLOCKED_EXTERNAL_EVIDENCE')
 def test_secrets_and_wrong_urls_are_rejected(self):
  for value in ['https://evil.example/repo','https://github.com/u/r?token=abc','password=secret']:
   with self.assertRaises(FarmControlError):self.checkpoint('github_repository_ready',value,'GITHUB REPOSITORY READY')
 def test_clear_checkpoint_requires_confirmation(self):
  self.checkpoint('etsy_seller_ready','https://www.etsy.com/shop/demo','ETSY SELLER READY')
  with self.assertRaises(FarmControlError):self.d.clear_checkpoint({'key':'etsy_seller_ready','reason':'Account changed','confirm':'yes'})
  self.d.clear_checkpoint({'key':'etsy_seller_ready','reason':'Account changed','confirm':'CLEAR CHECKPOINT'})
  self.assertNotIn('etsy_seller_ready',self.d.snapshot()['checkpoints'])
 def test_live_readiness_and_existing_work_change_lane_states(self):
  self.ready.ready=True;self.rev.prospects=[{'id':'p1'}];self.conv.cases=[{'status':'FULFILLMENT_RUNNING','payment_received_at':'x','onboarding_completed_at':'x'}]
  self.market.data={'listings':[{'state':'PUBLISHED_REPORTED'}],'sales':[{'ref':'s'}],'observed':{}}
  s=self.d.snapshot();states={x['id']:x['state'] for x in s['lanes']};self.assertEqual(states['price_marketing_acquisition'],'ACTIVE');self.assertEqual(states['price_marketing_fulfillment'],'ACTIVE');self.assertEqual(states['digital_product_etsy'],'ACTIVE')