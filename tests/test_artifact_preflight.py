import json
import tempfile
import unittest
from pathlib import Path

from engine.artifact_contracts import inspect, stage_files, stage_hint


def wf(name, stages, **kwargs):
    return {"id": name, "stages": stages, **kwargs}


def st(name, role="watchdog", **kwargs):
    return {"id": name, "agent_id": role, **kwargs}


class FakeWorkspace:
    def __init__(self, root):
        self._root = Path(root)

    def root(self, mission_id):
        return self._root

    def list_files(self, mission_id, include_preview=False):
        result = []
        for path in self._root.rglob("*"):
            if path.is_file():
                result.append({"path": path.relative_to(self._root).as_posix(),
                               "size": path.stat().st_size})
        return result


class ArtifactPreflightTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.ws = FakeWorkspace(self.tmp.name)

    def add(self, name, body="fixture"):
        path = Path(self.tmp.name) / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body, encoding="utf-8")

    def test_research_phase_does_not_demand_future_products(self):
        workflow = wf("passive_income_factory", [
            st("research", "oracle"), st("research_qa"),
            st("strategy", "vector"), st("scope_qa"),
            st("production", "forge"), st("qa"),
        ])
        stage = workflow["stages"][1]
        self.add("intelligence/passive_niche_research.md")
        result = inspect(self.ws, "test", workflow, stage)
        self.assertTrue(result["ok"])
        self.assertEqual(result["required_count"], 1)

    def test_production_missing_file_routes_to_forge_without_semantic_pass(self):
        workflow = wf("passive_income_factory", [
            st("research", "oracle"), st("strategy", "vector"),
            st("production", "forge"), st("qa", on_revise="production"),
        ])
        self.add("intelligence/passive_niche_research.md")
        self.add("plans/passive_catalog_strategy.md")
        result = inspect(self.ws, "test", workflow, workflow["stages"][-1])
        self.assertFalse(result["ok"])
        self.assertEqual(result["repair_stage"], "production")
        self.assertEqual(result["required_count"], 12)
        self.assertEqual(sum(item["problem"] == "missing" for item in result["issues"]), 10)

    def test_invalid_buyer_json_routes_to_responsible_producer(self):
        workflow = wf("active_cash_buyer_scout", [
            st("discover", "oracle"), st("qualify", "vector"),
            st("verify", "oracle"), st("shortlist", "forge"),
            st("qa", on_revise="verify"),
        ])
        self.add("intelligence/buyer_discovery.json", json.dumps({"candidates": [], "search_summary": {}}))
        self.add("plans/buyer_qualification.json", json.dumps({"qualified": [], "watchlist": [], "skips": []}))
        self.add("intelligence/buyer_verification.json", '{"bad": 1}')
        self.add("output/buyer_shortlist.json", json.dumps({"qualified": [], "watchlist": [], "skips": []}))
        result = inspect(self.ws, "test", workflow, workflow["stages"][-1])
        self.assertEqual(result["repair_stage"], "verify")
        self.assertEqual(result["issues"], [
            {"path": "intelligence/buyer_verification.json", "problem": "invalid_json_or_schema"}])

    def test_empty_file_is_blocked(self):
        workflow = wf("content_affiliate_pilot", [
            st("research", "oracle"), st("strategy", "vector"),
            st("drafts", "forge"), st("qa", on_revise="drafts"),
        ])
        self.add("intelligence/content_sources.md")
        self.add("plans/content_brief.md")
        for _, path in stage_files(workflow, workflow["stages"][-1]):
            if path.startswith("output/"):
                self.add(path, "" if path.endswith("guide.md") else "draft")
        result = inspect(self.ws, "test", workflow, workflow["stages"][-1])
        self.assertEqual(result["issues"], [{"path": "output/guide.md", "problem": "empty"}])

    def test_no_contract_leaves_existing_review_unmodified(self):
        workflow = wf("core_handoff", [st("recon", "oracle"), st("qa")])
        result = inspect(self.ws, "test", workflow, workflow["stages"][-1])
        self.assertFalse(result["applicable"])
        self.assertTrue(result["ok"])

    def test_stage_hint_is_bounded_to_owner(self):
        workflow = wf("active_cash_service", [
            st("research", "oracle"), st("research_qa"),
            st("strategy", "vector"), st("scope_qa"),
            st("production", "forge"), st("qa"),
        ])
        research_hint = stage_hint(workflow, workflow["stages"][0])
        self.assertIn("intelligence/buyer_research.md", research_hint)
        self.assertNotIn("output/proof_sample.md", research_hint)
        production_hint = stage_hint(workflow, workflow["stages"][4])
        self.assertIn("output/proof_sample.md", production_hint)
        self.assertNotIn("plans/offer.md", production_hint)

    def test_final_review_can_use_declared_output_contract(self):
        workflow = wf("custom", [
            st("build", "forge"),
            st("qa", required_text_outputs=["output/required.md"], on_revise="build"),
        ])
        result = inspect(self.ws, "test", workflow, workflow["stages"][-1])
        self.assertEqual(result["repair_stage"], "build")
        self.assertEqual(result["issues"][0]["problem"], "missing")


if __name__ == "__main__":
    unittest.main()
