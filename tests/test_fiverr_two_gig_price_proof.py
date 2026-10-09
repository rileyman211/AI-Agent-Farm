import json
import unittest
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]

class FiverrTwoGigPriceProofTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.p=json.loads((ROOT/"config/fiverr_profile_operator.json").read_text(encoding="utf-8"))
        cls.launch=json.loads((ROOT/"config/fiverr_etsy_launch.json").read_text(encoding="utf-8"))

    def test_only_two_launch_gigs_with_no_fake_two_columns(self):
        self.assertEqual(self.p["goals"]["priority_order"],["contractor_local_seo","local_promo_copy_pack"])
        self.assertEqual(len(self.p["gigs"]),2)
        self.assertTrue(self.p["goals"]["launch_only_two_gigs"])
        self.assertEqual(self.p["pricing_strategy"]["public_package_count"],1)
        self.assertIn("Custom Offer",self.launch["fiverr"]["package_display_policy"])

    def test_prices_and_seller_fee_are_correct(self):
        self.assertEqual(self.p["research_integrity"]["seller_earnings_rate"],0.8)
        ids={g["id"]:g for g in self.p["gigs"]}
        self.assertEqual([t["price_usd"] for t in ids["contractor_local_seo"]["packages"]],[125,350])
        self.assertEqual([t["price_usd"] for t in ids["local_promo_copy_pack"]["packages"]],[59,149])
        for gig in self.p["gigs"]:
            self.assertEqual([t["tier"] for t in gig["packages"]],["Basic","PremiumCustomOffer"])
            self.assertEqual(gig["platform_package_mode"],"SINGLE_PUBLIC_BASIC_WITH_PREMIUM_CUSTOM_OFFER")
            for t in gig["packages"]:
                self.assertAlmostEqual(t["expected_seller_earnings_usd"],0.8*t["price_usd"],2)

    def test_scope_does_not_accidentally_sell_site_editing(self):
        gig=next(x for x in self.p["gigs"] if x["id"]=="contractor_local_seo")
        self.assertTrue(all(t["target_hours_cap"]<=3.5 for t in gig["packages"]))
        self.assertIn("website edits",gig["excluded"])
        self.assertFalse(any("approved site editor" in s for s in gig["required_inputs"]))
        self.assertIn("GBP manager",gig["required_inputs"][-1] if "GBP manager" in gig["required_inputs"][-1] else gig["required_inputs"][-2])

    def test_research_does_not_claim_comparable_sales(self):
        disclaimer=self.p["research_integrity"]["prior_farm_research"].lower()
        self.assertIn("15%",disclaimer)
        self.assertIn("placeholder",disclaimer)
        doc=(ROOT/"docs/PRICE_MARKETING_FIVERR_TWO_GIG_PRICE_PROOF_20261008.md").read_text(encoding="utf-8").lower()
        self.assertIn("not a statistical market average",doc)
        self.assertIn("one public basic",doc)
        self.assertIn("80%",doc)

if __name__=="__main__":
    unittest.main()
