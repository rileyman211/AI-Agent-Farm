from __future__ import annotations

import argparse
import ctypes
import html
import json
import os
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

BASE = "http://127.0.0.1:8765"
DAYS = 7
MARKER_REL = Path("data") / "vacation_mode.json"
MONETIZATION_MARKER_REL = Path("data") / "monetization_mode.json"
STATUS_REL = Path("active_cash") / "VACATION_STATUS.html"
LOG_REL = Path("data") / "vacation_mode.log"
WATCHDOG_TASK_NAME = "ULTRON Vacation Watchdog"
SAFE_LOCAL_AUTO_APPROVE = {
    "active_cash_buyer_scout",
    "active_cash_microservice",
    "content_affiliate_pilot",
}
LIFE_SCIENCE_VACATION_BLOCKED_PACKS = {
    # FIRST CASH BRIDGE supporting lanes are intentionally allowed:
    # passive_income_factory / passive_distribution_prep (30%) and
    # content_affiliate_pilot (10%). Only unrelated legacy acquisition lanes
    # are suppressed here.
    "digital_product_pilot",
    "price_marketing_scout",
    "price_marketing_online_outreach",
    "money_opportunity_scout",
}
BUYER_PARAMS = {
    "query": "FIRST CASH BRIDGE v36. Find NEW zero-upfront buyer demand for fast-turn digital work ULTRON can prepare: B2B/contact research, lead lists, competitor research, spreadsheet/data cleanup, briefs, presentations/docs, copy/content, audits, repurposing, and AI research help. SEARCH ORDER: specific Lever, Greenhouse, Ashby, employer career/job pages first; then public agency/consultant/creator overflow requests. Ignore generic articles, definitions, category pages, and homepages. Prefer posts within 72h; reject older than 14 days unless explicitly open. Require an OPENED source plus a free professional application/contact URL. Never infer email, phone, date, budget, opening, or buyer intent. Reject Connects, paid credits, deposits, subscriptions, paid training/software, Etsy, Upwork paid bidding, Fiverr, Price Marketing acquisition, paid marketplaces, and scams. One opportunity per organization; avoid recently researched buyers unless a materially new opening is visible. Life-science is only a preference when stronger. Rank by payment probability x payout / operator effort / time-to-pay. Empty hours are valid. Draft truthful proof/application packs; external submit stays human-gated.",
    "buyer_types": "free-to-apply job posters, employers, agencies with overflow, freelancers seeking subcontractors, consultants, creators, online businesses, small-business owners",
    "quantity": "8",
    "auto_prepare_count": "5",
}
MONEY_PARAMS = {
    "goal": "Zero-upfront first-dollar cash only: find fresh explicit buyer or hiring intent with a free professional application/contact path for research, lead qualification, documents/presentations, content editing/QA, sales collateral, audits, or landing-page/copy work",
    "assets": "ULTRON research/production, source-backed buyer dossiers, truthful buyer-specific pitches and proof samples; external submission remains operator-approved",
    "budget": "$0 upfront; reject Connects, paid bids, ads, listing fees, subscriptions, deposits, inventory, and new paid software",
    "horizon": "Prefer last 72 hours and current/open opportunities; reject stale or unverifiable demand",
}
PASSIVE_PARAMS = {
    "goal": "Support existing First-Dollar Operator passive packages only; move existing work through QA to storefront/distribution preparation and free traffic without spawning duplicates",
    "audience_hint": "Use the audience already defined by each existing package",
    "product_constraints": "Do not create duplicate/random products; no Etsy fees, paid ads, paid marketplaces, or new paid software",
    "distribution_constraints": "Prepare storefront/distribution/free-traffic assets locally; never publish, create accounts, charge, or spend without operator approval",
}


def utcnow() -> str:
    return datetime.now(timezone.utc).isoformat()


def parse_dt(value: str | None):
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except Exception:
        return None


def pid_is_alive(pid: int) -> bool:
    """Best-effort local PID liveness check for watchdog duplicate suppression."""
    try:
        pid = int(pid or 0)
    except Exception:
        return False
    if pid <= 0:
        return False
    if pid == os.getpid():
        return True
    if os.name == "nt":
        try:
            PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
            STILL_ACTIVE = 259
            handle = ctypes.windll.kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
            if not handle:
                return False
            try:
                exit_code = ctypes.c_ulong()
                if not ctypes.windll.kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code)):
                    return False
                return int(exit_code.value) == STILL_ACTIVE
            finally:
                ctypes.windll.kernel32.CloseHandle(handle)
        except Exception:
            return False
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False
    except Exception:
        return False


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


def runtime_listener_alive(timeout: float = 0.75) -> bool:
    """Return True when the local ULTRON TCP listener still exists.

    Ollama work can make the HTTP health endpoint slow without the runtime dying.
    The watchdog must not kill a live listener merely because one HTTP probe times out.
    """
    try:
        with socket.create_connection(("127.0.0.1", 8765), timeout=timeout):
            return True
    except OSError:
        return False
    except Exception:
        return False


def live_runtime_health() -> dict:
    try:
        return request_json("/api/health", timeout=4)
    except Exception:
        return {}


