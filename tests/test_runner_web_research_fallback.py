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
        self.assertTrue(any(action["tool"] == "ats.search" for action in actions))
        self.assertTrue(any(action["tool"] == "jobfeed.search" for action in actions))
        for action in actions:
            self.assertIn(action["tool"], {"ats.search", "jobfeed.search", "web.search"})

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


    def test_direct_employer_only_fallback_uses_direct_ats_first(self):
        mission = {
            "workflow_id": "active_cash_buyer_scout",
            "workflow_pack": {
                "pack_id": "active_cash_buyer_scout",
                "params": {
                    "query": "FIRST-CASH DIRECT EMPLOYER ONLY: find free-to-apply roles on Lever and Greenhouse",
                    "buyer_types": "life-science direct employers with ATS/career applications",
                },
            },
        }
        actions = WorkflowEngine._fallback_web_search_actions(mission)
        self.assertGreaterEqual(len(actions), 2)
        self.assertEqual(actions[0]["tool"], "ats.search")
        self.assertTrue(any(x["tool"] == "jobfeed.search" for x in actions))
        self.assertTrue(all(x["tool"] in {"ats.search", "jobfeed.search", "web.search"} for x in actions))

    def test_ats_receipt_counts_as_research_compacts_and_deep_reads(self):
        receipt = {
            "tool": "ats.search", "ok": True, "query": "life science analyst",
            "source": "direct-ats-registry", "boards_scanned": 7,
            "jobs": [{
                "provider": "greenhouse", "company": "Example Bio", "sector": "biotech",
                "title": "Research Analyst", "url": "https://job-boards.greenhouse.io/example/jobs/123",
                "application_url": "https://job-boards.greenhouse.io/example/jobs/123",
                "published_at": "2026-10-07", "job_type": "", "location": "Remote, United States",
                "excerpt": "", "direct_ats": True
            }],
        }
        self.assertTrue(WorkflowEngine._has_successful_host_web_result([receipt]))
        compact = WorkflowEngine._compact_host_results_for_prompt([receipt])
        self.assertEqual(compact[0]["boards_scanned"], 7)
        self.assertTrue(compact[0]["jobs"][0]["direct_ats"])
        self.assertEqual(compact[0]["jobs"][0]["application_url"], "https://job-boards.greenhouse.io/example/jobs/123")
        fetches = WorkflowEngine._fallback_web_fetch_actions([receipt], max_actions=3)
        self.assertEqual(fetches[0]["tool"], "web.fetch")
        self.assertEqual(fetches[0]["url"], "https://job-boards.greenhouse.io/example/jobs/123")

    def test_application_pack_fallback_fetches_verified_role_urls(self):
        mission = {
            "workflow_id": "direct_employer_application",
            "workflow_pack": {
                "pack_id": "direct_employer_application_pack",
                "params": {
                    "source_url": "https://job-boards.greenhouse.io/example/jobs/123",
                    "application_url": "https://job-boards.greenhouse.io/example/jobs/123",
                },
            },
        }
        actions = WorkflowEngine._fallback_web_search_actions(mission)
        self.assertEqual(actions, [{
            "tool": "web.fetch",
            "url": "https://job-boards.greenhouse.io/example/jobs/123",
            "max_chars": 6000,
        }])

    def test_application_pack_required_stage_files_are_explicit(self):
        mission = {"workflow_id": "direct_employer_application"}
        expected = {
            "verify_role": ["intelligence/role_evidence.json"],
            "fit_plan": ["plans/application_fit.md", "plans/human_inputs.json"],
            "build": [
                "output/application_brief.md",
                "output/resume_tailoring.md",
                "output/cover_letter_draft.md",
                "output/proof_project.md",
                "output/application_checklist.md",
            ],
            "qa": ["qa/application_report.md"],
        }
        for stage_id, paths in expected.items():
            self.assertEqual(
                WorkflowEngine._required_stage_write_paths(mission, {"id": stage_id}),
                paths,
            )


    def test_no_approval_internal_workflow_can_complete_locally(self):
        engine = WorkflowEngine.__new__(WorkflowEngine)
        class Workspace:
            def list_files(self, mission_id, include_preview=False):
                return [{"path": "output/result.json"}]
        class Artifacts:
            def ship(self, mission):
                return "internal-bundle.zip"
        class Memory:
            def commit_candidates(self, mission_id, candidates):
                return []
        class Store:
            def __init__(self):
                self.state = {"metrics": {"memories_committed": 0, "completed": 0, "approval_stale": 0}}
        class Power:
            def expire_mission(self, mission_id):
                return None
        engine.workspace = Workspace()
        engine.artifacts = Artifacts()
        engine.memory = Memory()
        engine.store = Store()
        engine.power = Power()
        mission = {
            "id": "m1",
            "policy": {"approval_required": False},
            "approval": {"status": "NOT_REQUESTED"},
            "memory_candidates": [],
            "status": "RUNNING",
        }
        engine._complete_locked(mission)
        self.assertEqual(mission["status"], "COMPLETE")
        self.assertEqual(mission["approval"]["status"], "NOT_REQUIRED")
        # No-approval local workflow is completed internally, not externally shipped.
        self.assertIsNone(mission["outbox_file"])

    def test_approval_required_workflow_still_fails_closed(self):
        engine = WorkflowEngine.__new__(WorkflowEngine)
        mission = {
            "id": "m2",
            "policy": {"approval_required": True},
            "approval": {"status": "PENDING"},
        }
        with self.assertRaisesRegex(RuntimeError, "fresh Commander approval"):
            engine._complete_locked(mission)


if __name__ == "__main__":
    unittest.main()