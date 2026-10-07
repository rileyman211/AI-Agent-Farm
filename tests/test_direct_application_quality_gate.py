import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from engine.quality import QualityGate


class _FakeWorkspace:
    def __init__(self, root: Path):
        self._root = root

    def root(self, mission_id):
        return self._root

    def list_files(self, mission_id, include_preview=True):
        rows = []
        for path in sorted(self._root.rglob("*")):
            if not path.is_file() or "meta" in path.parts:
                continue
            rel = path.relative_to(self._root).as_posix()
            data = path.read_bytes()
            text = data.decode("utf-8", errors="replace")
            rows.append({
                "path": rel,
                "size": len(data),
                "sha256": hashlib.sha256(data).hexdigest(),
                "mime": "text/plain",
                "preview": text[:12000] if include_preview else "",
            })
        return rows

    def verify_inputs(self, mission_id, input_files):
        return []

    def runtime_write_json(self, mission_id, rel, payload):
        path = self._root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(payload, indent=2), encoding="utf-8")


class DirectApplicationQualityGateTests(unittest.TestCase):
    def test_host_fetch_fragment_backing_and_empty_revise_can_pass(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            files = {
                "intelligence/role_evidence.json": json.dumps({
                    "employer": "Example Biotech",
                    "role_title": "Program Coordinator",
                    "application_url": "https://job-boards.greenhouse.io/example/jobs/123",
                }),
                "plans/application_fit.md": (
                    "# Truthful Application Fit Plan\n"
                    "## User facts required before claiming fit\n"
                    "- [HUMAN INPUT REQUIRED: education]\n"
                    "## Not claimable without separate evidence\n"
                    "- Degree/education and employment history.\n"
                ),
                "plans/human_inputs.json": json.dumps({
                    "required": [
                        "education",
                        "work_authorization",
                        "sponsorship_need",
                        "employment_and_internship_history",
                        "years_and_type_of_relevant_experience",
                        "software_and_tools_proficiency",
                    ]
                }),
                "output/application_brief.md": "# Application Brief\nVerified role only.\n",
                "output/resume_tailoring.md": "# Resume Tailoring\nTruthful only.\n",
                "output/cover_letter_draft.md": (
                    "# Cover Letter\n"
                    "This project is not evidence of healthcare agency employment.\n"
                    "[HUMAN INPUT REQUIRED: legal_name]\n"
                ),
                "output/proof_project.md": (
                    "# Proof Project\n"
                    "This project does not prove a degree or employment history.\n"
                ),
                "output/application_checklist.md": (
                    "# Checklist\n"
                    "Human reviews legal attestations and submits the application; "
                    "ULTRON does not click Submit or certify legal statements.\n"
                ),
            }
            for rel, text in files.items():
                path = root / rel
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(text, encoding="utf-8")

            canonical = "https://job-boards.greenhouse.io/example/jobs/123"
            mission = {
                "id": "m1",
                "workflow_id": "direct_employer_application",
                "input_files": [],
                "tool_audit": [],
                "host_audit": [
                    {"kind": "DIRECT_APPLICATION_HOST_NORMALIZE_FIT"},
                    {"kind": "DIRECT_APPLICATION_HOST_NORMALIZE_BUILD"},
                ],
                "host_tool_audit": [
                    {
                        "tool": "web.fetch",
                        "ok": True,
                        "url": canonical + "#acceptance-run",
                    }
                ],
                "evidence_ledger": {
                    "sources": [
                        {
                            "type": "web_research",
                            "url": canonical,
                            "verification": "agent_attestation_only",
                        }
                    ]
                },
            }
            inspected = [
                "intelligence/role_evidence.json",
                "plans/application_fit.md",
                "plans/human_inputs.json",
                "output/application_brief.md",
                "output/resume_tailoring.md",
                "output/cover_letter_draft.md",
                "output/proof_project.md",
                "output/application_checklist.md",
            ]
            report = QualityGate(_FakeWorkspace(root)).evaluate(
                mission,
                {
                    "decision": "REVISE",
                    "reasons": [],
                    "instructions": "",
                    "inspected_paths": inspected,
                },
            )

            self.assertEqual(report["decision"], "PASS")
            self.assertTrue(report["host_empty_revise_override"])
            self.assertEqual(report["hard_failures"], [])
            self.assertEqual(report["warnings"], [])
            backing = next(x for x in report["checks"] if x["id"] == "research_evidence_backing")
            self.assertTrue(backing["ok"])


if __name__ == "__main__":
    unittest.main()