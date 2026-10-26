from __future__ import annotations

import argparse
import json
import os
import runpy
import shlex
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

def _runtime_base():
    port = os.environ.get('ULTRON_PORT', '8765')
    if not port.isascii() or not port.isdecimal() or len(port) > 5 or not 1 <= int(port) <= 65535:
        raise RuntimeError('Invalid ULTRON_PORT: expected a loopback runtime port between 1 and 65535')
    return 'http://127.0.0.1:' + str(int(port))


BASE = _runtime_base()
ROOT = Path(__file__).resolve().parent
HISTORY = ROOT / "data" / "chat_command_history.jsonl"
OBSERVATION_ACTIONS = frozenset({"status", "approvals", "logs", "applications", "application_followthrough"})
MUTATION_ACTIONS = frozenset({"buyer_scout", "money_scout", "passive", "commander", "vacation_start", "vacation_stop"})

BUYER_PARAMS = {
    "query": (
        "LIFE-SCIENCE ONLY: find current public evidence for biotech, pharmaceutical, CRO, PBM, payer, "
        "specialty-pharmacy, GPO, health-system, and life-science-services organizations that may need "
        "market-access, pricing/contracting, commercial operations, rebate/chargeback/gross-to-net, "
        "pharmacy/payer strategy, clinical-development support, vendor research, or B2B research. "
        "Identify Director, Senior Director, VP, SVP, Head, or C-suite decision-makers. Require a source-backed "
        "company trigger/need signal plus public professional evidence for the person's role. Prefer signals from "
        "the last 90 days. Exclude Etsy, Price Marketing local prospecting, Upwork, Fiverr, generic freelance "
        "marketplaces, and generic job-board hunting. Prepare source-backed dossiers and personalized outreach drafts."
    ),
    "buyer_types": "biotech, pharma, CROs, PBMs, payers, specialty pharmacies, GPOs, health systems, life-science service providers",
    "quantity": "30",
    "auto_prepare_count": "15",
}

MONEY_PARAMS = {
    "goal": "Life-science B2B revenue only: identify organizations and decision-makers with evidence-backed needs that fit research, prospect intelligence, market-access/commercial support, or related knowledge-work deliverables",
    "assets": "ULTRON research/production, source-backed prospect dossiers, personalized outreach drafts, approved email workflow, live Stripe only after a legitimate buyer agrees",
    "budget": "$0 upfront preferred; never spend without explicit operator approval",
    "horizon": "Current opportunities and near-term commercial triggers; exclude Etsy, Price Marketing, Upwork, Fiverr, and generic freelance marketplaces",
}

PASSIVE_PARAMS = {
    "goal": "Life-science authority and prospecting support only: create reusable research briefs, account-intelligence assets, or educational content that strengthens the life-science B2B pipeline",
    "audience_hint": "Biotech, pharma, CRO, payer/PBM, specialty-pharmacy, GPO, health-system, and life-science-services decision-makers",
    "product_constraints": "No Etsy, no generic digital-product marketplace work, no Price Marketing local-business work, no Upwork/Fiverr prospecting",
    "distribution_constraints": "Keep outputs local or draft-only unless the operator explicitly approves an external publish/send action",
}


def utcnow():
    return datetime.now(timezone.utc).isoformat()


def record(command: str, result: dict):
    HISTORY.parent.mkdir(parents=True, exist_ok=True)
    row = {"created_at": utcnow(), "command": command, "result": result}
    with HISTORY.open("a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def request_json(path: str, *, token: str = "", method: str = "GET", payload=None,
                 timeout: int = 30, max_bytes=None, follow_redirects=True):
    headers = {"Accept": "application/json"}
    if token:
        headers["X-ULTRON-Token"] = token
    data = None
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(BASE + path, data=data, headers=headers, method=method)
    open_request = (urllib.request.urlopen if follow_redirects else
                    urllib.request.build_opener(_NoRedirect()).open)
    with open_request(req, timeout=timeout) as resp:
        raw = resp.read() if max_bytes is None else resp.read(max_bytes + 1)
        if max_bytes is not None and len(raw) > max_bytes:
            raise RuntimeError("Health response exceeds its bounded size")
        return json.loads(raw.decode("utf-8") or "{}")


def health_ok():
    try:
        payload = request_json("/api/health", timeout=3, max_bytes=16384, follow_redirects=False)
        return isinstance(payload, dict) and payload.get("ok") is True
    except Exception:
        return False


