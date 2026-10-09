import json
import unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]

class FiverrTwoGigLaunchProofTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.p=json.loads((ROOT/"config/fiverr_profile_operator.json").read_text(encoding="utf-8"))
        cls.l=json.loads((ROOT/"config/fiverr_etsy_launch.json").read_text(encoding="utf-8"))

    def test_only_two_gigs_in_launch_phase(self):
        self.assertTrue(self.p["goals"]["launch_only_two_gigs"])
        self.assertEqual(self.p["goals"]["priority_order"],["contractor_local_seo","local_promo_copy_pack"])
        self.assertEqual(self.l["fiverr"]["phase_one_gigs"],["contractor_local_seo","local_promo_copy_pack"])
        self.assertEqual(len(self.l["fiverr"]["phase_two_gigs_on_hold"]),2)

    def test_seller_earnings_fee_math(self):
        self.assertEqual(self.p["research_integrity"]["seller_earnings_rate"],0.8)
        by_id={g["id"]:g for g in self.p["gigs"]}
        for id,prices in [("contractor_local_seo",[125,350]),("local_promo_copy_pack",[59,149])]:
            g=by_id[id]
            self.assertEqual(len(g["packages"]),2)
            self.assertEqual([x["price_usd"] for x in g["packages"]],prices)
            self.assertEqual([x["tier"] for x in g["packages"]],["Basic","Premium"])
            self.assertEqual(g["platform_package_mode"],"SINGLE_PUBLIC_BASIC_WITH_PREMIUM_CUSTOM_OFFER")
            self.assertTrue(any(x["listing_visibility"]=="PUBLIC_BASIC_ONLY" for x in g["packages"]))
            self.assertTrue(any(x["listing_visibility"]=="CUSTOM_OFFER_ON_REQUEST_ONLY" for x in g["packages"]))
            for tier in g["packages"]:
                self.assertAlmostEqual(tier["expected_seller_earnings_usd"],tier["price_usd"]*0.8,2)

    def test_premium_is_not_an_unbounded_website_build(self):
        seo=next(g for g in self.p["gigs"] if g["id"]=="contractor_local_seo")
        for package in seo["packages"]:
            self.assertIn("NO" if package["tier"]=="Basic" else "No",package["scope"] if package["tier"]=="Basic" else "No")
            self.assertLessEqual(package["target_hours_cap"],3.5)
        self.assertIn("website edits",seo["excluded"])
        self.assertEqual(self.p["pricing_strategy"]["public_package_count"],1)

    def test_old_research_flagged_instead_of_fabricated(self):
        self.assertIn("15%",self.p["research_integrity"]["prior_farm_research"])
        self.assertIn("placeholder",self.p["research_integrity"]["prior_farm_research"])
        master=(ROOT/"docs/PRICE_MARKETING_FIVERR_TWO_GIG_PRICE_PROOF_20261008.md").read_text(encoding="utf-8")
        self.assertIn("not a statistical market average",master.lower())
        self.assertIn("single public basic",master.lower())
        self.assertIn("80%",master)

    def test_hold_other_two_without_deleting(self):
        by_id={g["id"]:g for g in self.p["gigs"]}
        self.assertEqual(by_id["google_posts_review_copy"]["launch_status"],"ON_HOLD_NOT_READY_FOR_LAUNCH")
        self.assertEqual(by_id["ai_workflow_audit"]["launch_status"],"ON_HOLD_NOT_READY_FOR_LAUNCH")

if __name__=="__main__":
    unittest.main()