def live_runtime_ok() -> bool:
    health = live_runtime_health()
    model = str(health.get("model") or "").lower()
    queue_concurrency = int(health.get("automation_max_concurrency") or 0)
    return (
        bool(health.get("ok"))
        and str(health.get("mode") or "").lower() == "ollama"
        and str(health.get("provider_bridge") or "").lower() == "ollama"
        and bool(health.get("local_web_research"))
        and bool(health.get("live_research"))
        and (model == "qwen3:8b" or model.startswith("qwen3:8b"))
        and queue_concurrency >= 2
    )


def log(root: Path, message: str):
    path = root / LOG_REL
    path.parent.mkdir(parents=True, exist_ok=True)
    line = f"{utcnow()}  {message}\n"
    with path.open("a", encoding="utf-8") as f:
        f.write(line)
    print(message, flush=True)


def start_runtime(root: Path):
    if live_runtime_ok():
        return

    # Never kill a live listener merely because the HTTP health endpoint is
    # temporarily slow while Ollama/agents are working. Preserve the process and
    # let the next watchdog cycle re-check it. Destructive restarts are explicit.
    if runtime_listener_alive():
        for _ in range(6):
            if live_runtime_ok():
                return
            time.sleep(2)
        if runtime_listener_alive():
            log(root, "ULTRON listener is alive but health is busy/unverified; preserving active agents instead of restarting")
            return

    ps1 = root / "launch_local_ollama_farm_windows.ps1"
    bat = root / "ULTRON_LIVE_WINDOWS.bat"
    if not ps1.is_file() and not bat.is_file():
        raise RuntimeError("ULTRON live Ollama launcher not found")

    log_path = root / "data" / "vacation_runtime.log"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    log_handle = log_path.open("a", encoding="utf-8")
    creationflags = 0
    if os.name == "nt":
        creationflags = (
            getattr(subprocess, "DETACHED_PROCESS", 0)
            | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
            | getattr(subprocess, "CREATE_NO_WINDOW", 0)
        )

    launch_env = os.environ.copy()
    launch_env["ULTRON_AUTOMATION_CONCURRENCY"] = "2"
    launch_env["ULTRON_OPEN_BROWSER"] = "0"
    try:
        if ps1.is_file():
            subprocess.Popen(
                [
                    "powershell.exe", "-NoLogo", "-NoProfile", "-ExecutionPolicy", "Bypass",
                    "-File", str(ps1),
                ],
                cwd=str(root),
                stdin=subprocess.DEVNULL,
                stdout=log_handle,
                stderr=subprocess.STDOUT,
                creationflags=creationflags,
                close_fds=True,
                env=launch_env,
            )
        else:
            subprocess.Popen(
                ["cmd.exe", "/d", "/c", str(bat)],
                cwd=str(root),
                stdin=subprocess.DEVNULL,
                stdout=log_handle,
                stderr=subprocess.STDOUT,
                creationflags=creationflags,
                close_fds=True,
                env=launch_env,
            )
    finally:
        log_handle.close()

    deadline = time.time() + 120
    last = {}
    while time.time() < deadline:
        last = live_runtime_health()
        if live_runtime_ok():
            return
        time.sleep(2)
    raise RuntimeError(
        "ULTRON did not become vacation-ready on 127.0.0.1:8765 "
        f"(health={json.dumps(last, sort_keys=True)[:700]}). "
        f"See {log_path}"
    )


def token() -> str:
    value = str(request_json("/api/bootstrap", timeout=6).get("token") or "")
    if not value:
        raise RuntimeError("ULTRON bootstrap returned no API token")
    return value


def public_research_smoke(root: Path) -> dict:
    """Verify the same bounded read-only search broker used by local Ollama missions."""
    prior = os.environ.get("ULTRON_LOCAL_WEB_RESEARCH")
    os.environ["ULTRON_LOCAL_WEB_RESEARCH"] = "1"
    try:
        from engine.hosttools import HostToolBroker
        from engine.power import PowerBroker
        broker = HostToolBroker(root, root / "runs", PowerBroker(root / "data" / "power_grants.json"))
        result = broker.execute(
            "oracle",
            "vacation-preflight",
            {
                "tool": "web.search",
                "query": "biotech pharma CRO market access pricing contracting commercial operations decision maker",
                "limit": 3,
            },
        )
        rows = result.get("results") or []
        if not result.get("ok") or not any(str(x.get("url") or "").strip() for x in rows if isinstance(x, dict)):
            raise RuntimeError("bounded host web.search returned no usable public result")
        return {
            "ok": True,
            "source": result.get("source"),
            "result_count": len(rows),
            "sample_url": str((rows[0] or {}).get("url") or "")[:500] if rows else "",
        }
    finally:
        if prior is None:
            os.environ.pop("ULTRON_LOCAL_WEB_RESEARCH", None)
        else:
            os.environ["ULTRON_LOCAL_WEB_RESEARCH"] = prior


def read_marker(root: Path) -> dict:
    path = root / MARKER_REL
    if not path.is_file():
        return {}
    try:
        # Accept UTF-8 with or without BOM. Windows PowerShell's Set-Content may
        # write UTF-8 BOM files; treating that as an empty marker silently disables
        # watchdog recovery and auto-approval.
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except Exception:
        return {}


