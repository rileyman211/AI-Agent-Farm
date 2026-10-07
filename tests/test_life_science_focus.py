import json
import unittest
from pathlib import Path

import ULTRON_CHAT_CONTROL_WINDOWS as chat

ROOT = Path(__file__).resolve().parents[1]


class LifeScienceFocusTests(unittest.TestCase):
    def test_only_life_science_active_cash_offer_is_enabled(self):
        data = json.loads((ROOT / "config" / "active_cash_offers.json").read_text(encoding="utf-8"))
        enabled = [x["id"] for x in data["offers"] if x.get("enabled", True)]
        self.assertEqual(enabled, ["life_science_b2b_prospecting"])

    def test_buyer_scout_is_life_science_only(self):
        data = json.loads((ROOT / "config" / "buyer_scout.json").read_text(encoding="utf-8"))
        self.assertEqual(data["allowed_offer_ids"], ["life_science_b2b_prospecting"])
        self.assertIn("biotech", data["default_query"].lower())
        joined = " ".join(data.get("rules") or []).lower()
        self.assertIn("upwork", joined)
        self.assertIn("etsy", joined)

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
        self.assertIn("cold B2B", text)
        self.assertNotIn("public freelance/job posts", text)

    def test_unwanted_legacy_acquisition_packs_are_disabled_without_disabling_passive_swarm_lanes(self):
        data = json.loads((ROOT / "config" / "workflow_packs.json").read_text(encoding="utf-8"))
        packs = {x["id"]: x for x in data["packs"]}
        for pid in (
            "money_opportunity_scout",
            "price_marketing_scout",
            "price_marketing_prospect",
            "price_client_acquisition",
        ):
            self.assertFalse(packs[pid].get("enabled", True), pid)
        self.assertTrue(packs["active_cash_buyer_scout"].get("enabled"))
        self.assertTrue(packs["active_cash_microservice"].get("enabled"))
        self.assertIn("content_affiliate_pilot", packs)
        self.assertIn("passive_income_factory", packs)
        self.assertIn("passive_distribution_prep", packs)

    def test_money_and_passive_chat_aliases_route_to_life_science_scout(self):
        for phrase in ("money", "money scout", "passive", "build products"):
            self.assertEqual(chat.parse_command(phrase)["action"], "buyer_scout")


if __name__ == "__main__":
    unittest.main()
