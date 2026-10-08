import json
import unittest
from pathlib import Path

from engine.price_media import validate_media_manifest
from engine.packs import WorkflowPackRegistry

ROOT=Path(__file__).resolve().parents[1]


class PriceMarketingVisualMasterTests(unittest.TestCase):
    def _good(self):
        return {
          "version": 1,
          "prospects": [{
            "prospect_id": "sample-local-shop",
            "visuals": [{
              "asset": "B",
              "role": "hero",
              "source_kind": "licensed_stock",
              "source_url": "https://example.com/stock-photo",
              "license_or_permission": "licensed for commercial reuse",
              "depicts_real_business": False,
              "approved_for_client_use": True,
              "visual_description": "cobbler repairing shoe",
              "file_path": "sources/cobbler.jpg"
            }]
          }]
        }

    def test_current_master_link_and_source_priority(self):
        master=(ROOT/"docs/PRICE_MARKETING_ASSET_MASTER_V2026_10_08.md").read_text(encoding="utf-8")
        self.assertIn("three separate",master)
        self.assertIn("No fake",master.replace("no fake","No fake") if "No fake" in master else master)
        cfg=json.loads((ROOT/"config/price_marketing.json").read_text(encoding="utf-8"))
        self.assertEqual(cfg["current_master"]["source"],"docs/PRICE_MARKETING_ASSET_MASTER_V2026_10_08.md")
        self.assertEqual(cfg["asset_standard"]["photo_source_order"][-1],"generated_illustrative_only")

    def test_online_pack_uses_current_live_site_and_master(self):
        packs=WorkflowPackRegistry(ROOT/"config/workflow_packs.json")
        compiled=packs.compile("price_marketing_online_outreach",{
          "area":"St. Petersburg / Pinellas County, FL",
          "quantity":"30","draft_count":"8","categories":"restaurant","notes":""
        })
        brief=compiled["brief"]
        self.assertIn("docs/PRICE_MARKETING_ASSET_MASTER_V2026_10_08.md",brief)
        self.assertIn("https://pricemarketing727.wixsite.com/my-site-1",brief)
        self.assertNotIn("https://rileyfinnprice.wixsite.com/price-marketing",brief)
        self.assertIn("Asset C stays internal",brief)
        self.assertIn("real",brief.lower())

    def test_live_scout_and_sales_pack_reference_master(self):
        for name in ("price_marketing_scout","price_marketing_prospect"):
          packs=WorkflowPackRegistry(ROOT/"config/workflow_packs.json")
          p=packs.get(name)
          self.assertIn("PRICE_MARKETING_ASSET_MASTER_V2026_10_08.md",p["brief_template"])

    def test_proper_media_source_passes(self):
        self.assertEqual(validate_media_manifest(self._good(),["sample-local-shop"]),[])

    def test_missing_prospect_is_blocked(self):
        self.assertTrue(any("missing media proof" in x for x in validate_media_manifest(self._good(),["absent"])))

    def test_generated_fake_storefront_is_blocked(self):
        data=self._good()
        v=data["prospects"][0]["visuals"][0]
        v.update(source_kind="generated_support",depicts_real_business=True,approved_for_client_use=True)
        errors=validate_media_manifest(data,["sample-local-shop"])
        self.assertTrue(any("cannot represent actual business" in x for x in errors))
        self.assertTrue(any("cannot be approved" in x for x in errors))

    def test_pending_license_cannot_be_approved(self):
        data=self._good()
        data["prospects"][0]["visuals"][0]["license_or_permission"]="permission pending"
        self.assertTrue(any("unverified rights" in x for x in validate_media_manifest(data,["sample-local-shop"])))

    def test_empty_queue_can_have_empty_manifest(self):
        self.assertEqual(validate_media_manifest({"version":1,"prospects":[]},[]),[])


if __name__=="__main__":
    unittest.main()