def write_marker(root: Path, data: dict):
    path = root / MARKER_REL
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(data, indent=2)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{uuid.uuid4().hex}.tmp")
    tmp.write_text(payload, encoding="utf-8")
    last_error = None
    try:
        for attempt in range(8):
            try:
                os.replace(tmp, path)
                return
            except OSError as exc:
                last_error = exc
                if getattr(exc, "winerror", None) not in {5, 32} and not isinstance(exc, PermissionError):
                    raise
                time.sleep(0.025 * (attempt + 1))
        if last_error is not None and (
            getattr(last_error, "winerror", None) in {5, 32} or isinstance(last_error, PermissionError)
        ):
            with path.open("w", encoding="utf-8", newline="") as handle:
                handle.write(payload)
                handle.flush()
                os.fsync(handle.fileno())
            return
        if last_error is not None:
            raise last_error
    finally:
        try:
            if tmp.exists():
                tmp.unlink()
        except OSError:
            pass


def monetization_mode_active(root: Path) -> bool:
    path = root / MONETIZATION_MARKER_REL
    if not path.is_file():
        return False
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        return bool(data.get("active")) and str(data.get("mode") or "").upper() == "MONETIZATION_MODE"
    except Exception:
        return False


def pause_prior_vacation_schedules(api_token: str):
    snap = request_json("/api/automation", token=api_token)
    paused = []
    for row in snap.get("schedules") or []:
        if not str(row.get("name") or "").startswith("VACATION:"):
            continue
        if not row.get("enabled"):
            continue
        sid = str(row.get("id") or "")
        if not sid:
            continue
        try:
            request_json(f"/api/automation/{sid}/pause", token=api_token, method="POST", payload={})
            paused.append(sid)
        except Exception:
            pass
    return paused


def enqueue(api_token: str, pack_id: str, params: dict, priority: int):
    return request_json(
        "/api/automation/enqueue",
        token=api_token,
        method="POST",
        payload={"pack_id": pack_id, "params": params, "inputs": [], "priority": priority},
        timeout=45,
    )


OPEN_JOB_STATES = {"QUEUED", "STARTING", "RUNNING", "WAITING_HUMAN", "PAUSED"}
# In-memory suppression for protected jobs that the runtime intentionally refuses to
# cancel (HTTP 409). The daemon is long-lived, so this prevents a 45-second retry loop
# without mutating or force-cancelling protected passive work.
BLOCKED_CANCEL_TERMINAL = set()


def enqueue_if_idle(api_token: str, pack_id: str, params: dict, priority: int):
    snap = request_json("/api/automation", token=api_token)
    for row in snap.get("jobs") or []:
        if str(row.get("pack_id") or "") != pack_id:
            continue
        if str(row.get("state") or "").upper() not in OPEN_JOB_STATES:
            continue
        reused = dict(row)
        reused["vacation_reused_existing"] = True
        return reused
    job = enqueue(api_token, pack_id, params, priority)
    job["vacation_reused_existing"] = False
    return job


def add_schedule(api_token: str, *, name: str, pack_id: str, params: dict, interval_minutes: int, max_runs: int, priority: int):
    return request_json(
        "/api/automation/schedules",
        token=api_token,
        method="POST",
        payload={
            "name": name,
            "pack_id": pack_id,
            "params": params,
            "kind": "interval",
            "interval_minutes": interval_minutes,
            "enabled": True,
            "max_runs": max_runs,
            "priority": priority,
            "overlap_policy": "SKIP_IF_OPEN",
        },
        timeout=45,
    )


def eligible_for_local_autoapprove(mission: dict, started_at: datetime) -> bool:
    if str(mission.get("status") or "") != "AWAITING_APPROVAL":
        return False
    created = parse_dt(mission.get("created_at"))
    if not created or created < started_at:
        return False
    pack_id = str((mission.get("workflow_pack") or {}).get("pack_id") or "")
    if pack_id not in SAFE_LOCAL_AUTO_APPROVE:
        return False
    if str((mission.get("host_quality") or {}).get("decision") or "").upper() != "PASS":
        return False
    if mission.get("delivery_recipe_id"):
        return False
    if mission.get("external_action_plan") or mission.get("external_action_receipts"):
        return False
    action_approval = mission.get("external_action_approval") or {}
    if action_approval and str(action_approval.get("status") or "").upper() not in {"", "NOT_REQUESTED"}:
        return False
    return True


def autoapprove_local(api_token: str, state: dict, marker: dict, root: Path):
    started = parse_dt(marker.get("started_at")) or datetime.now(timezone.utc)
    approved = set(marker.get("autoapproved_missions") or [])
    changed = False
    for mission in state.get("missions") or []:
        mid = str(mission.get("id") or "")
        if not mid or mid in approved:
            continue
        if not eligible_for_local_autoapprove(mission, started):
            continue
        try:
            request_json(
                f"/api/missions/{mid}/approve",
                token=api_token,
                method="POST",
                payload={
                    "scope": "vacation_mode_local_only",
                    "note": "Vacation Mode preauthorization: QA-passed local-only output may continue to local SHIPPING. No external publish/send/payment/account action is authorized.",
                },
                timeout=30,
            )
            approved.add(mid)
            marker["autoapproved_missions"] = sorted(approved)
            marker["autoapproved_count"] = len(approved)
            marker["last_autoapprove_at"] = utcnow()
            changed = True
            log(root, f"Auto-approved local-only QA-passed mission {mid[:8]}")
        except Exception as exc:
            marker["last_autoapprove_error"] = str(exc)[:500]
            changed = True
    return changed


