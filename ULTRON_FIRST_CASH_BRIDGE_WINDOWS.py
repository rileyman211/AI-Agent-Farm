from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
BASE = "http://127.0.0.1:8765"
PREFIX = "FIRST CASH BRIDGE:"
MARKER = ROOT / "data" / "first_cash_bridge.json"
MONETIZATION_MARKER = ROOT / "data" / "monetization_mode.json"
LOG = ROOT / "data" / "first_cash_bridge_runtime.log"
OPEN_STATES = {"QUEUED", "STARTING", "RUNNING", "WAITING_HUMAN", "PAUSED"}

ACTIVE_CASH_PARAMS = {
    "query": (
        "ZERO-UPFRONT DIRECT-EMPLOYER FALLBACK: find current free-to-apply roles like the Azul Marketing AI contractor opening. "
        "Search direct employer ATS/career pages first: Lever, Greenhouse, Ashby, SmartRecruiters, Workable, Jobvite, and employer-owned careers. "
        "Prioritize remote-US contractor, internship, fixed-term, AI-agent, workflow-automation, MCP/connectors, API/Python/JavaScript, marketing-AI, "
        "research/data, operations, QA, documentation, presentation, lead-research, and internal-tool roles where ULTRON can build a truthful proof package. "
        "Require a current open role and free application URL. HARD BLOCK Upwork/Connects, Fiverr, Etsy, paid marketplaces, application fees, deposits, "
        "subscriptions, paid training/software, Price Marketing acquisition, and scams until the operator explicitly unlocks paid marketplaces after cash is available. "
        "Rank by probability of hire/payment x compensation / human effort / time to response. Prepare tailored application/proof materials; external submit remains human-gated."
    ),
    "buyer_types": (
        "direct employers, startups, agencies hiring contractors, AI/automation teams, marketing-operations teams, research/data teams, "
        "life-science companies with direct career pages, and other organizations with a free direct ATS or employer application path"
    ),
    "quantity": "8",
    "auto_prepare_count": "5",
}

PRODUCT_PARAMS = {
    "goal": (
        "FIRST CASH BRIDGE 30%: build ONE narrow evidence-backed direct digital product/catalog for a real buyer problem with "
        "finished buyer-ready assets, entry product, premium/bundle path, landing-page copy, FAQs, delivery instructions, free "
        "distribution assets, and a tested purchase-to-delivery workflow"
    ),
    "audience_hint": (
        "Choose a narrow current source-backed buyer/problem with observable commercial intent; prefer overlap with validated "
        "cash-service research when useful; avoid generic AI-productivity, hobbyist, and broad consumer audiences"
    ),
    "product_constraints": (
        "Digital-only, reusable actual buyer files rather than outlines; low support burden; no inventory, paid ads, or paid "
        "software required before first sale; no fabricated demand, metrics, outcomes, testimonials, guarantees, savings claims, "
        "page counts, or provider-readiness claims"
    ),
    "distribution_constraints": (
        "Owned/direct landing page plus configured live Stripe and any already-approved PayPal payment links after required "
        "approval; $0 upfront and free distribution; no Etsy, Upwork dependency, paid marketplace, paid ads, or Price Marketing "
        "storefront; never invent checkout readiness, publication, sales, settlement, payout, or bank arrival"
    ),
}

CONTENT_PARAMS = {
    "topic": "Free buyer-intent content supporting the currently validated cash-service or direct-product problem",
    "audience": "The narrow source-backed buyer audience selected by the active-cash/direct-product lanes",
    "content_id": "FIRST-CASH-BRIDGE-10PCT",
    "cta_url": "",
    "evidence": (
        "FIRST CASH BRIDGE 10% cap until M6. Use only verified public evidence and configured/approved destinations. If no approved "
        "affiliate program or destination exists, prepare publish-ready drafts and the exact human gate. Never invent access, "
        "publication, traffic, clicks, commissions, sales, payout, or revenue."
    ),
}

SPECS = [
    {
        "name": f"{PREFIX} Active Cash 60% Hourly",
        "pack_id": "active_cash_buyer_scout",
        "params": ACTIVE_CASH_PARAMS,
        "interval_minutes": 60,
        "priority": 100,
    },
    {
        "name": f"{PREFIX} Direct Product 30% Every 2h",
        "pack_id": "passive_income_factory",
        "params": PRODUCT_PARAMS,
        "interval_minutes": 120,
        "priority": 85,
    },
    {
        "name": f"{PREFIX} Content Affiliate 10% Every 6h",
        "pack_id": "content_affiliate_pilot",
        "params": CONTENT_PARAMS,
        "interval_minutes": 360,
        "priority": 60,
    },
]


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
        return json.loads(resp.read().decode("utf-8") or "{}")


