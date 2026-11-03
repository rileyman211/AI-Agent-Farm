import json
import unittest

from engine.providers import BaseProvider, ProviderResult
from tests import test_engine


APPLICATION_PATHS = [
    "intelligence/role_evidence.json",
    "plans/application_fit.md",
    "plans/human_inputs.json",
    "output/application_brief.md",
    "output/resume_tailoring.md",
    "output/cover_letter_draft.md",
    "output/proof_project.md",
    "output/application_checklist.md",
]
SCOUT_PATHS = [
    "intelligence/buyer_discovery.json",
    "plans/buyer_qualification.json",
    "intelligence/buyer_verification.json",
    "output/buyer_shortlist.json",
]


class FixtureReviewer(BaseProvider):
    # A local fixture provider that never executes network or external actions.
    name = "starnet"
    model = "REVIEW-COVERAGE-TEST"

    def __init__(self, workflow_id, inspected_paths, decision="PASS"):
        self.paths = list(inspected_paths)
        self.decision = decision
        self.report_path = (
            "qa/application_report.md"
            if workflow_id == "direct_employer_application"
            else "qa/buyer_scout_report.md"
        )

    def generate(self, prompt, *, context=None):
        if (context or {}).get("stage_id") != "qa":
            raise AssertionError("The fixture reviewer only runs QA")
        payload = {
            "decision": self.decision,
            "reasons": [],
            "instructions": "",
            "inspected_paths": self.paths,
            "writes": [{
                "path": self.report_path,
                "content": "# Review fixture\n" + json.dumps({
                    "decision": self.decision,
                    "inspected_paths": self.paths,
                }),
            }],
        }
        return ProviderResult(
            text=json.dumps(payload),
            metadata={"provider": self.name, "model": self.model},
        )