def prevent_sleep(enable: bool):
    if os.name != "nt":
        return
    try:
        ES_CONTINUOUS = 0x80000000
        ES_SYSTEM_REQUIRED = 0x00000001
        flags = ES_CONTINUOUS | ES_SYSTEM_REQUIRED if enable else ES_CONTINUOUS
        ctypes.windll.kernel32.SetThreadExecutionState(flags)
    except Exception:
        pass


def render_status(root: Path, marker: dict, automation: dict, state: dict, active_cash: dict | None = None, passive_publication: dict | None = None):
    counts = automation.get("counts") or {}
    active_cash = active_cash or {}
    cash_summary = active_cash.get("summary") or {}
    passive_publication = passive_publication or {}
    passive_counts = passive_publication.get("counts") or {}
    provider_live = int(passive_counts.get("PROVIDER_LIVE_OBSERVED_ARTIFACT_UNVERIFIED") or 0)
    reported_listings = int(passive_counts.get("OPERATOR_REPORTED_UNVERIFIED") or 0)
    verified_publications = int(passive_publication.get("verified_bound_artifact_publications") or 0)
    schedules = [x for x in automation.get("schedules") or [] if str(x.get("name") or "").startswith("VACATION:")]
    jobs = automation.get("jobs") or []
    recent = jobs[:30]
    missions = state.get("missions") or []
    waiting_external = [m for m in missions if str(m.get("status") or "") in {"AWAITING_ACTION_APPROVAL", "ACTION_REVIEW"}]
    waiting_review = [m for m in missions if str(m.get("status") or "") == "AWAITING_APPROVAL"]
    failed = [m for m in missions if str(m.get("status") or "") == "FAILED"][:12]
    def esc(v): return html.escape(str(v or ""))
    schedule_rows = "".join(
        f"<tr><td>{esc(s.get('name'))}</td><td>{esc(s.get('priority'))}</td><td>{esc(s.get('runs_count'))}/{esc(s.get('max_runs'))}</td><td>{esc(s.get('next_run_at'))}</td><td>{'ON' if s.get('enabled') else 'OFF'}</td></tr>"
        for s in schedules
    )
    job_rows = "".join(
        f"<tr><td>{esc(j.get('pack_id'))}</td><td>{esc(j.get('priority'))}</td><td>{esc(j.get('state'))}</td><td>{esc((j.get('error') or '')[:120])}</td></tr>"
        for j in recent
    )
    fail_rows = "".join(
        f"<li><b>{esc((m.get('title') or '')[:100])}</b> — {esc((m.get('error') or '')[:250])}</li>" for m in failed
    ) or "<li>None</li>"
    body = f"""<!doctype html><html><head><meta charset="utf-8"><meta http-equiv="refresh" content="60">
<title>ULTRON Vacation Mode</title><style>
body{{font:14px system-ui;background:#07100a;color:#d9ffe1;margin:0}}main{{max-width:1150px;margin:auto;padding:28px}}
h1,h2{{color:#7dff9b}}.cards{{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:10px}}
.card{{border:1px solid #164c26;background:#0b1b10;border-radius:10px;padding:14px}}.num{{font-size:25px;font-weight:800}}
table{{width:100%;border-collapse:collapse;background:#0b1b10}}th,td{{border:1px solid #164c26;padding:8px;text-align:left;vertical-align:top}}
small,.muted{{color:#82a889}}.warn{{color:#ffd36b}}.bad{{color:#ff8f8f}}
</style></head><body><main>
<h1>ULTRON // VACATION MODE</h1>
<p class="muted">Last heartbeat: {esc(marker.get('heartbeat_at'))} · Scheduled end: {esc(marker.get('end_at'))}</p>
<div class="cards">
<div class="card"><div class="num">{sum(int(v or 0) for v in counts.values())}</div>Tracked jobs</div>
<div class="card"><div class="num">{esc(counts.get('RUNNING',0))}</div>Running</div>
<div class="card"><div class="num">{esc(counts.get('QUEUED',0))}</div>Queued</div>
<div class="card"><div class="num">{esc(counts.get('WAITING_HUMAN',0))}</div>Waiting human</div>
<div class="card"><div class="num">{esc(marker.get('autoapproved_count',0))}</div>Local auto-approved</div>
<div class="card"><div class="num">{provider_live}</div>Provider-live listings<br><small>artifact identity unverified</small></div>
<div class="card"><div class="num">{verified_publications}</div>Hash-bound publications<br><small>strongest publication proof</small></div>
<div class="card"><div class="num">${float(cash_summary.get('payment_reported_total') or 0):.2f}</div>Recorded paid total<br><small>not payout/bank arrival</small></div>
<div class="card"><div class="num">{len(waiting_external)}</div><span class="warn">External gates locked</span></div>
</div>
<h2>Vacation schedules</h2><table><tr><th>Schedule</th><th>Priority</th><th>Runs</th><th>Next</th><th>State</th></tr>{schedule_rows}</table>
<h2>Recent jobs</h2><table><tr><th>Pack</th><th>Priority</th><th>State</th><th>Error</th></tr>{job_rows}</table>
<h2>Human gates</h2><p>{len(waiting_review)} local review gate(s) not eligible for safe auto-approval; {len(waiting_external)} external action gate(s). External gates are never auto-approved.</p>
<h2>Recent failures</h2><ul class="bad">{fail_rows}</ul>
<p class="muted">Truth boundary: local builds, drafts, buyer research, and packaged artifacts are not sales. No application, publication, payment, payout, or bank arrival is claimed without an observed receipt.</p>
</main></body></html>"""
    path = root / STATUS_REL
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body, encoding="utf-8")


