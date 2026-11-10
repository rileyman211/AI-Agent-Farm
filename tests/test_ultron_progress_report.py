import unittest
from tools.ultron_progress_report import render

BASE={'native_runs':[],'products':{'excel':{'actual_files':True,'independent_qa':True}},
      'repeatable_fulfillment':False,'commercial':{'independent_paid_order_receipt':False}}

class ReportTests(unittest.TestCase):
 def test_evidence_accurate_and_no_stale_instructions(self):
  r=render(BASE,[{'path':'demo.xlsx','sha256':'a'*64,'qa':'PASS_ISOLATED'}])
  self.assertIn('Two independently verified native Windows jobs: **BLOCKED**',r)
  self.assertIn('Independent native Excel product QA: **PASS_ISOLATED**',r)
  self.assertIn('Verified paid delivery gate:** BLOCKED',r)
  self.assertNotIn('install the tested v2.2 bridge',r)
  self.assertNotIn('approve new fixed-probe issue #132',r)
 def test_missing_artifact_proof_refused(self):
  with self.assertRaises(ValueError):render(BASE,[{'path':'file'}])
 def test_bad_hash_refused(self):
  with self.assertRaises(ValueError):render(BASE,[{'path':'demo.csv','sha256':'abc','qa':'PASS_ISOLATED'}])
 def test_unsupported_qa_status_refused(self):
  with self.assertRaises(ValueError):render(BASE,[{'path':'demo.csv','sha256':'c'*64,'qa':'FULLY_READY'}])
 def test_native_receipts_then_excel_next(self):
  x=dict(BASE)
  r={'issue':132,'approved':True,'command_exit_code':0,'file_sha256_verified':True,'independent_qa':True}
  x['native_runs']=[r,{**r,'issue':134}]
  s=render(x,[])
  self.assertIn('Two independently verified native Windows jobs: **PASS**',s)
  self.assertIn('Independently inspect the existing Windows Excel workbook',s)
 def test_empty_artifacts_explained(self):
  self.assertIn('No independently inspected file artifacts',render(BASE,[]))

if __name__=='__main__': unittest.main()