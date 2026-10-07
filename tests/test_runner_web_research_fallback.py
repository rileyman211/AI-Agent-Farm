import unittest

from engine.runner import WorkflowEngine


class RunnerWebResearchFallbackTests(unittest.TestCase):
    def test_buyer_scout_fallback_is_life_science_bounded_read_only_search(self):
        mission = {
            "workflow_id": "active_cash_buyer_scout",
            "title": "Life-Science B2B Prospect Scout",
            "brief": "Find current public life-science business triggers.",
            "workflow_pack": {
                "pack_id": "active_cash_buyer_scout",
                "params": {
                    "query": "life-science biotech pharma CRO market access pricing contracting",
                    "buyer_types": "biotech pharma CRO payer PBM",
                },
            },
        }
        actions = WorkflowEngine._fallback_web_search_actions(mission)
        self.assertGreaterEqual(len(actions), 1)
        self.assertLessEqual(len(actions), 3)
        joined = " ".join(x["query"] for x in actions).lower()
        self.assertTrue(any(term in joined for term in ("biotech", "pharma", "market access", "cro", "cdmo", "pbm", "payer", "life science")))
        self.assertNotIn("upwork", joined)
        self.assertNotIn("freelance", joined)
        for action in actions:
            self.assertEqual(action["tool"], "web.search")
            self.assertTrue(action["query"])
            self.assertLessEqual(action["limit"], 8)

    def test_life_science_first_cash_fallback_stays_sector_specific(self):
        mission = {
            "workflow_id": "active_cash_buyer_scout",
            "workflow_pack": {
                "pack_id": "active_cash_buyer_scout",
                "params": {
                    "query": "LIFE-SCIENCE FIRST CASH zero-upfront free-to-apply buyer demand",
                    "buyer_types": "biotech pharma CRO specialty pharmacy market access",
                },
            },
        }
        actions = WorkflowEngine._fallback_web_search_actions(mission)
        joined = " ".join(x["query"] for x in actions).lower()
        self.assertTrue(any(term in joined for term in ("biotech", "pharma", "life science", "cro", "specialty pharmacy")))
        self.assertNotIn("remote content editor", joined)
        self.assertNotIn("spreadsheet data cleanup", joined)
        self.assertTrue(any(action["tool"] == "jobfeed.search" for action in actions))
        for action in actions:
            self.assertIn(action["tool"], {"jobfeed.search", "web.search"})

    def test_jobfeed_receipt_counts_as_host_research_and_compacts_jobs(self):
        receipt = {
            "tool": "jobfeed.search", "ok": True, "query": "biotech research",
            "source": "jobicy+himalayas",
            "jobs": [{"provider":"jobicy","company":"Example Bio","title":"Research Analyst","url":"https://example.com/job","published_at":"2026-10-06","job_type":"Contract","location":"USA","excerpt":"Clinical market research"}],
        }
        self.assertTrue(WorkflowEngine._has_successful_host_web_result([receipt]))
        compact = WorkflowEngine._compact_host_results_for_prompt([receipt])
        self.assertEqual(compact[0]["jobs"][0]["company"], "Example Bio")
        self.assertEqual(compact[0]["jobs"][0]["url"], "https://example.com/job")

    def test_buyer_scout_required_stage_files_are_explicit(self):
        mission = {"workflow_id": "active_cash_buyer_scout"}
        expected = {
            "discover": "intelligence/buyer_discovery.json",
            "qualify": "plans/buyer_qualification.json",
            "verify": "intelligence/buyer_verification.json",
            "shortlist": "output/buyer_shortlist.json",
            "qa": "qa/buyer_scout_report.md",
        }
        for stage_id, path in expected.items():
            self.assertEqual(
                WorkflowEngine._required_stage_write_path(mission, {"id": stage_id}),
                path,
            )

    def test_content_drafts_required_stage_files_are_explicit(self):
        mission = {"workflow_id": "content_affiliate_pilot"}
        self.assertEqual(
            WorkflowEngine._required_stage_write_paths(mission, {"id": "drafts"}),
            [
                "output/guide.md",
                "output/social_post_1.md",
                "output/social_post_2.md",
                "output/tracking_plan.md",
                "output/publishing_checklist.md",
            ],
        )

    def test_passive_factory_fallback_uses_concrete_market_queries_not_commander_instructions(self):
        mission = {
            "workflow_id": "passive_income_factory",
            "title": "Passive Income Factory",
            "brief": "Build a narrow source-backed product catalog.",
            "workflow_pack": {
                "pack_id": "passive_income_factory",
                "params": {
                    "audience_hint": "Choose a narrow current source-backed buyer with observable commercial intent; avoid generic AI productivity",
                    "goal": "Choose the strongest current buyer niche",
                },
            },
        }
        actions = WorkflowEngine._fallback_web_search_actions(mission)
        self.assertEqual(len(actions), 4)
        joined = " ".join(x["query"] for x in actions).lower()
        self.assertNotIn("choose a narrow", joined)
        self.assertNotIn("generic ai productivity", joined)
        self.assertNotIn("productivity enthusiasts", joined)
        for term in ("sales prospecting", "consultant client discovery", "vendor evaluation", "competitive intelligence"):
            self.assertIn(term, joined)
        for action in actions:
            self.assertEqual(action["tool"], "web.search")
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


    def test_price_marketing_fallback_uses_area_and_categories_not_brand_title(self):
        mission = {
            "workflow_id": "price_marketing_scout",
            "title": "Price Marketing Live Scout — St. Petersburg / Pinellas County, FL",
            "brief": "Run the Price Marketing Master Local Prospect Finder.",
            "workflow_pack": {
                "pack_id": "price_marketing_scout",
                "params": {
                    "area": "St. Petersburg / Pinellas County, FL",
                    "categories": "restaurants, salons/barbers, specialty retail, repair/service shops, contractors",
                },
            },
        }
        actions = WorkflowEngine._fallback_web_search_actions(mission)
        self.assertEqual(len(actions), 3)
        joined = " ".join(x["query"] for x in actions)
        self.assertIn("St. Petersburg", joined)
        self.assertIn("restaurants", joined)
        self.assertIn("salons", joined)
        self.assertIn("repair", joined)
        self.assertNotIn("Price Marketing Live Scout", joined)
        for action in actions:
            self.assertEqual(action["tool"], "web.search")
            self.assertLessEqual(action["limit"], 8)


if __name__ == "__main__":
    unittest.main()