def install_watchdog_task(root: Path):
    if os.name != "nt":
        return {"installed": False, "reason": "not_windows"}
    script = root / "ULTRON_VACATION_MODE_WINDOWS.py"
    if not script.is_file():
        return {"installed": False, "reason": "watchdog_script_missing"}
    launcher = Path(sys.executable).with_name("pythonw.exe")
    if not launcher.is_file():
        launcher = Path(sys.executable)

    escaped_launcher = str(launcher).replace("'", "''")
    escaped_script = str(script).replace("'", "''")
    ps = (
        "$ErrorActionPreference='Stop';"
        f"$name='{WATCHDOG_TASK_NAME}';"
        f"$launcher='{escaped_launcher}';"
        f"$script='{escaped_script}';"
        "$action=New-ScheduledTaskAction -Execute $launcher -Argument ('""'+$script+'"" --daemon');"
        "$triggers=@("
        "(New-ScheduledTaskTrigger -AtLogOn),"
        "(New-ScheduledTaskTrigger -Once -At ((Get-Date).AddMinutes(1)) "
        "-RepetitionInterval (New-TimeSpan -Minutes 5) "
        "-RepetitionDuration (New-TimeSpan -Days 3650))"
        ");"
        "$settings=New-ScheduledTaskSettingsSet -StartWhenAvailable -WakeToRun "
        "-AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -MultipleInstances IgnoreNew;"
        "Register-ScheduledTask -TaskName $name -Action $action -Trigger $triggers -Settings $settings -Force | Out-Null"
    )
    try:
        proc = subprocess.run(
            [
                "powershell.exe", "-NoLogo", "-NoProfile", "-NonInteractive", "-WindowStyle", "Hidden", "-ExecutionPolicy", "Bypass",
                "-Command", ps,
            ],
            capture_output=True,
            text=True,
            timeout=35,
        )
        if proc.returncode == 0:
            return {
                "installed": True,
                "mode": "hidden_pythonw_logon_5m",
                "returncode": 0,
                "stdout": (proc.stdout or "")[-1000:],
                "stderr": (proc.stderr or "")[-1000:],
            }
    except Exception:
        proc = None

    task_run = f'"{launcher}" "{script}" --daemon'
    command = [
        "schtasks.exe", "/Create", "/F",
        "/SC", "MINUTE", "/MO", "5",
        "/TN", WATCHDOG_TASK_NAME,
        "/TR", task_run,
    ]
    fallback = subprocess.run(command, capture_output=True, text=True, timeout=30)
    return {
        "installed": fallback.returncode == 0,
        "mode": "hidden_pythonw_five_minute_fallback",
        "returncode": fallback.returncode,
        "stdout": (fallback.stdout or "")[-1000:],
        "stderr": (fallback.stderr or "")[-1000:],
    }


def remove_watchdog_task():
    if os.name != "nt":
        return
    try:
        subprocess.run(
            ["schtasks.exe", "/Delete", "/F", "/TN", WATCHDOG_TASK_NAME],
            capture_output=True, text=True, timeout=20,
        )
    except Exception:
        pass


def install_remote_bridge_task(root: Path):
    if os.name != "nt":
        return {"installed": False, "reason": "not_windows"}
    script = root / "ULTRON_REMOTE_BRIDGE_WATCHDOG_WINDOWS.ps1"
    if not script.is_file():
        return {"installed": False, "reason": "remote_bridge_script_missing"}
    proc = subprocess.run(
        [
            "powershell.exe", "-NoLogo", "-NoProfile", "-ExecutionPolicy", "Bypass",
            "-File", str(script), "-Install",
        ],
        capture_output=True, text=True, timeout=45,
    )
    return {
        "installed": proc.returncode == 0,
        "returncode": proc.returncode,
        "stdout": (proc.stdout or "")[-1500:],
        "stderr": (proc.stderr or "")[-1500:],
    }


