"""Read-only, evidence-conservative yield metrics for ULTRON workflows."""
from __future__ import annotations

from collections import defaultdict
from typing import Any

TARGET_PACKS = {
    "active_cash_buyer_scout",
    "direct_employer_application_pack",
    "life_science_b2b_prospecting",
}
OPEN_STATES = {"QUEUED", "STARTING", "RUNNING", "PAUSED", "WAITING_HUMAN"}


def _state(item: dict) -> str:
    return str(item.get("state") or "").upper()


def summarize_yield(jobs: list[dict], missions: list[dict]) -> dict[str, Any]:
    """Measure output readiness, not guessed leads, applications or revenue.

    Job COMPLETE means automation completed, never that an application was
    submitted. READY_FOR_HUMAN is inferred only from host QA PASS plus actual
    required draft paths in the mission's inspected-file or write audit.
    """
    by_id = {str(m.get("id")): m for m in missions if m.get("id")}
    by_pack: dict[str, dict] = {}
    blockers: list[dict] = []
    for job in jobs:
        pack = str(job.get("pack_id") or "")
        if pack not in TARGET_PACKS:
            continue
        metrics = by_pack.setdefault(pack, {
            "pack_id": pack, "jobs": 0, "complete": 0, "failed": 0,
            "open": 0, "human_review_ready": 0, "human_gate": 0,
            "qa_churn": 0,
        })
        metrics["jobs"] += 1
        state = _state(job)
        if state == "COMPLETE":
            metrics["complete"] += 1
        elif state == "FAILED":
            metrics["failed"] += 1
        elif state in OPEN_STATES:
            metrics["open"] += 1

        mission = by_id.get(str(job.get("mission_id") or ""), {})
        status = str(mission.get("status") or "").upper()
        audit = mission.get("tool_audit") or []
        paths = {
            str(x.get("path") or x.get("relative_path") or "")
            for x in audit if isinstance(x, dict)
        }
        host_qa = mission.get("host_quality") or {}
        qa_pass = (
            str(host_qa.get("decision") or "").upper() == "PASS"
            or str((mission.get("host_quality_report") or {}).get("decision") or "").upper() == "PASS"
        )
        if pack == "direct_employer_application_pack":
            required = {
                "output/resume_tailoring.md",
                "output/cover_letter_draft.md",
                "output/proof_project.md",
                "output/application_checklist.md",
            }
            if state == "COMPLETE" and qa_pass and required.issubset(paths):
                metrics["human_review_ready"] += 1
        if status == "WAITING_HUMAN" or state == "WAITING_HUMAN":
            metrics["human_gate"] += 1
        error = str(job.get("error") or mission.get("error") or "").lower()
        if "revision limit" in error or "qa churn" in error:
            metrics["qa_churn"] += 1
        if state == "FAILED" or status == "WAITING_HUMAN":
            blockers.append({
                "job_id": job.get("id"),
                "pack_id": pack,
                "kind": "QA_CHURN" if "revision limit" in error else ("HUMAN_GATE" if status == "WAITING_HUMAN" else "FAILED"),
                "error": str(job.get("error") or mission.get("error") or "")[:350],
            })

    groups = []
    for pack in sorted(by_pack):
        row = by_pack[pack]
        terminal = row["complete"] + row["failed"]
        row["completion_rate"] = round(row["complete"] / terminal, 3) if terminal else None
        groups.append(row)
    blockers.sort(key=lambda x: (0 if x["kind"] == "QA_CHURN" else 1, str(x["job_id"])))
    return {
        "version": 3,
        "scope": "recent_snapshot_only",
        "packs": groups,
        "blockers": blockers[:15],
        "verified_applications_submitted": None,
        "verified_revenue": None,
        "note": (
            "Completion and review readiness are internal workflow metrics, not evidence "
            "that an application was submitted, a job offer received, or revenue earned."
        ),
    }
