import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from engine.buyer_scout import BuyerScoutOS


class FakeAutomation:
    def __init__(self):
        self.calls = []

    def enqueue(self, pack_id, params, inputs, priority=50, idempotency_key=None):
        self.calls.append({
            "pack_id": pack_id,
            "params": dict(params),
            "inputs": list(inputs),
            "priority": priority,
            "idempotency_key": idempotency_key,
        })
        return {"id": "application-job-1", "pack_id": pack_id}


class FakeActiveCash:
    def __init__(self):
        self.created = []
        self.status_updates = []

    def create(self, data):
        self.created.append(dict(data))
        return {"id": 42, "status": "IDENTIFIED"}

    def snapshot(self):
        return {
            "offers": [{
                "id": "direct_employer_application",
                "workflow_pack_id": "direct_employer_application_pack",
                "typical_price": "employment / contract compensation",
            }]
        }

    def get(self, opportunity_id):
        return {"id": opportunity_id, "status": "IDENTIFIED"}

    def update_status(self, data):
        self.status_updates.append(dict(data))
        return dict(data)


class DirectEmployerPreparationTests(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.addCleanup(self.td.cleanup)
        root = Path(self.td.name)
        self.automation = FakeAutomation()
        self.active_cash = FakeActiveCash()
        self.os = BuyerScoutOS(
            root / "buyer.sqlite3",
            Path(__file__).resolve().parents[1] / "config" / "buyer_scout.json",
            self.automation,
            self.active_cash,
            root / "runs",
            live_research=True,
        )

    def test_verified_ats_role_spawns_application_pack(self):
        raw = {
            "buyer_name": "Example Biotech",
            "buyer_type": "direct_employer_role",
            "offer_id": "direct_employer_application",
            "public_need_statement": "Research Operations Analyst",
            "need_evidence": ["Employer ATS shows the role as open."],
            "proposed_deliverable": "Role-specific application and proof package",
            "why_now": "Current open role",
            "sources": [{"url": "https://job-boards.greenhouse.io/example/jobs/123", "label": "role"}],
            "public_contact": {
                "channel": "ats",
                "reference": "direct application",
                "url": "https://job-boards.greenhouse.io/example/jobs/123",
            },
            "component_scores": {
                "need_evidence": 3,
                "ability_to_pay": 2,
                "public_contact_path": 2,
                "offer_fit": 2,
                "near_term_signal": 1,
            },
            "verification": {
                "final_verdict": "verified",
                "checks_attempted": ["opened ATS source", "confirmed direct application"],
                "sources": ["https://job-boards.greenhouse.io/example/jobs/123"],
            },
        }
        candidate = self.os.policy.normalize(raw, "qualified")
        self.assertEqual(candidate["classification"], "Qualified")
        fp = self.os._upsert_candidate("scout-test", candidate)

        application_url = "https://job-boards.greenhouse.io/example/jobs/123"
        # This test proves the verified-role handoff, not the availability of an
        # external example ATS page. Production URL verification stays enabled.
        with patch("engine.buyer_scout._probe_application_url", return_value={
            "ok": True,
            "reason": "synthetic_test_fixture",
            "status": 200,
            "final_url": application_url,
        }) as probe:
            job_id = self.os._prepare_candidate(fp)

        probe.assert_called_once_with(application_url)

        self.assertEqual(job_id, "application-job-1")
        self.assertEqual(self.automation.calls[0]["pack_id"], "direct_employer_application_pack")
        self.assertEqual(self.automation.calls[0]["priority"], 110)
        self.assertEqual(self.automation.calls[0]["params"]["employer"], "Example Biotech")
        self.assertEqual(
            self.automation.calls[0]["params"]["application_url"],
            "https://job-boards.greenhouse.io/example/jobs/123",
        )
        self.assertEqual(self.active_cash.created[0]["offer_id"], "direct_employer_application")
        self.assertEqual(self.active_cash.status_updates[0]["status"], "PREPARING_LOCAL")


if __name__ == "__main__":
    unittest.main()