def install_github_remote_control_task(root: Path):
    if os.name != "nt":
        return {"installed": False, "reason": "not_windows"}
    script = root / "ULTRON_GITHUB_REMOTE_CONTROL_INSTALL_WINDOWS.ps1"
    if not script.is_file():
        return {"installed": False, "reason": "github_remote_control_installer_missing"}
    proc = subprocess.run(
        [
            "powershell.exe", "-NoLogo", "-NoProfile", "-ExecutionPolicy", "Bypass",
            "-File", str(script),
        ],
        capture_output=True,
        text=True,
        timeout=45,
    )
    return {
        "installed": proc.returncode == 0,
        "returncode": proc.returncode,
        "stdout": (proc.stdout or "")[-1500:],
        "stderr": (proc.stderr or "")[-1500:],
    }


def remove_remote_bridge_task(root: Path):
    if os.name != "nt":
        return
    script = root / "ULTRON_REMOTE_BRIDGE_WATCHDOG_WINDOWS.ps1"
    if not script.is_file():
        return
    try:
        subprocess.run(
            [
                "powershell.exe", "-NoLogo", "-NoProfile", "-ExecutionPolicy", "Bypass",
                "-File", str(script), "-Remove",
            ],
            capture_output=True, text=True, timeout=30,
        )
    except Exception:
        pass


def pause_marker_schedules(root: Path, marker: dict):
    try:
        start_runtime(root)
        api_token = token()
    except Exception:
        return
    for sid in marker.get("schedule_ids") or []:
        try:
            request_json(f"/api/automation/{sid}/pause", token=api_token, method="POST", payload={})
        except Exception:
            pass


def cancel_stale_scout_jobs(api_token: str, automation: dict, root: Path):
    """Prevent one wedged local scout from blocking every later hourly fire.

    The scout is read-only/local until human approval, so cancelling an obviously stale
    STARTING/RUNNING/PAUSED scout is safer than leaving SKIP_IF_OPEN blocked indefinitely.
    External-action jobs are not handled here.
    """
    now = datetime.now(timezone.utc)
    cancelled = []
    for job in automation.get("jobs") or []:
        if str(job.get("pack_id") or "") != "active_cash_buyer_scout":
            continue
        state = str(job.get("state") or "").upper()
        if state not in {"STARTING", "RUNNING", "PAUSED"}:
            continue
        stamp = parse_dt(job.get("started_at") or job.get("updated_at") or job.get("created_at"))
        if not stamp:
            continue
        age_minutes = (now - stamp).total_seconds() / 60.0
        limit = 50.0 if state in {"STARTING", "RUNNING"} else 15.0
        if age_minutes < limit:
            continue
        try:
            request_json(f"/api/automation/{job.get('id')}/cancel", token=api_token, method="POST", payload={})
            cancelled.append(str(job.get("id") or ""))
            log(root, f"Cancelled stale zero-upfront scout {str(job.get('id') or '')[:8]} ({state}, {age_minutes:.1f}m) so hourly schedule can recover")
        except Exception as exc:
            log(root, f"Failed to cancel stale zero-upfront scout {str(job.get('id') or '')[:8]}: {exc}")
    return cancelled


def cancel_blocked_vacation_jobs(api_token: str, automation: dict, root: Path):
    """Keep Life-Science Vacation Mode from being starved by legacy money/passive/local packs."""
    cancelled = []
    for job in automation.get("jobs") or []:
        pack_id = str(job.get("pack_id") or "")
        state = str(job.get("state") or "").upper()
        if pack_id not in LIFE_SCIENCE_VACATION_BLOCKED_PACKS:
            continue
        job_id = str(job.get("id") or "")
        if not job_id or job_id in BLOCKED_CANCEL_TERMINAL:
            continue
        if state not in {"QUEUED", "STARTING", "RUNNING", "WAITING_HUMAN", "PAUSED"}:
            continue
        try:
            request_json(f"/api/automation/{job_id}/cancel", token=api_token, method="POST", payload={})
            cancelled.append(job_id)
            log(root, f"Cancelled blocked non-life-science Vacation job {job_id[:8]} ({pack_id}/{state})")
        except urllib.error.HTTPError as exc:
            if exc.code == 409:
                # Protected passive work deliberately requires force=true. Vacation Mode
                # must not force-cancel it, and retrying the same safe refusal forever is
                # pointless. Treat this cancellation attempt as terminal for this daemon.
                BLOCKED_CANCEL_TERMINAL.add(job_id)
                log(root, f"Protected Vacation job {job_id[:8]} ({pack_id}/{state}) refused cancellation with HTTP 409; preserving it and suppressing repeat attempts")
            else:
                log(root, f"Failed to cancel blocked Vacation job {job_id[:8]} ({pack_id}): HTTP {exc.code}")
        except Exception as exc:
            log(root, f"Failed to cancel blocked Vacation job {job_id[:8]} ({pack_id}): {exc}")
    return cancelled


