import copy
import unittest
from tools.ultron_gate_evaluator import decide

BASE={'native_runs':[], 'products':{'excel':{'actual_files':True,'independent_qa':True},
                                    'pdf':{'actual_files':True,'independent_qa':True},
                                    'etsy':{'actual_files':True,'independent_qa':True,'owner_creative_approval':False}},
      'repeatable_fulfillment':False,'commercial':{'independent_paid_order_receipt':False,'customer_delivery_verified':False}}


class GateTests(unittest.TestCase):
    def test_isolated_product_not_native(self):
        r=decide(BASE)
        self.assertEqual(r['gate_1_native_execution'],'BLOCKED')
        self.assertEqual(r['gate_2_excel_product'],'PASS_ISOLATED')
        self.assertEqual(r['gate_3_three_products'],'BLOCKED')
        self.assertEqual(r['gate_5_revenue'],'BLOCKED')

    def test_one_native_receipt_insufficient(self):
        e=copy.deepcopy(BASE)
        e['native_runs']=[{'issue':132,'approved':True,'command_exit_code':0,'file_sha256_verified':True,'independent_qa':True}]
        self.assertEqual(decide(e)['gate_1_native_execution'],'BLOCKED')

    def test_duplicate_issue_not_two_receipts(self):
        e=copy.deepcopy(BASE)
        row={'issue':132,'approved':True,'command_exit_code':0,'file_sha256_verified':True,'independent_qa':True}
        e['native_runs']=[row,dict(row)]
        self.assertEqual(decide(e)['gate_1_native_execution'],'BLOCKED')

    def test_native_requires_independent_qa(self):
        e=copy.deepcopy(BASE)
        e['native_runs']=[{'issue':132,'approved':True,'command_exit_code':0,'file_sha256_verified':True,'independent_qa':True},
                          {'issue':133,'approved':True,'command_exit_code':0,'file_sha256_verified':True,'independent_qa':False}]
        self.assertEqual(decide(e)['gate_1_native_execution'],'BLOCKED')

    def test_paid_claim_requires_delivery(self):
        e=copy.deepcopy(BASE)
        e['commercial']['independent_paid_order_receipt']=True
        self.assertEqual(decide(e)['gate_5_revenue'],'BLOCKED')

    def test_full_evidence_pass(self):
        e=copy.deepcopy(BASE)
        e['native_runs']=[{'issue':132,'approved':True,'command_exit_code':0,'file_sha256_verified':True,'independent_qa':True},
                          {'issue':133,'approved':True,'command_exit_code':0,'file_sha256_verified':True,'independent_qa':True}]
        e['products']['etsy']['owner_creative_approval']=True
        e['repeatable_fulfillment']=True
        e['commercial']={'independent_paid_order_receipt':True,'customer_delivery_verified':True}
        self.assertEqual([v for k,v in decide(e).items() if k.startswith('gate_')], ['PASS','PASS_ISOLATED','PASS','PASS','PASS'])


if __name__=='__main__':unittest.main()
