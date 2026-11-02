"""Actual local-engine acceptance for evidence delivered to a WATCHDOG attempt."""
import hashlib
import json
import unittest
from zipfile import ZipFile

from PIL import Image

from engine.review_context import ReviewContext
from engine.passive_phase_quality import evaluate_passive_phase
from engine.providers import BaseProvider, ProviderResult, SimulationProvider
from engine.runner import WorkflowEngine
from engine.state import StateStore
from tests import test_engine
from tests import test_watchdog_review_coverage


class LocalReviewer(BaseProvider):
    name = "review-context-fixture"
    model = "LOCAL_ONLY"

    def __init__(self, paths, *, actions=None, before_final=None, decision="PASS", instructions="", extra=None):
        self.paths = list(paths)
        self.actions = list(actions or [])
        self.action_batches = [self.actions] if self.actions else []
        self.before_final = before_final
        self.decision = decision
        self.instructions = instructions
        self.extra = dict(extra or {})
        self.prompts = []
        self.contexts = []

    def generate(self, prompt, *, context=None):
        self.prompts.append(prompt)
        self.contexts.append(dict(context or {}))
        if len(self.prompts) <= len(self.action_batches):
            payload = {"host_actions": self.action_batches[len(self.prompts) - 1], "writes": []}
        else:
            if self.before_final:
                self.before_final()
            payload = {
                "decision": self.decision, "reasons": [], "instructions": self.instructions,
                "inspected_paths": self.paths,
                "writes": [{"path": "qa/latest_report.md", "content": "Local fixture semantic report.\n"}],
                **self.extra,
            }
        return ProviderResult(text=json.dumps(payload), metadata={"provider": self.name, "model": self.model})


class WatchdogContextEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.case = test_engine.EngineTests(methodName="runTest")
        self.case.setUp()
        self.addCleanup(self.case.tearDown)
        self.engine = self.case.engine

    def core(self):
        self.engine.provider = SimulationProvider()
        mission = self.engine.create_mission(
            "Local QA evidence fixture", "Build the ordinary physical local artifact.", run_mode="manual",
        )
        self.case.run_manual_to_approval(mission["id"])
        return mission

    def write(self, mission, path, text):
        target = self.case.workspace.root(mission["id"]) / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
        return target

    def crowd_inputs(self, mission, count=32):
        for index in range(count):
            self.write(mission, "input/early-%03d.txt" % index, "Ordinary local input %d.\n" % index)
        marker = "UNSEEN_INPUT_CONTENT_SENTINEL_972341"
        self.write(mission, "input/zz_unseen.txt", marker)
        return marker

    def review(self, mission, reviewer, stage="qa"):
        mission["next_stage_id"] = stage
        mission["status"] = "PAUSED"
        mission["approval"] = {"status": "NOT_REQUESTED"}
        self.engine.provider = reviewer
        result = self.engine.step(mission["id"])
        self.assertNotIn("error", result, result.get("error"))
        step = mission["steps"][-1]
        self.assertEqual(step["agent_id"], "watchdog")
        return step, step["qa"]

    def context_check(self, qa, expected):
        gate = qa.get("host_gate") or {}
        checks = [row for row in gate.get("checks", []) if row.get("id") == "watchdog_context_evidence"]
        self.assertEqual(len(checks), 1, gate)
        self.assertEqual(checks[0]["ok"], expected, checks[0])

    def dependency_review(self):
        mission = self.core()
        self.write(mission, "input/reviewed_source.txt", "CURRENT_REVIEWED_INPUT_SENTINEL_831092")
        reviewer = LocalReviewer(["output/deliverable.md", "plans/production_plan.md", "input/reviewed_source.txt"])
        _, qa = self.review(mission, reviewer)
        self.assertEqual(qa["decision"], "PASS")
        return mission

    def erase_review_proof(self, mission):
        for step in mission["steps"]:
            step.pop("review_context", None)
            ((step.get("qa") or {}).get("host_gate") or {}).pop("review_context", None)
        (mission.get("host_quality") or {}).pop("review_context", None)
        meta = self.case.workspace.root(mission["id"]) / "meta"
        for path in meta.glob("review_context_*.json"):
            path.unlink()
        for filename in ("quality_report.json", "lineage.json"):
            path = meta / filename
            payload = json.loads(path.read_text())
            for key in ("review_context", "watchdog_verified_text_paths", "watchdog_binary_metadata_paths", "watchdog_context_artifact"):
                payload.pop(key, None)
            path.write_text(json.dumps(payload))

    def test_malformed_saved_qa_gate_rejects_approval_without_io(self):
        # The host must reject corrupted/untrusted persisted QA before loading
        # a receipt or reconsidering an old approval. No workspace I/O needed.
        mission = {'id': 'synthetic-proof-shape'}
        stage = {'id': 'qa'}
        receipt = {'version': 1, 'mission_id': mission['id'], 'stage_id': 'qa',
                   'attempt': 1, 'semantic_prompt_sha256': 'a' * 64}
        base = {'review_context': receipt, 'attempt': 1, 'provider_metadata': {}}
        malformed = (
            None, [{'decision': 'PASS'}], 'PASS',
            {'host_gate': ['watchdog_context_evidence']},
            {'host_gate': {'checks': 'watchdog_context_evidence'}},
            {'host_gate': {'checks': [{'id': 'watchdog_context_evidence', 'ok': 1}]}},
            {'host_gate': {'checks': [None]}},
            {'host_gate': {'checks': [{'id': 'other', 'ok': True}]}},
        )
        for qa in malformed:
            with self.subTest(qa=repr(qa)[:100]):
                self.assertFalse(ReviewContext.current_proof(
                    self.case.workspace, mission, stage, {**base, 'qa': qa}))

    def test_malformed_model_inspection_claims_fail_closed(self):
        mission = self.core()
        review = ReviewContext(self.case.workspace, mission['id'], {'id': 'qa'})
        review.record_prompt(review.snapshot)
        malformed = (
            None, 'output/deliverable.md', {'output/deliverable.md': True},
            [['output/deliverable.md']], [None], [123], [''],
            ['x' * 241], ['output/deliverable.md'] * 129,
        )
        for claims in malformed:
            with self.subTest(claims=repr(claims)[:100]):
                check = review.validate(claims)
                self.assertFalse(check['ok'])
                self.assertIn('invalid inspected_paths', check['detail'])
                self.assertEqual(review.receipt['verified_text_paths'], [])
        self.assertTrue(review.validate(['output/deliverable.md'])['ok'])

    def test_many_inputs_cannot_starve_physical_output_and_receipt_is_durable(self):
        mission = self.core()
        self.crowd_inputs(mission)
        marker = "ACTUAL_OUTPUT_REVIEW_SENTINEL_613907"
        output = self.case.workspace.root(mission["id"]) / "output/deliverable.md"
        output.write_text(output.read_text() + "\n" + marker)
        reviewer = LocalReviewer(["output/deliverable.md"])

        step, qa = self.review(mission, reviewer)

        self.assertIn(marker, reviewer.prompts[-1])
        self.assertIn(marker, reviewer.contexts[-1]["workspace_snapshot"])
        self.assertEqual(qa["decision"], "PASS")
        self.assertEqual(mission["status"], "AWAITING_APPROVAL")
        self.context_check(qa, True)
        receipt = step.get("review_context")
        self.assertIsInstance(receipt, dict)
        self.assertTrue(receipt)
        durable = json.loads(self.case.store.path.read_text())
        saved = next(row for row in durable["missions"] if row["id"] == mission["id"])
        self.assertEqual(saved["steps"][-1]["review_context"], receipt)

    def test_revoked_workspace_read_capability_blocks_qa_before_provider_generation(self):
        mission = self.core()
        reviewer = LocalReviewer(["output/deliverable.md"])
        self.case.permissions.agent("watchdog")["deny"].append("read_workspace")
        mission["next_stage_id"] = "qa"
        mission["status"] = "PAUSED"
        self.engine.provider = reviewer

        result = self.engine.step(mission["id"])

        self.assertIn("read_workspace", result.get("error", ""))
        self.assertEqual(reviewer.prompts, [])
        self.assertFalse(mission.get("step_in_progress"))
        self.assertIsNone(mission.get("active_agent"))
        self.assertNotEqual(mission["status"], "AWAITING_APPROVAL")

    def test_every_current_text_output_must_be_claimed_not_only_one(self):
        mission = self.core()
        self.write(mission, "output/second.md", "PROVENANCE: local fixture\nSecond required physical text deliverable.\n")
        reviewer = LocalReviewer(["output/deliverable.md"])

        _, qa = self.review(mission, reviewer)

        self.assertIn("Second required physical text deliverable", reviewer.prompts[-1])
        self.assertEqual(qa["decision"], "REVISE")
        self.context_check(qa, False)
        self.assertNotEqual(mission["status"], "AWAITING_APPROVAL")

    def test_two_fully_delivered_and_claimed_text_outputs_pass(self):
        mission = self.core()
        self.write(mission, "output/second.md", "PROVENANCE: local fixture\nSecond approved semantic file.\n")
        reviewer = LocalReviewer(["output/deliverable.md", "output/second.md"])

        _, qa = self.review(mission, reviewer)

        self.assertEqual(qa["decision"], "PASS")
        self.context_check(qa, True)

    def test_truncated_output_prefix_cannot_support_semantic_pass(self):
        mission = self.core()
        marker = "TRUNCATED_OUTPUT_TAIL_SENTINEL_143807"
        self.write(mission, "output/deliverable.md", "PROVENANCE: local fixture\n" + "x" * 13000 + marker)
        reviewer = LocalReviewer(["output/deliverable.md"])

        _, qa = self.review(mission, reviewer)

        self.assertNotIn(marker, reviewer.prompts[-1])
        self.assertLess(len(reviewer.contexts[-1]["workspace_snapshot"]), 125000)
        self.assertEqual(qa["decision"], "REVISE")
        self.context_check(qa, False)

    def test_unseen_input_claim_and_model_supplied_receipt_cannot_forge_review(self):
        mission = self.core()
        marker = self.crowd_inputs(mission)
        reviewer = LocalReviewer(
            ["output/deliverable.md", "input/zz_unseen.txt"],
            extra={"review_context": {"approved": True, "complete": True,
                                      "semantic_paths": ["output/deliverable.md", "input/zz_unseen.txt"]}},
        )

        step, qa = self.review(mission, reviewer)

        self.assertNotIn(marker, reviewer.prompts[-1])
        self.assertEqual(qa["decision"], "REVISE")
        self.context_check(qa, False)
        self.assertNotEqual(step.get("review_context"), reviewer.extra["review_context"])
        self.assertEqual(json.loads(step["raw_output"])["inspected_paths"], reviewer.paths)

    def test_nonexistent_declared_path_is_rejected_even_with_valid_output_coverage(self):
        mission = self.core()
        reviewer = LocalReviewer(["output/deliverable.md", "intelligence/nonexistent.md"])

        _, qa = self.review(mission, reviewer)

        self.assertEqual(qa["decision"], "REVISE")
        self.context_check(qa, False)

    def test_same_size_output_change_after_prompt_invalidates_the_delivered_hash(self):
        mission = self.core()
        output = self.case.workspace.root(mission["id"]) / "output/deliverable.md"
        previous = output.read_bytes()
        replacement = (b"Z" if previous[:1] != b"Z" else b"Y") + previous[1:]
        reviewer = LocalReviewer(["output/deliverable.md"], before_final=lambda: output.write_bytes(replacement))

        _, qa = self.review(mission, reviewer)

        self.assertEqual(len(previous), output.stat().st_size)
        self.assertEqual(qa["decision"], "REVISE")
        self.context_check(qa, False)

    def test_binary_metadata_acknowledgment_and_complete_text_review_can_pass(self):
        mission = self.core()
        path = self.case.workspace.root(mission["id"]) / "output/preview.png"
        Image.new("RGB", (8, 8), (40, 90, 130)).save(path)
        with Image.open(path) as image:
            image.verify()
        reviewer = LocalReviewer(["output/deliverable.md", "output/preview.png"])

        _, qa = self.review(mission, reviewer)

        self.assertEqual(qa["decision"], "PASS")
        self.context_check(qa, True)
        self.assertIn("output/preview.png", reviewer.contexts[-1]["workspace_snapshot"])
        # This generic workflow only establishes delivered binary metadata;
        # image openability above is fixture verification, not model vision.

    def test_binary_metadata_does_not_replace_required_text_semantic_coverage(self):
        mission = self.core()
        path = self.case.workspace.root(mission["id"]) / "output/preview.png"
        Image.new("RGB", (8, 8), (40, 90, 130)).save(path)
        reviewer = LocalReviewer(["output/preview.png"])

        _, qa = self.review(mission, reviewer)

        self.assertEqual(qa["decision"], "REVISE")
        self.context_check(qa, False)

    def test_invalid_utf8_or_nul_markdown_cannot_escape_required_text_review(self):
        for malformed in (b"PROVENANCE: local fixture\nInvalid UTF8: \xff", b"PROVENANCE: local fixture\nNUL: \x00hidden"):
            with self.subTest(malformed=malformed):
                mission = self.core()
                path = self.case.workspace.root(mission["id"]) / "output/unreadable.md"
                path.write_bytes(malformed)
                reviewer = LocalReviewer(["output/deliverable.md"])

                step, qa = self.review(mission, reviewer)

                self.assertEqual(qa["decision"], "REVISE")
                self.context_check(qa, False)
                self.assertIn("output/unreadable.md", step["review_context"]["required_text_paths"])
                self.assertNotIn("output/unreadable.md", step["review_context"]["binary_metadata_paths"])

    def test_actual_elevated_host_read_delivers_omitted_text_before_it_counts(self):
        mission = self.core()
        paths = ["output/deliverable.md"]
        marker = "HOST_READ_25TH_OUTPUT_SENTINEL_972341"
        for index in range(24):
            relative = "output/extra-%02d.md" % index
            self.write(mission, relative, "PROVENANCE: local fixture\n" + (marker if index == 23 else "Reviewed extra deliverable %d." % index))
            paths.append(relative)
        reviewer = LocalReviewer(
            paths,
            actions=[{"tool": "fs.read", "path": "output/extra-23.md"}],
        )
        self.engine.power.grant("watchdog", "ELEVATED", mission["id"], reason="Isolated local acceptance")

        _, qa = self.review(mission, reviewer)

        self.assertEqual(len(reviewer.prompts), 2)
        self.assertNotIn(marker, reviewer.prompts[0])
        self.assertIn(marker, reviewer.prompts[1])
        self.assertTrue(any(row.get("tool") == "fs.read" and row.get("ok")
                            for row in reviewer.contexts[-1]["host_tool_results"]))
        self.assertEqual(qa["decision"], "PASS")
        self.context_check(qa, True)

    def test_successful_broker_read_with_truncated_forwarded_text_cannot_pass(self):
        mission = self.core()
        self.crowd_inputs(mission)
        marker = "HOST_READ_TRUNCATED_TAIL_SENTINEL_319082"
        self.write(mission, "input/zz_unseen.txt", "x" * 14000 + marker)
        reviewer = LocalReviewer(
            ["output/deliverable.md", "input/zz_unseen.txt"],
            actions=[{"tool": "fs.read", "path": "input/zz_unseen.txt"}],
        )
        self.engine.power.grant("watchdog", "ELEVATED", mission["id"], reason="Isolated local acceptance")

        _, qa = self.review(mission, reviewer)

        reads = reviewer.contexts[-1]["host_tool_results"]
        self.assertTrue(any(row.get("ok") and marker in row.get("content", "") for row in reads))
        self.assertNotIn(marker, reviewer.prompts[-1])
        self.assertEqual(qa["decision"], "REVISE")
        self.context_check(qa, False)

    def test_two_read_rounds_are_both_delivered_in_the_final_semantic_prompt(self):
        mission = self.core()
        paths = ["output/deliverable.md"]
        markers = ["FIRST_OMITTED_OUTPUT_SENTINEL_831729", "SECOND_OMITTED_OUTPUT_SENTINEL_592301"]
        for index in range(25):
            relative = "output/extra-%02d.md" % index
            content = markers[index - 23] if index >= 23 else "Extra deliverable %d." % index
            self.write(mission, relative, "PROVENANCE: local fixture\n" + content)
            paths.append(relative)
        reviewer = LocalReviewer(paths)
        reviewer.action_batches = [
            [{"tool": "fs.read", "path": "output/extra-23.md"}],
            [{"tool": "fs.read", "path": "output/extra-24.md"}],
        ]
        self.engine.power.grant("watchdog", "ELEVATED", mission["id"], reason="Isolated local acceptance")

        step, qa = self.review(mission, reviewer)

        self.assertEqual(len(reviewer.prompts), 3)
        for marker in markers:
            self.assertNotIn(marker, reviewer.prompts[0])
            self.assertIn(marker, reviewer.prompts[-1])
        self.assertIn(markers[0], reviewer.prompts[1])
        self.assertNotIn(markers[1], reviewer.prompts[1])
        self.assertEqual(qa["decision"], "PASS")
        self.context_check(qa, True)
        self.assertEqual(set(step["review_context"]["verified_text_paths"]), set(paths))

    def test_denied_normal_tier_read_never_creates_review_evidence(self):
        mission = self.core()
        marker = self.crowd_inputs(mission)
        reviewer = LocalReviewer(
            ["output/deliverable.md", "input/zz_unseen.txt"],
            actions=[{"tool": "fs.read", "path": "input/zz_unseen.txt"}],
        )

        _, qa = self.review(mission, reviewer)

        self.assertNotIn(marker, reviewer.prompts[-1])
        self.assertTrue(any(not row.get("ok") for row in reviewer.contexts[-1]["host_tool_results"]))
        self.assertEqual(qa["decision"], "REVISE")
        self.context_check(qa, False)

    def test_prior_attempt_host_read_receipt_cannot_be_reused_after_restart(self):
        mission = self.core()
        marker = self.crowd_inputs(mission)
        first = LocalReviewer(
            ["output/deliverable.md", "input/zz_unseen.txt"],
            actions=[{"tool": "fs.read", "path": "input/zz_unseen.txt"}],
        )
        self.engine.power.grant("watchdog", "ELEVATED", mission["id"], reason="Isolated local acceptance")
        _, qa = self.review(mission, first)
        self.assertEqual(qa["decision"], "PASS")

        fresh_store = StateStore(self.case.store.path, test_engine.default_state)
        self.engine = WorkflowEngine(
            fresh_store, self.case.workflows, self.case.permissions, self.case.artifacts,
            self.case.workspace, LocalReviewer([]), "simulation", memory=self.case.memory, evidence=self.case.evidence,
        )
        self.case.store = fresh_store
        self.case.engine = self.engine
        restored = next(row for row in fresh_store.state["missions"] if row["id"] == mission["id"])
        reviewer = LocalReviewer(["output/deliverable.md", "input/zz_unseen.txt"])

        _, qa = self.review(restored, reviewer)

        self.assertNotIn(marker, reviewer.prompts[-1])
        self.assertEqual(qa["decision"], "REVISE")
        self.context_check(qa, False)

    def test_early_research_prioritizes_research_and_does_not_require_future_output(self):
        mission = self.engine.create_mission("Research phase fixture", "Local evidence only.", "active_cash_service", "manual")
        self.crowd_inputs(mission)
        marker = "CURRENT_RESEARCH_SOURCE_SENTINEL_741932"
        self.write(mission, "intelligence/buyer_research.md", "Buyer/urgency/contact are UNKNOWN.\n" + marker)
        reviewer = LocalReviewer(["intelligence/buyer_research.md"])

        _, qa = self.review(mission, reviewer, "research_qa")

        self.assertIn(marker, reviewer.prompts[-1])
        self.assertEqual(qa["decision"], "PASS")
        self.assertEqual(mission["next_stage_id"], "strategy")
        self.context_check(qa, True)
        self.assertFalse(any((self.case.workspace.root(mission["id"]) / "output").iterdir()))

    def test_early_scope_requires_both_plan_and_explicit_research_handoff(self):
        mission = self.engine.create_mission("Scope phase fixture", "Local evidence only.", "active_cash_service", "manual")
        self.crowd_inputs(mission)
        self.write(mission, "intelligence/buyer_research.md", "Research facts UNKNOWN.\nSCOPE_RESEARCH_SENTINEL_619238")
        self.write(mission, "plans/offer.md", "One bounded local deliverable.\nSCOPE_PLAN_SENTINEL_831492")
        reviewer = LocalReviewer(["intelligence/buyer_research.md", "plans/offer.md"])

        _, qa = self.review(mission, reviewer, "scope_qa")

        self.assertIn("SCOPE_RESEARCH_SENTINEL_619238", reviewer.prompts[-1])
        self.assertIn("SCOPE_PLAN_SENTINEL_831492", reviewer.prompts[-1])
        self.assertEqual(qa["decision"], "PASS")
        self.assertEqual(mission["next_stage_id"], "production")
        self.context_check(qa, True)

    def test_early_scope_rejects_unclaimed_research_even_when_plan_is_reviewed(self):
        mission = self.engine.create_mission("Scope phase fixture", "Local evidence only.", "active_cash_service", "manual")
        self.write(mission, "intelligence/buyer_research.md", "Supplied facts remain UNKNOWN.")
        self.write(mission, "plans/offer.md", "One bounded local deliverable.")
        reviewer = LocalReviewer(["plans/offer.md"])

        _, qa = self.review(mission, reviewer, "scope_qa")

        self.assertEqual(qa["decision"], "REVISE")
        self.assertEqual(mission["next_stage_id"], "strategy")
        self.context_check(qa, False)

    def test_passive_phase_override_cannot_hide_truncated_research_evidence(self):
        mission = self.engine.create_mission("Passive phase fixture", "Local evidence only.", "passive_income_factory", "manual")
        research = "\n".join(
            "## Niche %d\nBuyer/problem: narrow operational pain.\nDirect source URL: https://example.com/source-%d\n"
            "Checked: 2026-10-22\nCommercial signal: paid alternative visible.\nRecurring pain: repeated need.\n"
            "Distribution access: public community.\nMaintenance burden: low.\nUNKNOWN: conversion rate.\n" % (index, index)
            for index in range(1, 5)
        ) + "\n## Chosen Niche\nNiche 2 has observable commercial evidence.\n" + "x" * 13000
        self.write(mission, "intelligence/passive_niche_research.md", research)
        self.assertEqual(evaluate_passive_phase(self.case.workspace, mission["id"], "research_qa")["decision"], "PASS")
        reviewer = LocalReviewer(
            ["intelligence/passive_niche_research.md"], decision="REVISE",
            instructions="Missing output/ files and Excel templates must be built before this review can pass.",
        )
        # This local fixture only exercises the already-written phase QA. The
        # workflow's provider capability gate also applies to QA; select its
        # accepted harness identity without invoking any harness or web tool.
        reviewer.name = "starnet"

        _, qa = self.review(mission, reviewer, "research_qa")

        self.assertEqual(qa["decision"], "REVISE")
        self.context_check(qa, False)
        self.assertEqual(mission["next_stage_id"], "research")

    def test_final_qa_explicit_plan_is_required_in_addition_to_all_text_outputs(self):
        mission = self.engine.create_mission("Final scope fixture", "Local evidence only.", "active_cash_service", "manual")
        self.write(mission, "plans/offer.md", "Bounded scope.\nFINAL_EXPLICIT_PLAN_SENTINEL_470913")
        paths = ["output/" + name for name in (
            "proof_sample.md", "outreach_draft.md", "fulfillment_checklist.md", "delivery_manifest.md",
        )]
        for path in paths:
            self.write(mission, path, "PROVENANCE: local fixture\nDraft local-only artifact; no external action occurred.\n")
        reviewer = LocalReviewer(paths)

        _, qa = self.review(mission, reviewer)

        self.assertIn("FINAL_EXPLICIT_PLAN_SENTINEL_470913", reviewer.prompts[-1])
        self.assertEqual(qa["decision"], "REVISE")
        self.context_check(qa, False)

    def test_legacy_qa_without_delivery_proof_must_repeat_qa_before_approval(self):
        mission = self.core()
        self.erase_review_proof(mission)
        self.assertEqual(mission["steps"][-1]["qa"]["decision"], "PASS")

        with self.assertRaisesRegex(RuntimeError, "(?i)review|context|QA"):
            self.engine.approve(mission["id"], "Local legacy proof fixture")

        self.assertEqual(mission["status"], "PAUSED")
        self.assertEqual(mission["next_stage_id"], "qa")
        self.assertEqual(mission["approval"]["status"], "STALE")
        self.assertIsNone(mission.get("outbox_file"))
        self.assertEqual(mission["steps"][-1]["qa"]["decision"], "PASS")

    def test_reviewed_plan_or_input_change_after_qa_requires_fresh_review(self):
        for relative in ("plans/production_plan.md", "input/reviewed_source.txt"):
            with self.subTest(relative=relative):
                mission = self.dependency_review()
                path = self.case.workspace.root(mission["id"]) / relative
                path.write_text(path.read_text() + "\nUNREVIEWED_DEPENDENCY_CHANGE")

                with self.assertRaisesRegex(RuntimeError, "(?i)review|context|QA"):
                    self.engine.approve(mission["id"], "Local dependency drift fixture")

                self.assertEqual(mission["status"], "PAUSED")
                self.assertEqual(mission["next_stage_id"], "qa")
                self.assertEqual(mission["approval"]["status"], "STALE")
                self.assertIsNone(mission.get("outbox_file"))

    def test_approved_missing_proof_or_changed_dependency_blocks_shipping_before_provider(self):
        for missing_proof in (False, True):
            with self.subTest(missing_proof=missing_proof):
                mission = self.dependency_review()
                self.engine.approve(mission["id"], "Local approved fixture")
                if missing_proof:
                    self.erase_review_proof(mission)
                else:
                    path = self.case.workspace.root(mission["id"]) / "input/reviewed_source.txt"
                    path.write_text("UNREVIEWED_REPLACEMENT_INPUT")
                reviewer = LocalReviewer([])
                self.engine.provider = reviewer

                result = self.engine.step(mission["id"])

                self.assertTrue(result.get("review_required"), result)
                self.assertEqual(reviewer.prompts, [])
                self.assertEqual(mission["status"], "PAUSED")
                self.assertEqual(mission["next_stage_id"], "qa")
                self.assertEqual(mission["approval"]["status"], "STALE")
                self.assertIsNone(mission.get("outbox_file"))

    def test_persisted_current_delivery_proof_supports_approval_and_shipping_after_restart(self):
        mission = self.dependency_review()
        receipt = mission["steps"][-1]["review_context"]
        fresh_store = StateStore(self.case.store.path, test_engine.default_state)
        self.engine = WorkflowEngine(
            fresh_store, self.case.workflows, self.case.permissions, self.case.artifacts,
            self.case.workspace, SimulationProvider(), "simulation", memory=self.case.memory, evidence=self.case.evidence,
        )
        self.case.store = fresh_store
        self.case.engine = self.engine
        restored = next(row for row in fresh_store.state["missions"] if row["id"] == mission["id"])

        self.engine.approve(restored["id"], "Local reconstructed proof fixture")
        result = self.engine.step(restored["id"])

        self.assertNotIn("error", result)
        self.assertEqual(restored["status"], "COMPLETE")
        self.assertEqual(restored["approval"]["status"], "APPROVED")
        qa_steps = [step for step in restored["steps"] if step["agent_id"] == "watchdog"]
        self.assertEqual(qa_steps[-1]["review_context"], receipt)
        with ZipFile(self.case.artifacts.outbox_dir / restored["outbox_file"]) as archive:
            self.assertIsNone(archive.testzip())
            self.assertEqual(archive.read("output/deliverable.md"),
                             (self.case.workspace.root(restored["id"]) / "output/deliverable.md").read_bytes())

    def test_mandatory_report_correction_receives_full_current_semantic_context(self):
        fixture = test_watchdog_review_coverage.WatchdogReviewCoverageTests(methodName="runTest")
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        engine = fixture.engine
        mission = engine.create_mission(
            "Required report context fixture", "Review prewritten local application artifacts only.",
            workflow_id="direct_employer_application", run_mode="manual",
        )
        fixture.prepare_application(mission)
        root = fixture.case.workspace.root(mission["id"])
        marker = "MANDATORY_REPORT_SEMANTIC_CONTENT_SENTINEL_618039"
        path = root / "output/application_brief.md"
        path.write_text(path.read_text() + "\n" + marker)
        for index in range(5):
            (root / "input" / ("context-%d.txt" % index)).write_text("ordinary context\n" + "x" * 4000)

        class ReportCorrectionReviewer(BaseProvider):
            name = "local-report-fixture"
            model = "LOCAL_ONLY"

            def __init__(self):
                self.prompts = []

            def generate(self, prompt, *, context=None):
                self.prompts.append(prompt)
                correcting = len(self.prompts) > 1
                payload = {
                    "decision": "PASS" if correcting else "REVISE",
                    "reasons": [] if correcting else ["Needs a careful semantic review."],
                    "instructions": "",
                    "inspected_paths": test_watchdog_review_coverage.APPLICATION_PATHS,
                    "writes": [{"path": "qa/application_report.md", "content": "Physical QA report."}]
                    if correcting else [],
                }
                return ProviderResult(text=json.dumps(payload), metadata={"provider": self.name, "model": self.model})

        reviewer = ReportCorrectionReviewer()
        engine.provider = reviewer
        mission["next_stage_id"] = "qa"

        result = engine.step(mission["id"])

        self.assertNotIn("error", result)
        self.assertEqual(len(reviewer.prompts), 2)
        self.assertGreater(len(reviewer.prompts[0]), 16000)
        self.assertIn(marker, reviewer.prompts[0])
        self.assertIn(marker, reviewer.prompts[1])
        self.assertEqual(mission["steps"][-1]["required_write_repair_attempts"], 1)
        receipt = mission["steps"][-1]["review_context"]
        self.assertEqual(receipt["semantic_prompt_sha256"], hashlib.sha256(reviewer.prompts[-1].encode()).hexdigest())
        self.assertIn("output/application_brief.md", receipt["verified_text_paths"])
        self.assertEqual(mission["steps"][-1]["qa"]["decision"], "PASS")


if __name__ == "__main__":
    unittest.main()