def daemon(root: Path):
    if monetization_mode_active(root):
        marker = read_marker(root)
        if marker.get("active"):
            marker["active"] = False
            marker["ended_at"] = utcnow()
            marker["end_reason"] = "monetization_mode_active"
            write_marker(root, marker)
        remove_watchdog_task()
        log(root, "Vacation watchdog refused to run because Monetization Mode is active")
        return 0
    marker = read_marker(root)
    if not marker.get("active"):
        return 0
    own_pid = os.getpid()
    prior_pid = int(marker.get("daemon_pid") or 0)
    heartbeat = parse_dt(marker.get("heartbeat_at"))
    if prior_pid and prior_pid != own_pid and heartbeat and (datetime.now(timezone.utc) - heartbeat) < timedelta(minutes=2) and pid_is_alive(prior_pid):
        return 0
    marker["daemon_pid"] = own_pid
    marker["daemon_started_at"] = utcnow()
    write_marker(root, marker)
    prevent_sleep(True)
    log(root, "Vacation watchdog started; Windows sleep suppression active while watchdog runs")
    try:
        while True:
            marker = read_marker(root)
            if monetization_mode_active(root):
                pause_marker_schedules(root, marker)
                marker["active"] = False
                marker["ended_at"] = utcnow()
                marker["end_reason"] = "monetization_mode_active"
                write_marker(root, marker)
                remove_watchdog_task()
                log(root, "Vacation watchdog stopped because Monetization Mode became active")
                break
            if not marker.get("active"):
                break
            end = parse_dt(marker.get("end_at"))
            if end and datetime.now(timezone.utc) >= end:
                pause_marker_schedules(root, marker)
                marker["active"] = False
                marker["ended_at"] = utcnow()
                marker["end_reason"] = "seven_day_window_complete"
                write_marker(root, marker)
                remove_watchdog_task()
                log(root, "Vacation Mode seven-day window completed; schedules paused; vacation watchdog removed; remote bridge watchdog retained")
                break
            try:
                if not health_ok():
                    if runtime_listener_alive():
                        # A busy Ollama/agent step can delay HTTP responses while the
                        # host process and listener are still healthy. Preserve the
                        # running mission instead of turning a slow probe into a crash.
                        log(root, "Runtime HTTP health probe missed, but port 8765 listener is alive; preserving active agents and deferring restart")
                    else:
                        log(root, "Runtime listener is absent; restarting ULTRON")
                        start_runtime(root)
                api_token = token()
                state = request_json("/api/state", token=api_token, timeout=15)
                automation = request_json("/api/automation", token=api_token, timeout=15)
                stale_cancelled = cancel_stale_scout_jobs(api_token, automation, root)
                blocked_cancelled = cancel_blocked_vacation_jobs(api_token, automation, root)
                if stale_cancelled or blocked_cancelled:
                    automation = request_json("/api/automation", token=api_token, timeout=15)
                    state = request_json("/api/state", token=api_token, timeout=15)
                active_cash = request_json("/api/active-cash", token=api_token, timeout=15)
                passive_publication = request_json("/api/passive-publication", token=api_token, timeout=15)
                marker["heartbeat_at"] = utcnow()
                marker["runtime_healthy"] = True
                marker["last_error"] = ""
                autoapprove_local(api_token, state, marker, root)
                render_status(root, marker, automation, state, active_cash, passive_publication)
                write_marker(root, marker)
            except Exception as exc:
                marker["heartbeat_at"] = utcnow()
                marker["runtime_healthy"] = False
                marker["last_error"] = str(exc)[:800]
                write_marker(root, marker)
                log(root, f"Vacation watchdog iteration error: {exc}")
            time.sleep(45)
    finally:
        prevent_sleep(False)
        log(root, "Vacation watchdog stopped; Windows sleep suppression released")
    return 0


