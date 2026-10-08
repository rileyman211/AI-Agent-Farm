import json
import unittest
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]

def read(relative):
    return json.loads((ROOT/relative).read_text(encoding="utf-8"))

class CapitalFlexibleLaunchPolicyTests(unittest.TestCase):
    def test_zero_upfront_lock_lifted_without_any_automatic_spending(self):
        bridge=read("config/first_cash_bridge.json")
        self.assertEqual(bridge["mode"],"CAPITAL_FLEXIBLE_REVENUE_LAUNCH")
        policy=bridge["capital_policy"]
        self.assertIsNone(policy["startup_budget_cap_usd"])
        self.assertFalse(policy["automatic_spend_approved"])
        self.assertTrue(policy["per_transaction_approval_required"])
        for term in ("Connects","Etsy fees","paid ads"):
            self.assertNotIn(term,bridge["blocked"])

    def test_marketplace_scope_and_asset_truth(self):
        market=read("config/fiverr_etsy_launch.json")
        self.assertTrue(market["capital_policy"]["payments_or_fees_not_yet_authorized"])
        # Budget eligibility is not actual authorization. False here means fees not authorized.
        self.assertIn("connects",market["channel_boundaries"]["upwork"].lower())
        names=[x["id"] for x in market["etsy"]["launch_products"]]
        self.assertEqual(names,["restaurant_starter_29"])
        self.assertIn("instant",market["launch_law"][-1].lower())

    def test_live_checkout_truth_preserved(self):
        offers=read("config/active_cash_offers.json")
        by_id={o["id"]:o for o in offers["offers"]}
        for name in ("restaurant_starter_29","quick_marketing_audit","same_day_promo_pack"):
            self.assertTrue(by_id[name]["enabled"])
            self.assertTrue(by_id[name]["checkout_url"].startswith("https://buy.stripe.com/"))
        for name in ("restaurant_growth_49","price_marketing_custom_149"):
            self.assertFalse(by_id[name]["enabled"])
        self.assertFalse(by_id["premium_local_presence"].get("checkout_url"))
        self.assertTrue(offers["capital_policy"]["individual_spend_requires_human_approval"])

    def test_paid_ads_remain_explicitly_human_gated(self):
        acq=read("config/price_marketing_cash_acquisition.json")
        self.assertTrue(acq["paid_marketing_policy"]["paid_ads_eligible"])
        self.assertFalse(acq["paid_marketing_policy"]["automatic_budget_allocation"])
        self.assertTrue(acq["paid_marketing_policy"]["charge_requires_explicit_approval"])

    def test_canonical_prompt_overrides_expired_sprint(self):
        text=(ROOT/"docs/ULTRON_CANONICAL_CASH_MACHINE_PROMPT.md").read_text(encoding="utf-8")
        self.assertIn("OCTOBER 8 PAID-LAUNCH SUPERSESSION",text)
        self.assertIn("NO PRESET STARTUP BUDGET CAP",text)
        self.assertIn("EXACT USER APPROVAL",text)
        self.assertIn("TRUTH",text)

if __name__=="__main__":
    unittest.main()
