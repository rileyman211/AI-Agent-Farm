import json
import tempfile
import unittest
from pathlib import Path

from PIL import Image
import fitz

from engine.sales_assets import SalesAssetRenderer


ROOT = Path(__file__).resolve().parents[1]


class SalesAssetRendererCurrentMasterTests(unittest.TestCase):
    def test_business_named_one_page_assets_and_contact_sheet_with_sourced_media(self):
        with tempfile.TemporaryDirectory() as td:
            ws = Path(td)
            out = ws / 'output'
            intel = ws / 'intelligence'
            media = ws / 'media'
            out.mkdir()
            intel.mkdir()
            media.mkdir()

            image_path = media / 'official_food.jpg'
            Image.new('RGB', (1200, 800), 'white').save(image_path, quality=90)
            (intel / 'asset_source_manifest.json').write_text(json.dumps({
                'business_name': 'Demo Cafe',
                'sources': [{
                    'source_url': 'https://example.com/menu',
                    'source_type': 'official website',
                    'asset_kind': 'product photo',
                    'description': 'official menu image',
                    'official_business_source': True,
                    'local_path_if_downloaded': 'workspace:media/official_food.jpg',
                    'usage_note': 'private prospect mockup',
                }],
            }), encoding='utf-8')

            common = 'PROVENANCE: test source\n'
            (out / 'asset_a_service_sheet.md').write_text(
                '# A\n## Demo Cafe\n## Why this matters\nMake ordering easier.\n'
                '## 3 Growth Opportunities\n- Office lunch\n- Direct order path\n- Repeat customers\n'
                '## Illustrative Revenue Opportunity\n10 additional orders x $50 = $500. Illustrative only.\n'
                '## 30-Day Action Plan\nWeek 1 plan. Week 2 media. Week 3 launch. Week 4 refine.\n'
                '## What Price Marketing Will Build\n- Landing page\n- Customer media\n' + common,
                encoding='utf-8',
            )
            (out / 'asset_b_media_concept.md').write_text(
                '# B\n## Demo Cafe\n## Lunch Made Easy\nFresh lunch for the neighborhood.\n'
                '## Order\nCall to order or visit today.\n' + common,
                encoding='utf-8',
            )
            (out / 'asset_c_personalized_pitch.md').write_text(
                '# C\n## Demo Cafe\n## Decision Maker\nAsk for the owner/operator.\n'
                '## Opening\nHey, I put together two ideas.\n## Questions\n- What do you want to grow?\n'
                '## Objections\n- We are busy. Keep the focus narrow.\n' + common,
                encoding='utf-8',
            )

            renderer = SalesAssetRenderer(ROOT / 'config' / 'price_marketing.json')
            rows = renderer.render(ws, business_name='Demo Cafe')

            for suffix in (
                'Demo_Cafe_Asset_A_Sales_Growth_Plan.pdf',
                'Demo_Cafe_Asset_B_Customer_Media.pdf',
                'Demo_Cafe_Asset_C_Personalized_Pitch.pdf',
            ):
                path = out / suffix
                self.assertTrue(path.is_file())
                with fitz.open(path) as doc:
                    self.assertEqual(len(doc), 1)

            self.assertTrue((out / 'Demo_Cafe_ABC_Contact_Sheet_QA.png').is_file())
            self.assertTrue((ws / 'meta' / 'sales_render_media' / 'b_hero.jpg').is_file())
            self.assertTrue(any(x.get('kind') == 'qa_contact_sheet' for x in rows))


if __name__ == '__main__':
    unittest.main()