def start(root: Path):
    if monetization_mode_active(root):
        existing = read_marker(root)
        if existing.get("active"):
            try:
                api_token = token()
                pause_marker_schedules(root, existing)
            except Exception:
                pass
            existing["active"] = False
            existing["ended_at"] = utcnow()
            existing["end_reason"] = "monetization_mode_active"
            write_marker(root, existing)
        remove_watchdog_task()
        print("[LOCKED] Monetization Mode is active; Vacation Mode will not start buyer scouting or recurring research.")
        return 0
    existing = read_marker(root)
    hb = parse_dt(existing.get("heartbeat_at"))
    end = parse_dt(existing.get("end_at"))
    if existing.get("active") and hb and end and datetime.now(timezone.utc) < end and (datetime.now(timezone.utc)-hb) < timedelta(minutes=3):
        print("[OK] Vacation Mode is already active.")
        bridge_result = install_remote_bridge_task(root)
        github_fallback = install_github_remote_control_task(root)
        print("Remote phone bridge watchdog:", "ON" if bridge_result.get("installed") else "WARNING - bridge watchdog unavailable")
        print("GitHub fallback control:", "ON" if github_fallback.get("installed") else "WARNING - GitHub fallback task unavailable")
        print("Status:", root / STATUS_REL)
        return 0

    print("[1/8] Starting/checking vacation-ready ULTRON...")
    start_runtime(root)
    health = live_runtime_health()
    if not live_runtime_ok():
        raise RuntimeError(f"Vacation Mode refuses to arm on non-live runtime: {health}")

    print("[2/8] Verifying bounded public-web research...")
    research_smoke = public_research_smoke(root)
    print(
        "      live runtime:",
        f"{health.get('mode')} / {health.get('model')} / web={health.get('live_research')}",
    )
    print(
        "      research smoke:",
        f"{research_smoke.get('source')} / {research_smoke.get('result_count')} result(s)",
    )
    api_token = token()

    print("[3/8] Pausing any prior Vacation schedules...")
    pause_prior_vacation_schedules(api_token)

    started = datetime.now(timezone.utc)
    end_at = started + timedelta(days=DAYS)

    print("[4/8] Queuing initial cash/passive work...")
    initial_jobs = [
        enqueue_if_idle(api_token, "active_cash_buyer_scout", BUYER_PARAMS, 100),
    ]
    for row in initial_jobs:
        if row.get("vacation_reused_existing"):
            log(root, f"Vacation Mode reused open {row.get('pack_id')} job {str(row.get('id') or '')[:8]} instead of duplicating it")

    print("[5/8] Creating seven-day recurring schedules...")
    schedules = [
        add_schedule(api_token, name="VACATION: Zero-Upfront Free Application Scout Hourly", pack_id="active_cash_buyer_scout", params=BUYER_PARAMS, interval_minutes=60, max_runs=168, priority=100),
    ]

    marker = {
        "version": 1,
        "active": True,
        "started_at": started.isoformat(),
        "end_at": end_at.isoformat(),
        "heartbeat_at": utcnow(),
        "schedule_ids": [str(x.get("id") or "") for x in schedules],
        "initial_job_ids": [str(x.get("id") or "") for x in initial_jobs],
        "autoapprove_policy": "QA-PASS local-only allowlist; external action approvals forbidden",
        "autoapproved_missions": [],
        "autoapproved_count": 0,
        "runtime_healthy": True,
        "runtime_health": health,
        "research_smoke": research_smoke,
    }
    write_marker(root, marker)

    print("[6/8] Writing initial Vacation status...")
    state = request_json("/api/state", token=api_token)
    automation = request_json("/api/automation", token=api_token)
    active_cash = request_json("/api/active-cash", token=api_token)
    passive_publication = request_json("/api/passive-publication", token=api_token)
    render_status(root, marker, automation, state, active_cash, passive_publication)

    print("[7/8] Starting detached keep-awake/recovery watchdog...")
    creationflags = 0
    if os.name == "nt":
        creationflags = (
            getattr(subprocess, "DETACHED_PROCESS", 0)
            | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
            | getattr(subprocess, "CREATE_NO_WINDOW", 0)
        )
    proc = subprocess.Popen(
        [sys.executable, str(Path(__file__).resolve()), "--daemon"],
        cwd=str(root),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=creationflags,
        close_fds=True,
    )
    marker["daemon_pid"] = int(proc.pid)
    task_result = install_watchdog_task(root)
    bridge_result = install_remote_bridge_task(root)
    github_fallback = install_github_remote_control_task(root)
    marker["watchdog_task"] = task_result
    marker["remote_bridge_task"] = bridge_result
    marker["github_remote_control_task"] = github_fallback
    write_marker(root, marker)

    print("[8/8] Vacation Mode armed.")
    print()
    print("Zero-Upfront Free Application Scout: hourly // priority 100 // overlap skipped // up to 12 found + 6 prepared")
    print("Local-only QA-passed review gates: AUTO-CONTINUE")
    print("External send/publish/account/spend/payment gates: LOCKED")
    print("Watchdog scheduled-task backup:", "ON" if task_result.get("installed") else "WARNING - task creation failed")
    print("Remote phone bridge watchdog:", "ON" if bridge_result.get("installed") else "WARNING - bridge watchdog unavailable")
    print("Automatic stop:", end_at.astimezone().isoformat())
    print("Status page:", root / STATUS_REL)
    return 0


def stop(root: Path):
    marker = read_marker(root)
    daemon_pid = 0
    if marker:
        try:
            daemon_pid = int(marker.get("daemon_pid") or 0)
        except Exception:
            daemon_pid = 0
        pause_marker_schedules(root, marker)
        marker["active"] = False
        marker["ended_at"] = utcnow()
        marker["end_reason"] = "operator_stop"
        write_marker(root, marker)
    remove_watchdog_task()
    # A fast stop -> start used to race the old daemon's polling loop and briefly create
    # duplicate watchdogs. Give it a bounded graceful window, then terminate only the
    # recorded old daemon tree if it is still alive.
    if daemon_pid and daemon_pid != os.getpid():
        for _ in range(15):
            if not pid_is_alive(daemon_pid):
                break
            time.sleep(0.2)
        if pid_is_alive(daemon_pid) and os.name == "nt":
            try:
                subprocess.run(
                    ["taskkill.exe", "/PID", str(daemon_pid), "/T", "/F"],
                    capture_output=True, text=True, timeout=10,
                )
            except Exception:
                pass
        if marker:
            marker["daemon_pid"] = 0
            write_marker(root, marker)
    print("[OK] Vacation Mode stopped; Vacation schedules paused; vacation watchdog removed; remote bridge watchdog retained.")
    return 0


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--daemon", action="store_true")
    parser.add_argument("--stop", action="store_true")
    args = parser.parse_args()
    root = Path(__file__).resolve().parent
    if args.daemon:
        return daemon(root)
    if args.stop:
        return stop(root)
    return start(root)


if __name__ == "__main__":
    try:
        raise SystemExit(main())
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