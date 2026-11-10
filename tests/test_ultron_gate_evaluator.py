import copy
import unittest
from tools.ultron_gate_evaluator import decide

GOOD_RUN = {'issue':132,'approved':True,'command_exit_code':0,
            'file_sha256_verified':True,'independent_qa':True}
NATIVE_PRODUCT = {'actual_files':True,'independent_qa':True,
                  'native_windows_verified':True,'physical_hash_verified':True}
BASE = {
 'native_runs':[],
 'products':{'excel':{'actual_files':True,'independent_qa':True},
             'pdf':{'actual_files':True,'independent_qa':True},
             'etsy':{'actual_files':True,'independent_qa':True,
                     'owner_creative_approval':False,'source_assets_reviewed':False}},
 'repeatable_fulfillment':False,'fulfillment_runs':[],
 'commercial':{'independent_paid_order_receipt':False,
               'customer_delivery_verified':False,'same_order_receipt_delivery_match':False},
}

class GateTests(unittest.TestCase):
 def test_isolated_sample_not_native(self):
  r=decide(BASE)
  self.assertEqual(r['gate_2_excel_product'],'PASS_ISOLATED')
  self.assertEqual(r['gate_3_three_products'],'BLOCKED')
  self.assertEqual(r['gate_5_revenue'],'BLOCKED')
 def test_two_distinct_receipts(self):
  e=copy.deepcopy(BASE); e['native_runs']=[GOOD_RUN,{**GOOD_RUN,'issue':134}]
  self.assertEqual(decide(e)['gate_1_native_execution'],'PASS')
 def test_duplicate_issue_not_two_receipts(self):
  e=copy.deepcopy(BASE);e['native_runs']=[GOOD_RUN,dict(GOOD_RUN)]
  self.assertEqual(decide(e)['gate_1_native_execution'],'BLOCKED')
 def test_one_bad_native_receipt(self):
  e=copy.deepcopy(BASE);e['native_runs']=[GOOD_RUN,{**GOOD_RUN,'issue':134,'independent_qa':False}]
  self.assertEqual(decide(e)['gate_1_native_execution'],'BLOCKED')
 def test_native_excel_requires_hash(self):
  e=copy.deepcopy(BASE);e['products']['excel']={**NATIVE_PRODUCT,'physical_hash_verified':False}
  self.assertEqual(decide(e)['gate_2_excel_product'],'PASS_ISOLATED')
 def test_native_excel_pass(self):
  e=copy.deepcopy(BASE);e['products']['excel']=NATIVE_PRODUCT
  self.assertEqual(decide(e)['gate_2_excel_product'],'PASS_NATIVE')
 def test_three_products_require_native_pdf_and_creative(self):
  e=copy.deepcopy(BASE);e['products']['excel']=NATIVE_PRODUCT
  e['products']['etsy']['owner_creative_approval']=True
  e['products']['etsy']['source_assets_reviewed']=True
  self.assertEqual(decide(e)['gate_3_three_products'],'BLOCKED')
 def test_repeatability_needs_distinct_jobs(self):
  e=copy.deepcopy(BASE);e['repeatable_fulfillment']=True
  row={'job_id':20,'native_execution':True,'buyer_zip_verified':True,'independent_qa':True}
  e['fulfillment_runs']=[row,dict(row)]
  self.assertEqual(decide(e)['gate_4_repeatable_fulfillment'],'BLOCKED')
  e['fulfillment_runs'][1]={**row,'job_id':21}
  self.assertEqual(decide(e)['gate_4_repeatable_fulfillment'],'PASS')
 def test_payment_requires_matching_delivery(self):
  e=copy.deepcopy(BASE);e['commercial']={'independent_paid_order_receipt':True,
   'customer_delivery_verified':True,'same_order_receipt_delivery_match':False}
  self.assertEqual(decide(e)['gate_5_revenue'],'BLOCKED')
 def test_full_evidence_pass(self):
  e=copy.deepcopy(BASE);e['native_runs']=[GOOD_RUN,{**GOOD_RUN,'issue':134}]
  e['products']['excel']=NATIVE_PRODUCT
  e['products']['pdf']=NATIVE_PRODUCT
  e['products']['etsy']={**NATIVE_PRODUCT,'owner_creative_approval':True,'source_assets_reviewed':True}
  e['repeatable_fulfillment']=True
  e['fulfillment_runs']=[{'job_id':10,'native_execution':True,'buyer_zip_verified':True,'independent_qa':True},
                         {'job_id':11,'native_execution':True,'buyer_zip_verified':True,'independent_qa':True}]
  e['commercial']={'independent_paid_order_receipt':True,
                  'customer_delivery_verified':True,'same_order_receipt_delivery_match':True}
  self.assertEqual([v for k,v in decide(e).items() if k.startswith('gate_')],
                   ['PASS','PASS_NATIVE','PASS','PASS','PASS'])
 def test_invalid_nested_shapes(self):
  for bad in ({'native_runs':1},{'products':[]},{'commercial':[]}):
   with self.assertRaises(ValueError):decide(bad)

if __name__=='__main__':unittest.main()