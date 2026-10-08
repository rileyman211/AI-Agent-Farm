import json
import tempfile
import unittest
from pathlib import Path

from engine.runner import WorkflowEngine


class _Workspace:
    def __init__(self, root):
        self._root = Path(root)
    def root(self, mission_id):
        return self._root


class BuyerScoutEmployerDiversityTests(unittest.TestCase):
    def test_only_one_role_per_employer_stays_qualified(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "intelligence").mkdir()
            (root / "plans").mkdir()
            (root / "output").mkdir()

            urls = [
                "https://job-boards.greenhouse.io/example/jobs/111",
                "https://job-boards.greenhouse.io/example/jobs/222",
            ]
            candidates = []
            qualified = []
            verifications = []
            for idx, url in enumerate(urls, start=1):
                row = {
                    "buyer_name": "Example Biotech",
                    "buyer_type": "direct_employer_role",
                    "offer_id": "direct_employer_application",
                    "public_need_statement": f"Role {idx}",
                    "need_evidence": ["Current ATS role"],
                    "sources": [{"url": url, "label": "ATS"}],
                    "public_contact": {"channel": "ats", "reference": "direct application", "url": url},
                    "proposed_deliverable": "Role-specific application and proof package",
                    "why_now": "Current open role",
                    "role_title": f"Role {idx}",
                    "role_url": url,
                    "application_url": url,
                    "source_opened": True,
                }
                candidates.append(dict(row))
                qualified.append({
                    **row,
                    "component_scores": {
                        "need_evidence": 3,
                        "ability_to_pay": 2,
                        "public_contact_path": 2,
                        "offer_fit": 2,
                        "near_term_signal": 1,
                    },
                })
                verifications.append({
                    "buyer_name": "Example Biotech",
                    "role_title": f"Role {idx}",
                    "application_url": url,
                    "final_verdict": "verified",
                    "current_open": true,
                    "zero_upfront": true,
                    "application_path": true,
                    "sources": [{"url": url, "label": "ATS"}],
                })

            (root / "intelligence" / "buyer_discovery.json").write_text(
                json.dumps({"candidates": candidates}), encoding="utf-8"
            )
            (root / "plans" / "buyer_qualification.json").write_text(
                json.dumps({"qualified": qualified, "watchlist": [], "skips": []}), encoding="utf-8"
            )
            (root / "intelligence" / "buyer_verification.json").write_text(
                json.dumps({"verifications": verifications}), encoding="utf-8"
            )

            payload = {
                "writes": [{
                    "path": "output/buyer_shortlist.json",
                    "content": json.dumps({
                        "qualified": [
                            {**qualified[i], "verification": verifications[i]}
                            for i in range(2)
                        ],
                        "watchlist": [],
                        "skips": [],
                    }),
                }]
            }
            engine = WorkflowEngine.__new__(WorkflowEngine)
            engine.workspace = _Workspace(root)
            mission = {"id": "m1", "workflow_id": "active_cash_buyer_scout"}

            out, changed = engine._sanitize_cash_shortlist_payload(mission, "shortlist", payload)
            body = json.loads(out["writes"][0]["content"])

            self.assertEqual(len(body["qualified"]), 1)
            self.assertEqual(len(body["watchlist"]), 1)
            self.assertEqual(body["watchlist"][0]["classification"], "Watchlist")
            self.assertIn("host diversity cap", " ".join(body["watchlist"][0].get("host_notes", [])))
            self.assertGreaterEqual(changed, 1)


if __name__ == "__main__":
    unittest.main()
