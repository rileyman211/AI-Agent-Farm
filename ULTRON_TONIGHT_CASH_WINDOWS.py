from __future__ import annotations

import json
import subprocess
import sys
import time
import urllib.error
import urllib.request
import webbrowser
from pathlib import Path

BASE = "http://127.0.0.1:8765"
PROMPT = """MAKE MONEY TONIGHT. Find up to 8 current verified buyers who are actively asking for digital work I can fulfill tonight or within 24 hours, excluding Price Marketing and Etsy. Prefer posts from the last 72 hours and normally reject anything older than 14 days unless clearly still open. Require a real public application/contact path. Prioritize lead research, presentations/documents, copy, landing pages, audits, simple graphics, sales collateral, research, and similar fast-turn work. Prepare every verified opportunity you find: personalized application/message, scope, suggested price, proof/sample when useful, fulfillment plan, and exact next action. Do not stop after the top few. Do not spend money, create accounts, fake demand, or claim payment."""
EXPECTED = ["active_cash_buyer_scout", "money_opportunity_scout"]


def request_json(path: str, *, token: str = "", method: str = "GET", payload=None, timeout: int = 20):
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
        raise RuntimeError("ULTRON launcher not found in this folder")
    subprocess.Popen(
        ["cmd.exe", "/c", "start", "", str(launcher)],
        cwd=str(root),
        creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0),
    )
    deadline = time.time() + 75
    while time.time() < deadline:
        if health_ok():
            return
        time.sleep(1.5)
    raise RuntimeError("ULTRON did not become healthy on 127.0.0.1:8765 within 75 seconds")


def validate_plan(plan: dict):
    jobs = list(plan.get("jobs") or [])
    ids = [str(j.get("pack_id") or "") for j in jobs]
    if ids != EXPECTED:
        raise RuntimeError(
            "Tonight Cash preflight refused to queue because Commander did not return exactly "
            f"{EXPECTED}. Actual: {ids or 'NO JOBS'}"
        )
    buyer = jobs[0]
    params = buyer.get("params") or {}
    if str(params.get("quantity")) != "8" or str(params.get("auto_prepare_count")) != "8":
        raise RuntimeError(
            "Tonight Cash preflight refused to queue because Buyer Scout is not configured 8 found / 8 prepared. "
            f"Actual quantity={params.get('quantity')} prepare={params.get('auto_prepare_count')}"
        )
    if int(buyer.get("priority") or 0) != 100:
        raise RuntimeError("Tonight Cash Buyer Scout priority is not 100")
    if int(jobs[1].get("priority") or 0) < 90:
        raise RuntimeError("Tonight Cash supplemental scout priority is unexpectedly low")
    return jobs


def main():
    root = Path(__file__).resolve().parent
    print("=" * 68)
    print("ULTRON // TONIGHT CASH // VERIFIED ONE-CLICK LAUNCH")
    print("=" * 68)
    print("[1/5] Checking local ULTRON runtime...")
    start_runtime(root)

    print("[2/5] Getting local API token...")
    token = str(request_json("/api/bootstrap").get("token") or "")
    if not token:
        raise RuntimeError("ULTRON bootstrap returned no API token")

    print("[3/5] Preflighting Commander routing (no jobs queued yet)...")
    plan = request_json(
        "/api/commander/plan",
        token=token,
        method="POST",
        payload={"prompt": PROMPT, "mode": "live_money"},
        timeout=45,
    )
    jobs = validate_plan(plan)
    print("      PASS: exactly 2 jobs")
    print("      Buyer Scout: priority 100 // find 8 // prepare 8")
    print(f"      Supplemental Scout: priority {jobs[1].get('priority')}")

    print("[4/5] Queuing Tonight Cash sprint...")
    result = request_json(
        "/api/commander/run",
        token=token,
        method="POST",
        payload={"prompt": PROMPT, "mode": "live_money"},
        timeout=45,
    )
    queued = list(result.get("jobs") or [])
    qids = [str(j.get("pack_id") or "") for j in queued]
    if qids != EXPECTED:
        raise RuntimeError(f"Queue result changed after preflight. Actual: {qids}")
    for row in queued:
        print(
            f"      QUEUED: {row.get('pack_label') or row.get('pack_id')} "
            f"// priority {row.get('priority')} // job {str(row.get('job_id') or '')[:8]}"
        )

    print("[5/5] Opening Apply Now dashboard...")
    try:
        dashboard = root / "active_cash" / "APPLY_NOW.html"
        if dashboard.is_file():
            webbrowser.open(dashboard.resolve().as_uri())
        else:
            webbrowser.open(BASE + "/?view=active-cash")
    except Exception:
        pass
    print()
    print("[SUCCESS] Tonight Cash sprint queued correctly.")
    print("          Do not resubmit the prompt. Let the queue work.")
    print("          External applications/sends/payments still stop at the existing human gates.")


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
