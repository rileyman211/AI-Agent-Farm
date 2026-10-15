import importlib.util,sys,unittest
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('verified_ats',ROOT/'tools'/'ULTRON_VERIFIED_ATS_SOURCES_20261015.py')
scout=importlib.util.module_from_spec(spec);spec.loader.exec_module(scout)
class VerifiedATSScoutTests(unittest.TestCase):
 def test_explicit_remote_us_allowed(self):
  self.assertTrue(scout.qualifies({'title':'Marketing Operations Specialist','location':{'name':'Remote - US'}}))
 def test_foreign_remote_rejected(self):
  self.assertFalse(scout.qualifies({'title':'Contract: Deal Support Coordinator','location':{'name':'Remote - Argentina; Brazil; Chile'}}))
 def test_undefined_remote_rejected(self):
  self.assertFalse(scout.qualifies({'title':'Marketing Coordinator','location':{'name':'Remote'}}))
 def test_senior_and_management_rejected(self):
  for title in ('Senior Marketing Operations Analyst','Channel Marketing Manager (Contract)','Director of Marketing','Lead Operations Analyst'):
   with self.subTest(title=title):self.assertFalse(scout.qualifies({'title':title,'location':{'name':'Remote - US'}}))
 def test_live_official_board_filter(self):
  def mock_get(url):
   return {'jobs':[
    {'title':'Marketing Operations Specialist','location':{'name':'Remote - US'},'absolute_url':'https://job-boards.greenhouse.io/newsela/jobs/1000','id':1000},
    {'title':'Marketing Coordinator','location':{'name':'Remote - Europe'},'absolute_url':'https://job-boards.greenhouse.io/newsela/jobs/2000','id':2000},
    {'title':'Content Coordinator','location':{'name':'Remote - US'},'absolute_url':'https://fake.example/jobs/3000','id':3000}]}
  with patch.object(scout,'get_json',side_effect=mock_get):
   with patch.dict(scout.BOARDS,{'newsela':'Newsela'},clear=True):
    rows,status=scout.collect()
  self.assertEqual([x['job_id'] for x in rows],['1000'])
  self.assertEqual(status[0]['status'],'LIVE_200')
 def test_failed_source_cannot_produce_candidate(self):
  with patch.object(scout,'get_json',side_effect=ValueError('HTTP 404')):
   with patch.dict(scout.BOARDS,{'missing':'Missing'},clear=True):
    rows,status=scout.collect()
  self.assertEqual(rows,[])
  self.assertEqual(status[0]['status'],'UNAVAILABLE')
if __name__=='__main__':unittest.main()
