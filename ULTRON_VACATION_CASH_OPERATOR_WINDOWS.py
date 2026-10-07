from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
BASE = "http://127.0.0.1:8765"
STATE_PATH = ROOT / "data" / "vacation_cash_operator.json"
LOG_PATH = ROOT / "data" / "vacation_cash_operator.log"
LOCK_PATH = ROOT / "data" / "vacation_cash_operator.lock"
POLL_SECONDS = 300
SCOUT_COOLDOWN_HOURS = 12
BACKLOG_TARGET = 3
SAFE_LOCAL_AUTO_APPROVE = {
    "active_cash_buyer_scout",
    "active_cash_microservice",
    "active_cash_white_label",
}
OPEN_JOB_STATES = {"QUEUED", "STARTING", "RUNNING", "WAITING_HUMAN", "PAUSED"}
DIRECT_EMPLOYER_PARAMS = {
    "query": (
        "ZERO-UPFRONT DIRECT-EMPLOYER VACATION FALLBACK. Find current free-to-apply remote-US contractor, internship, "
        "fixed-term, AI-agent, workflow-automation, MCP/connectors, API/Python/JavaScript, marketing-AI, research/data, "
        "operations, QA, documentation, presentation, lead-research, and internal-tool roles. Search direct employer ATS/"
        "career pages first: Lever, Greenhouse, Ashby, SmartRecruiters, Workable, Jobvite, and employer-owned careers. "
        "Require a current open role and free application URL. HARD BLOCK Upwork/Connects, Fiverr, Etsy, paid marketplaces, "
        "application fees, deposits, subscriptions, paid training/software, Price Marketing acquisition, and scams. "
        "Prepare truthful proof/application materials only; external submit remains human-gated."
    ),
    "buyer_types": (
        "direct employers, startups, agencies hiring contractors, AI/automation teams, marketing-operations teams, "
        "research/data teams, life-science companies with direct career pages, and other organizations with a free direct ATS "
        "or employer application path"
    ),
    "quantity": "5",
    "auto_prepare_count": "3",
}

_LOCK_HANDLE = None


def utcnow() -> str:
    return datetime.now(timezone.utc).isoformat()


def parse_dt(value):
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except Exception:
        return None


def log(message: str):
    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    with LOG_PATH.open("a", encoding="utf-8") as f:
        f.write(f"{utcnow()} {message}\n")


def acquire_lock() -> bool:
    global _LOCK_HANDLE
    LOCK_PATH.parent.mkdir(parents=True, exist_ok=True)
    handle = LOCK_PATH.open("a+b")
    if handle.tell() == 0:
        handle.write(b"0")
        handle.flush()
    try:
        if os.name == "nt":
            import msvcrt
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        _LOCK_HANDLE = handle
        return True
    except Exception:
        handle.close()
        return False


