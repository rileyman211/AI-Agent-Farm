from __future__ import annotations

import argparse
import ctypes
import html
import json
import os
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
STATUS_REL = Path("active_cash") / "VACATION_STATUS.html"
LOG_REL = Path("data") / "vacation_mode.log"
WATCHDOG_TASK_NAME = "ULTRON Vacation Watchdog"
SAFE_LOCAL_AUTO_APPROVE = {
    "active_cash_buyer_scout",
    "active_cash_microservice",
    "active_cash_white_label",
    "money_opportunity_scout",
    "passive_income_factory",
    "passive_distribution_prep",
    "content_affiliate_pilot",
}
BUYER_PARAMS = {
    "query": (
        "VACATION MODE: current public buyer requests, freelance/job posts, agency overflow/capacity requests, "
        "creator/consultant help requests, and online-business requests. Prefer the last 72 hours; normally reject "
        "anything older than 14 days unless still explicitly open. Require a real public professional application/contact "
        "path and a fast-turn digital deliverable ULTRON can fulfill: lead research/qualification, presentations/documents, "
        "copy/content, landing-page or sales copy, audits, simple promotional graphics, sales collateral, research packs, "
        "or similar knowledge work. Exclude Price Marketing and Etsy. Prepare every verified opportunity in this batch."
    ),
    "buyer_types": "job posters, small agencies, consultants, creators, online businesses, and current freelance buyers",
    "quantity": "8",
    "auto_prepare_count": "8",
}
MONEY_PARAMS = {
    "goal": "Find the strongest realistic zero/low-upfront paths to collected revenue while Vacation Mode runs; current buyer demand first, passive/direct digital second; exclude Price Marketing and Etsy",
    "assets": "ULTRON local research/production, current Active Cash queue, live Stripe payment links, direct digital product capability, passive product factory, content production",
    "budget": "$0 upfront preferred; never spend without explicit operator approval",
    "horizon": "Next 24 hours, refreshed daily during a seven-day unattended run",
}
PASSIVE_PARAMS = {
    "goal": "Build one evidence-backed reusable two-product catalog and traffic flywheel with a realistic path to repeat sales while the operator is away",
    "audience_hint": "Choose the strongest current evidence-backed buyer niche; avoid duplicating a prior catalog when a meaningfully better niche/problem is available",
    "product_constraints": "Digital-only, reusable, low support burden, no inventory, no paid ads required, differentiated from generic free AI output, exclude Price Marketing services and Etsy",
    "distribution_constraints": "No Etsy; do not use Price Marketing as storefront; $0 upfront preferred; prepare owned/direct or legitimate third-party distribution locally; account creation, terms, identity/tax/payment connection, spending, publishing, and charging remain externally gated",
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


def live_runtime_health() -> dict:
    try:
        return request_json("/api/health", timeout=4)
    except Exception:
        return {}


def live_runtime_ok() -> bool:
    health = live_runtime_health()
    model = str(health.get("model") or "").lower()
    return (
        bool(health.get("ok"))
        and str(health.get("mode") or "").lower() == "ollama"
        and str(health.get("provider_bridge") or "").lower() == "ollama"
        and bool(health.get("local_web_research"))
        and bool(health.get("live_research"))
        and (model == "qwen3:8b" or model.startswith("qwen3:8b"))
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

    # A healthy simulation/StarNet/stale runtime is not sufficient for unattended
    # money work. Stop only the local 8765 listener, then launch the explicit
    # direct-Ollama + public-web runtime with ExecutionPolicy Bypass.
    if os.name == "nt":
        try:
            probe = subprocess.run(
                [
                    "powershell.exe", "-NoLogo", "-NoProfile", "-ExecutionPolicy", "Bypass",
                    "-Command",
                    "Get-NetTCPConnection -LocalPort 8765 -State Listen -ErrorAction SilentlyContinue | "
                    "ForEach-Object { if ($_.OwningProcess -gt 0) { Stop-Process -Id $_.OwningProcess -Force -ErrorAction SilentlyContinue } }",
                ],
                cwd=str(root),
                capture_output=True,
                text=True,
                timeout=20,
            )
        except Exception:
            pass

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
                "query": "remote freelance lead research presentation content editing jobs",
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
        return json.loads(path.read_text(encoding="utf-8"))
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
    bat = root / "ULTRON_VACATION_WATCHDOG_WINDOWS.bat"
    if not bat.is_file():
        return {"installed": False, "reason": "watchdog_bat_missing"}

    escaped_bat = str(bat).replace("'", "''")
    ps = (
        "$ErrorActionPreference='Stop';"
        f"$name='{WATCHDOG_TASK_NAME}';"
        f"$bat='{escaped_bat}';"
        "$action=New-ScheduledTaskAction -Execute 'cmd.exe' -Argument ('/d /c ""'+$bat+'""');"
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
                "powershell.exe", "-NoLogo", "-NoProfile", "-ExecutionPolicy", "Bypass",
                "-Command", ps,
            ],
            capture_output=True,
            text=True,
            timeout=35,
        )
        if proc.returncode == 0:
            return {
                "installed": True,
                "mode": "wake_logon_5m",
                "returncode": 0,
                "stdout": (proc.stdout or "")[-1000:],
                "stderr": (proc.stderr or "")[-1000:],
            }
    except Exception as exc:
        proc = None

    command = [
        "schtasks.exe", "/Create", "/F",
        "/SC", "MINUTE", "/MO", "5",
        "/TN", WATCHDOG_TASK_NAME,
        "/TR", f'"{bat}"',
    ]
    fallback = subprocess.run(command, capture_output=True, text=True, timeout=30)
    return {
        "installed": fallback.returncode == 0,
        "mode": "five_minute_fallback",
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


def daemon(root: Path):
    marker = read_marker(root)
    if not marker.get("active"):
        return 0
    own_pid = os.getpid()
    prior_pid = int(marker.get("daemon_pid") or 0)
    heartbeat = parse_dt(marker.get("heartbeat_at"))
    if prior_pid and prior_pid != own_pid and heartbeat and (datetime.now(timezone.utc) - heartbeat) < timedelta(minutes=2):
        return 0
    marker["daemon_pid"] = own_pid
    marker["daemon_started_at"] = utcnow()
    write_marker(root, marker)
    prevent_sleep(True)
    log(root, "Vacation watchdog started; Windows sleep suppression active while watchdog runs")
    try:
        while True:
            marker = read_marker(root)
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
                    log(root, "Runtime health check failed; restarting ULTRON")
                    start_runtime(root)
                api_token = token()
                state = request_json("/api/state", token=api_token, timeout=15)
                automation = request_json("/api/automation", token=api_token, timeout=15)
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
        enqueue_if_idle(api_token, "money_opportunity_scout", MONEY_PARAMS, 92),
        enqueue_if_idle(api_token, "passive_income_factory", PASSIVE_PARAMS, 72),
    ]
    for row in initial_jobs:
        if row.get("vacation_reused_existing"):
            log(root, f"Vacation Mode reused open {row.get('pack_id')} job {str(row.get('id') or '')[:8]} instead of duplicating it")

    print("[5/8] Creating seven-day recurring schedules...")
    schedules = [
        add_schedule(api_token, name="VACATION: Buyer Scout 12h", pack_id="active_cash_buyer_scout", params=BUYER_PARAMS, interval_minutes=720, max_runs=14, priority=100),
        add_schedule(api_token, name="VACATION: Money Scout 24h", pack_id="money_opportunity_scout", params=MONEY_PARAMS, interval_minutes=1440, max_runs=7, priority=92),
        add_schedule(api_token, name="VACATION: Passive Factory 24h", pack_id="passive_income_factory", params=PASSIVE_PARAMS, interval_minutes=1440, max_runs=7, priority=72),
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
    print("Buyer Scout: every 12 hours // priority 100 // up to 8 found + 8 prepared")
    print("Money Scout: every 24 hours // priority 92")
    print("Passive Factory: every 24 hours // priority 72")
    print("Local-only QA-passed review gates: AUTO-CONTINUE")
    print("External send/publish/account/spend/payment gates: LOCKED")
    print("Watchdog scheduled-task backup:", "ON" if task_result.get("installed") else "WARNING - task creation failed")
    print("Remote phone bridge watchdog:", "ON" if bridge_result.get("installed") else "WARNING - bridge watchdog unavailable")
    print("Automatic stop:", end_at.astimezone().isoformat())
    print("Status page:", root / STATUS_REL)
    return 0


def stop(root: Path):
    marker = read_marker(root)
    if marker:
        pause_marker_schedules(root, marker)
        marker["active"] = False
        marker["ended_at"] = utcnow()
        marker["end_reason"] = "operator_stop"
        write_marker(root, marker)
    remove_watchdog_task()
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
