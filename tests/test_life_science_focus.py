import json
import unittest
from pathlib import Path

import ULTRON_CHAT_CONTROL_WINDOWS as chat

ROOT = Path(__file__).resolve().parents[1]


class LifeScienceFocusTests(unittest.TestCase):
    def test_first_cash_prioritizes_direct_applications_then_life_science_services(self):
        data = json.loads((ROOT / "config" / "active_cash_offers.json").read_text(encoding="utf-8"))
        enabled = [x["id"] for x in data["offers"] if x.get("enabled", True)]
        self.assertEqual(enabled[:4], ["direct_employer_application", "life_science_b2b_prospecting", "ai_microservice", "white_label_fulfillment"])
        self.assertIn("quick_marketing_audit", enabled)
        self.assertIn("same_day_promo_pack", enabled)
        self.assertGreater(
            next(x["cash_priority"] for x in data["offers"] if x["id"] == "direct_employer_application"),
            next(x["cash_priority"] for x in data["offers"] if x["id"] == "life_science_b2b_prospecting"),
        )
        self.assertGreater(
            next(x["cash_priority"] for x in data["offers"] if x["id"] == "life_science_b2b_prospecting"),
            next(x["cash_priority"] for x in data["offers"] if x["id"] == "ai_microservice"),
        )
        self.assertIn("upwork.com", data.get("blocked_source_hosts") or [])

    def test_buyer_scout_uses_free_direct_employer_mode_and_blocks_paid_marketplaces(self):
        data = json.loads((ROOT / "config" / "buyer_scout.json").read_text(encoding="utf-8"))
        self.assertIn("direct_employer_application", data["allowed_offer_ids"])
        self.assertTrue(set(data["allowed_offer_ids"]).issubset({
            "direct_employer_application", "ai_microservice", "white_label_fulfillment"
        }))
        self.assertIn("direct-employer", data["default_query"].lower())
        self.assertIn("today cash", data["default_query"].lower())
        self.assertIn("jobs.lever.co", data.get("preferred_source_hosts") or [])
        joined = " ".join(data.get("rules") or []).lower()
        self.assertIn("upwork", joined)
        self.assertIn("fiverr", joined)
        self.assertIn("etsy", joined)
        self.assertIn("honest zero-result", joined)

    def test_workflow_writes_all_required_contract_files(self):
        data = json.loads((ROOT / "config" / "workflows" / "active_cash_buyer_scout.json").read_text(encoding="utf-8"))
        text = json.dumps(data)
        for path in (
            "intelligence/buyer_discovery.json",
            "plans/buyer_qualification.json",
            "intelligence/buyer_verification.json",
            "output/buyer_shortlist.json",
            "qa/buyer_scout_report.md",
        ):
            self.assertIn(path, text)
        self.assertIn("today cash", text.lower())
        self.assertIn("direct employer", text.lower())
        self.assertIn("ats", text.lower())
        self.assertIn("upwork", text.lower())
        self.assertIn("honest empty", text.lower())

    def test_first_cash_pack_enablement(self):
        data = json.loads((ROOT / "config" / "workflow_packs.json").read_text(encoding="utf-8"))
        packs = {x["id"]: x for x in data["packs"]}
        for pid in (
            "money_opportunity_scout",
            "digital_product_pilot",
            "price_client_acquisition",
        ):
            self.assertFalse(packs[pid].get("enabled", True), pid)

        # Price Marketing acquisition is allowed again, but only as a bounded,
        # zero-upfront, human-gated conversion lane. Enabling these packs must
        # never imply permission to send cold outreach automatically.
        for pid in ("price_marketing_scout", "price_marketing_prospect"):
            self.assertTrue(packs[pid].get("enabled"), pid)
        acquisition = json.loads(
            (ROOT / "config" / "price_marketing_cash_acquisition.json").read_text(encoding="utf-8")
        )
        self.assertEqual(acquisition["daily_limits"]["external_sends_without_human_approval"], 0)
        self.assertIn("never auto-send", packs["price_marketing_scout"]["brief_template"].lower())
        self.assertIn("human approval", packs["price_marketing_prospect"]["brief_template"].lower())

        for pid in (
            "active_cash_buyer_scout",
            "direct_employer_application_pack",
            "active_cash_microservice",
            "active_cash_white_label",
            "passive_income_factory",
            "passive_distribution_prep",
            "content_affiliate_pilot",
        ):
            self.assertTrue(packs[pid].get("enabled"), pid)
        self.assertGreaterEqual(packs["active_cash_microservice"]["token_budget"], 80000)

    def test_money_and_passive_chat_aliases_route_to_life_science_scout(self):
        for phrase in ("money", "money scout", "passive", "build products"):
            self.assertEqual(chat.parse_command(phrase)["action"], "buyer_scout")


if __name__ == "__main__":
    unittest.main()