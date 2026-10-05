from __future__ import annotations

import hashlib
import json
import os
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

BASE = os.environ.get("ULTRON_STATUS_BASE", "http://127.0.0.1:8765").rstrip("/")
ROOT = Path(__file__).resolve().parent
OUT = ROOT / "data" / "PROJECT_SYNC_STATUS.json"


def get_json(path: str, token: str = "", timeout: int = 10):
    headers = {"Accept": "application/json"}
    if token:
        headers["X-ULTRON-Token"] = token
    req = urllib.request.Request(BASE + path, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8") or "{}")


def sha256(path: Path) -> str | None:
    if not path.is_file():
        return None
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def safe(path: str, token: str):
    try:
        return {"ok": True, "data": get_json(path, token)}
    except Exception as exc:
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}


def _compact_job(job: dict) -> dict:
    return {
        "id": job.get("id"),
        "pack_id": job.get("pack_id"),
        "state": job.get("state"),
        "mission_id": job.get("mission_id"),
        "priority": job.get("priority"),
        "error": job.get("error"),
        "failure_kind": job.get("failure_kind"),
        "recovery_state": job.get("recovery_state"),
        "retry_count": job.get("retry_count"),
        "created_at": job.get("created_at"),
        "updated_at": job.get("updated_at"),
    }


def summarize(snapshot: dict) -> dict:
    automation = snapshot.get("automation", {}).get("data") or {}
    passive = snapshot.get("passive_launch", {}).get("data") or {}
    operator = snapshot.get("operator_queue", {}).get("data") or {}
    farm = snapshot.get("farm_control", {}).get("data") or {}

    jobs = automation.get("jobs") or []
    counts = {}
    for job in jobs:
        state = str(job.get("state") or "UNKNOWN")
        counts[state] = counts.get(state, 0) + 1

    passive_mission = passive.get("mission") or {}
    passive_jobs = [
        job for job in jobs
        if str(job.get("pack_id") or "") == "passive_income_factory"
        or (
            passive_mission.get("id")
            and str(job.get("mission_id") or "") == str(passive_mission.get("id") or "")
        )
    ]
    latest_passive_job = _compact_job(passive_jobs[0]) if passive_jobs else None
    waiting_human = [_compact_job(job) for job in jobs if str(job.get("state") or "") == "WAITING_HUMAN"]
    paused = [_compact_job(job) for job in jobs if str(job.get("state") or "") == "PAUSED"]
    failed = [_compact_job(job) for job in jobs if str(job.get("state") or "") == "FAILED"]

    passive_failure = {
        "mission_id": passive_mission.get("id"),
        "mission_status": passive_mission.get("status"),
        "mission_error": passive_mission.get("error"),
        "host_qa": passive_mission.get("host_qa"),
        "revision_count": passive_mission.get("revision_count"),
        "max_revisions": passive_mission.get("max_revisions"),
        "latest_job": latest_passive_job,
    }

    return {
        "runtime_reachable": bool(snapshot.get("health", {}).get("ok")),
        "passive_state": passive.get("state"),
        "passive_next_action": passive.get("next_action"),
        "passive_operator_required": passive.get("operator_required"),
        "passive_packages_ready": passive.get("packages_ready"),
        "passive_publication_verified": passive.get("external_publication_verified"),
        "passive_progress": passive.get("progress") or {},
        "passive_failure": passive_failure,
        "automation_job_counts_recent_window": counts,
        "waiting_human_jobs": waiting_human[:5],
        "paused_jobs": paused[:5],
        "recent_failed_jobs": failed[:8],
        "operator_next_action": operator.get("next_operator_action"),
        "operator_task_count": len(operator.get("tasks") or []),
        "farm_next_operator_action": farm.get("next_operator_action"),
    }


