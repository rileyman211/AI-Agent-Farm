import base64,hashlib,io,json,tempfile,threading,unittest,zipfile
from pathlib import Path
from types import SimpleNamespace
from engine.publication import PublicationDesk,REQUIRED

class PublicationTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name);self.out=self.root/'out';self.out.mkdir()
  self.store=SimpleNamespace(lock=threading.RLock(),state={'missions':[]})
  self.desk=PublicationDesk(self.root/'desk.db',self.out,self.root/'drafts',self.store)
  self.mission={'id':'live123','title':'Restaurant guide','workflow_id':'content_affiliate_pilot','status':'COMPLETE','approval':{'status':'APPROVED','snapshot':{'outputs':[]}},'host_quality':{'decision':'PASS'},'outbox_file':'approved.zip','steps':[{'provider':'starnet'}]}
  self.texts={n:'# Reviewed content\n<script>alert(1)</script>\nSource: https://example.com/official\nPROVENANCE: private review record\n' for n in REQUIRED}
  self.build()
  self.store.state['missions']=[self.mission]
 def tearDown(self):self.tmp.cleanup()
 def build(self):
  self.mission['approval']['snapshot']['outputs']=[{'path':n,'size':len(t.encode()),'sha256':hashlib.sha256(t.encode()).hexdigest()} for n,t in self.texts.items()]
  with zipfile.ZipFile(self.out/'approved.zip','w') as z:
   for n,t in self.texts.items():z.writestr(n,t)
 def test_public_export_escapes_html_and_preserves_sources(self):
  result=self.desk.prepare('live123');self.assertTrue(result['publishable'])
  data=base64.b64decode(self.desk.download('live123')['base64'])
  with zipfile.ZipFile(io.BytesIO(data)) as z:
   text=z.read('article_preview.html').decode();self.assertNotIn('<script>',text);self.assertIn('&lt;script&gt;',text)
   self.assertIn('https://example.com/official',text);self.assertNotIn('private review record',text)
   self.assertNotIn('bundle_manifest.json',z.namelist())
 def test_before_approval_and_wrong_workflow_are_blocked(self):
  for field,value in [('status','AWAITING_APPROVAL'),('workflow_id','price_marketing_revenue')]:
   saved=self.mission[field];self.mission[field]=value
   with self.assertRaises(ValueError):self.desk.prepare('live123')
   self.mission[field]=saved
  self.mission['approval']['status']='PENDING'
  with self.assertRaises(ValueError):self.desk.prepare('live123')
 def test_changed_approved_output_is_rejected(self):
  with zipfile.ZipFile(self.out/'approved.zip','w') as z:
   for n,t in self.texts.items():z.writestr(n,t+'tamper')
  with self.assertRaises(ValueError):self.desk.prepare('live123')
  self.assertEqual(self.desk.snapshot()['bundles'],[])
 def test_simulation_is_review_only_and_cannot_report_publication(self):
  self.mission['steps']=[{'provider':'simulation'}]
  record=self.desk.prepare('live123');self.assertFalse(record['publishable'])
  with self.assertRaises(ValueError):self.desk.report({'mission_id':'live123','channel':'blog','url':'https://example.com/article','confirmed_manual_publication':True})
 def test_prepare_is_idempotent_and_download_checks_hash(self):
  first=self.desk.prepare('live123');second=self.desk.prepare('live123');self.assertEqual(first,second)
  (self.root/'drafts'/first['filename']).write_bytes(b'tampered')
  with self.assertRaises(ValueError):self.desk.download('live123')
  with self.assertRaises(ValueError):self.desk.report({'mission_id':'live123','channel':'blog','url':'https://example.com/article','confirmed_manual_publication':True})
 def test_report_requires_confirmation_and_stores_unverified_url_once(self):
  self.desk.prepare('live123');d={'mission_id':'live123','channel':'blog','url':'https://example.com/article'}
  with self.assertRaises(ValueError):self.desk.report(d)
  d['confirmed_manual_publication']=True
  self.assertFalse(self.desk.report(d)['verified_live']);self.desk.report(d)
  self.assertEqual(len(self.desk.snapshot()['reported_publications']),1)
  d['url']='javascript:alert(1)'
  with self.assertRaises(ValueError):self.desk.report(d)
 def test_unknown_mission_and_source_escape_are_blocked(self):
  with self.assertRaises(ValueError):self.desk.prepare('missing')
  self.mission['outbox_file']='../approved.zip'
  with self.assertRaises(ValueError):self.desk.prepare('live123')