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

    return {
        "runtime_reachable": bool(snapshot.get("health", {}).get("ok")),
        "passive_state": passive.get("state"),
        "passive_next_action": passive.get("next_action"),
        "passive_operator_required": passive.get("operator_required"),
        "passive_packages_ready": passive.get("packages_ready"),
        "passive_publication_verified": passive.get("external_publication_verified"),
        "automation_job_counts": counts,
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
    print("automation_job_counts:", json.dumps(s["automation_job_counts"], sort_keys=True))
    print("operator_next_action:", s["operator_next_action"])
    print("status_file:", OUT)
    print()
    print("Paste this output or the JSON file into any project chat to synchronize")
    print("that chat to the same live local runtime state.")


if __name__ == "__main__":
    main()
