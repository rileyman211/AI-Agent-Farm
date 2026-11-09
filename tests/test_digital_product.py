import json
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch
from digital_product_launch import build_buyer_download
from engine.digital_product import validate
from engine.packs import WorkflowPackRegistry
from engine.workflows import WorkflowRegistry
from engine.quality import QualityGate
from tests.pack_fixture import enabled_pack_registry

ROOT = Path(__file__).resolve().parents[1]

class Workspace:
    def __init__(self, root): self.directory = root
    def root(self, *args): return self.directory
    def list_files(self, *args, **kwargs):
        return [{'path':p.relative_to(self.directory).as_posix(), 'size':p.stat().st_size, 'preview':''}
                for p in (self.directory/'output').rglob('*') if p.is_file()]
    def verify_inputs(self, *args): return []
    def runtime_write_json(self, *args): pass

class DigitalProductTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source_tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.source_tmp.cleanup)
        launch = Path(cls.source_tmp.name) / 'launch'
        with patch.object(build_buyer_download, 'LAUNCH', launch):
            cls.source_archive = build_buyer_download.build()

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        out = self.root/'output'; out.mkdir()
        raw = self.source_archive
        (out/'BUYER_DOWNLOAD.zip').write_bytes(raw.read_bytes())
        with zipfile.ZipFile(raw) as z:
            for name in z.namelist():
                leaf = Path(name).name.replace('buyer_instructions.txt','buyer_instructions.md').replace('license.txt','license.md')
                (out/leaf).write_bytes(z.read(name))
        for name in ['product_brief.md','listing_draft.md','editability_check.md']:
            (out/name).write_text('test review fixture')
        (out/'listing_preview.png').write_bytes((ROOT/'digital_product_sample/listing_preview.png').read_bytes())
        self.workspace = Workspace(self.root)
        self.paths = [p['path'] for p in self.workspace.list_files()]

    def gate(self, paths=None):
        return QualityGate(self.workspace).evaluate({'id':'test','workflow_pack':{'pack_id':'digital_product_pilot'}},
                    {'decision':'PASS','inspected_paths':self.paths if paths is None else paths})

    def test_complete_real_archive_passes_structure(self):
        self.assertTrue(validate(self.root/'output/BUYER_DOWNLOAD.zip')['structural_check_passed'])
        self.assertEqual(self.gate()['decision'], 'PASS')

    def test_stale_buyer_archive_is_rejected(self):
        (self.root/'output/catering_menu.svg').write_text('changed source')
        self.assertIn('digital_product_zip_matches_reviewed_files', self.gate()['hard_failures'])

    def test_review_must_cover_required_readable_documents(self):
        paths = [p for p in self.paths if p != 'output/listing_draft.md']
        self.assertEqual(self.gate(paths)['decision'], 'REVISE')
        self.assertIn('digital_product_coverage', self.gate(paths)['hard_failures'])

    def test_binary_files_do_not_require_fake_semantic_inspection(self):
        readable = [
            'output/product_brief.md', 'output/listing_draft.md',
            'output/buyer_instructions.md', 'output/license.md',
            'output/editability_check.md',
        ]
        self.assertEqual(self.gate(readable)['decision'], 'PASS')

    def test_missing_archive_is_rejected(self):
        (self.root/'output/BUYER_DOWNLOAD.zip').unlink()
        self.assertEqual(self.gate()['decision'], 'REVISE')

    def test_internal_files_active_content_external_urls_rejected(self):
        original = self.root/'output/BUYER_DOWNLOAD.zip'
        with zipfile.ZipFile(original) as z: entries={n:z.read(n) for n in z.namelist()}
        for payload in [b'<svg xmlns="http://www.w3.org/2000/svg" onload="alert(1)"/>',
                        b'<svg xmlns="http://www.w3.org/2000/svg"><rect style="fill:url(#x);stroke:url(https://example.com)"/></svg>',
                        b'<svg xmlns="http://www.w3.org/2000/svg"><style>@import "https://example.com";</style></svg>']:
            with self.subTest(payload=payload):
                entries['editable_sources/order_sign.svg']=payload
                bad=self.root/'bad.zip'
                with zipfile.ZipFile(bad,'w') as z:
                    for n,b in entries.items(): z.writestr(n,b)
                self.assertFalse(validate(bad)['structural_check_passed'])

    def test_direct_digital_product_workflow_exists(self):
        workflows=WorkflowRegistry(ROOT/'config/workflows')
        workflow=workflows.get('direct_digital_product')
        self.assertEqual(workflow['id'],'direct_digital_product')
        self.assertNotIn('Etsy', workflow['name'])

    def test_pack_requires_supplied_research(self):
        registry=enabled_pack_registry(ROOT/'config/workflow_packs.json', self.root/'workflow_packs.test.json', {'digital_product_pilot'})
        with self.assertRaises(ValueError): registry.compile('digital_product_pilot',{})
        pack=registry.compile('digital_product_pilot',{'research_notes':'Competition exists; demand unverified.'})
        self.assertEqual(pack['workflow_id'],'direct_digital_product')
        self.assertIsNone(pack['delivery_recipe_id'])
