"""Real-engine regression for pre-WATCHDOG artifact blocking.

No network, no model, no production side effects.
"""
import unittest
from unittest.mock import patch

from tests import test_engine
from engine.ollama_structured import output_format


class HostPreflightRoutingTests(unittest.TestCase):
    def setUp(self):
        self.case = test_engine.EngineTests(methodName="runTest")
        self.case.setUp()
        self.addCleanup(self.case.tearDown)
        self.engine = self.case.engine
        self.workspace = self.case.workspace
        self.store = self.case.store

    def prepare(self):
        mission = self.engine.create_mission(
            "preflight fixture", "Synthetic local-only content draft",
            "content_affiliate_pilot", "manual")
        root = self.workspace.root(mission["id"])
        for path in ("intelligence/content_sources.md", "plans/content_brief.md"):
            file = root / path
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_text("# Local fixture\nUNKNOWN\n", encoding="utf-8")
        with self.store.lock:
            current = self.engine._mission(mission["id"])
            current["next_stage_id"] = "qa"
            current["status"] = "PAUSED"
            self.store.save()
        return mission["id"]

    def test_missing_output_skips_model_and_reenters_forge(self):
        mission_id = self.prepare()
        with patch.object(self.engine.provider, "generate", side_effect=AssertionError("model called")):
            result = self.engine.step(mission_id)
        self.assertTrue(result["artifact_preflight_blocked"])
        self.assertFalse(result["terminal"])
        state = result["mission"]
        self.assertEqual(state["next_stage_id"], "drafts")
        self.assertEqual(state["run_mode"], "manual")
        self.assertEqual(state["tokens_used"], 0)
        self.assertFalse(state["step_in_progress"])
        self.assertFalse(any(row["stage_id"] == "qa" for row in state["steps"]))
        self.assertEqual(state["artifact_preflight"]["status"], "BLOCKED")

    def test_identical_omission_stops_rather_than_repeat_qa(self):
        mission_id = self.prepare()
        with patch.object(self.engine.provider, "generate", side_effect=AssertionError("model called")):
            first = self.engine.step(mission_id)
            self.assertEqual(first["mission"]["next_stage_id"], "drafts")
            with self.store.lock:
                current = self.engine._mission(mission_id)
                current["next_stage_id"] = "qa"  # synthetic producer that made no progress
                self.store.save()
            second = self.engine.step(mission_id)
        self.assertTrue(second["terminal"])
        self.assertEqual(second["mission"]["status"], "FAILED")
        self.assertIn("same defects after repair", second["mission"]["error"])
        self.assertEqual(second["mission"]["tokens_used"], 0)


class LocalSchemaTests(unittest.TestCase):
    def test_json_remains_default(self):
        self.assertEqual(output_format({"agent": "WATCHDOG"}), "json")
        self.assertEqual(output_format({"agent": "FORGE"}, "json"), "json")

    def test_schema_review_is_explicit_and_bounded(self):
        schema = output_format({"agent_id": "watchdog"}, "schema")
        self.assertEqual(schema["properties"]["decision"]["enum"], ["PASS", "REVISE"])
        self.assertIn("inspected_paths", schema["required"])
        self.assertNotIn("external_actions", schema["properties"])

    def test_schema_build_preserves_host_actions(self):
        schema = output_format({"agent_id": "forge"}, "schema")
        self.assertIn("host_actions", schema["properties"])
        self.assertEqual(schema["properties"]["writes"]["type"], "array")


if __name__ == "__main__":
    unittest.main()
