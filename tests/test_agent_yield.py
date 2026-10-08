# Trigger Supervisor v3 CI verification rerun
import unittest

from engine.agent_yield import summarize_yield


class AgentYieldTests(unittest.TestCase):
    def test_completion_never_implies_application_or_money(self):
        jobs = [
            {"id": "1", "pack_id": "direct_employer_application_pack", "state": "COMPLETE", "mission_id": "m"},
        ]
        summary = summarize_yield(jobs, [{"id": "m", "status": "COMPLETE"}])
        self.assertEqual(summary["packs"][0]["complete"], 1)
        self.assertEqual(summary["packs"][0]["human_review_ready"], 0)
        self.assertIsNone(summary["verified_applications_submitted"])
        self.assertIsNone(summary["verified_revenue"])

    def test_host_qa_and_all_files_required_for_review_ready(self):
        files = (
            "output/resume_tailoring.md",
            "output/cover_letter_draft.md",
            "output/proof_project.md",
            "output/application_checklist.md",
        )
        jobs = [{"id": "1", "pack_id": "direct_employer_application_pack", "state": "COMPLETE", "mission_id": "m"}]
        mission = {
            "id": "m", "status": "COMPLETE",
            "host_quality": {"decision": "PASS"},
            "tool_audit": [{"path": path} for path in files],
        }
        result = summarize_yield(jobs, [mission])
        self.assertEqual(result["packs"][0]["human_review_ready"], 1)
        mission["host_quality"]["decision"] = "REVISE"
        self.assertEqual(summarize_yield(jobs, [mission])["packs"][0]["human_review_ready"], 0)

    def test_failure_and_human_gate_are_reported_without_auto_approval(self):
        jobs = [
            {"id": "1", "pack_id": "active_cash_buyer_scout", "state": "FAILED", "error": "QA revision limit exceeded"},
            {"id": "2", "pack_id": "direct_employer_application_pack", "state": "WAITING_HUMAN"},
        ]
        result = summarize_yield(jobs, [])
        scout = next(x for x in result["packs"] if x["pack_id"] == "active_cash_buyer_scout")
        self.assertEqual(scout["qa_churn"], 1)
        self.assertEqual(result["blockers"][0]["kind"], "QA_CHURN")
        self.assertEqual(result["packs"][1]["human_gate"], 1)

    def test_ignored_packs_and_no_terminal_rate(self):
        jobs = [
            {"id": "1", "pack_id": "price_marketing_scout", "state": "COMPLETE"},
            {"id": "2", "pack_id": "active_cash_buyer_scout", "state": "RUNNING"},
        ]
        result = summarize_yield(jobs, [])
        self.assertEqual(len(result["packs"]), 1)
        self.assertIsNone(result["packs"][0]["completion_rate"])


if __name__ == "__main__":
    unittest.main()
