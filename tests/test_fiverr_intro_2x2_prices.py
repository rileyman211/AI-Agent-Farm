import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

def load(name):
    return json.loads((ROOT / name).read_text(encoding="utf-8"))

class FiverrIntroOfferTests(unittest.TestCase):
    def test_two_launch_gigs_two_commercial_scopes(self):
        profile = load("config/fiverr_profile_operator.json")
        self.assertEqual(profile["version"], 3)
        gigs = {g["id"]: g for g in profile["gigs"]}
        self.assertEqual(set(gigs), {"contractor_local_seo","local_promo_copy_pack"})
        for gig in gigs.values():
            self.assertEqual(len(gig["packages"]), 2)
            self.assertEqual(gig["packages"][0]["listing_visibility"], "PUBLIC_BASIC_ONLY")
            self.assertEqual(gig["packages"][1]["listing_visibility"], "BUYER_REQUESTED_CUSTOM_OFFER_ONLY")
            for tier in gig["packages"]:
                self.assertEqual(tier["expected_seller_earnings_usd"], round(tier["price_usd"] * 0.8, 2))
                self.assertGreaterEqual(tier["revisions"], 1)
                self.assertGreater(tier["target_hours_cap"], 0)

    def test_intro_price_scope_definitions(self):
        profile = load("config/fiverr_profile_operator.json")
        gigs = {g["id"]: g for g in profile["gigs"]}
        self.assertEqual([v["price_usd"] for v in gigs["contractor_local_seo"]["packages"]],[100,299])
        self.assertEqual([v["price_usd"] for v in gigs["local_promo_copy_pack"]["packages"]],[49,129])
        seo = gigs["contractor_local_seo"]["packages"]
        self.assertIn("Read-only",seo[0]["scope"])
        self.assertIn("manager access",seo[1]["scope"])
        self.assertIn("No website editing",seo[1]["scope"])
        promo = gigs["local_promo_copy_pack"]["packages"]
        self.assertTrue(all("No graphics" in v["scope"] for v in promo))
        self.assertEqual(profile["goals"]["hold_until_demand"],["google_posts_review_copy","ai_workflow_audit"])

    def test_storefront_matches_plan_and_human_gates(self):
        f = load("config/fiverr_etsy_launch.json")
        g = {x["id"]:x for x in f["fiverr"]["proposed_gigs"]}
        self.assertEqual(len(g),2)
        self.assertEqual((g["contractor_local_seo"]["public_basic_usd"],g["contractor_local_seo"]["custom_offer_premium_usd"]),(100,299))
        self.assertEqual((g["local_promo_copy_pack"]["public_basic_usd"],g["local_promo_copy_pack"]["custom_offer_premium_usd"]),(49,129))
        self.assertTrue(f["capital_policy"]["paid_actions_require_explicit_user_approval"])
        self.assertTrue(f["capital_policy"]["payments_or_fees_not_yet_authorized"])

    def test_pack_briefs_do_not_instruct_outdated_launch_prices(self):
        packs=load("config/workflow_packs.json")["packs"]
        for id in ("fiverr_profile_quick_services","fiverr_etsy_launch"):
            p=next(x for x in packs if x["id"]==id)
            self.assertIn("PRICE_MARKETING_FIVERR_2X2_LAUNCH_V3_20261008.md",p["brief_template"])
            self.assertIn("$100",p["brief_template"])
            self.assertIn("$299",p["brief_template"])
            self.assertIn("$49",p["brief_template"])
            self.assertIn("$129",p["brief_template"])
            self.assertIn("Custom Offer",p["brief_template"])

if __name__ == "__main__":
    unittest.main()
