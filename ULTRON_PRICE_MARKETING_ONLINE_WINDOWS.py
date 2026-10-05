from __future__ import annotations

import json
import subprocess
import time
import urllib.error
import urllib.request
import webbrowser
from pathlib import Path

BASE = "http://127.0.0.1:8765"
SCHEDULE_NAME = "PRICE ONLINE: Daily Prospect + Gmail Draft Queue"
PACK_ID = "price_marketing_scout"
PROMPT = """PRICE MARKETING ONLINE MODE. Every day, find up to 30 established local businesses in St. Petersburg / Pinellas County with real verified customer-facing marketing gaps and a public professional email/contact path. Skip polished businesses, chains, businesses already contacted, and anything with uncertain contact identity. Run the mandatory second-pass verification. Prepare up to 8 best prospects for online outreach: one proofed teaser/media asset, a 70-135 word personalized email, website link, source-backed contact path, and Gmail draft payload. Queue follow-ups for day 3 and day 7 only after an observed send. Research/build drafts automatically; never auto-send without my batch approval."""
PARAMS = {
    "area": "St. Petersburg / Pinellas County, FL",
    "quantity": "30",
    "categories": "restaurants, salons/barbers, specialty retail, repair/service shops, contractors",
    "auto_prepare_count": "8",
    "outreach_mode": "online_email",
    "require_public_contact": "true",
}


def request_json(path: str, *, token: str = "", method: str = "GET", payload=None, timeout: int = 25):
    headers = {"Accept": "application/json"}
    if token:
        headers["X-ULTRON-Token"] = token
    data = None
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(BASE + path, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read().decode("utf-8")
    return json.loads(raw or "{}")


def health_ok() -> bool:
    try:
        return bool(request_json("/api/health", timeout=3).get("ok"))
    except Exception:
        return False


def start_runtime(root: Path):
    if health_ok():
        return
    launcher = root / "ULTRON_LIVE_WINDOWS.bat"
    if not launcher.is_file():
        launcher = root / "ULTRON_START_WINDOWS.bat"
    if not launcher.is_file():
        raise RuntimeError("ULTRON launcher not found")
    subprocess.Popen(
        ["cmd.exe", "/d", "/c", "start", "", str(launcher)],
        cwd=str(root),
        creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0),
    )
    deadline = time.time() + 90
    while time.time() < deadline:
        if health_ok():
            return
        time.sleep(1.5)
    raise RuntimeError("ULTRON did not become healthy on 127.0.0.1:8765 within 90 seconds")


def api_token() -> str:
    value = str(request_json("/api/bootstrap", timeout=8).get("token") or "")
    if not value:
        raise RuntimeError("ULTRON bootstrap returned no API token")
    return value


def validate_plan(plan: dict):
    jobs = list(plan.get("jobs") or [])
    if len(jobs) != 1 or str(jobs[0].get("pack_id") or "") != PACK_ID:
        ids = [str(x.get("pack_id") or "") for x in jobs]
        raise RuntimeError(f"Online Price Marketing preflight expected only {PACK_ID}; actual={ids}")
    params = jobs[0].get("params") or {}
    if (
        str(params.get("quantity")) != "30"
        or str(params.get("auto_prepare_count")) != "8"
        or str(params.get("outreach_mode")) != "online_email"
        or str(params.get("require_public_contact")).lower() != "true"
    ):
        raise RuntimeError(
            "Online Price Marketing preflight lost its 30 research / 8 master-pack target: "
            f"quantity={params.get('quantity')} prepare={params.get('auto_prepare_count')} "
            f"mode={params.get('outreach_mode')} contact={params.get('require_public_contact')}"
        )
    return jobs[0]


OPEN_JOB_STATES = {"QUEUED", "STARTING", "RUNNING", "WAITING_HUMAN", "PAUSED"}


def row_params(row: dict) -> dict:
    value = row.get("params")
    if isinstance(value, dict):
        return value
    raw = row.get("params_json")
    if isinstance(raw, str) and raw.strip():
        try:
            parsed = json.loads(raw)
            return parsed if isinstance(parsed, dict) else {}
        except Exception:
            return {}
    return {}


