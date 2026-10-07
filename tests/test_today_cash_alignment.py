import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class TodayCashAlignmentTests(unittest.TestCase):
    def test_canonical_product_state(self):
        ladder = json.loads((ROOT / "config" / "price_marketing_entry_ladder.json").read_text(encoding="utf-8-sig"))
        tiers = {x["id"]: x for x in ladder["tiers"]}
        self.assertEqual(ladder["status"], "PARTIAL_LIVE")
        self.assertEqual(tiers["restaurant_starter_29"]["status"], "LIVE_AUTODELIVERY")
        self.assertEqual(tiers["restaurant_starter_29"]["stripe_payment_link_id"], "plink_1UNxA8IVP6IwaaNgI4mDu5oC")
        self.assertEqual(tiers["restaurant_growth_49"]["status"], "DISABLED_REBUILD_REQUIRED")
        self.assertEqual(tiers["price_marketing_custom_149"]["status"], "DISABLED_REVALIDATION_REQUIRED")
        self.assertFalse(tiers["restaurant_growth_49"].get("checkout_url"))
        self.assertFalse(tiers["price_marketing_custom_149"].get("checkout_url"))

    def test_active_cash_offer_state(self):
        data = json.loads((ROOT / "config" / "active_cash_offers.json").read_text(encoding="utf-8-sig"))
        offers = {x["id"]: x for x in data["offers"]}
        self.assertTrue(offers["restaurant_starter_29"]["enabled"])
        self.assertEqual(offers["restaurant_starter_29"]["stripe_payment_link_id"], "plink_1UNxA8IVP6IwaaNgI4mDu5oC")
        self.assertFalse(offers["restaurant_growth_49"]["enabled"])
        self.assertFalse(offers["price_marketing_custom_149"]["enabled"])
        self.assertTrue(data.get("blocked_source_hosts"))
        self.assertIn("upwork.com", data["blocked_source_hosts"])

    def test_scout_freshness_and_marketplace_lock(self):
        scout = json.loads((ROOT / "config" / "buyer_scout.json").read_text(encoding="utf-8-sig"))
        self.assertTrue(scout["upwork_locked"])
        self.assertIn("upwork.com", scout["blocked_source_hosts"])
        joined = " ".join(scout["rules"]).lower()
        self.assertIn("re-open", joined)
        self.assertIn("expired", joined)
        self.assertIn("verified resume profile", joined)

    def test_application_workflow_revalidates_url(self):
        wf = json.loads((ROOT / "config" / "workflows" / "direct_employer_application.json").read_text(encoding="utf-8-sig"))
        verify = next(x for x in wf["stages"] if x["id"] == "verify_role")
        text = verify["instructions"].lower()
        self.assertIn("revalidate immediately", text)
        self.assertIn("closed_or_stale", text)
        self.assertIn("active direct apply", text)

    def test_canonical_prompt_has_today_sprint(self):
        text = (ROOT / "docs" / "ULTRON_CANONICAL_CASH_MACHINE_PROMPT.md").read_text(encoding="utf-8")
        self.assertIn("TODAY CASH SPRINT OVERRIDE", text)
        self.assertIn("https://buy.stripe.com/cNi6oIbOA2ch7hh4m54F20c", text)
        self.assertNotIn("All three entry tiers are live", text)
        self.assertNotIn("durable allocation is 60% direct cash / 25% direct product / 15% owned content", text)


if __name__ == "__main__":
    unittest.main()