def start_runtime():
    if health_ok():
        return
    model = os.environ.get('OLLAMA_MODEL', '')
    if not model:
        raise RuntimeError('Background startup requires an explicit existing local OLLAMA_MODEL; no launcher was run')
    # Load by trusted source path so isolated (-I) terminal execution does not
    # require adding the checkout to global import paths. Observation commands
    # never load this helper or acquire a startup lock.
    guard_class = runpy.run_path(str(ROOT / 'tools/runtime_autostart.py'),
                                run_name='_ultron_background_startup')['RuntimeGuard']
    guard = guard_class(ROOT, model)
    try:
        state = guard.tick()
        if state != 'RUNTIME_START_REQUESTED':
            raise RuntimeError('Background startup held: ' + state + '; existing work was preserved')
        deadline = time.monotonic() + 75
        while time.monotonic() < deadline:
            if health_ok():
                return
            if guard.child.poll() is not None:
                raise RuntimeError('Background runtime exited before health was verified; inspect data/runtime_autostart.child.log')
            time.sleep(1.5)
        raise RuntimeError('Background startup health was not verified; any live runtime was preserved. Inspect data/runtime_autostart.child.log')
    finally:
        # The runtime-only guard reaps exited children and never kills a live
        # one. No legacy BAT/browser/sidecar/installer is invoked, even when old
        # ULTRON_OPEN_BROWSER or ULTRON_FORCE_RESTART environment flags are set.
        guard.close()


def token():
    value = str(request_json("/api/bootstrap", timeout=8).get("token") or "")
    if not value:
        raise RuntimeError("ULTRON bootstrap returned no token")
    return value


def parse_command(raw: str):
    text = str(raw or "").strip()
    if not text:
        return {"action": "help"}
    low = text.lower()

    if low in {"help", "commands", "?"}:
        return {"action": "help"}
    if low == "health":
        return {"action": "health"}
    if low in {"status", "check", "check ultron"}:
        return {"action": "status"}
    if low in {"approvals", "what needs me", "needs me", "human gates", "gates"}:
        return {"action": "approvals"}
    if low in {"logs", "log", "recent logs"}:
        return {"action": "logs"}
    if low in {"applications", "application queue", "job applications", "applied jobs"}:
        return {"action": "applications"}
    if low in {"followthrough", "application followups", "follow-ups", "follow ups", "next applications"}:
        return {"action": "application_followthrough"}
    if low in {"buyer scout", "scout buyers", "buyers", "cash scout", "money scout", "scout money", "money", "passive", "passive factory", "build products"}:
        return {"action": "buyer_scout"}
    if low in {"vacation on", "vacation start", "start vacation", "vacation mode", "overnight on", "overnight start", "start overnight", "overnight"}:
        return {"action": "vacation_start"}
    if low in {"vacation off", "vacation stop", "stop vacation", "overnight off", "overnight stop", "stop overnight"}:
        return {"action": "vacation_stop"}
    if low in {"vacation status", "status vacation", "overnight status", "status overnight"}:
        return {"action": "vacation_status"}
    if low in {"start", "start ultron", "wake ultron"}:
        return {"action": "start"}
    for prefix in ("commander ", "run "):
        if low.startswith(prefix):
            prompt = text[len(prefix):].strip()
            if not prompt:
                raise ValueError("Commander prompt is empty")
            return {"action": "commander", "prompt": prompt}
    raise ValueError(
        "Unsupported remote command. Use help, status, approvals, logs, buyer scout, money scout, passive, "
        "vacation on/off/status, start, or commander <prompt>."
    )


def compact_job(job):
    return {
        "id": job.get("id"),
        "pack_id": job.get("pack_id"),
        "state": job.get("state"),
        "priority": job.get("priority"),
        "error": (job.get("error") or "")[:240],
    }


