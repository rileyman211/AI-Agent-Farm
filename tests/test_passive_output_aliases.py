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