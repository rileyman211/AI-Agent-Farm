import copy
import json
import tempfile
import unittest
from pathlib import Path

from engine.permissions import CapabilityError, CapabilityRegistry
from engine.providers import BaseProvider, ProviderResult
from engine.workflows import WorkflowRegistry
from tests import test_engine


ROOT = Path(__file__).resolve().parents[1]


class ReviseOnlyProvider(BaseProvider):
    name = "contract-test"
    model = "TEST"

    def generate(self, prompt, *, context=None):
        return ProviderResult(text=json.dumps({
            "decision": "REVISE",
            "reasons": ["The deliverable needs a production repair."],
            "instructions": "Repair the production deliverable before another QA pass.",
            "inspected_paths": [],
            "writes": [{"path": "qa/latest_report.md", "content": "REVISE: production repair required."}],
        }), metadata={"provider": self.name, "model": self.model})


class WorkflowRegistryContractTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.directory = Path(self.tmp.name)
        self.workflow = {
            "id": "example",
            "stages": [
                {"id": "build", "agent_id": "forge", "label": "BUILD"},
                {"id": "qa", "agent_id": "watchdog", "label": "QA", "on_revise": "build"},
                {"id": "ship", "agent_id": "shipper", "label": "SHIP"},
            ],
        }

    def write(self, workflow, name="example.json"):
        (self.directory / name).write_text(json.dumps(workflow), encoding="utf-8")

    def test_current_workflows_resolve_agent_execution_contracts(self):
        registry = WorkflowRegistry(ROOT / "config" / "workflows")
        permissions = CapabilityRegistry(ROOT / "config" / "agents.json")
        for workflow in registry.list():
            with self.subTest(workflow=workflow["id"]):
                registry.validate_for_execution(workflow["id"], permissions)

    def test_unknown_transition_is_rejected_without_replacing_live_registry(self):
        self.write(self.workflow)
        registry = WorkflowRegistry(self.directory)
        original = registry.get("example")
        invalid = copy.deepcopy(self.workflow)
        invalid["stages"][1]["on_revise"] = "missing_build"
        self.write(invalid)

        with self.assertRaisesRegex(ValueError, "invalid on_revise target: missing_build"):
            registry.reload()
        self.assertIs(registry.get("example"), original)
        self.assertEqual(registry.get("example")["stages"][1]["on_revise"], "build")

    def test_duplicate_workflow_ids_do_not_silently_override_a_plan(self):
        self.write(self.workflow, "a.json")
        self.write(self.workflow, "b.json")
        with self.assertRaisesRegex(ValueError, "duplicate workflow id example"):
            WorkflowRegistry(self.directory)

    def test_qa_assigned_to_production_role_is_rejected(self):
        self.workflow["stages"][1]["agent_id"] = "forge"
        self.write(self.workflow)
        with self.assertRaisesRegex(ValueError, "qa stage requires watchdog"):
            WorkflowRegistry(self.directory)

    def test_missing_stage_label_is_rejected_before_execution(self):
        del self.workflow["stages"][0]["label"]
        self.write(self.workflow)
        with self.assertRaisesRegex(ValueError, "requires stage id, agent_id and label"):
            WorkflowRegistry(self.directory)

    def test_pass_route_cannot_name_the_non_executable_complete_sentinel(self):
        self.workflow["stages"][1]["on_pass"] = "complete"
        self.write(self.workflow)
        with self.assertRaisesRegex(ValueError, "invalid on_pass target: complete"):
            WorkflowRegistry(self.directory)


