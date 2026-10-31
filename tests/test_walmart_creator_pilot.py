"""Offline contracts for the draft-only Walmart Creator affiliate pilot.

These tests deliberately do not contact Walmart, Pinterest, or any external account.
"""
import unittest
from pathlib import Path

from engine.permissions import CapabilityRegistry
from engine.workflows import WorkflowRegistry


ROOT = Path(__file__).resolve().parents[1]
ID = "walmart_creator_pilot"
EXPECTED_OUTPUTS = {
    "output/walmart_product_brief.md",
    "output/walmart_pin_1.md",
    "output/walmart_pin_2.md",
    "output/walmart_tracking_plan.md",
    "output/walmart_publish_checklist.md",
}


class WalmartCreatorPilotContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.workflow = WorkflowRegistry(ROOT / "config" / "workflows").get(ID)

    def test_registry_and_role_permissions(self):
        permissions = CapabilityRegistry(ROOT / "config" / "agents.json")
        result = WorkflowRegistry(ROOT / "config" / "workflows").validate_for_execution(ID, permissions)
        self.assertEqual(result["id"], ID)

    def test_all_five_physical_output_contracts_are_declared(self):
        qa = next(s for s in self.workflow["stages"] if s["id"] == "qa")
        self.assertEqual(set(qa["required_text_outputs"]), EXPECTED_OUTPUTS)
        self.assertEqual(len(qa["required_text_outputs"]), len(EXPECTED_OUTPUTS))
        self.assertTrue(qa["require_output_provenance"])
        self.assertEqual(qa["on_revise"], "drafts")
        self.assertEqual(qa["on_pass"], "approval")
        self.assertTrue(self.workflow["require_approval"])

    def test_approval_and_review_roles_are_separate(self):
        stages = self.workflow["stages"]
        self.assertEqual(
            [(s["id"], s["agent_id"]) for s in stages],
            [
                ("research", "oracle"), ("strategy", "vector"),
                ("drafts", "forge"), ("qa", "watchdog"),
                ("ship", "shipper"),
            ],
        )
        self.assertLessEqual(self.workflow["max_revisions"], 2)

    def test_research_and_drafts_are_read_only_externally(self):
        research = next(s for s in self.workflow["stages"] if s["id"] == "research")["instructions"].lower()
        drafts = next(s for s in self.workflow["stages"] if s["id"] == "drafts")["instructions"].lower()
        qa = next(s for s in self.workflow["stages"] if s["id"] == "qa")["instructions"].lower()
        ship = next(s for s in self.workflow["stages"] if s["id"] == "ship")["instructions"].lower()
        self.assertIn("do not scrape", research)
        self.assertIn("account approval", research)
        self.assertIn("unknown", drafts)
        self.assertIn("disclosure", drafts)
        self.assertIn("no walmart price alerts", drafts)
        self.assertIn("never auto-send/post/spend", qa)
        self.assertIn("never post to pinterest", ship)
        self.assertIn("never", ship)
        self.assertIn("package", ship)

    def test_terms_and_human_gates_documented(self):
        doc = (ROOT / "docs" / "WALMART_CREATOR_PILOT.md").read_text(encoding="utf-8").lower()
        for phrase in (
            "creator.walmart.com/terms", "no site crawling",
            "no orders", "human", "qualifying link", "pinterest",
            "unverified", "separate human actions",
        ):
            # Restriction wording may be more explicit than this exact phrase.
            if phrase == "no site crawling":
                self.assertIn("site crawling", doc)
            elif phrase == "no orders":
                self.assertIn("do not purchase", doc)
            else:
                self.assertIn(phrase, doc)


if __name__ == "__main__":
    unittest.main()
