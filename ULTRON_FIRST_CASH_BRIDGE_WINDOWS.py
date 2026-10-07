from __future__ import annotations



import json

import os

import sqlite3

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

AUTOMATION_DB = ROOT / "data" / "automation.sqlite3"
CORE_CODE_FILES = (
    ROOT / "engine" / "runner.py",
    ROOT / "engine" / "queueing.py",
    ROOT / "engine" / "buyer_scout.py",
    ROOT / "engine" / "hosttools.py",
    ROOT / "ULTRON_FIRST_CASH_BRIDGE_WINDOWS.py",
)

OPEN_STATES = {"QUEUED", "STARTING", "RUNNING", "WAITING_HUMAN", "PAUSED"}



ACTIVE_CASH_PARAMS = {

    "query": (

        "FIRST-CASH DIRECT EMPLOYER ONLY: find current free-to-apply roles like the Azul Marketing AI contractor opening. Do not spend this lane on generic company/CRO/CDMO research or inferred B2B demand. "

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

    "quantity": "5",

    "auto_prepare_count": "3",

}



PRODUCT_PARAMS = {
    "topic": "DIRECT PRODUCT 25%: Build the Price Marketing restaurant entry ladder ($29 Starter, $49 Growth, $149 Custom) without advertising unfinished tiers",
    "audience": "Independent restaurant and catering operators",
    "content_id": "PRICE-MARKETING-ENTRY-LADDER-BUILD",
    "cta_url": "",
    "evidence": (
        "SOURCE OF TRUTH: config/price_marketing_entry_ladder.json and docs/PRICE_MARKETING_ENTRY_LADDER.md. "
        "Build in this order: $29 Restaurant Direct-Order Starter Kit, $49 Restaurant Growth Marketing Kit, then the $149 Price Marketing Custom Launch Pack fulfillment system. "
        "The $49 tier must materially extend the $29 tier. The $149 tier is a tightly scoped done-for-you service with up to six finished assets, supporting copy, two revision rounds, and 2-3 business-day target delivery after buyer inputs are supplied. "
        "HARD READINESS GATE: do not create sales copy that implies a new tier is live until its deliverables exist, host QA passes, and its exact checkout is verified live. Do not invent checkout URLs and do not reuse the legacy $19 link for $29/$49/$149. "
        "The existing $19 Restaurant Direct-Order Marketing Kit remains a legacy fallback only during transition. No guaranteed revenue/sales/ROI claims. "
        "For especially promising prospects, a personalized preview may be prepared using verified business facts, clearly labeled preview, with external send human-gated."
    ),
}

CONTENT_PARAMS = {
    "topic": "ZERO-AUDIENCE DISTRIBUTION 15%: prepare zero-audience distribution for the Price Marketing restaurant entry ladder without promoting unfinished tiers",
    "audience": "Independent restaurant and catering operators reachable through public professional contact routes, free storefronts, and promotion-permitted community threads",
    "content_id": "FIRST-CASH-BRIDGE-15PCT-ZERO-AUDIENCE",
    "cta_url": "https://buy.stripe.com/dRmbJ2g4Q6sx6ddcSB4F202",
    "evidence": (
        "ZERO-AUDIENCE MODE. CTA_TYPE=OWNED_DIRECT_PRODUCT. AFFILIATE_STATUS=NOT_APPLICABLE. "
        "The operator does not currently have an owned social following/community, so do NOT make social audience growth a prerequisite. "
        "The new $29/$49/$149 ladder is BUILDING and must not be externally quoted until deliverables, QA and exact checkout verification are complete. The legacy $19 kit may remain fallback during transition. Zero-cost distribution means no paid ads or upfront channel spend. "
        "The validated GPT handoff packet is digital_product_launch/SELL_NOW_19_KIT/GPT_HANDOFF_READY and the distribution workspace is digital_product_launch/ZERO_AUDIENCE_DISTRIBUTION. "
        "Prioritize: (1) personalized direct restaurant/catering outreach through current public professional email/contact forms, (2) the existing free Wix Passive Income Hub landing-page draft once Riley approves publication, "
        "(3) rule-compliant self-promotion threads only when current community rules explicitly allow promotion, and (4) optional no-upfront storefront setup packets such as Payhip or Gumroad only behind account/login/payout human gates. "
        "Read config/price_marketing_entry_ladder.json. Prepare transition-safe outreach variants, personalized-preview plans, contact-form copy, listing/storefront copy, channel checklists, source-backed prospect batches and tracking plans. Do not publish new-tier prices until readiness gates pass. "
        "Never send, publish, create accounts, accept terms, or configure payout identity without Riley approval. Never invent traffic, sales, ROI, savings, order lift, customer results, or publication state."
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

        "name": f"{PREFIX} Direct Product Conversion 25% Every 144m",

        "pack_id": "content_affiliate_pilot",

        "params": PRODUCT_PARAMS,

        "interval_minutes": 144,

        "priority": 85,

    },

    {

        "name": f"{PREFIX} Zero-Audience Distribution 15% Every 4h",

        "pack_id": "content_affiliate_pilot",

        "params": CONTENT_PARAMS,

        "interval_minutes": 240,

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





def schedule_circuit_quarantined(schedule_id: str, *, db_path: Path | None = None, code_files=None) -> bool:
    """Keep a host-code-tripped schedule disabled until core code changes after the trip."""
    sid = str(schedule_id or "").strip()
    db = Path(db_path) if db_path is not None else AUTOMATION_DB
    files = tuple(code_files or CORE_CODE_FILES)
    if not sid or not db.is_file():
        return False
    try:
        con = sqlite3.connect(str(db), timeout=1.0)
        try:
            row = con.execute(
                "SELECT ts FROM scheduler_events WHERE schedule_id=? AND kind='CIRCUIT_BREAKER' ORDER BY id DESC LIMIT 1",
                (sid,),
            ).fetchone()
        finally:
            con.close()
        if not row or not row[0]:
            return False
        tripped = datetime.fromisoformat(str(row[0]).replace("Z", "+00:00"))
        if tripped.tzinfo is None:
            tripped = tripped.replace(tzinfo=timezone.utc)
        mtimes = [
            datetime.fromtimestamp(Path(path).stat().st_mtime, timezone.utc)
            for path in files
            if Path(path).is_file()
        ]
        if not mtimes:
            return True
        return max(mtimes) <= tripped
    except Exception:
        # Fail safe: if quarantine state cannot be read, do not invent a quarantine.
        return False


def configure_schedules(token: str, specs: list[dict]):

    """Reuse requested schedules and pause other First Cash Bridge schedules."""

    snap = request_json("/api/automation", token=token)

    existing = list(snap.get("schedules") or [])

    requested_pack_ids = {
        str(spec.get("pack_id") or "")
        for spec in specs
        if str(spec.get("pack_id") or "")
    }

    keep_ids = set()

    configured = []



    for spec in specs:

        exact = sorted(
            [row for row in existing if str(row.get("name") or "") == spec["name"]],
            key=lambda row: str(row.get("updated_at") or row.get("created_at") or ""),
            reverse=True,
        )

        valid = next((

            row for row in exact

            if str(row.get("pack_id") or "") == spec["pack_id"]

            and int(row.get("interval_minutes") or 0) == int(spec["interval_minutes"])

            and int(row.get("priority") or 0) == int(spec["priority"])

            and str(row.get("overlap_policy") or "SKIP_IF_OPEN") == "SKIP_IF_OPEN"
            and json.loads(str(row.get("params_json") or "{}")) == spec["params"]

        ), None)

        if valid:

            sid = str(valid.get("id") or "")

            if not valid.get("enabled"):

                if schedule_circuit_quarantined(sid):
                    valid = dict(valid)
                    valid["quarantined"] = True
                    valid["quarantine_reason"] = "host-code circuit breaker remains active until core code changes"
                else:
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

            and (
                str(row.get("name") or "").startswith(PREFIX)
                or str(row.get("pack_id") or "") in requested_pack_ids
            )

        ):

            request_json(f"/api/automation/{sid}/pause", token=token, method="POST", payload={"force": True})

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

    # MONETIZATION LAW: recurring discovery schedules are OFF. Existing submitted
    # applications and live conversion assets outrank new scouting. Conditional
    # direct-employer refill is handled elsewhere only when actionable backlog drops
    # below the canonical threshold; a recovery/reload must never recreate hourly scouts.
    active_specs = [] if monetizing else SPECS

    schedules, paused = configure_schedules(token, active_specs)

    # Never seed discovery merely because a recovery/reload happened while idle.
    # A circuit-broken pack must also stay quiet until code changes clear quarantine.
    quarantined_pack_ids = {
        str(row.get("pack_id") or "")
        for row in schedules
        if row.get("quarantined")
    }
    initial_jobs = [] if monetizing else [
        enqueue_if_idle(token, spec)
        for spec in active_specs
        if str(spec.get("pack_id") or "") not in quarantined_pack_ids
    ]

    marker = {

        "version": 1,

        "active": True,

        "mode": "MONETIZATION_MODE" if monetizing else "FIRST_CASH_BRIDGE",

        "activated_at": datetime.now(timezone.utc).isoformat(),

        "allocation": ({"conversion_existing_opportunities": 80, "live_direct_product_sales": 20, "new_discovery": 0} if monetizing else {"direct_cash_conversion": 60, "direct_digital_products": 25, "owned_content_distribution": 15, "new_discovery": 0}),

        "cadence_ratio": "conversion-first + live $29 checkout; no recurring discovery schedules; direct-employer refill is conditional only when actionable backlog is below threshold" if monetizing else "12:5:3 target lane cadence per twelve-hour window",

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