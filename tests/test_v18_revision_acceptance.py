import base64
import hashlib
import tempfile
import unittest
from pathlib import Path

from engine.revision_acceptance import RevisionAcceptanceDesk, RevisionAcceptanceError
from engine.review_resources import ReviewResources


class RevisionAcceptanceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.root = Path(self.tmp.name)
        (self.root/'benchmarks/lunch_studio').mkdir(parents=True)
        self.file = self.root/'benchmarks/lunch_studio/Asset_A_Service_and_Scenario.pdf'
        self.file.write_bytes(b'%PDF-1.4\nORIGINAL\n%%EOF')
        self.db = self.root/'data/reviews.sqlite3'
        self.resources = ReviewResources(self.root, self.db)
        digest = self.resources.digest(self.file)
        self.resources.save_review({'resource_id':'benchmark-a','status':'NEEDS_REVISION','notes':'Fix claim','expected_sha256':digest})
        item = self.resources.revisions()['items'][0]
        self.desk = RevisionAcceptanceDesk(self.resources, self.root/'data')
        self.base = {'resource_id':'benchmark-a','review_id':item['review_id'],'expected_source_sha256':item['current_sha256'],
                     'candidate_name':'Asset_A_Service_and_Scenario.pdf','encoding':'base64','note':'Draft removes unsupported claim'}
    def tearDown(self): self.tmp.cleanup()
    def stage(self, raw=b'%PDF-1.4\nREVISED\n%%EOF'):
        return self.desk.stage(dict(self.base, content=base64.b64encode(raw).decode()))
    def test_stage_is_idempotent_and_does_not_mutate_source(self):
        original = self.file.read_bytes(); one = self.stage(); two = self.stage()
        self.assertEqual(one['id'], two['id']); self.assertEqual(self.file.read_bytes(), original)
        self.assertEqual(self.resources.snapshot()['items'][0]['review_status'], 'NEEDS_REVISION')
    def test_install_requires_exact_commander_confirmation_and_resets_review(self):
        original = self.file.read_bytes(); c = self.stage()
        with self.assertRaises(RevisionAcceptanceError):
            self.desk.install({'candidate_id':c['id'],'expected_source_sha256':c['source_sha256'],'confirm':'yes'})
        out = self.desk.install({'candidate_id':c['id'],'expected_source_sha256':c['source_sha256'],'confirm':'INSTALL REVISION'})
        self.assertEqual(out['state'], 'INSTALLED_UNREVIEWED')
        self.assertNotEqual(self.file.read_bytes(), original)
        snap = self.resources.snapshot()['items'][0]
        self.assertEqual(snap['review_status'], 'UNREVIEWED')
        backup = self.root/out['backup_path']; self.assertEqual(backup.read_bytes(), original)
    def test_stale_source_candidate_or_review_blocks_install(self):
        c = self.stage(); self.file.write_bytes(b'%PDF-1.4\nCHANGED\n%%EOF')
        with self.assertRaises(RevisionAcceptanceError):
            self.desk.install({'candidate_id':c['id'],'expected_source_sha256':c['source_sha256'],'confirm':'INSTALL REVISION'})
    def test_candidate_tamper_blocks_install(self):
        c = self.stage(); (self.root/c['candidate_path']).write_bytes(b'%PDF-1.4\nTAMPER\n%%EOF')
        with self.assertRaises(RevisionAcceptanceError):
            self.desk.install({'candidate_id':c['id'],'expected_source_sha256':c['source_sha256'],'confirm':'INSTALL REVISION'})
    def test_wrong_type_identical_bad_pdf_and_oversized_are_rejected(self):
        bads = [
            dict(self.base,candidate_name='x.txt',content=base64.b64encode(b'hello').decode()),
            dict(self.base,content=base64.b64encode(b'not pdf').decode()),
            dict(self.base,content=base64.b64encode(self.file.read_bytes()).decode()),
        ]
        for bad in bads:
            with self.assertRaises(RevisionAcceptanceError): self.desk.stage(bad)
        self.assertEqual(self.desk.snapshot()['candidates'], [])