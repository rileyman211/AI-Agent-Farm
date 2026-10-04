import tempfile
import unittest
from pathlib import Path

import fitz

from engine.conversion import ClientConversionOS, ConversionError
from engine.packs import WorkflowPackRegistry
from engine.queueing import AutomationQueue
from engine.revenue import PriceMarketingRevenueOS
from engine.state import StateStore

ROOT = Path(__file__).resolve().parents[1]


def state0():
    return {'version':'test','missions':[],'events':[],'agents':[],'runtime':{},'metrics':{},'event_seq':0}


class FakeEngine:
    def __init__(self, store): self.store=store; self.n=0
    def create_mission(self, title, brief, workflow_id='core_handoff', run_mode='auto', inputs=None, trigger=None, token_budget=None, stage_token_limit=None, delivery_recipe_id=None, workflow_pack=None, queue_job_id=None):
        self.n += 1
        m={'id':f'm{self.n}','title':title,'brief':brief,'workflow_id':workflow_id,'run_mode':run_mode,'status':'RUNNING','trigger':trigger or {},'workflow_pack':workflow_pack or {},'queue_job_id':queue_job_id,'error':None}
        with self.store.lock:
            self.store.state['missions'].insert(0,m); self.store.save()
        return m
    def cancel(self, mission_id):
        m=next(x for x in self.store.state['missions'] if x['id']==mission_id);m['status']='CANCELLED';self.store.save();return m


class ConversionTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.base=Path(self.tmp.name)
        self.store=StateStore(self.base/'data'/'state.json', state0)
        self.packs=WorkflowPackRegistry(ROOT/'config'/'workflow_packs.json')
        self.fake=FakeEngine(self.store)
        self.queue=AutomationQueue(self.base/'data'/'automation.sqlite3',self.packs,self.fake,self.store,tick_seconds=.05)
        self.rev=PriceMarketingRevenueOS(self.base/'data'/'price_marketing.sqlite3',ROOT/'config'/'price_marketing.json',self.queue,self.store)
        self.conv=ClientConversionOS(self.base/'data'/'price_marketing.sqlite3',ROOT/'config'/'price_marketing.json',self.rev,self.queue,self.store,self.base)
    def tearDown(self):
        self.queue.stop(); self.tmp.cleanup()

    def interested(self, name='Conversion Cafe'):
        p=self.rev.add_prospect({'business_name':name,'logo_status':'poor','city':'St. Petersburg, FL'})
        self.rev.set_stage(p['id'],'INTERESTED','Owner asked for proposal.')
        return self.rev.get(p['id'])

    def test_case_requires_real_sales_progress(self):
        p=self.rev.add_prospect({'business_name':'Too Early','logo_status':'poor'})
        with self.assertRaises(ConversionError):
            self.conv.open_case(p['id'])
        p=self.interested('Ready Lead')
        case=self.conv.open_case(p['id'])
        self.assertEqual(case['status'],'OPEN')
        self.assertGreater(case['quoted_price'],0)
        self.assertEqual(self.conv.open_case(p['id'])['id'],case['id'])

    def test_proposal_is_physical_hashed_pdf_and_versioned(self):
        p=self.interested(); case=self.conv.open_case(p['id'])
        case=self.conv.generate_proposal(case['id'])
        self.assertEqual(case['status'],'PROPOSAL_READY')
        pdf=self.base/case['proposal_pdf']; md=self.base/case['proposal_md']
        self.assertTrue(pdf.exists()); self.assertTrue(md.exists())
        self.assertEqual(len(case['proposal_sha256']),64)
        doc=fitz.open(pdf); self.assertGreaterEqual(len(doc),1); doc.close()
        v1=case['proposal_version']
        case=self.conv.generate_proposal(case['id'])
        self.assertEqual(case['proposal_version'],v1+1)

    def test_signed_and_paid_are_exact_commander_attestations(self):
        p=self.interested(); case=self.conv.open_case(p['id']); case=self.conv.generate_proposal(case['id'])
        with self.assertRaises(ConversionError): self.conv.record_milestone(case['id'],'PROPOSAL_SENT',confirm='yes')
        case=self.conv.record_milestone(case['id'],'PROPOSAL_SENT',confirm='PROPOSAL SENT')
        self.assertIsNotNone(case['proposal_sent_at'])
        with self.assertRaises(ConversionError): self.conv.record_milestone(case['id'],'PAYMENT_RECEIVED',confirm='PAYMENT RECEIVED',amount=950)
        case=self.conv.record_milestone(case['id'],'AGREEMENT_SIGNED',confirm='AGREEMENT SIGNED',reference='DocuSign envelope verified manually')
        with self.assertRaises(ConversionError): self.conv.record_milestone(case['id'],'PAYMENT_RECEIVED',confirm='paid',amount=950)
        case=self.conv.record_milestone(case['id'],'PAYMENT_RECEIVED',confirm='PAYMENT RECEIVED',amount=950,reference='Square receipt manually verified')
        self.assertEqual(case['status'],'ONBOARDING_PENDING')
        self.assertEqual(self.rev.get(p['id'])['crm_stage'],'CLIENT')
        self.assertEqual(case['payment_amount'],950)
        self.assertTrue((self.base/case['onboarding_form_pdf']).exists())

    def test_fulfillment_requires_signed_paid_and_completed_onboarding(self):
        p=self.interested(); case=self.conv.open_case(p['id']); case=self.conv.generate_proposal(case['id'])
        with self.assertRaises(ConversionError): self.conv.launch_fulfillment(case['id'])
        self.conv.record_milestone(case['id'],'AGREEMENT_SIGNED',confirm='AGREEMENT SIGNED')
        case=self.conv.record_milestone(case['id'],'PAYMENT_RECEIVED',confirm='PAYMENT RECEIVED',amount=case['quoted_price'])
        with self.assertRaises(ConversionError): self.conv.launch_fulfillment(case['id'])
        case=self.conv.submit_onboarding(case['id'],{'goal':'Increase direct orders','approver':'Owner','deadline':'Unknown'})
        self.assertEqual(case['status'],'ONBOARDING_COMPLETE')
        result=self.conv.launch_fulfillment(case['id'])
        self.assertEqual(result['job']['pack_id'],'verified_production')
        self.assertFalse(result['reused'])
        again=self.conv.launch_fulfillment(case['id'])
        self.assertTrue(again['reused'])
        self.assertEqual(again['job']['id'],result['job']['id'])

    def test_snapshot_uses_recorded_cash_not_pipeline_estimate(self):
        p=self.interested(); case=self.conv.open_case(p['id'],quoted_price=1100); self.conv.generate_proposal(case['id'])
        self.conv.record_milestone(case['id'],'AGREEMENT_SIGNED',confirm='AGREEMENT SIGNED')
        snap=self.conv.snapshot(); self.assertEqual(snap['cash_collected_recorded'],0); self.assertEqual(snap['signed_unpaid_value'],1100)
        self.conv.record_milestone(case['id'],'PAYMENT_RECEIVED',confirm='PAYMENT RECEIVED',amount=500)
        snap=self.conv.snapshot(); self.assertEqual(snap['cash_collected_recorded'],500); self.assertEqual(snap['signed_unpaid_value'],0)


if __name__=='__main__': unittest.main()