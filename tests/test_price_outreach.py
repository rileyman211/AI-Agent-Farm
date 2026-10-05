import json
from contextlib import closing
import shutil
import tempfile
import threading
import unittest
import uuid
from pathlib import Path
from types import SimpleNamespace
from email import policy
from email.parser import BytesParser
from engine.price_outreach import PriceOutreach,BODY,HIHELLO,WEBSITE,ASSETS
from install_price_outreach import install,patched

ROOT=Path(__file__).resolve().parents[1]

class OutreachTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name);self.mid=str(uuid.uuid4())
  self.prospect={'id':'p1','business_name':'Example Cafe','contact_email':'cafe@example.org','mission_id':self.mid,'crm_stage':'REVIEW'}
  self.revenue=SimpleNamespace(get=lambda pid:self.prospect if pid=='p1' else (_ for _ in ()).throw(ValueError('Unknown prospect')),list=lambda:[self.prospect])
  self.mission={'id':self.mid,'status':'AWAITING_APPROVAL','host_quality':{'decision':'PASS'}}
  self.engine=SimpleNamespace(runtime_mode='openai',store=SimpleNamespace(lock=threading.RLock(),state={'missions':[self.mission]}))
  self.output=self.root/'runs'/self.mid/'workspace/output';self.output.mkdir(parents=True)
  for name in ASSETS:(self.output/name).write_bytes(b'%PDF-1.4\nFixture '+name.encode())
  self.desk=PriceOutreach(self.root,self.root/'data/outreach.sqlite3',self.revenue,self.engine)
  self.request={'prospect_id':'p1','recipient':'cafe@example.org','review_note':'Verified public email; inspected both business PDFs','confirm':'PREPARE REVIEWED OUTREACH'}
 def tearDown(self):self.tmp.cleanup()
 def prepare(self):return self.desk.prepare(self.request)
 def approve(self,row):return self.desk.approve({'id':row['id'],'expected_sha256':row['sha256'],'confirm':'APPROVE OUTREACH HANDOFF'})
 def test_exact_template_and_no_send(self):
  row=self.prepare();self.assertEqual(row['body'],BODY.format(business='Example Cafe',website=WEBSITE,hihello=HIHELLO));self.assertEqual(row['truth'],'NOT_SENT');self.assertEqual(row['status'],'PENDING_REVIEW')
  self.assertNotIn('content',row['attachments'][0]);self.assertEqual(self.desk.snapshot()['items'][0]['id'],row['id'])
 def test_duplicate_prepare_and_restart_are_idempotent(self):
  one=self.prepare();self.assertEqual(one['id'],self.prepare()['id']);self.approve(one)
  desk=PriceOutreach(self.root,self.desk.db,self.revenue,self.engine);self.assertEqual(desk.prepare(self.request)['status'],'APPROVED_FOR_HANDOFF');self.assertEqual(len(desk.snapshot()['items']),1)
 def test_export_requires_exact_approval_and_retains_attachments(self):
  row=self.prepare()
  with self.assertRaises(ValueError):self.desk.export(row['id'])
  with self.assertRaises(ValueError):self.desk.approve({'id':row['id'],'expected_sha256':'wrong','confirm':'APPROVE OUTREACH HANDOFF'})
  self.approve(row);msg=BytesParser(policy=policy.default).parsebytes(self.desk.export(row['id']))
  self.assertEqual(msg['To'],'cafe@example.org');self.assertEqual(msg['Subject'],'A couple marketing ideas for Example Cafe');self.assertIsNone(msg['From'])
  self.assertEqual([p.get_filename() for p in msg.iter_attachments()],list(ASSETS))
  for part in msg.iter_attachments():self.assertEqual(part.get_payload(decode=True),(self.output/part.get_filename()).read_bytes())
 def test_recipient_and_header_injection_blocked(self):
  for value in ('other@example.org','Name <cafe@example.org>','cafe@example.org\nBcc:evil@example.org'):
   with self.assertRaises(ValueError):self.desk.prepare(dict(self.request,recipient=value))
  self.prospect['business_name']='Cafe\nBcc:evil@example.org'
  with self.assertRaises(ValueError):self.prepare()
 def test_attestation_quality_and_simulation_gates(self):
  with self.assertRaises(ValueError):self.desk.prepare(dict(self.request,confirm='yes'))
  with self.assertRaises(ValueError):self.desk.prepare(dict(self.request,review_note=''))
  self.engine.runtime_mode='simulation'
  with self.assertRaises(ValueError):self.prepare()
  self.engine.runtime_mode='openai';self.mission['host_quality']['decision']='FAIL'
  with self.assertRaises(ValueError):self.prepare()
 def test_missing_unrelated_running_and_unsafe_assets_blocked(self):
  self.prospect['mission_id']=str(uuid.uuid4())
  with self.assertRaises(ValueError):self.prepare()
  self.prospect['mission_id']=self.mid;self.mission['status']='RUNNING'
  with self.assertRaises(ValueError):self.prepare()
  self.mission['status']='AWAITING_APPROVAL';path=self.output/ASSETS[0];path.unlink();path.symlink_to(self.output/ASSETS[1])
  with self.assertRaises(ValueError):self.prepare()
 def test_changed_asset_contact_or_business_invalidates_handoff(self):
  row=self.prepare();self.approve(row);path=self.output/ASSETS[0];original=path.read_bytes();path.write_bytes(original+b'changed')
  with self.assertRaises(ValueError):self.desk.export(row['id'])
  fresh=self.prepare();self.assertNotEqual(fresh['id'],row['id']);self.assertEqual(fresh['status'],'PENDING_REVIEW')
  path.write_bytes(original);self.prospect['contact_email']='other@example.org'
  with self.assertRaises(ValueError):self.desk.export(row['id'])
  self.prospect['contact_email']='cafe@example.org';self.prospect['business_name']='Another Cafe'
  with self.assertRaises(ValueError):self.desk.export(row['id'])
 def test_invalid_pdf_and_payload_tampering_blocked(self):
  row=self.prepare();self.approve(row)
  with closing(self.desk.connect()) as con,con:con.execute('UPDATE price_outreach SET payload=?',(json.dumps({'to':'evil@example.org'}),))
  with self.assertRaises(ValueError):self.desk.export(row['id'])
  (self.output/ASSETS[0]).write_text('not a PDF')
  with self.assertRaises(ValueError):self.prepare()