def is_online_params(params: dict) -> bool:
    return (
        str(params.get("outreach_mode") or "") == "online_email"
        and str(params.get("require_public_contact") or "").lower() == "true"
        and str(params.get("quantity") or "") == "30"
        and str(params.get("auto_prepare_count") or "") == "8"
    )


def ensure_initial_job(token: str):
    snap = request_json("/api/automation", token=token, timeout=15)
    for row in snap.get("jobs") or []:
        if (
            str(row.get("pack_id") or "") == PACK_ID
            and str(row.get("state") or "").upper() in OPEN_JOB_STATES
            and is_online_params(row_params(row))
        ):
            return dict(row), True
    job = request_json(
        "/api/automation/enqueue",
        token=token,
        method="POST",
        payload={"pack_id": PACK_ID, "params": PARAMS, "inputs": [], "priority": 100},
        timeout=45,
    )
    return job, False


def ensure_daily_schedule(token: str):
    snap = request_json("/api/automation", token=token, timeout=15)
    for row in snap.get("schedules") or []:
        if str(row.get("name") or "") != SCHEDULE_NAME or not bool(row.get("enabled")):
            continue
        if str(row.get("pack_id") or "") == PACK_ID and is_online_params(row_params(row)):
            return dict(row), True
        stale_id = str(row.get("id") or "")
        if stale_id:
            request_json(f"/api/automation/{stale_id}/pause", token=token, method="POST", payload={})
    schedule = request_json(
        "/api/automation/schedules",
        token=token,
        method="POST",
        payload={
            "name": SCHEDULE_NAME,
            "pack_id": PACK_ID,
            "params": PARAMS,
            "kind": "interval",
            "interval_minutes": 1440,
            "enabled": True,
            "priority": 100,
            "overlap_policy": "SKIP_IF_OPEN",
        },
        timeout=45,
    )
    return schedule, False


def main():
    root = Path(__file__).resolve().parent
    print("=" * 74)
    print("ULTRON // PRICE MARKETING ONLINE PROSPECTING // DAILY AUTOPILOT")
    print("=" * 74)

    print("[1/6] Checking ULTRON runtime...")
    start_runtime(root)

    print("[2/6] Getting local API token...")
    token = api_token()

    print("[3/6] Preflighting Commander routing...")
    plan = request_json(
        "/api/commander/plan",
        token=token,
        method="POST",
        payload={"prompt": PROMPT, "mode": "live_money"},
        timeout=60,
    )
    job_plan = validate_plan(plan)
    print(f"      PASS: {job_plan.get('pack_id')} // research 30 // build top 8 A/B/C packs")

    print("[4/6] Ensuring today's online prospecting run...")
    job, reused = ensure_initial_job(token)
    print(
        "      " + ("REUSED" if reused else "QUEUED") +
        f": {str(job.get('id') or job.get('job_id') or '')[:12]} // state {job.get('state') or 'QUEUED'}"
    )

    print("[5/6] Ensuring daily 24-hour schedule...")
    schedule, reused_schedule = ensure_daily_schedule(token)
    print(
        "      " + ("REUSED" if reused_schedule else "CREATED") +
        f": {schedule.get('name') or SCHEDULE_NAME}"
    )

    print("[6/6] Opening ULTRON...")
    try:
        webbrowser.open(BASE + "/?view=price-marketing")
    except Exception:
        pass

    print()
    print("[SUCCESS] Price Marketing Online Mode is armed.")
    print("  - Up to 30 businesses researched each run")
    print("  - Best ~8 automatically queued for latest-master Asset A + B + C production")
    print("  - Public professional contact paths only")
    print("  - Polished / already-contacted / low-fit businesses suppressed")
    print("  - Daily schedule skips overlap if the prior run is still open")
    print("  - After proofed A/B/C exist, Riley-template Gmail payloads are prepared; EMAIL SENDS ARE NOT AUTOMATIC")
    print("  - Follow-ups are day 3 and day 7 only after an observed send")


if __name__ == "__main__":
    try:
        main()
    except urllib.error.HTTPError as exc:
        body = ""
        try:
            body = exc.read().decode("utf-8", "replace")
        except Exception:
            pass
        print(f"\n[FAILED] ULTRON API returned HTTP {exc.code}: {body or exc.reason}")
        raise SystemExit(1)
    except Exception as exc:
        print(f"\n[FAILED] {exc}")
        raise SystemExit(1)