def load_state() -> dict:
    try:
        data = json.loads(STATE_PATH.read_text(encoding="utf-8-sig"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def save_state(state: dict):
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = STATE_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")
    tmp.replace(STATE_PATH)


def request_json(path: str, *, token: str = "", method: str = "GET", payload=None, timeout: int = 15):
    headers = {"Accept": "application/json"}
    if token:
        headers["X-ULTRON-Token"] = token
    data = None
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(BASE + path, headers=headers, data=data, method=method)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8") or "{}")


def listener_alive() -> bool:
    try:
        with socket.create_connection(("127.0.0.1", 8765), timeout=0.75):
            return True
    except Exception:
        return False


def start_runtime_hidden():
    if listener_alive():
        return
    launcher = ROOT / "ULTRON_MONETIZATION_MODE_WINDOWS.py"
    pythonw = Path(sys.executable).with_name("pythonw.exe")
    exe = str(pythonw if pythonw.is_file() else Path(sys.executable))
    flags = 0
    if os.name == "nt":
        flags = (
            getattr(subprocess, "CREATE_NO_WINDOW", 0)
            | getattr(subprocess, "DETACHED_PROCESS", 0)
            | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        )
    subprocess.Popen(
        [exe, str(launcher)],
        cwd=str(ROOT),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=flags,
        close_fds=True,
    )


def get_token() -> str:
    token = str(request_json("/api/bootstrap", timeout=5).get("token") or "")
    if not token:
        raise RuntimeError("bootstrap returned no token")
    return token


def mission_pack(mission: dict) -> str:
    return str((mission.get("workflow_pack") or {}).get("pack_id") or "")


def safe_local_approval(mission: dict) -> bool:
    if str(mission.get("status") or "") != "AWAITING_APPROVAL":
        return False
    if mission_pack(mission) not in SAFE_LOCAL_AUTO_APPROVE:
        return False
    if str((mission.get("host_quality") or {}).get("decision") or "").upper() != "PASS":
        return False
    if mission.get("delivery_recipe_id"):
        return False
    if mission.get("external_action_plan") or mission.get("external_action_receipts"):
        return False
    action = mission.get("external_action_approval") or {}
    if action and str(action.get("status") or "").upper() not in {"", "NOT_REQUESTED"}:
        return False
    return True


def auto_continue_local(token: str, state: dict, ledger: dict) -> int:
    approved = set(ledger.get("autoapproved_missions") or [])
    count = 0
    for mission in state.get("missions") or []:
        mid = str(mission.get("id") or "")
        if not mid or mid in approved or not safe_local_approval(mission):
            continue
        request_json(
            f"/api/missions/{mid}/approve",
            token=token,
            method="POST",
            payload={
                "scope": "vacation_cash_local_only",
                "note": (
                    "Vacation Cash Operator auto-continues QA-passed local-only preparation. "
                    "No external submit/send/publish/account/spend/payment action is authorized."
                ),
            },
            timeout=20,
        )
        approved.add(mid)
        count += 1
        log(f"auto-approved local-only mission {mid} pack={mission_pack(mission)}")
    ledger["autoapproved_missions"] = sorted(approved)[-1000:]
    return count


def current_backlog(active_cash: dict, closer: dict, payments: dict) -> int:
    open_cash = [
        x for x in (active_cash.get("opportunities") or [])
        if str(x.get("status") or "").upper() not in {"LOST", "PAID", "FULFILLED", "CANCELLED"}
    ]
    ready = list(closer.get("ready_for_review") or [])
    replies = list(closer.get("replies") or [])
    followups = int((closer.get("summary") or {}).get("followups_due") or 0)
    payment_ready = list(payments.get("ready") or [])
    return len(open_cash) + len(ready) + len(replies) + followups + len(payment_ready)


def active_scout_exists(automation: dict) -> bool:
    for job in automation.get("jobs") or []:
        if str(job.get("pack_id") or "") != "active_cash_buyer_scout":
            continue
        if str(job.get("state") or "").upper() in OPEN_JOB_STATES:
            return True
    return False


def maybe_refill_direct_employer(token: str, automation: dict, active_cash: dict, closer: dict, payments: dict, ledger: dict):
    backlog = current_backlog(active_cash, closer, payments)
    ledger["backlog_count"] = backlog
    if backlog >= BACKLOG_TARGET or active_scout_exists(automation):
        return None

    last = parse_dt(ledger.get("last_direct_employer_scout_at"))
    if last and datetime.now(timezone.utc) - last < timedelta(hours=SCOUT_COOLDOWN_HOURS):
        return None

    job = request_json(
        "/api/automation/enqueue",
        token=token,
        method="POST",
        payload={
            "pack_id": "active_cash_buyer_scout",
            "params": DIRECT_EMPLOYER_PARAMS,
            "inputs": [],
            "priority": 90,
        },
        timeout=30,
    )
    ledger["last_direct_employer_scout_at"] = utcnow()
    ledger["last_direct_employer_scout_job_id"] = str(job.get("id") or "")
    log(f"conditional direct-employer refill queued job={ledger['last_direct_employer_scout_job_id']} backlog={backlog}")
    return job


def tick(ledger: dict):
    start_runtime_hidden()
    if not listener_alive():
        raise RuntimeError("runtime listener unavailable after recovery attempt")

    token = get_token()
    state = request_json("/api/state", token=token)
    automation = request_json("/api/automation", token=token)
    active_cash = request_json("/api/active-cash", token=token)
    closer = request_json("/api/cash-closer", token=token)
    payments = request_json("/api/payment-router", token=token)

    auto_count = auto_continue_local(token, state, ledger)
    maybe_refill_direct_employer(token, automation, active_cash, closer, payments, ledger)

    ledger.update({
        "active": True,
        "mode": "VACATION_CASH_OPERATOR",
        "last_tick_at": utcnow(),
        "runtime_listener": True,
        "upwork_locked": True,
        "external_actions_auto_authorized": False,
        "poll_seconds": POLL_SECONDS,
        "scout_cooldown_hours": SCOUT_COOLDOWN_HOURS,
        "backlog_target": BACKLOG_TARGET,
        "last_autoapproved_count": auto_count,
        "closer_summary": closer.get("summary") or {},
        "payment_summary": payments.get("summary") or {},
        "last_error": "",
    })


def main():
    if not acquire_lock():
        return 0
    ledger = load_state()
    ledger["active"] = True
    ledger["mode"] = "VACATION_CASH_OPERATOR"
    ledger["started_at"] = ledger.get("started_at") or utcnow()
    save_state(ledger)
    log("vacation cash operator started")

    while True:
        try:
            tick(ledger)
        except Exception as exc:
            ledger["last_tick_at"] = utcnow()
            ledger["last_error"] = f"{type(exc).__name__}: {exc}"[:1000]
            log("tick error: " + ledger["last_error"])
        save_state(ledger)
        time.sleep(POLL_SECONDS)


if __name__ == "__main__":
    raise SystemExit(main())