class InstallerTests(unittest.TestCase):
 def fixture(self,root):
  (root/'frontend').mkdir();(root/'engine').mkdir();(root/'engine/revenue.py').write_text('# fixture')
  (root/'runtime.py').write_text("from engine.revenue import PriceMarketingRevenueOS, RevenueError\nlaunch_doctor = RevenueLaunchDoctor()\ndef get():\n        if parsed.path == '/api/revenue':\n            pass\ndef post():\n        if parsed.path == '/api/revisions/candidates/stage':\n            pass\n")
  (root/'frontend/index.html').write_text('<nav id="nav"></nav>');(root/'data').mkdir();(root/'data/sentinel').write_text('keep');(root/'.env').write_text('keep')
 def test_install_is_narrow_backed_up_and_idempotent(self):
  with tempfile.TemporaryDirectory() as td:
   root=Path(td);self.fixture(root);old=(root/'runtime.py').read_bytes();out=install(root,ROOT)
   self.assertEqual((Path(out['backup'])/'runtime.py').read_bytes(),old);self.assertEqual((root/'data/sentinel').read_text(),'keep');self.assertEqual((root/'.env').read_text(),'keep')
   self.assertEqual(out['emails_sent'],0);text=(root/'runtime.py').read_text();install(root,ROOT);self.assertEqual((root/'runtime.py').read_text(),text)
 def test_unknown_layout_changes_nothing(self):
  with tempfile.TemporaryDirectory() as td:
   root=Path(td);self.fixture(root);(root/'runtime.py').write_text('unknown=1');before=(root/'runtime.py').read_bytes()
   with self.assertRaises(ValueError):install(root,ROOT)
   self.assertEqual((root/'runtime.py').read_bytes(),before);self.assertFalse((root/'backups').exists())
 def test_modified_addon_is_preserved(self):
  with tempfile.TemporaryDirectory() as td:
   root=Path(td);self.fixture(root);(root/'engine/price_outreach.py').write_text('# custom')
   with self.assertRaises(ValueError):install(root,ROOT)
   self.assertEqual((root/'engine/price_outreach.py').read_text(),'# custom')
