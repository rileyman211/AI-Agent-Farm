import unittest

from engine.runner import WorkflowEngine


class RunnerWebResearchFallbackTests(unittest.TestCase):
    def test_buyer_scout_fallback_is_bounded_read_only_search(self):
        mission = {
            "workflow_id": "active_cash_buyer_scout",
            "title": "Buyer Scout",
            "brief": "Find current public buyer demand.",
            "workflow_pack": {"pack_id": "active_cash_buyer_scout"},
        }
        actions = WorkflowEngine._fallback_web_search_actions(mission)
        self.assertGreaterEqual(len(actions), 1)
        self.assertLessEqual(len(actions), 3)
        for action in actions:
            self.assertEqual(action["tool"], "web.search")
            self.assertTrue(action["query"])
            self.assertLessEqual(action["limit"], 8)

    def test_distribution_fallback_checks_named_provider_routes(self):
        mission = {
            "workflow_id": "passive_distribution_prep",
            "title": "Distribution Prep",
            "brief": "Compare legitimate non-Etsy storefronts.",
            "workflow_pack": {"pack_id": "passive_distribution_prep"},
        }
        joined = " ".join(x["query"] for x in WorkflowEngine._fallback_web_search_actions(mission))
        self.assertIn("Gumroad", joined)
        self.assertIn("Payhip", joined)
        self.assertIn("Lemon Squeezy", joined)


if __name__ == "__main__":
    unittest.main()
