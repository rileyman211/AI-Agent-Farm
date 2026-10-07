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
                "checks_attempted": ["opened source", "confirmed application path"]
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


if __name__ == "__main__":
    unittest.main()