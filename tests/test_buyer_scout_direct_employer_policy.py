import tempfile
import unittest
from pathlib import Path

from engine.buyer_scout import BuyerScoutPolicy


class DirectEmployerPolicyTests(unittest.TestCase):
    def setUp(self):
        self.policy = BuyerScoutPolicy(Path(__file__).resolve().parents[1] / "config" / "buyer_scout.json")

    def candidate(self, url):
        return {
            "buyer_name": "Example Biotech Company",
            "buyer_type": "biotech direct employer",
            "offer_id": "direct_employer_application",
            "public_need_statement": "Open remote contractor role supporting life-science market research and commercial operations.",
            "need_evidence": ["Employer page says the role is open and accepts applications."],
            "proposed_deliverable": "Truthful application draft plus project proof package.",
            "why_now": "Current open role.",
            "sources": [{"url": url, "label": "Open role"}],
            "public_contact": {"channel": "application", "reference": "Apply", "url": url},
            "component_scores": {
                "need_evidence": 3,
                "ability_to_pay": 2,
                "public_contact_path": 2,
                "offer_fit": 2,
                "near_term_signal": 1
            },
            "expected_value": 1000,
            "verification": {
                "final_verdict": "verified",
                "current_open": True,
                "checks_attempted": ["opened source", "confirmed application path", "confirmed current_open=true"]
            }
        }

    def test_direct_lever_application_can_qualify(self):
        row = self.policy.normalize(self.candidate("https://jobs.lever.co/example/abc123"))
        self.assertEqual(row["classification"], "Qualified")
        self.assertEqual(row["public_contact"]["channel"], "application")
        self.assertEqual(row["offer_id"], "direct_employer_application")

    def test_upwork_is_hard_blocked_while_locked(self):
        row = self.policy.normalize(self.candidate("https://www.upwork.com/jobs/~0123456789"))
        self.assertEqual(row["classification"], "Skip")
        notes = " ".join(row["host_notes"]).lower()
        self.assertIn("blocked source host", notes)
        self.assertIn("upwork/connects are locked", notes)

    def test_sparse_verified_greenhouse_role_is_recovered_as_qualified(self):
        row = self.policy.normalize({
            "buyer_name": "Precision Medicine Group",
            "buyer_type": "direct_employer_role",
            "offer_id": "direct_employer_application",
            "role_title": "Program Coordinator, Medical Communications",
            "role_url": "https://job-boards.greenhouse.io/precisionmedicinegroup/jobs/6216771004",
            "application_url": "https://job-boards.greenhouse.io/precisionmedicinegroup/jobs/6216771004",
            "component_scores": {
                "need_evidence": 3,
                "ability_to_pay": 2,
                "public_contact_path": 2,
                "offer_fit": 2,
                "near_term_signal": 1,
            },
            "verification": {
                "final_verdict": "verified",
                "current_open": True,
                "checks_attempted": ["URL accessibility", "Free application confirmation", "Current opening verification"],
                "sources": [{"url": "https://job-boards.greenhouse.io/precisionmedicinegroup/jobs/6216771004", "label": "Greenhouse ATS listing"}],
                "application_url": "https://job-boards.greenhouse.io/precisionmedicinegroup/jobs/6216771004",
            },
        })
        self.assertEqual(row["classification"], "Qualified")
        self.assertEqual(row["public_contact"]["channel"], "ats")
        self.assertEqual(row["public_contact"]["url"], row["application_url"])
        self.assertTrue(row["sources"])
        self.assertTrue(row["need_evidence"])
        self.assertEqual(row["proposed_deliverable"], "Role-specific application and proof package")

    def test_two_roles_at_same_employer_have_distinct_fingerprints(self):
        base = {
            "buyer_name": "Precision Medicine Group",
            "buyer_type": "direct_employer_role",
            "offer_id": "direct_employer_application",
        }
        a = dict(base, role_title="Assistant Account Executive, Market Access Marketing",
                 application_url="https://job-boards.greenhouse.io/precisionmedicinegroup/jobs/6183041004")
        b = dict(base, role_title="Program Coordinator, Medical Communications",
                 application_url="https://job-boards.greenhouse.io/precisionmedicinegroup/jobs/6216771004")
        self.assertNotEqual(self.policy.fingerprint(a), self.policy.fingerprint(b))


if __name__ == "__main__":
    unittest.main()
