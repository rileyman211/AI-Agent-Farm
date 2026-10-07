import json
import tempfile
import unittest
import zipfile
from pathlib import Path

import fitz

from engine.passive_income_builder import build_passive_income_workspace, MINIMUM_MD_BYTES


class PassiveIncomeBuilderTests(unittest.TestCase):
    def test_builds_customer_downloads_and_seller_launch_bundle(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            out=root/'output'
            plans=root/'plans'
            out.mkdir(parents=True)
            plans.mkdir(parents=True)

            sources={
                'product_1.md':'# Product One\n\nPROVENANCE: test\n\nUseful product one content.\n' + ('A useful checklist item.\n'*80),
                'product_1_quick_start.md':'# Product One Quick Start\n\nPROVENANCE: test\n\n1. Open it\n2. Use it\n',
                'product_1_sales_page.md':'PROVENANCE: test\n# Product One Sales\nClear value.',
                'product_2.md':'# Product Two\n\nPROVENANCE: test\n\nUseful product two content.\n' + ('A different workflow item.\n'*80),
                'product_2_quick_start.md':'# Product Two Quick Start\n\nPROVENANCE: test\n\n1. Open it\n2. Use it\n',
                'product_2_sales_page.md':'PROVENANCE: test\n# Product Two Sales\nClear value.',
                'lead_magnet.md':'# Free Lead Magnet\n\nPROVENANCE: test\n\nUseful free resource.',
                'content_cluster.md':'PROVENANCE: test\n# Content Cluster\n' + ('- Buyer intent article brief\n'*50),
                'fulfillment_plan.md':'PROVENANCE: test\n# Fulfillment\n' + ('- Local automated step\n'*40),
                'storefront_bundle.md':'PROVENANCE: test\n# Storefront\n' + ('- Listing and FAQ detail\n'*40),
            }
            for name,body in sources.items():
                (out/name).write_text(body,encoding='utf-8')
            (plans/'passive_catalog_strategy.md').write_text('Primary audience: test buyers',encoding='utf-8')

            records=build_passive_income_workspace(root,{})
            self.assertTrue(records)

            for name in ('product_1.pdf','product_2.pdf','lead_magnet.pdf'):
                p=out/name
                self.assertTrue(p.is_file())
                with fitz.open(p) as doc:
                    self.assertGreaterEqual(len(doc),1)

            expected={
                'PRODUCT_1_DOWNLOAD.zip':{'product_1.pdf','quick_start.pdf'},
                'PRODUCT_2_DOWNLOAD.zip':{'product_2.pdf','quick_start.pdf'},
                'LEAD_MAGNET_DOWNLOAD.zip':{'lead_magnet.pdf'},
            }
            for name,members in expected.items():
                with zipfile.ZipFile(out/name) as zf:
                    self.assertEqual(set(zf.namelist()),members)
                    self.assertIsNone(zf.testzip())

            with zipfile.ZipFile(out/'PASSIVE_SELLER_LAUNCH.zip') as zf:
                names=set(zf.namelist())
                self.assertIn('downloads/PRODUCT_1_DOWNLOAD.zip',names)
                self.assertIn('downloads/PRODUCT_2_DOWNLOAD.zip',names)
                self.assertIn('seller/storefront_bundle.md',names)
                self.assertIn('seller/passive_catalog_strategy.md',names)
                self.assertIsNone(zf.testzip())

    def test_host_hardens_thin_outputs_without_commercial_promises(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            out=root/'output'; plans=root/'plans'
            out.mkdir(parents=True); plans.mkdir(parents=True)
            plans.joinpath('passive_catalog_strategy.md').write_text(str({
                'PRIMARY BUYER':'independent consultants',
                'PRODUCT 1':{'name':'Discovery Toolkit'},
                'PRODUCT 2':{'name':'Decision Scorecard'},
                'LEAD MAGNET':{'name':'Discovery Checklist'},
            }),encoding='utf-8')
            for name in MINIMUM_MD_BYTES:
                body='PROVENANCE: test\n# Thin file\nReusable working material.\n'
                if name in {'product_1_sales_page.md','product_2_sales_page.md'}:
                    body += 'No hidden fees. Instant digital download. Delivered instantly after payment confirmation.\n'
                out.joinpath(name).write_text(body,encoding='utf-8')

            build_passive_income_workspace(root,{})
            for name,minimum in MINIMUM_MD_BYTES.items():
                p=out/name
                self.assertGreaterEqual(p.stat().st_size,minimum,name)
                text=p.read_text(encoding='utf-8').lower()
                self.assertNotIn('no hidden fees',text)
                self.assertNotIn('money-back guarantee',text)
                self.assertNotIn('satisfaction guarantee',text)
                self.assertNotIn('pre-configured stripe',text)
                self.assertNotIn('backed by',text)

            self.assertIn('Interview Planning Worksheet',(out/'product_1.md').read_text(encoding='utf-8'))
            self.assertIn('Interview Scorecard',(out/'product_2.md').read_text(encoding='utf-8'))
            self.assertIn('Fulfillment Control Plan',(out/'fulfillment_plan.md').read_text(encoding='utf-8'))

    def test_workflow_requires_substance_and_explicit_qa_coverage(self):
        root = Path(__file__).resolve().parents[1]
        workflow = json.loads((root/'config'/'workflows'/'passive_income_factory.json').read_text(encoding='utf-8'))
        stages = {row['id']: row for row in workflow['stages']}
        production = stages['production']['instructions']
        qa = stages['qa']['instructions']
        self.assertIn('at least 1600 bytes', production)
        self.assertIn('at least 1800 bytes', production)
        self.assertIn('at least 1200 bytes', production)
        self.assertIn('unsupported quantified', production)
        for rel in (
            'output/product_1.md','output/product_1_quick_start.md','output/product_1_sales_page.md',
            'output/product_2.md','output/product_2_quick_start.md','output/product_2_sales_page.md',
            'output/lead_magnet.md','output/content_cluster.md','output/fulfillment_plan.md','output/storefront_bundle.md',
        ):
            self.assertIn(rel, qa)
        self.assertIn('inspected_paths', qa)


if __name__=='__main__':
    unittest.main()