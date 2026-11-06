import unittest
from tools.ultron_progress_report import render


class ReportTests(unittest.TestCase):
    def test_no_fabricated_native_or_payment(self):
        e={'native_runs':[],'products':{'excel':{'actual_files':True,'independent_qa':True}},
           'repeatable_fulfillment':False,'commercial':{'independent_paid_order_receipt':False,'customer_delivery_verified':False}}
        r=render(e,[{'path':'demo.xlsx','sha256':'a'*64,'qa':'PASS'}])
        self.assertIn('Native Windows execution (two distinct jobs): **BLOCKED**',r)
        self.assertIn('verified revenue:** none',r)
        self.assertIn('Excel sample: **PASS_ISOLATED**',r)

    def test_missing_artifact_proof_refused(self):
        with self.assertRaises(ValueError):
            render({'native_runs':[],'products':{},'commercial':{}},[{'path':'file'}])


if __name__=='__main__':unittest.main()
