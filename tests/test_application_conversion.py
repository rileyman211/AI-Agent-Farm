import json
import tempfile
import threading
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from engine.application_conversion import (
    ApplicationConversionDesk,
    ApplicationConversionError,
    canonical_url,
)


URL = "https://job-boards.greenhouse.io/example/jobs/123"


class FakeScout:
    def __init__(self, candidates):
        self.candidates = candidates

    def snapshot(self):
        return {"qualified": self.candidates}


class FakeAutomation:
    def __init__(self, jobs):
        self.jobs = jobs

    def snapshot(self, job_limit=300):
        return {"jobs": list(self.jobs)}


class FakeStore:
    def __init__(self, missions):
        self.lock = threading.RLock()
        self.state = {"missions": missions}


class ApplicationConversionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.now = datetime.now(timezone.utc).isoformat()
        self.candidate = {
            "fingerprint": "candidate-1",
            "buyer_name": "Example Biotech",
            "offer_id": "direct_employer_application",
            "need_statement": "Program Coordinator",
            "cash_fit_score": 82,
            "pack_job_id": "pack-1",
            "public_contact": {
                "url": URL + "#details",
                "channel": "ats",
            },
        }
        self.scout = FakeScout([self.candidate])
        self.jobs = [{
            "id": "pack-1",
            "pack_id": "direct_employer_application_pack",
            "state": "COMPLETE",
            "mission_id": "mission-1",
        }]
        self.automation = FakeAutomation(self.jobs)
        self.mission = {
            "id": "mission-1",
            "status": "COMPLETE",
            "host_quality": {"decision": "PASS"},
        }
        self.store = FakeStore([self.mission])
        self.desk = ApplicationConversionDesk(
            self.root / "data" / "conversion.sqlite3",
            self.scout, self.automation, self.store, self.root / "runs",
        )
        self.workspace = self.root / "runs" / "mission-1" / "workspace"
        (self.workspace / "intelligence").mkdir(parents=True)
        (self.workspace / "output").mkdir(parents=True)
        self.write_role()
        for name in (
            "application_brief.md", "resume_tailoring.md", "cover_letter_draft.md",
            "proof_project.md", "application_checklist.md",
        ):
            (self.workspace / "output" / name).write_text("# " + name + "\n" + "reviewable evidence " * 4)

    def write_role(self, status="OPEN", checked=None, receipts=True):
        (self.workspace / "intelligence" / "role_evidence.json").write_text(
            json.dumps({
                "role_title": "Program Coordinator",
                "employer": "Example Biotech",
                "application_url": URL,
                "current_status": status,
                "checked_at": self.now if checked is None else checked,
                "host_fetch_receipts": [{"url": URL, "sha256": "sha"}] if receipts else [],
            })
        )

    def item(self):
        return self.desk.snapshot()["review_queue"][0]

    def reviewed(self):
        return self.desk.action({
            "role_key": URL,
            "action": "reviewed",
            "confirm": "I_REVIEWED_THIS_APPLICATION",
        })

    def submitted(self):
        return self.desk.action({
            "role_key": URL,
            "action": "submitted",
            "reference": "real-ATS-application-123",
            "confirm": "I_SUBMITTED_THIS_APPLICATION",
        })

    def test_canonical_role_dedupes_fragments_and_tracking(self):
        self.assertEqual(canonical_url(URL + "?utm_source=bot#apply"), canonical_url(URL))
        first = self.desk.snapshot()
        self.assertEqual(first["summary"]["discovered_roles"], 1)
        self.candidate["fingerprint"] = "candidate-2"
        self.desk.reconcile()
        second = self.desk.snapshot()
        self.assertEqual(second["summary"]["discovered_roles"], 1)
        self.assertEqual(second["review_queue"][0]["scout_fingerprint"], "candidate-2")

    def test_complete_pack_is_reviewable_not_submitted(self):
        result = self.desk.snapshot()
        self.assertEqual(result["summary"]["pack_reviewable"], 1)
        self.assertEqual(result["summary"]["operator_reported_submitted"], 0)
        self.assertIsNone(result["summary"]["externally_verified_submissions"])
        self.assertEqual(result["review_queue"][0]["next_action"], "OPERATOR_REVIEW_REQUIRED")

    def test_five_real_files_and_host_qa_are_required(self):
        (self.workspace / "output" / "proof_project.md").unlink()
        self.assertEqual(self.item()["next_action"], "FINISH_AND_QA_APPLICATION_PACK")
        self.write_role()
        (self.workspace / "output" / "proof_project.md").write_text("restored reviewable file content" * 3)
        self.mission["host_quality"]["decision"] = "REVISE"
        self.assertEqual(self.item()["next_action"], "FINISH_AND_QA_APPLICATION_PACK")

    def test_stale_closed_or_unverified_role_cannot_be_review_confirmed(self):
        self.write_role(status="CLOSED_OR_STALE")
        self.assertEqual(self.item()["next_action"], "VERIFY_ROLE_IS_STILL_OPEN")
        with self.assertRaises(ApplicationConversionError):
            self.reviewed()
        self.write_role(checked=(datetime.now(timezone.utc) - timedelta(days=5)).isoformat())
        self.assertEqual(self.item()["evidence_status"], "RECHECK_REQUIRED")
        with self.assertRaises(ApplicationConversionError):
            self.reviewed()
        self.write_role(receipts=False)
        self.assertEqual(self.item()["evidence_status"], "NOT_VERIFIED")
        with self.assertRaises(ApplicationConversionError):
            self.reviewed()

    def test_cannot_report_submission_without_review_and_reference(self):
        with self.assertRaises(ApplicationConversionError):
            self.submitted()
        with self.assertRaises(ApplicationConversionError):
            self.desk.action({"role_key": URL, "action": "reviewed", "confirm": "yes"})
        self.reviewed()
        with self.assertRaises(ApplicationConversionError):
            self.desk.action({
                "role_key": URL, "action": "submitted",
                "confirm": "I_SUBMITTED_THIS_APPLICATION",
            })
        record = self.submitted()
        self.assertEqual(record["operator_state"], "SUBMITTED_REPORTED")
        self.assertTrue(record["submitted_is_operator_reported"])
        self.assertEqual(self.desk.snapshot()["summary"]["operator_reported_submitted"], 1)

    def test_operator_state_survives_scout_refresh(self):
        self.reviewed()
        self.submitted()
        self.candidate["fingerprint"] = "candidate-later"
        self.candidate["cash_fit_score"] = 84
        self.desk.reconcile()
        item = self.item()
        self.assertEqual(item["operator_state"], "SUBMITTED_REPORTED")
        self.assertEqual(item["submission_reference"], "real-ATS-application-123")
        self.assertEqual(item["scout_fingerprint"], "candidate-later")
        self.assertEqual(item["qualification_score"], 84)

    def test_follow_up_and_outcome_are_operator_reported_only(self):
        self.reviewed()
        self.submitted()
        future = (datetime.now(timezone.utc) + timedelta(days=7)).isoformat()
        self.desk.action({
            "role_key": URL, "action": "schedule_follow_up",
            "follow_up_due_at": future,
            "confirm": "I_SCHEDULED_THIS_FOLLOW_UP",
        })
        with self.assertRaises(ApplicationConversionError):
            self.desk.action({"role_key": URL, "action": "outcome", "outcome": "OFFER_REPORTED"})
        self.desk.action({
            "role_key": URL, "action": "outcome", "outcome": "INTERVIEW_REPORTED",
            "confirm": "I_CONFIRM_THIS_OUTCOME",
        })
        snap = self.desk.snapshot()
        self.assertEqual(snap["summary"]["interviews_reported"], 1)
        self.assertEqual(snap["summary"]["offers_reported"], 0)
        self.assertEqual(snap["history"][0]["operator_state"], "INTERVIEW_REPORTED")

    def test_authenticated_runtime_and_cli_are_wired_without_auto_submit(self):
        root = Path(__file__).resolve().parents[1]
        runtime = (root / "runtime.py").read_text(encoding="utf-8")
        cli = (root / "ULTRON_APPLICATIONS_WINDOWS.py").read_text(encoding="utf-8")
        control = (root / "ULTRON_CHAT_CONTROL_WINDOWS.py").read_text(encoding="utf-8")
        self.assertIn("application_conversion = ApplicationConversionDesk(", runtime)
        self.assertIn("application_conversion.reconcile()", runtime)
        self.assertIn("if parsed.path == '/api/application-conversion':", runtime)
        self.assertIn("if parsed.path == '/api/application-conversion/action':", runtime)
        self.assertIn("if low in {\"applications\"", control)
        self.assertIn('"/api/application-conversion/action"', cli)
        self.assertNotIn("selenium", cli.lower())
        self.assertNotIn("playwright", cli.lower())

    def test_acknowledged_followup_clears_overdue_reminder(self):
        self.reviewed()
        self.submitted()
        future = (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat()
        self.desk.action({
            "role_key": URL, "action": "schedule_follow_up",
            "follow_up_due_at": future,
            "confirm": "I_SCHEDULED_THIS_FOLLOW_UP",
        })
        self.assertIsNotNone(self.item()["follow_up_due_at"])
        self.desk.action({
            "role_key": URL, "action": "follow_up",
            "confirm": "I_RECORDED_THIS_FOLLOW_UP",
        })
        self.assertIsNone(self.item()["follow_up_due_at"])
        self.assertIsNotNone(self.item()["last_follow_up_at"])

    def test_terminal_rejection_clears_followup_due(self):
        self.reviewed()
        self.submitted()
        future = (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat()
        self.desk.action({
            "role_key": URL, "action": "schedule_follow_up",
            "follow_up_due_at": future,
            "confirm": "I_SCHEDULED_THIS_FOLLOW_UP",
        })
        self.desk.action({
            "role_key": URL, "action": "outcome",
            "outcome": "REJECTED_REPORTED",
            "confirm": "I_CONFIRM_THIS_OUTCOME",
        })
        entry = self.desk.snapshot()["history"][0]
        self.assertIsNone(entry["follow_up_due_at"])

    def test_snapshot_does_not_call_external_actions(self):
        self.desk.snapshot()
        self.reviewed()
        self.submitted()
        self.assertFalse(hasattr(self.automation, "enqueue"))
        self.assertFalse(hasattr(self.desk, "submit_to_ats"))

    def test_future_dated_source_receipt_not_accepted(self):
        far_future = (datetime.now(timezone.utc) + timedelta(days=30)).isoformat()
        self.write_role(checked=far_future)
        # This should be RECHECK_REQUIRED, never trusted as a current source.
        self.assertEqual(self.item()["evidence_status"], "RECHECK_REQUIRED")


if __name__ == "__main__":
    unittest.main()
