from __future__ import annotations

import json
import subprocess
import time
import urllib.error
import urllib.request
import webbrowser
from pathlib import Path

BASE = "http://127.0.0.1:8765"
SCHEDULE_NAME = "Price Marketing Live Scout — St. Petersburg / Pinellas County, FL"
PACK_ID = "price_marketing_scout"
AREA = "St. Petersburg / Pinellas County, FL"
CATEGORIES = "restaurants, salons/barbers, specialty retail, repair/service shops, contractors"
QUANTITY = 30
AUTO_PREPARE_COUNT = 8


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


OPEN_JOB_STATES = {"QUEUED", "STARTING", "RUNNING", "WAITING_HUMAN", "PAUSED"}


def pause_legacy_online_schedule(token: str):
    snap = request_json("/api/automation", token=token, timeout=15)
    paused = []
    for row in snap.get("schedules") or []:
        if not bool(row.get("enabled")):
            continue
        if str(row.get("pack_id") or "") != "price_marketing_online_outreach":
            continue
        sid = str(row.get("id") or "")
        if not sid:
            continue
        request_json(f"/api/automation/{sid}/pause", token=token, method="POST", payload={}, timeout=15)
        paused.append(sid)
    return paused


def ensure_initial_job(token: str):
    snap = request_json("/api/automation", token=token, timeout=15)
    for row in snap.get("jobs") or []:
        if str(row.get("pack_id") or "") == PACK_ID and str(row.get("state") or "").upper() in OPEN_JOB_STATES:
            return dict(row), True
    run = request_json(
        "/api/revenue/scout",
        token=token,
        method="POST",
        payload={
            "area": AREA,
            "quantity": QUANTITY,
            "categories": CATEGORIES,
            "auto_prepare_count": AUTO_PREPARE_COUNT,
            "priority": 100,
        },
        timeout=45,
    )
    return run, False


def ensure_daily_schedule(token: str):
    snap = request_json("/api/automation", token=token, timeout=15)
    for row in snap.get("schedules") or []:
        if not bool(row.get("enabled")):
            continue
        if str(row.get("pack_id") or "") != PACK_ID:
            continue
        try:
            params = json.loads(row.get("params_json") or "{}")
        except Exception:
            params = {}
        if str(params.get("area") or "") == AREA and str(params.get("quantity") or "") == str(QUANTITY) and str(params.get("auto_prepare_count") or "") == str(AUTO_PREPARE_COUNT):
            return dict(row), True
    schedule = request_json(
        "/api/revenue/scout/schedule",
        token=token,
        method="POST",
        payload={
            "area": AREA,
            "quantity": QUANTITY,
            "categories": CATEGORIES,
            "auto_prepare_count": AUTO_PREPARE_COUNT,
            "interval_hours": 24,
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

    print("[3/6] Retiring the legacy generic online schedule...")
    paused = pause_legacy_online_schedule(token)
    print(f"      PASS: {len(paused)} legacy schedule(s) paused")

    print("[4/6] Ensuring today's online prospecting run...")
    job, reused = ensure_initial_job(token)
    print(
        "      " + ("REUSED" if reused else "QUEUED") +
        f": {str(job.get('job_id') or job.get('id') or '')[:12]} // state {job.get('state') or 'QUEUED'}"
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
    print("  - Best ~8 Strong Leads auto-prepared into Price Marketing A/B/C prospect packs")
    print("  - Public professional contact paths only")
    print("  - Polished / already-contacted / low-fit businesses suppressed")
    print("  - Daily schedule skips overlap if the prior run is still open")
    print("  - EMAIL SENDS ARE NOT AUTOMATIC: Riley batch approval remains required")
    print("  - The hourly ULTRON operator turns completed A/B/C packs into the approval-gated email queue and repairs QA failures")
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