def health_ok() -> bool:
    try:
        h = request_json("/api/health", timeout=3)
        return bool(h.get("ok")) and str(h.get("mode") or "").lower() == "ollama" and bool(h.get("live_research"))
    except Exception:
        return False


def start_hidden_runtime():
    if health_ok():
        return
    env = dict(os.environ)
    env.update({
        "ULTRON_MODE": "ollama",
        "OLLAMA_MODEL": "qwen3:8b",
        "OLLAMA_URL": "http://127.0.0.1:11434/api/generate",
        "OLLAMA_TEMPERATURE": "0.1",
        "OLLAMA_NUM_CTX": "8192",
        "ULTRON_AUTOMATION_CONCURRENCY": "2",
        "ULTRON_COMMANDER_DETERMINISTIC": "1",
        "ULTRON_LOCAL_WEB_RESEARCH": "1",
        "ULTRON_WEB_TIMEOUT": "12",
        "ULTRON_WEB_MAX_BYTES": "750000",
        "ULTRON_HOST_TOOL_ROUNDS": "6",
    })
    LOG.parent.mkdir(parents=True, exist_ok=True)
    handle = LOG.open("a", encoding="utf-8")
    flags = 0
    if os.name == "nt":
        flags = (
            getattr(subprocess, "CREATE_NO_WINDOW", 0)
            | getattr(subprocess, "DETACHED_PROCESS", 0)
            | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        )
    subprocess.Popen(
        [sys.executable, str(ROOT / "runtime.py")],
        cwd=str(ROOT),
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=handle,
        stderr=subprocess.STDOUT,
        creationflags=flags,
        close_fds=True,
    )
    handle.close()
    for _ in range(30):
        if health_ok():
            return
        time.sleep(1)
    raise RuntimeError(f"ULTRON runtime did not become healthy; see {LOG}")


def get_token() -> str:
    value = str(request_json("/api/bootstrap", timeout=5).get("token") or "")
    if not value:
        raise RuntimeError("ULTRON bootstrap returned no API token")
    return value