def main():
    OUT.parent.mkdir(parents=True, exist_ok=True)

    bootstrap = get_json("/api/bootstrap")
    token = str(bootstrap.get("token") or "")
    if not token:
        raise RuntimeError("ULTRON bootstrap returned no API token")

    snapshot = {
        "schema": 1,
        "captured_at": datetime.now(timezone.utc).isoformat(),
        "source": "local_ultron_runtime",
        "base": BASE,
        "local_code": {
            "runtime_py_sha256": sha256(ROOT / "runtime.py"),
            "commander_py_sha256": sha256(ROOT / "engine" / "commander.py"),
            "queueing_py_sha256": sha256(ROOT / "engine" / "queueing.py"),
        },
        "health": safe("/api/health", token),
        "automation": safe("/api/automation", token),
        "passive_launch": safe("/api/passive-launch", token),
        "operator_queue": safe("/api/operator-queue", token),
        "farm_control": safe("/api/farm-control", token),
        "passive_publication": safe("/api/passive-publication", token),
    }
    snapshot["summary"] = summarize(snapshot)
    snapshot["truth_boundary"] = (
        "This file is a local runtime snapshot. It is not a GitHub sync receipt, not publication, "
        "not a sale/payment/payout/bank-arrival receipt, and not proof that another ChatGPT conversation "
        "has read it. Cross-chat visibility requires the snapshot or its facts to be shared through a "
        "common accessible surface."
    )

    tmp = OUT.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(snapshot, indent=2, sort_keys=True), encoding="utf-8")
    tmp.replace(OUT)

    s = snapshot["summary"]
    print("=" * 72)
    print("ULTRON // PROJECT SYNC STATUS")
    print("=" * 72)
    print("captured_at:", snapshot["captured_at"])
    print("runtime_reachable:", s["runtime_reachable"])
    print("passive_state:", s["passive_state"])
    print("passive_next_action:", s["passive_next_action"])
    print("passive_operator_required:", s["passive_operator_required"])
    print("passive_packages_ready:", s["passive_packages_ready"])
    progress = s.get("passive_progress") or {}
    print("passive_current_stage:", progress.get("current_stage_id"))
    print("passive_current_stage_label:", progress.get("current_stage_label"))
    print("passive_active_agent:", progress.get("active_agent"))
    print("passive_stage_progress_percent:", progress.get("stage_progress_percent"))
    print("passive_completed_stages:", json.dumps(progress.get("completed_stage_ids") or []))
    print("passive_source_files:", f"{progress.get('source_files_ready', 0)}/{progress.get('source_files_total', 0)}")
    print("passive_rendered_files:", f"{progress.get('rendered_files_ready', 0)}/{progress.get('rendered_files_total', 0)}")
    print("passive_package_files:", f"{progress.get('packages_ready_count', 0)}/{progress.get('packages_total', 0)}")
    pf = s.get("passive_failure") or {}
    print("passive_mission_id:", pf.get("mission_id"))
    print("passive_mission_status:", pf.get("mission_status"))
    print("passive_mission_error:", pf.get("mission_error"))
    print("passive_host_qa:", pf.get("host_qa"))
    print("passive_revision_count:", f"{pf.get('revision_count')}/{pf.get('max_revisions')}")
    latest = pf.get("latest_job") or {}
    print("passive_job_state:", latest.get("state"))
    print("passive_job_failure_kind:", latest.get("failure_kind"))
    print("passive_job_recovery_state:", latest.get("recovery_state"))
    print("passive_job_retry_count:", latest.get("retry_count"))
    print("passive_job_error:", latest.get("error"))
    print("automation_job_counts_recent_window:", json.dumps(s["automation_job_counts_recent_window"], sort_keys=True))
    print("waiting_human_jobs:", json.dumps(s["waiting_human_jobs"], sort_keys=True))
    print("paused_jobs:", json.dumps(s["paused_jobs"], sort_keys=True))
    print("recent_failed_jobs:", json.dumps(s["recent_failed_jobs"], sort_keys=True))
    print("operator_next_action:", s["operator_next_action"])
    print("status_file:", OUT)
    print()
    print("Paste this output or the JSON file into any project chat to synchronize")
    print("that chat to the same live local runtime state.")


if __name__ == "__main__":
    main()
