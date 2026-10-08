# CI verification: follow-through v5
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from engine.application_followthrough import plan_followthrough


NOW = datetime(2026, 10, 8, 18, 0, tzinfo=timezone.utc)


def row(key, **overrides):
    result = {
        "role_key": f"https://jobs.lever.co/example/{key}",
        "application_url": f"https://jobs.lever.co/example/{key}",
        "employer": "Example Lab",
        "role_title": "Research Program Coordinator",
        "qualification_score": 82,
        "operator_state": "UNREVIEWED",
        "evidence_status": "RECENTLY_VERIFIED",
        "pack_state": "COMPLETE",
        "submission_confirmed_at": None,
        "follow_up_due_at": None,
        "last_follow_up_at": None,
    }
    result.update(overrides)
    return result


class ApplicationFollowthroughTests(unittest.TestCase):
    def test_due_submitted_application_first_and_draft_never_sends(self):
        overdue = row(
            "submitted",
            operator_state="SUBMITTED_REPORTED",
            submission_confirmed_at=(NOW - timedelta(days=12)).isoformat(),
            follow_up_due_at=(NOW - timedelta(days=1)).isoformat(),
        )
        reviewed = row("reviewed", operator_state="REVIEWED", qualification_score=99)
        result = plan_followthrough({"review_queue": [reviewed, overdue]}, now=NOW)
        self.assertEqual(result["next_action"]["action"], "REVIEW_FOLLOW_UP_DRAFT")
        self.assertEqual(result["summary"]["follow_ups_due"], 1)
        self.assertEqual(result["summary"]["reviewed_awaiting_submission"], 1)
        draft = result["tasks"][0]["draft"]
        self.assertEqual(draft["delivery"], "DRAFT_ONLY_HUMAN_APPROVAL_REQUIRED")
        self.assertIn("Research Program Coordinator", draft["subject"])
        self.assertIn("[HUMAN INPUT REQUIRED", draft["message"])
        self.assertNotIn("sent", result["next_action"]["action"].lower())

    def test_no_submission_confirmation_no_followup_draft(self):
        unverified = row(
            "no-receipt",
            operator_state="SUBMITTED_REPORTED",
            follow_up_due_at=(NOW - timedelta(days=1)).isoformat(),
        )
        result = plan_followthrough({"review_queue": [unverified]}, now=NOW)
        self.assertEqual(result["next_action"]["action"], "VERIFY_SUBMISSION_RECORD")
        self.assertNotIn("draft", result["next_action"])
        self.assertEqual(result["summary"]["follow_ups_due"], 0)

    def test_last_followup_after_due_suppresses_duplicate_reminder(self):
        r = row(
            "acknowledged",
            operator_state="SUBMITTED_REPORTED",
            submission_confirmed_at=(NOW - timedelta(days=15)).isoformat(),
            follow_up_due_at=(NOW - timedelta(days=2)).isoformat(),
            last_follow_up_at=(NOW - timedelta(days=1)).isoformat(),
        )
        result = plan_followthrough({"review_queue": [r]}, now=NOW)
        self.assertEqual(result["summary"]["follow_ups_due"], 0)
        self.assertEqual(result["next_action"]["action"], "WAIT_FOR_REPLY_OR_FOLLOW_UP_DATE")

    def test_closed_outcomes_not_treated_as_live_tasks(self):
        rejected = row("closed", operator_state="REJECTED_REPORTED", follow_up_due_at=NOW.isoformat())
        result = plan_followthrough({"review_queue": [], "history": [rejected]}, now=NOW)
        self.assertEqual(result["summary"]["outcomes_recorded"], 1)
        self.assertEqual(result["summary"]["follow_ups_due"], 0)
        self.assertEqual(result["tasks"], [])

    def test_stale_role_reverify_before_review(self):
        r = row("stale", evidence_status="RECHECK_REQUIRED")
        result = plan_followthrough({"review_queue": [r]}, now=NOW)
        self.assertEqual(result["next_action"]["action"], "REVERIFY_CURRENT_ATS_ROLE")
        self.assertEqual(result["summary"]["roles_to_reverify"], 1)

    def test_incomplete_pack_requires_fix_and_does_not_count_ready(self):
        r = row("build", pack_state="REVIEW_INCOMPLETE")
        result = plan_followthrough({"review_queue": [r]}, now=NOW)
        self.assertEqual(result["next_action"]["action"], "REPAIR_OR_COMPLETE_LOCAL_APPLICATION_PACK")
        self.assertEqual(result["summary"]["packs_to_finish"], 1)

    def test_interview_report_with_due_date_still_can_have_draft(self):
        r = row(
            "interview",
            operator_state="INTERVIEW_REPORTED",
            submission_confirmed_at=(NOW - timedelta(days=20)).isoformat(),
            follow_up_due_at=(NOW - timedelta(days=1)).isoformat(),
        )
        result = plan_followthrough({"history": [r]}, now=NOW)
        self.assertEqual(result["summary"]["follow_ups_due"], 1)

    def test_deduped_across_review_and_history_and_bounded(self):
        r = row("x")
        result = plan_followthrough({"review_queue": [r], "history": [r]}, now=NOW, limit=99)
        self.assertEqual(result["observed_roles"], 1)
        self.assertEqual(len(result["tasks"]), 1)
        self.assertEqual(result["task_limit"], 50)

    def test_wiring_exposes_read_only_followthrough(self):
        root = Path(__file__).resolve().parents[1]
        runtime = (root / "runtime.py").read_text(encoding="utf-8")
        cli = (root / "ULTRON_APPLICATIONS_WINDOWS.py").read_text(encoding="utf-8")
        control = (root / "ULTRON_CHAT_CONTROL_WINDOWS.py").read_text(encoding="utf-8")
        self.assertIn("plan_followthrough(application_conversion.snapshot())", runtime)
        self.assertIn("if parsed.path == '/api/application-followthrough':", runtime)
        self.assertIn("args.action == \"followthrough\"", cli)
        self.assertIn('request_json("/api/application-followthrough"', control)
        self.assertNotIn("selenium", cli.lower())
        self.assertNotIn("playwright", cli.lower())


if __name__ == "__main__":
    unittest.main()