def _local_user_env(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if value or os.name != "nt":
        return value
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Environment") as key:
            value, _ = winreg.QueryValueEx(key, name)
        return str(value or "").strip()
    except Exception:
        return ""


def start_sms_watcher_hidden():
    """Start critical Twilio alerts only when local SMS credentials are configured."""
    required = ("TWILIO_ACCOUNT_SID", "TWILIO_AUTH_TOKEN", "TWILIO_FROM_NUMBER", "ULTRON_SMS_TO")
    resolved = {name: _local_user_env(name) for name in required}
    if not all(resolved.values()):
        return {"enabled": False, "reason": "Twilio local environment not configured"}
    watcher = ROOT / "ULTRON_SMS_WATCHER_WINDOWS.py"
    if not watcher.is_file():
        return {"enabled": False, "reason": "SMS watcher file missing"}
    flags = 0
    if os.name == "nt":
        flags = (
            getattr(subprocess, "CREATE_NO_WINDOW", 0)
            | getattr(subprocess, "DETACHED_PROCESS", 0)
            | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        )
    watcher_env = dict(os.environ)
    watcher_env.update(resolved)
    subprocess.Popen(
        [sys.executable, str(watcher)],
        cwd=str(ROOT),
        env=watcher_env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=flags,
        close_fds=True,
    )
    return {"enabled": True}


def monetization_mode_active() -> bool:
    try:
        data = json.loads(MONETIZATION_MARKER.read_text(encoding="utf-8"))
        return bool(data.get("active")) and str(data.get("mode") or "").upper() == "MONETIZATION_MODE"
    except Exception:
        return False


def configure_schedules(token: str, specs: list[dict]):
    """Reuse requested schedules and pause other First Cash Bridge schedules."""
    snap = request_json("/api/automation", token=token)
    existing = list(snap.get("schedules") or [])
    keep_ids = set()
    configured = []

    for spec in specs:
        exact = [row for row in existing if str(row.get("name") or "") == spec["name"]]
        valid = next((
            row for row in exact
            if str(row.get("pack_id") or "") == spec["pack_id"]
            and int(row.get("interval_minutes") or 0) == int(spec["interval_minutes"])
            and int(row.get("priority") or 0) == int(spec["priority"])
            and str(row.get("overlap_policy") or "SKIP_IF_OPEN") == "SKIP_IF_OPEN"
        ), None)
        if valid:
            sid = str(valid.get("id") or "")
            if not valid.get("enabled"):
                valid = request_json(f"/api/automation/{sid}/enable", token=token, method="POST", payload={})
            configured.append(valid)
            keep_ids.add(str(valid.get("id") or sid))
        else:
            created = add_schedule(token, spec)
            configured.append(created)
            keep_ids.add(str(created.get("id") or ""))

    paused = []
    for row in existing:
        sid = str(row.get("id") or "")
        if (
            sid
            and sid not in keep_ids
            and row.get("enabled")
            and str(row.get("name") or "").startswith(PREFIX)
        ):
            request_json(f"/api/automation/{sid}/pause", token=token, method="POST", payload={})
            paused.append(sid)
    return configured, paused


def enqueue_if_idle(token: str, spec: dict):
    snap = request_json("/api/automation", token=token)
    for row in snap.get("jobs") or []:
        if str(row.get("pack_id") or "") == spec["pack_id"] and str(row.get("state") or "").upper() in OPEN_STATES:
            return {"id": row.get("id"), "pack_id": spec["pack_id"], "state": row.get("state"), "reused": True}
    job = request_json(
        "/api/automation/enqueue",
        token=token,
        method="POST",
        payload={"pack_id": spec["pack_id"], "params": spec["params"], "inputs": [], "priority": spec["priority"]},
        timeout=45,
    )
    return {"id": job.get("id"), "pack_id": spec["pack_id"], "state": job.get("state"), "reused": False}


def add_schedule(token: str, spec: dict):
    return request_json(
        "/api/automation/schedules",
        token=token,
        method="POST",
        payload={
            "name": spec["name"],
            "pack_id": spec["pack_id"],
            "params": spec["params"],
            "kind": "interval",
            "interval_minutes": spec["interval_minutes"],
            "enabled": True,
            "priority": spec["priority"],
            "overlap_policy": "SKIP_IF_OPEN",
        },
        timeout=45,
    )


def main():
    start_hidden_runtime()
    token = get_token()
    sms = start_sms_watcher_hidden()
    monetizing = monetization_mode_active()
    active_specs = [] if monetizing else SPECS
    schedules, paused = configure_schedules(token, active_specs)
    initial_jobs = [] if monetizing else [enqueue_if_idle(token, spec) for spec in active_specs]
    marker = {
        "version": 1,
        "active": True,
        "mode": "MONETIZATION_MODE" if monetizing else "FIRST_CASH_BRIDGE",
        "activated_at": datetime.now(timezone.utc).isoformat(),
        "allocation": ({"conversion_existing_opportunities": 100, "new_discovery": 0} if monetizing else {"active_cash_services": 60, "direct_digital_products": 30, "content_affiliate_groundwork": 10}),
        "cadence_ratio": "conversion-first; direct-employer fallback only; no recurring discovery" if monetizing else "6:3:1 per six-hour window",
        "schedule_ids": [str(x.get("id") or "") for x in schedules],
        "initial_jobs": initial_jobs,
        "paused_prior_schedule_ids": paused,
        "milestone_gate": "M6_FIRST_VERIFIED_PAYMENT",
        "prompt_path": "docs/MONETIZATION_MODE_PROMPT.md" if monetizing else "docs/FIRST_CASH_BRIDGE_PROMPT.md",
        "sms_alerts": sms,
    }
    MARKER.parent.mkdir(parents=True, exist_ok=True)
    MARKER.write_text(json.dumps(marker, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({
        "ok": True,
        "allocation": marker["allocation"],
        "cadence_ratio": marker["cadence_ratio"],
        "schedules": [
            {
                "name": x.get("name"),
                "pack_id": x.get("pack_id"),
                "interval_minutes": x.get("interval_minutes"),
                "priority": x.get("priority"),
                "enabled": x.get("enabled"),
            }
            for x in schedules
        ],
        "initial_jobs": initial_jobs,
    }, indent=2))


if __name__ == "__main__":
    main()