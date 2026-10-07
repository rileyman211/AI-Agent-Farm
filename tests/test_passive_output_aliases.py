import unittest

from engine.runner import WorkflowEngine


class PassiveOutputAliasTests(unittest.TestCase):
    def mission(self):
        return {
            "workflow_id": "passive_income_factory",
            "workflow_pack": {"pack_id": "passive_income_factory"},
        }

    def test_production_summary_output_map_becomes_canonical_writes(self):
        payload = {
            "summary": {
                "output": {
                    "product_1.md": "PROVENANCE: test\n# Product 1\nUseful content",
                    "product_2.md": "PROVENANCE: test\n# Product 2\nDifferent useful content",
                    "not_allowed.md": "ignore me",
                }
            }
        }
        normalized, count = WorkflowEngine._normalize_passive_output_aliases(
            self.mission(), "production", payload
        )
        self.assertEqual(count, 2)
        paths = {row["path"] for row in normalized["writes"]}
        self.assertEqual(paths, {"output/product_1.md", "output/product_2.md"})

    def test_research_alias_gets_intelligence_prefix(self):
        payload = {
            "output": {
                "passive_niche_research.md": "Evidence-backed niche research"
            }
        }
        normalized, count = WorkflowEngine._normalize_passive_output_aliases(
            self.mission(), "research", payload
        )
        self.assertEqual(count, 1)
        self.assertEqual(
            normalized["writes"][0]["path"],
            "intelligence/passive_niche_research.md",
        )

    def test_top_level_structured_strategy_file_is_serialized_to_write(self):
        payload = {
            "plans/passive_catalog_strategy.md": {
                "PRIMARY BUYER": "Independent consultants",
                "EVIDENCE": "Opened source URL",
                "ASSUMPTIONS / UNKNOWN": "Pricing unknown",
                "PRODUCT 1": {"name": "Discovery toolkit"},
                "PRODUCT 2": {"name": "Strategy bundle"},
                "LEAD MAGNET": {"name": "Checklist"},
                "BUNDLE": {"name": "Suite"},
                "SAME PRIMARY BUYER": "Independent consultants",
                "$0-UPFRONT FIRST-SALE PATH": "Owned/direct route",
                "PLANNED CHECKOUT / FULFILLMENT AFTER APPROVAL": "Stripe only after approval",
            },
            "memory_candidates": [{"lesson": "ignore this non-file key"}],
        }
        normalized, count = WorkflowEngine._normalize_passive_output_aliases(
            self.mission(), "strategy", payload
        )
        self.assertEqual(count, 1)
        self.assertEqual(normalized["writes"][0]["path"], "plans/passive_catalog_strategy.md")
        self.assertIsInstance(normalized["writes"][0]["content"], str)
        self.assertIn('"PRIMARY BUYER": "Independent consultants"', normalized["writes"][0]["content"])

    def test_canonical_writes_take_precedence(self):
        payload = {
            "writes": [{"path": "output/product_1.md", "content": "canonical"}],
            "summary": {"output": {"product_2.md": "alias"}},
        }
        normalized, count = WorkflowEngine._normalize_passive_output_aliases(
            self.mission(), "production", payload
        )
        self.assertEqual(count, 0)
        self.assertEqual(normalized["writes"][0]["content"], "canonical")

    def test_production_file_map_under_writes_becomes_canonical_array(self):
        payload = {
            "writes": {
                "product_1.md": "PROVENANCE: test\nProduct one",
                "product_2.md": "PROVENANCE: test\nProduct two",
                "not_allowed.md": "must be dropped",
            }
        }
        normalized, count = WorkflowEngine._normalize_passive_output_aliases(
            self.mission(), "production", payload
        )
        self.assertEqual(count, 2)
        self.assertIsInstance(normalized["writes"], list)
        self.assertEqual(
            {row["path"] for row in normalized["writes"]},
            {"output/product_1.md", "output/product_2.md"},
        )

    def test_content_file_map_under_writes_becomes_canonical_array(self):
        payload = {
            "writes": {
                "guide.md": "PROVENANCE: source\nGuide",
                "social_post_1.md": "PROVENANCE: source\nPost",
                "evil.md": "must be dropped",
            }
        }
        mission = {
            "workflow_id": "content_affiliate_pilot",
            "workflow_pack": {"pack_id": "content_affiliate_pilot"},
        }
        normalized, count = WorkflowEngine._normalize_passive_output_aliases(
            mission, "drafts", payload
        )
        self.assertEqual(count, 2)
        self.assertEqual(
            {row["path"] for row in normalized["writes"]},
            {"output/guide.md", "output/social_post_1.md"},
        )

    def test_nested_content_wrapper_unwraps_actual_markdown_body(self):
        payload = {
            "output": {
                "guide.md": {
                    "summary": "guide wrapper",
                    "writes": {
                        "guide.md": "PROVENANCE: https://example.com\n# Actual guide\nUseful body"
                    },
                }
            }
        }
        mission = {
            "workflow_id": "content_affiliate_pilot",
            "workflow_pack": {"pack_id": "content_affiliate_pilot"},
        }
        normalized, count = WorkflowEngine._normalize_passive_output_aliases(
            mission, "drafts", payload
        )
        self.assertEqual(count, 1)
        self.assertEqual(normalized["writes"][0]["path"], "output/guide.md")
        self.assertTrue(normalized["writes"][0]["content"].startswith("PROVENANCE:"))
        self.assertIn("# Actual guide", normalized["writes"][0]["content"])
        self.assertNotIn('"summary"', normalized["writes"][0]["content"])

    def test_other_workflows_are_untouched(self):
        payload = {"summary": {"output": {"product_1.md": "x"}}}
        normalized, count = WorkflowEngine._normalize_passive_output_aliases(
            {"workflow_id": "other"}, "production", payload
        )
        self.assertEqual(count, 0)
        self.assertNotIn("writes", normalized)

    def test_passive_fallback_uses_audience_hint(self):
        mission = {
            "workflow_id": "passive_income_factory",
            "workflow_pack": {
                "pack_id": "passive_income_factory",
                "params": {
                    "audience_hint": "B2B prospect researchers and small sales agencies",
                    "goal": "Build a reusable research toolkit",
                },
            },
            "title": "Passive factory",
            "brief": "Build products",
        }
        actions = WorkflowEngine._fallback_web_search_actions(mission)
        self.assertEqual(len(actions), 4)
        self.assertTrue(all(row["tool"] == "web.search" for row in actions))
        joined = " ".join(row["query"] for row in actions).lower()
        self.assertIn("procurement", joined)
        self.assertIn("competitive intelligence", joined)


if __name__ == "__main__":
    unittest.main()
