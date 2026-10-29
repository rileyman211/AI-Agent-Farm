"""Read-only planning contracts; no runtime, live providers, or customer data."""

import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from engine.price_marketing_plan import build_price_marketing_plan


ROOT = Path(__file__).resolve().parents[1]
CONFIGS = (
    "price_marketing.json",
    "price_marketing_entry_ladder.json",
    "price_marketing_custom_launch.json",
    "price_marketing_cash_acquisition.json",
)


def tree_snapshot(root):
    return {
        str(path.relative_to(root)): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in root.rglob("*")
        if path.is_file()
    }


class PriceMarketingPlanTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        (self.root / "config").mkdir()
        for filename in CONFIGS:
            content = (ROOT / "config" / filename).read_text(encoding="utf-8-sig")
            (self.root / "config" / filename).write_text(content, encoding="utf-8")

    def rewrite(self, filename, change):
        path = self.root / "config" / filename
        config = json.loads(path.read_text(encoding="utf-8"))
        change(config)
        path.write_text(json.dumps(config), encoding="utf-8")

    def test_current_offers_distinguish_live_promo_from_disabled_growth(self):
        plan = build_price_marketing_plan(self.root)
        offers = {offer["id"]: offer for offer in plan["offers"]}
        for offer_id, price in (
            ("restaurant_starter_29", 29),
            ("quick_marketing_audit_35", 35),
            ("same_day_promo_pack_49", 49),
        ):
            with self.subTest(offer=offer_id):
                self.assertTrue(offers[offer_id]["can_promote"])
                self.assertEqual(offers[offer_id]["price_usd"], price)
        for offer_id in ("restaurant_growth_49", "price_marketing_custom_149"):
            with self.subTest(offer=offer_id):
                offer = offers[offer_id]
                self.assertFalse(offer["can_promote"])
                self.assertTrue(offer["status"].startswith("DISABLED"))
                self.assertFalse(offer.get("checkout_url"))
        self.assertEqual(len(offers), len(plan["offers"]), "duplicate offer IDs")

    def test_brand_and_service_prices_are_read_from_selected_root(self):
        def customize(config):
            config["brand"]["name"] = "Synthetic Planning Agency"
            config["packages"][0]["price"] = 731

        self.rewrite("price_marketing.json", customize)
        plan = build_price_marketing_plan(self.root)
        self.assertEqual(plan["business"]["name"], "Synthetic Planning Agency")
        by_id = {offer["id"]: offer for offer in plan["offers"]}
        self.assertEqual(by_id["brand_refresh"]["price_usd"], 731)

    def test_disabled_offer_cannot_leak_legacy_checkout_from_ladder(self):
        forbidden = "https://buy.stripe.com/synthetic-retired-checkout"

        def add_old_url(config):
            for tier in config["tiers"]:
                if tier["id"] == "restaurant_growth_49":
                    tier["checkout_url"] = forbidden

        self.rewrite("price_marketing_entry_ladder.json", add_old_url)
        plan = build_price_marketing_plan(self.root)
        self.assertNotIn(forbidden, json.dumps(plan))

    def test_missing_ladder_cannot_turn_a_stale_starter_listing_into_readiness(self):
        (self.root / 'config' / 'price_marketing_entry_ladder.json').unlink()
        plan = build_price_marketing_plan(self.root)
        starter = next(offer for offer in plan['offers'] if offer['id'] == 'restaurant_starter_29')
        self.assertFalse(starter['can_promote'])
        self.assertIn('missing', starter['readiness_issue'].lower())

    def test_disabled_custom_intake_still_blocks_when_ladder_is_missing(self):
        (self.root / 'config' / 'price_marketing_entry_ladder.json').unlink()

        def stale_listing(config):
            config['disabled_offers'] = []
            config['live_offers'].append({
                'offer_id': 'price_marketing_custom_149',
                'label': 'Stale Custom listing', 'price_usd': 149,
            })

        self.rewrite('price_marketing_cash_acquisition.json', stale_listing)
        plan = build_price_marketing_plan(self.root)
        custom = next(offer for offer in plan['offers'] if offer['id'] == 'price_marketing_custom_149')
        self.assertFalse(custom['can_promote'])
        self.assertTrue(custom['status'].startswith('DISABLED'))

    def test_explicit_disabled_status_wins_over_a_stale_live_offer(self):
        forbidden = "https://buy.stripe.com/synthetic-disabled-live-collision"

        def add_stale_live(config):
            config["live_offers"].append({
                "offer_id": "restaurant_growth_49",
                "label": "Stale Growth checkout",
                "price_usd": 49,
                "checkout_url": forbidden,
                "fulfillment": "Stale claim of readiness",
            })

        self.rewrite("price_marketing_cash_acquisition.json", add_stale_live)
        plan = build_price_marketing_plan(self.root)
        matches = [offer for offer in plan["offers"] if offer["id"] == "restaurant_growth_49"]
        self.assertEqual(len(matches), 1)
        self.assertFalse(matches[0]["can_promote"])
        self.assertTrue(matches[0]["status"].startswith("DISABLED"))
        self.assertNotIn(forbidden, json.dumps(plan))

    def test_missing_or_malformed_config_fails_closed_without_writing(self):
        absent_root = self.root / "does-not-exist"
        absent = build_price_marketing_plan(absent_root)
        self.assertFalse(absent_root.exists())
        self.assertFalse(any(offer["can_promote"] for offer in absent["offers"]))
        for filename in CONFIGS:
            (self.root / "config" / filename).write_text("{broken json", encoding="utf-8")
        before = tree_snapshot(self.root)
        malformed = build_price_marketing_plan(self.root)
        self.assertFalse(any(offer["can_promote"] for offer in malformed["offers"]))
        self.assertEqual(before, tree_snapshot(self.root))

    def test_starter_readiness_cannot_be_bypassed_by_cash_live_listing(self):
        self.rewrite("price_marketing_entry_ladder.json", lambda config:
                     config["readiness_gate"].update({"checkout_29_verified": False}))
        plan = build_price_marketing_plan(self.root)
        starter = next(offer for offer in plan["offers"] if offer["id"] == "restaurant_starter_29")
        self.assertFalse(starter["can_promote"])

    def test_custom_intake_disabled_status_blocks_a_stale_live_listing(self):
        def stale_ladder(config):
            tier = next(tier for tier in config["tiers"] if tier["id"] == "price_marketing_custom_149")
            tier.update({"status": "LIVE_SERVICE", "checkout_intake_verified": True,
                         "readiness_issue": ""})

        def stale_cash(config):
            config["disabled_offers"] = [offer for offer in config["disabled_offers"]
                                         if offer["offer_id"] != "price_marketing_custom_149"]
            config["live_offers"].append({"offer_id": "price_marketing_custom_149",
                                          "label": "Stale Custom", "price_usd": 149,
                                          "checkout_url": "https://buy.stripe.com/stale-custom"})

        self.rewrite("price_marketing_entry_ladder.json", stale_ladder)
        self.rewrite("price_marketing_cash_acquisition.json", stale_cash)
        plan = build_price_marketing_plan(self.root)
        custom = next(offer for offer in plan["offers"] if offer["id"] == "price_marketing_custom_149")
        self.assertFalse(custom["can_promote"])
        self.assertTrue(custom["status"].startswith("DISABLED"))
        self.assertFalse(custom.get("checkout_url"))

    def test_plan_is_read_only_repeatable_and_does_not_claim_execution(self):
        before = tree_snapshot(self.root)
        first = build_price_marketing_plan(self.root)
        second = build_price_marketing_plan(self.root)
        self.assertEqual(first, second)
        self.assertEqual(before, tree_snapshot(self.root))
        self.assertTrue(first["assumptions"])
        self.assertTrue(first["stages"])
        self.assertEqual({stage["status"] for stage in first["stages"]}, {"PLANNED"})
        self.assertEqual(first["website"]["status"], "PLANNED")

    def test_flow_is_connected_with_useful_handoffs_and_recovery(self):
        plan = build_price_marketing_plan(self.root)
        stages = plan["stages"]
        ids = {stage["id"] for stage in stages}
        self.assertEqual(len(stages), len(ids))
        self.assertGreaterEqual(len(stages), 12)
        edges = plan["edges"]
        for edge in edges:
            self.assertIn(edge["from"], ids)
            self.assertIn(edge["to"], ids)
            self.assertIn(edge["kind"], {"main", "loop", "branch"})
        reached = {stages[0]["id"]}
        while True:
            expanded = reached | {edge["to"] for edge in edges if edge["from"] in reached}
            if expanded == reached:
                break
            reached = expanded
        self.assertEqual(reached, ids)
        for stage in stages:
            with self.subTest(stage=stage["id"]):
                for field in ("owner", "goal", "inputs", "tasks", "outputs", "gate", "if_blocked"):
                    self.assertTrue(stage[field], field)
                for link in stage["links"]:
                    self.assertIn(link["view"], {
                        "map", "revenue", "conversion", "launch", "workspace", "automation", "commander"
                    })
        text = json.dumps(plan).lower()
        for lifecycle_term in ("website", "payment", "onboard", "renew", "offboard"):
            self.assertIn(lifecycle_term, text)
        self.assertTrue(any(edge["kind"] == "loop" for edge in edges))


if __name__ == "__main__":
    unittest.main()
