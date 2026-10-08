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


class BuyerScoutShortlistRehydrationTests(unittest.TestCase):
    def test_compressed_verified_role_is_rehydrated_not_demoted(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "intelligence").mkdir()
            (root / "plans").mkdir()
            (root / "output").mkdir()
            url = "https://job-boards.greenhouse.io/example/jobs/123"
            discovery = {
                "candidates": [{
                    "buyer_name": "Example Biotech",
                    "buyer_type": "direct_employer_role",
                    "offer_id": "direct_employer_application",
                    "public_need_statement": "Research Operations Analyst",
                    "sources": [{"url": url, "label": "ATS"}],
                    "public_contact": {"channel": "ats", "reference": "direct application", "url": url},
                    "role_title": "Research Operations Analyst",
                    "role_url": url,
                    "application_url": url,
                    "source_opened": True,
                }]
            }
            qualification_row = {
                **discovery["candidates"][0],
                "component_scores": {
                    "need_evidence": 3,
                    "ability_to_pay": 2,
                    "public_contact_path": 2,
                    "offer_fit": 2,
                    "near_term_signal": 1,
                },
                "fit_notes": ["ATS role verified"],
                "human_only_fields": ["work authorization"],
            }
            qualification = {"qualified": [qualification_row], "watchlist": [], "skips": []}
            verification = {
                "verifications": [{
                    "buyer_name": "Example Biotech",
                    "role_title": "Research Operations Analyst",
                    "application_url": url,
                    "final_verdict": "verified",
                    "current_open": True,
                    "zero_upfront": True,
                    "application_path": True,
                    "checks_attempted": ["opened ATS source"],
                    "sources": [{"url": url, "label": "ATS"}],
                }]
            }
            (root / "intelligence" / "buyer_discovery.json").write_text(json.dumps(discovery), encoding="utf-8")
            (root / "plans" / "buyer_qualification.json").write_text(json.dumps(qualification), encoding="utf-8")
            (root / "intelligence" / "buyer_verification.json").write_text(json.dumps(verification), encoding="utf-8")

            compressed = {
                "qualified": [{
                    "buyer_name": "Example Biotech",
                    "role_title": "Research Operations Analyst",
                    "role_url": url,
                    "application_url": url,
                    "verification": verification["verifications"][0],
                }],
                "watchlist": [],
                "skips": [],
            }
            payload = {"writes": [{"path": "output/buyer_shortlist.json", "content": json.dumps(compressed)}]}
            engine = WorkflowEngine.__new__(WorkflowEngine)
            engine.workspace = _Workspace(root)
            mission = {"id": "m1", "workflow_id": "active_cash_buyer_scout"}

            out, changed = engine._sanitize_cash_shortlist_payload(mission, "shortlist", payload)
            body = json.loads(out["writes"][0]["content"])

            self.assertEqual(len(body["qualified"]), 1)
            self.assertEqual(body["qualified"][0]["buyer_type"], "direct_employer_role")
            self.assertEqual(body["qualified"][0]["offer_id"], "direct_employer_application")
            self.assertEqual(body["qualified"][0]["public_contact"]["url"], url)
            self.assertFalse(any("host sanitizer demoted" in " ".join(x.get("host_notes", [])) for x in body["skips"]))
            self.assertGreaterEqual(changed, 0)


    def test_shortlist_joins_physical_verification_by_role_url_without_nested_verification(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "intelligence").mkdir()
            (root / "plans").mkdir()
            (root / "output").mkdir()
            url = "https://job-boards.greenhouse.io/example/jobs/999"
            discovery = {
                "candidates": [{
                    "buyer_name": "Example Health",
                    "buyer_type": "direct_employer_role",
                    "offer_id": "direct_employer_application",
                    "role_title": "Operations Analyst",
                    "application_url": url,
                    "role_url": url,
                    "sources": [{"url": url, "label": "ATS"}],
                    "public_contact": {"channel": "ats", "url": url},
                    "source_opened": True,
                }]
            }
            qualification = {
                "qualified": [{
                    "buyer_type": "direct_employer_role",
                    "offer_id": "direct_employer_application",
                    "role_title": "Operations Analyst",
                    "application_url": url,
                    "role_url": url,
                    "sources": [{"url": url, "label": "ATS"}],
                    "public_contact": {"channel": "ats", "url": url},
                }],
                "watchlist": [],
                "skips": [],
            }
            verification = {
                "verifications": [{
                    "buyer_name": "Example Health",
                    "role_title": "Operations Analyst",
                    "application_url": url,
                    "final_verdict": "qualified",
                    "current_open": True,
                    "zero_upfront": True,
                    "application_path": True,
                    "sources": [{"url": url, "label": "ATS"}],
                }]
            }
            (root / "intelligence" / "buyer_discovery.json").write_text(json.dumps(discovery), encoding="utf-8")
            (root / "plans" / "buyer_qualification.json").write_text(json.dumps(qualification), encoding="utf-8")
            (root / "intelligence" / "buyer_verification.json").write_text(json.dumps(verification), encoding="utf-8")

            payload = {"writes": [{
                "path": "output/buyer_shortlist.json",
                "content": json.dumps({
                    "qualified": [{
                        "buyer_type": "direct_employer_role",
                        "offer_id": "direct_employer_application",
                        "role_title": "Operations Analyst",
                        "application_url": url,
                        "role_url": url,
                    }],
                    "watchlist": [],
                    "skips": [],
                }),
            }]}
            engine = WorkflowEngine.__new__(WorkflowEngine)
            engine.workspace = _Workspace(root)
            engine._recent_buyer_exclusions = lambda **kwargs: {"direct_employer_names": [], "role_urls": []}
            mission = {"id": "m1", "workflow_id": "active_cash_buyer_scout"}

            out, changed = engine._sanitize_cash_shortlist_payload(mission, "shortlist", payload)
            body = json.loads(out["writes"][0]["content"])
            self.assertEqual(len(body["qualified"]), 1)
            row = body["qualified"][0]
            self.assertEqual(row["buyer_name"], "Example Health")
            self.assertEqual(row["verification"]["final_verdict"], "qualified")
            self.assertEqual(row["application_url"], url)
            self.assertGreaterEqual(changed, 1)


if __name__ == "__main__":
    unittest.main()
