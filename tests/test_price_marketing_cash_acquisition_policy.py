import json
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class PriceMarketingCashAcquisitionPolicyTests(unittest.TestCase):
    def load(self, rel):
        return json.loads((ROOT / rel).read_text(encoding="utf-8-sig"))

    def test_exact_live_low_ticket_offers_and_send_gate(self):
        cfg = self.load("config/price_marketing_cash_acquisition.json")
        offers = {x["offer_id"]: x for x in cfg["live_offers"]}
        self.assertEqual(set(offers), {
            "restaurant_starter_29",
            "quick_marketing_audit_35",
            "same_day_promo_pack_49",
        })
        self.assertEqual(cfg["daily_limits"]["external_sends_without_human_approval"], 0)
        self.assertEqual(offers["restaurant_starter_29"]["price_usd"], 29)
        self.assertEqual(offers["quick_marketing_audit_35"]["price_usd"], 35)
        self.assertEqual(offers["same_day_promo_pack_49"]["price_usd"], 49)

    def test_disabled_tiers_stay_disabled(self):
        cfg = self.load("config/price_marketing_cash_acquisition.json")
        disabled = {x["offer_id"]: x["status"] for x in cfg["disabled_offers"]}
        self.assertEqual(disabled["restaurant_growth_49"], "DISABLED_REBUILD_REQUIRED")
        self.assertEqual(disabled["price_marketing_custom_149"], "DISABLED_REVALIDATION_REQUIRED")
        self.assertEqual(disabled["legacy_restaurant_19"], "RETIRED")

    def test_acquisition_packs_are_enabled_without_auto_send_language(self):
        cfg = self.load("config/workflow_packs.json")
        packs = {x["id"]: x for x in cfg["packs"]}
        self.assertTrue(packs["price_marketing_scout"]["enabled"])
        self.assertTrue(packs["price_marketing_prospect"]["enabled"])
        combined = (
            packs["price_marketing_scout"].get("brief_template", "")
            + packs["price_marketing_prospect"].get("brief_template", "")
        ).lower()
        self.assertIn("never auto-send", combined)
        self.assertIn("human approval", combined)

    def test_revenue_workflow_contains_all_live_ctas_and_disabled_boundaries(self):
        cfg = self.load("config/workflows/price_marketing_revenue.json")
        raw = json.dumps(cfg)
        for url in (
            "https://buy.stripe.com/cNi6oIbOA2ch7hh4m54F20c",
            "https://buy.stripe.com/aFafZig4Q2chbxx6ud4F200",
            "https://buy.stripe.com/eVq9AUf0McQVcBB9Gp4F201",
        ):
            self.assertIn(url, raw)
        self.assertIn("DISABLED_REBUILD_REQUIRED", raw)
        self.assertIn("DISABLED_REVALIDATION_REQUIRED", raw)

    def test_review_queue_truth_boundary(self):
        queue = self.load("active_cash/PRICE_MARKETING_REVIEW_QUEUE_2026-10-08.json")
        self.assertEqual(queue["metrics"]["drafts_ready"], 7)
        self.assertEqual(queue["metrics"]["sends_observed"], 0)
        self.assertEqual(queue["metrics"]["verified_paid_sales"], 0)
        self.assertTrue(queue["rules"]["do_not_auto_send"])
        self.assertTrue(all(x["status"] == "DRAFT_READY" for x in queue["prospects"]))


if __name__ == "__main__":
    unittest.main()