class WorkflowExecutionContractTests(unittest.TestCase):
    def setUp(self):
        # Reuse the real engine fixture without importing another TestCase class
        # into this module's unittest discovery namespace.
        self.case = test_engine.EngineTests(methodName="runTest")
        self.case.setUp()
        self.addCleanup(self.case.tearDown)
        self.engine = self.case.engine
        self.workflow = self.case.workflows.get("core_handoff")

    def mission(self):
        return self.engine.create_mission("Contract test", "Build a verified local artifact", run_mode="manual")

    def assert_not_acquired(self, mission):
        self.assertFalse(mission.get("step_in_progress"))
        self.assertIsNone(mission["started_at"])
        self.assertIsNone(mission["active_agent"])
        self.assertEqual(mission["steps"], [])
        self.assertEqual(mission["status"], "PAUSED")
        saved = json.loads(self.case.store.path.read_text())
        durable = next(m for m in saved["missions"] if m["id"] == mission["id"])
        self.assertFalse(durable.get("step_in_progress"))

    def assert_can_retry_recon(self, mission):
        result = self.engine.step(mission["id"])
        self.assertNotIn("error", result)
        self.assertFalse(mission.get("step_in_progress"))
        self.assertEqual(mission["steps"][0]["status"], "COMPLETE")
        self.assertEqual(mission["steps"][0]["stage_id"], "recon")
        self.assertTrue(any((self.case.workspace.root(mission["id"]) / "intelligence").iterdir()))

    def test_unknown_agent_prevents_mission_creation_without_side_effects(self):
        self.workflow["stages"][0]["agent_id"] = "missing_agent"
        with self.assertRaisesRegex(CapabilityError, "unknown agent: missing_agent"):
            self.mission()
        self.assertEqual(self.case.store.state["missions"], [])
        self.assertEqual(self.case.store.state["metrics"]["runs"], 0)

    def test_unknown_agent_after_creation_does_not_latch_and_can_be_repaired(self):
        mission = self.mission()
        self.workflow["stages"][0]["agent_id"] = "missing_agent"
        with self.assertRaisesRegex(CapabilityError, "unknown agent: missing_agent"):
            self.engine.step(mission["id"])
        self.assert_not_acquired(mission)

        self.workflow["stages"][0]["agent_id"] = "oracle"
        self.assert_can_retry_recon(mission)

    def test_invalid_transition_after_creation_does_not_latch_and_can_be_repaired(self):
        mission = self.mission()
        qa = next(stage for stage in self.workflow["stages"] if stage["id"] == "qa")
        qa["on_revise"] = "missing_build"
        with self.assertRaisesRegex(ValueError, "invalid on_revise target: missing_build"):
            self.engine.step(mission["id"])
        self.assert_not_acquired(mission)

        qa["on_revise"] = "build"
        self.assert_can_retry_recon(mission)

    def test_invalid_next_stage_does_not_latch_and_can_be_repaired(self):
        mission = self.mission()
        mission["next_stage_id"] = "missing_stage"
        with self.assertRaisesRegex(RuntimeError, "stage not found: missing_stage"):
            self.engine.step(mission["id"])
        self.assert_not_acquired(mission)

        mission["next_stage_id"] = "recon"
        self.assert_can_retry_recon(mission)

    def test_revoked_role_capability_does_not_latch_and_can_be_repaired(self):
        mission = self.mission()
        role = self.case.permissions.agent("oracle")
        role["deny"].append("model")
        with self.assertRaisesRegex(CapabilityError, "not permitted.*model"):
            self.engine.step(mission["id"])
        self.assert_not_acquired(mission)

        role["deny"].remove("model")
        self.assert_can_retry_recon(mission)

    def test_service_offer_rejection_returns_to_build_without_shipping_or_approval(self):
        mission = self.engine.create_mission(
            "Service offer QA", "Improve the original service offer.",
            workflow_id="service_offer_factory", run_mode="manual",
        )
        # This case exercises semantic QA revision, not missing-file preflight.
        # Supply the declared physical files first; never weaken preflight.
        root = self.case.workspace.root(mission["id"])
        plan = root / "plans/service_offer_plan.md"
        plan.parent.mkdir(parents=True, exist_ok=True)
        plan.write_text("PROVENANCE: local test fixture\nBounded service scope.\n", encoding="utf-8")
        for name in (
            "offer_sheet.md", "listing_or_sales_page_draft.md",
            "faq_and_requirements.md", "sample_deliverable.md",
            "fulfillment_checklist.md", "pricing_test_note.md",
            "channel_launch_packet.md",
        ):
            target = root / "output" / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text("PROVENANCE: local test fixture\nSynthetic draft for QA REVISE.\n", encoding="utf-8")
        mission["next_stage_id"] = "qa"
        self.engine.provider = ReviseOnlyProvider()

        result = self.engine.step(mission["id"])

        self.assertNotIn("error", result)
        self.assertEqual(mission["steps"][-1]["qa"]["decision"], "REVISE")
        self.assertEqual(mission["next_stage_id"], "build")
        self.assertEqual(mission["approval"]["status"], "NOT_REQUESTED")
        self.assertIsNone(mission["outbox_file"])
        self.assertFalse(mission.get("step_in_progress"))


if __name__ == "__main__":
    unittest.main()