def execute(parsed: dict):
    action = parsed["action"]

    if action == "help":
        return {
            "ok": True,
            "commands": [
                "status",
                "health (health endpoint only; never starts ULTRON)",
                "approvals",
                "applications / application queue",
                "followthrough / application followups",
                "logs",
                "buyer scout / money / passive (all route to life-science prospecting)",
                "vacation on / overnight on",
                "vacation off / overnight off",
                "vacation status / overnight status",
                "start",
                "commander <your instruction>",
            ],
            "safety": "No arbitrary shell execution. External sends/publishing/spend/payment/account actions remain gated.",
        }

    if action == "start":
        start_runtime()
        return {"ok": health_ok(), "runtime": "healthy" if health_ok() else "unhealthy"}

    if action == "health":
        healthy = health_ok()
        return {"ok": healthy, "runtime_healthy": healthy,
                "runtime": "healthy" if healthy else "unreachable_or_unhealthy",
                "runtime_started": False, "observation_only": True}

    if action == "vacation_status":
        marker = ROOT / "data" / "vacation_mode.json"
        payload = {}
        if marker.is_file():
            try:
                payload = json.loads(marker.read_text(encoding="utf-8"))
            except Exception as exc:
                payload = {"read_error": str(exc)}
        return {"ok": True, "vacation": payload, "runtime_healthy": health_ok(),
                "runtime_started": False, "marker_is_live_runtime_proof": False}

    if action in OBSERVATION_ACTIONS:
        if not health_ok():
            return {"ok": False, "runtime": "unreachable_or_unhealthy", "runtime_healthy": False,
                    "runtime_started": False,
                    "error": "Existing runtime health could not be verified; no startup was attempted."}
    elif action in MUTATION_ACTIONS:
        start_runtime()
    else:
        raise ValueError("Unsupported action")
    api_token = token()

    if action == "status":
        state = request_json("/api/state", token=api_token)
        auto = request_json("/api/automation", token=api_token)
        supervisor = request_json("/api/agent-supervisor", token=api_token)
        applications = request_json("/api/application-conversion", token=api_token)
        followthrough = request_json("/api/application-followthrough", token=api_token)
        active = request_json("/api/active-cash", token=api_token)
        passive = request_json("/api/passive-launch", token=api_token)
        operator = request_json("/api/operator-queue", token=api_token)
        marker = ROOT / "data" / "vacation_mode.json"
        vacation = {}
        if marker.is_file():
            try:
                vacation = json.loads(marker.read_text(encoding="utf-8"))
            except Exception as exc:
                vacation = {"read_error": str(exc)}
        return {
            "ok": True,
            "runtime_healthy": health_ok(),
            "automation_counts": auto.get("counts") or {},
            "application_conversion": {
                "summary": applications.get("summary") or {},
                "next_review": (applications.get("review_queue") or [])[:3],
            },
            "application_followthrough": {
                "summary": followthrough.get("summary") or {},
                "next_action": followthrough.get("next_action"),
                "tasks": (followthrough.get("tasks") or [])[:5],
            },
            "recent_jobs": [compact_job(x) for x in (auto.get("jobs") or [])[:10]],
            "agent_supervisor": {
                "version": supervisor.get("version"),
                "active": supervisor.get("active"),
                "code_fingerprint": supervisor.get("code_fingerprint"),
                "next_action": supervisor.get("next_action"),
                "agent_health": supervisor.get("agent_health") or [],
                "pack_health": supervisor.get("pack_health") or [],
                "yield": supervisor.get("yield") or {},
                "active_quarantines": (supervisor.get("active_quarantines") or [])[:5],
                "advisory_quarantine_count": len(supervisor.get("advisory_quarantine") or []),
                "recent_recoveries": (supervisor.get("recoveries") or [])[:5],
                "recent_supervisor_events": (supervisor.get("events") or [])[:8],
            },
            "mission_count": len(state.get("missions") or []),
            "active_cash_summary": active.get("summary") or {},
            "passive": {
                "state": passive.get("state"),
                "next_action": passive.get("next_action"),
                "operator_required": passive.get("operator_required"),
                "packages_ready": passive.get("packages_ready"),
                "progress": passive.get("progress") or {},
            },
            "operator_next_action": operator.get("next_operator_action"),
            "operator_task_count": len(operator.get("tasks") or []),
            "vacation": {
                "active": vacation.get("active"),
                "heartbeat_at": vacation.get("heartbeat_at"),
                "runtime_healthy": vacation.get("runtime_healthy"),
                "last_error": vacation.get("last_error"),
                "end_at": vacation.get("end_at"),
            },
        }

    if action == "approvals":
        auto = request_json("/api/automation", token=api_token)
        operator = request_json("/api/operator-queue", token=api_token)
        passive = request_json("/api/passive-launch", token=api_token)
        waiting = [
            compact_job(x) for x in (auto.get("jobs") or [])
            if str(x.get("state") or "") == "WAITING_HUMAN"
        ][:10]
        return {
            "ok": True,
            "operator_next_action": operator.get("next_operator_action"),
            "tasks": (operator.get("tasks") or [])[:10],
            "waiting_human_jobs": waiting,
            "passive_state": passive.get("state"),
            "passive_next_action": passive.get("next_action"),
            "passive_operator_required": passive.get("operator_required"),
            "safety": "This view reports gates only; it does not auto-approve external actions.",
        }

    if action == "logs":
        vac = ROOT / "data" / "vacation_mode.log"
        lines = []
        if vac.is_file():
            lines = vac.read_text(encoding="utf-8", errors="replace").splitlines()[-80:]
        auto = request_json("/api/automation", token=api_token)
        return {
            "ok": True,
            "vacation_log_tail": lines,
            "recent_jobs": [compact_job(x) for x in (auto.get("jobs") or [])[:15]],
        }

    if action == "applications":
        data = request_json("/api/application-conversion", token=api_token)
        return {"ok": True, **data}

    if action == "application_followthrough":
        data = request_json("/api/application-followthrough", token=api_token)
        return {"ok": True, **data}

    if action == "buyer_scout":
        job = request_json(
            "/api/automation/enqueue",
            token=api_token,
            method="POST",
            payload={"pack_id": "active_cash_buyer_scout", "params": BUYER_PARAMS, "inputs": [], "priority": 100},
            timeout=45,
        )
        return {"ok": True, "queued": compact_job(job)}

    if action == "money_scout":
        job = request_json(
            "/api/automation/enqueue",
            token=api_token,
            method="POST",
            payload={"pack_id": "money_opportunity_scout", "params": MONEY_PARAMS, "inputs": [], "priority": 92},
            timeout=45,
        )
        return {"ok": True, "queued": compact_job(job)}

    if action == "passive":
        job = request_json(
            "/api/automation/enqueue",
            token=api_token,
            method="POST",
            payload={"pack_id": "passive_income_factory", "params": PASSIVE_PARAMS, "inputs": [], "priority": 72},
            timeout=45,
        )
        return {"ok": True, "queued": compact_job(job)}

    if action == "commander":
        result = request_json(
            "/api/commander/run",
            token=api_token,
            method="POST",
            payload={"prompt": parsed["prompt"], "mode": "live_money"},
            timeout=60,
        )
        return {
            "ok": True,
            "summary": result.get("summary"),
            "jobs": [
                {
                    "job_id": x.get("job_id"),
                    "pack_id": x.get("pack_id"),
                    "pack_label": x.get("pack_label"),
                    "priority": x.get("priority"),
                }
                for x in (result.get("jobs") or [])
            ],
        }

    if action in {"vacation_start", "vacation_stop"}:
        if action == "vacation_start":
            script = ROOT / "ULTRON_VACATION_MODE_WINDOWS.py"
            proc = subprocess.run([sys.executable, str(script)], cwd=str(ROOT), capture_output=True, text=True, timeout=120)
            return {"ok": proc.returncode == 0, "returncode": proc.returncode, "output": (proc.stdout + "\n" + proc.stderr)[-5000:]}
        if action == "vacation_stop":
            script = ROOT / "ULTRON_VACATION_MODE_WINDOWS.py"
            proc = subprocess.run([sys.executable, str(script), "--stop"], cwd=str(ROOT), capture_output=True, text=True, timeout=60)
            return {"ok": proc.returncode == 0, "returncode": proc.returncode, "output": (proc.stdout + "\n" + proc.stderr)[-5000:]}

    raise ValueError("Unsupported action")


def main():
    parser = argparse.ArgumentParser(description="Safe remote-chat command surface for ULTRON")
    parser.add_argument("command", nargs="*", help="Remote command, e.g. status or commander find buyers tonight")
    parser.add_argument("--json", action="store_true", help="Emit compact JSON only")
    args = parser.parse_args()
    raw = " ".join(args.command).strip() or "help"
    try:
        parsed = parse_command(raw)
        result = execute(parsed)
        record(raw, result)
        print(json.dumps(result, indent=None if args.json else 2, ensure_ascii=False))
        return 0 if result.get("ok", False) else 1
    except urllib.error.HTTPError as exc:
        body = ""
        try:
            body = exc.read().decode("utf-8", "replace")
        except Exception:
            pass
        result = {"ok": False, "error": f"HTTP {exc.code}: {body or exc.reason}"}
    except Exception as exc:
        result = {"ok": False, "error": str(exc)}
    record(raw, result)
    print(json.dumps(result, indent=None if args.json else 2, ensure_ascii=False))
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
