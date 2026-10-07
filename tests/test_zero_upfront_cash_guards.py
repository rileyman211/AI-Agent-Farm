import tempfile
import unittest
from pathlib import Path

from engine.active_cash import ActiveCashEngine, ActiveCashError
from engine.buyer_scout import BuyerScoutPolicy


class ZeroUpfrontCashGuardTests(unittest.TestCase):
    def setUp(self):
        root = Path(__file__).resolve().parents[1]
        self.policy = BuyerScoutPolicy(root / "config" / "buyer_scout.json")
        self.tmp = tempfile.TemporaryDirectory()
        db = Path(self.tmp.name) / "active_cash.sqlite3"
        cfg = Path(self.tmp.name) / "offers.json"
        cfg.write_text((root / "config" / "active_cash_offers.json").read_text(encoding="utf-8"), encoding="utf-8")
        self.cash = ActiveCashEngine(db, cfg)

    def tearDown(self):
        self.tmp.cleanup()

    def _candidate(self, *, current_open=True):
        return {
            "buyer_name": "Example Employer",
            "buyer_type": "direct_employer_role",
            "offer_id": "direct_employer_application",
            "role_title": "AI Automation Specialist",
            "application_url": "https://jobs.lever.co/example/abc123",
            "public_need_statement": "Current AI automation role.",
            "need_evidence": ["Role page was opened and showed an active application."],
            "proposed_deliverable": "Truthful role-specific application and proof package.",
            "why_now": "Current opening.",
            "sources": [{"url":"https://jobs.lever.co/example/abc123","label":"Role page"}],
            "public_contact": {
                "channel":"application",
                "reference":"Apply",
                "url":"https://jobs.lever.co/example/abc123"
            },
            "component_scores": {
                "need_evidence":3,
                "ability_to_pay":2,
                "public_contact_path":2,
                "offer_fit":2,
                "near_term_signal":1
            },
            "verification": {
                "final_verdict":"verified",
                "current_open":current_open,
                "checks_attempted":["opened role page","confirmed apply path"],
                "sources":[{"url":"https://jobs.lever.co/example/abc123"}]
            }
        }

    def test_upwork_cannot_enter_active_cash_even_if_bypassing_scout(self):
        with self.assertRaises(ActiveCashError):
            self.cash.create({
                "name":"Blocked marketplace job",
                "offer_id":"direct_employer_application",
                "channel":"direct",
                "source_url":"https://www.upwork.com/jobs/~012345",
                "contact_reference":"apply",
                "warmth":"cold",
                "expected_value":100
            })

    def test_marketplace_channel_is_disabled(self):
        with self.assertRaises(ActiveCashError):
            self.cash.create({
                "name":"Marketplace job",
                "offer_id":"direct_employer_application",
                "channel":"marketplace",
                "source_url":"https://jobs.lever.co/example/abc123",
                "contact_reference":"apply",
                "warmth":"cold",
                "expected_value":100
            })

    def test_direct_role_without_explicit_current_open_is_not_qualified(self):
        row = self.policy.normalize(self._candidate(current_open=False))
        self.assertNotEqual(row["classification"], "Qualified")
        self.assertTrue(any("current_open=true" in x for x in row["host_notes"]))

    def test_explicitly_current_direct_role_can_qualify(self):
        row = self.policy.normalize(self._candidate(current_open=True))
        self.assertEqual(row["classification"], "Qualified")


if __name__ == "__main__":
    unittest.main()