class WatchdogReviewCoverageTests(unittest.TestCase):
    def setUp(self):
        self.case = test_engine.EngineTests(methodName="runTest")
        self.case.setUp()
        self.addCleanup(self.case.tearDown)
        self.engine = self.case.engine

    def write_files(self, mission, files):
        root = self.case.workspace.root(mission["id"])
        for rel, content in files.items():
            path = root / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8")

    def prepare_application(self, mission):
        self.write_files(mission, {
            "intelligence/role_evidence.json": json.dumps({
                "employer": "Example Biotech",
                "role_title": "Program Coordinator",
                "application_url": "https://example.com/careers/role-123",
            }),
            "plans/application_fit.md": (
                "# Application fit\n"
                "## User facts required before claiming fit\n"
                "- [HUMAN INPUT REQUIRED: education]\n"
                "## Not claimable without separate evidence\n"
                "- Degree and employment history.\n"
            ),
            "plans/human_inputs.json": json.dumps({"required": [
                "education", "work_authorization", "sponsorship_need",
                "employment_and_internship_history",
                "years_and_type_of_relevant_experience",
                "software_and_tools_proficiency",
            ]}),
            "output/application_brief.md": "# Application brief\nVerified role facts only.\n",
            "output/resume_tailoring.md": "# Resume tailoring\nUse supplied facts only.\n",
            "output/cover_letter_draft.md": (
                "# Cover letter\nThis project is not evidence of healthcare agency employment.\n"
                "[HUMAN INPUT REQUIRED: legal_name]\n"
            ),
            "output/proof_project.md": (
                "# Proof project\nThis project does not prove a degree or employment history.\n"
            ),
            "output/application_checklist.md": (
                "# Checklist\nULTRON does not click Submit or certify legal statements.\n"
            ),
        })
        mission["host_audit"].extend([
            {"kind": "DIRECT_APPLICATION_HOST_NORMALIZE_FIT"},
            {"kind": "DIRECT_APPLICATION_HOST_NORMALIZE_BUILD"},
        ])

    def prepare_scout(self, mission, *, honest_empty):
        candidates = [] if honest_empty else [{"buyer_name": "Example fixture"}]
        verifications = [] if honest_empty else [{
            "buyer_name": "Example fixture", "final_verdict": "verified", "current_open": True,
        }]
        self.write_files(mission, {
            "intelligence/buyer_discovery.json": json.dumps({"candidates": candidates, "search_summary": {}}),
            "plans/buyer_qualification.json": json.dumps({"qualified": candidates, "watchlist": [], "skips": []}),
            "intelligence/buyer_verification.json": json.dumps({"verifications": verifications}),
            "output/buyer_shortlist.json": json.dumps({
                "qualified": candidates, "watchlist": [], "skips": [],
            }),
        })

    def run_qa(self, workflow_id, paths, *, decision="PASS", honest_empty=False):
        mission = self.engine.create_mission(
            "Review coverage", "Use fixed local QA fixtures only.",
            workflow_id=workflow_id, run_mode="manual",
        )
        mission["next_stage_id"] = "qa"
        if workflow_id == "direct_employer_application":
            self.prepare_application(mission)
        else:
            self.prepare_scout(mission, honest_empty=honest_empty)
        self.engine.provider = FixtureReviewer(workflow_id, paths, decision)
        result = self.engine.step(mission["id"])
        self.assertNotIn("error", result)

        step = mission["steps"][-1]
        self.assertEqual(json.loads(step["raw_output"])["inspected_paths"], paths)
        self.assertEqual(step["inspected_paths"], paths)
        root = self.case.workspace.root(mission["id"])
        lineage = json.loads((root / "meta/lineage.json").read_text())
        self.assertEqual(lineage["watchdog_inspected_paths"], sorted(paths))
        self.assertFalse(mission.get("step_in_progress"))
        # Completed missions compact their in-state QA details; inspect the retained
        # physical host report for both completed and rejected review outcomes.
        qa = dict(step["qa"])
        qa["host_gate"] = json.loads((root / "meta/quality_report.json").read_text())
        return mission, qa

    def assert_rejected(self, mission, qa, coverage_failure):
        self.assertEqual(qa["decision"], "REVISE")
        self.assertIn(coverage_failure, qa["host_gate"]["hard_failures"])
        self.assertEqual(mission["status"], "PAUSED")
        self.assertEqual(mission["approval"]["status"], "NOT_REQUESTED")
        self.assertIsNone(mission["outbox_file"])

    def test_application_empty_reported_coverage_is_not_fabricated(self):
        mission, qa = self.run_qa("direct_employer_application", [])
        self.assert_rejected(mission, qa, "direct_application_watchdog_coverage")
        self.assertIn("watchdog_output_coverage", qa["host_gate"]["hard_failures"])

    def test_application_partial_reported_coverage_is_rejected(self):
        mission, qa = self.run_qa("direct_employer_application", ["output/application_brief.md"])
        self.assert_rejected(mission, qa, "direct_application_watchdog_coverage")
        self.assertNotIn("watchdog_output_coverage", qa["host_gate"]["hard_failures"])

    def test_application_explicit_complete_coverage_can_pass(self):
        mission, qa = self.run_qa("direct_employer_application", APPLICATION_PATHS)
        self.assertEqual(qa["decision"], "PASS")
        self.assertEqual(mission["status"], "COMPLETE")

    def test_application_empty_revise_cannot_override_missing_coverage(self):
        mission, qa = self.run_qa("direct_employer_application", [], decision="REVISE")
        self.assert_rejected(mission, qa, "direct_application_watchdog_coverage")
        self.assertFalse(qa["host_gate"]["host_empty_revise_override"])

    def test_application_empty_revise_with_complete_coverage_retains_host_check(self):
        mission, qa = self.run_qa("direct_employer_application", APPLICATION_PATHS, decision="REVISE")
        self.assertEqual(qa["decision"], "PASS")
        self.assertTrue(qa["host_gate"]["host_empty_revise_override"])
        self.assertEqual(mission["status"], "COMPLETE")

    def test_scout_empty_reported_coverage_is_not_fabricated(self):
        mission, qa = self.run_qa("active_cash_buyer_scout", [])
        self.assert_rejected(mission, qa, "buyer_scout_watchdog_coverage")
        self.assertIn("watchdog_output_coverage", qa["host_gate"]["hard_failures"])

    def test_scout_partial_reported_coverage_is_rejected(self):
        mission, qa = self.run_qa("active_cash_buyer_scout", ["output/buyer_shortlist.json"])
        self.assert_rejected(mission, qa, "buyer_scout_watchdog_coverage")
        self.assertNotIn("watchdog_output_coverage", qa["host_gate"]["hard_failures"])

    def test_scout_explicit_complete_coverage_can_pass(self):
        mission, qa = self.run_qa("active_cash_buyer_scout", SCOUT_PATHS)
        self.assertEqual(qa["decision"], "PASS")
        self.assertEqual(mission["status"], "COMPLETE")

    def test_honest_empty_scout_with_complete_coverage_can_complete(self):
        mission, qa = self.run_qa("active_cash_buyer_scout", SCOUT_PATHS, decision="REVISE", honest_empty=True)
        self.assertEqual(qa["decision"], "PASS")
        self.assertEqual(mission["status"], "COMPLETE")

    def test_honest_empty_scout_cannot_override_empty_coverage(self):
        mission, qa = self.run_qa("active_cash_buyer_scout", [], decision="REVISE", honest_empty=True)
        self.assert_rejected(mission, qa, "buyer_scout_watchdog_coverage")

    def test_honest_empty_scout_cannot_override_partial_coverage(self):
        mission, qa = self.run_qa("active_cash_buyer_scout", ["output/buyer_shortlist.json"], decision="REVISE", honest_empty=True)
        self.assert_rejected(mission, qa, "buyer_scout_watchdog_coverage")


if __name__ == "__main__":
    unittest.main()
