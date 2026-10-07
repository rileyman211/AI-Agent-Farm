from __future__ import annotations

import base64
import json
import os
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
BASE = os.environ.get("ULTRON_BASE_URL", "http://127.0.0.1:8765").rstrip("/")
STATE_PATH = ROOT / "data" / "sms_alert_state.json"
LOG_PATH = ROOT / "data" / "sms_alerts.log"
POLL_SECONDS = int(os.environ.get("ULTRON_SMS_POLL_SECONDS", "45") or 45)
DASHBOARD_URL = os.environ.get("ULTRON_DASHBOARD_URL", "http://127.0.0.1:8765")
LOCK_PATH = ROOT / "data" / "sms_alerts.lock"
_LOCK_HANDLE = None


def acquire_singleton() -> bool:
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


def log(message: str) -> None:
    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).isoformat()
    with LOG_PATH.open("a", encoding="utf-8") as f:
        f.write(f"{stamp} {message}\n")


def load_state() -> dict:
    try:
        data = json.loads(STATE_PATH.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def save_state(state: dict) -> None:
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = STATE_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")
    tmp.replace(STATE_PATH)


def request_json(path: str, *, token: str = "", timeout: int = 10) -> dict:
    headers = {"Accept": "application/json"}
    if token:
        headers["X-ULTRON-Token"] = token
    req = urllib.request.Request(BASE + path, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8") or "{}")


def local_env(name: str) -> str:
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


def twilio_ready() -> tuple[bool, list[str]]:
    required = ["TWILIO_ACCOUNT_SID", "TWILIO_AUTH_TOKEN", "TWILIO_FROM_NUMBER", "ULTRON_SMS_TO"]
    missing = [name for name in required if not local_env(name)]
    return (not missing, missing)


def send_sms(body: str) -> str:
    sid = local_env("TWILIO_ACCOUNT_SID")
    token = local_env("TWILIO_AUTH_TOKEN")
    sender = local_env("TWILIO_FROM_NUMBER")
    recipient = local_env("ULTRON_SMS_TO")
    trial_mode = local_env("ULTRON_TWILIO_TRIAL") == "1"
    fields = {"To": recipient, "Body": "sms_internal_alerts" if trial_mode else body[:1500]}
    if sender:
        fields["From"] = sender
    payload = urllib.parse.urlencode(fields).encode("utf-8")
    auth = base64.b64encode(f"{sid}:{token}".encode("utf-8")).decode("ascii")
    req = urllib.request.Request(
        f"https://api.twilio.com/2010-04-01/Accounts/{urllib.parse.quote(sid)}/Messages.json",
        data=payload,
        headers={
            "Authorization": f"Basic {auth}",
            "Content-Type": "application/x-www-form-urlencoded",
            "User-Agent": "ULTRON-SMS-Watcher/1.0",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        data = json.loads(resp.read().decode("utf-8") or "{}")
    message_sid = str(data.get("sid") or "")
    if not message_sid:
        raise RuntimeError(f"Twilio returned no message SID: {data}")
    return message_sid


def get_token() -> str:
    return str(request_json("/api/bootstrap", timeout=5).get("token") or "")


def mission_map(token: str) -> dict[str, dict]:
    try:
        snap = request_json("/api/state", token=token, timeout=10)
    except Exception:
        return {}
    return {str(m.get("id") or ""): m for m in (snap.get("missions") or []) if m.get("id")}


def compact_action(job: dict, mission: dict | None) -> tuple[str, str, str]:
    mission = mission or {}
    status = str(mission.get("status") or job.get("state") or "WAITING_HUMAN")
    title = str(mission.get("title") or job.get("pack_id") or "ULTRON mission").strip()
    reason = str(job.get("error") or "").strip()
    approval = mission.get("approval") or {}
    external = mission.get("external_action_approval") or {}

    if status == "AWAITING_APPROVAL":
        action = "Open ULTRON and review/approve the prepared deliverable."
        why = "Commander approval is required before ULTRON can continue this gated action."
    elif status == "AWAITING_ACTION_APPROVAL":
        action = "Open ULTRON and approve or reject the external action."
        why = "ULTRON will not send/publish/submit externally without your approval."
    elif status == "ACTION_REVIEW":
        action = "Open ULTRON and review the external-action result."
        why = "ULTRON needs operator review before closing this action."
    else:
        action = "Open ULTRON and complete the human-only gate shown for this mission."
        why = reason or "This mission reached a human-only gate such as login, CAPTCHA, 2FA, identity, or approval."

    if approval.get("reason"):
        why = str(approval.get("reason"))
    if external.get("reason"):
        why = str(external.get("reason"))
    return title[:180], action[:300], why[:400]


def alert_waiting_human(token: str, state: dict) -> bool:
    changed = False
    snap = request_json("/api/automation", token=token, timeout=10)
    missions = mission_map(token)
    notified = set(state.get("waiting_human_notified") or [])

    for job in snap.get("jobs") or []:
        if str(job.get("state") or "").upper() != "WAITING_HUMAN":
            continue
        job_id = str(job.get("id") or "")
        if not job_id or job_id in notified:
            continue
        mission_id = str(job.get("mission_id") or "")
        mission = missions.get(mission_id) or {}
        raw_title = str(mission.get("title") or "")
        pack_id = str(job.get("pack_id") or "")
        if pack_id == "verified_production" or raw_title.lower().startswith("swarm v1 proof"):
            log(f"skipped internal proof WAITING_HUMAN job={job_id}")
            notified.add(job_id)
            changed = True
            continue
        safe_local_packs = {"active_cash_buyer_scout", "active_cash_microservice", "active_cash_white_label"}
        mission_pack = str((mission.get("workflow_pack") or {}).get("pack_id") or pack_id)
        host_quality = str((mission.get("host_quality") or {}).get("decision") or "").upper()
        external_plan = mission.get("external_action_plan") or mission.get("external_action_receipts")
        external_approval = mission.get("external_action_approval") or {}
        if (
            str(mission.get("status") or "") == "AWAITING_APPROVAL"
            and mission_pack in safe_local_packs
            and host_quality == "PASS"
            and not mission.get("delivery_recipe_id")
            and not external_plan
            and str(external_approval.get("status") or "").upper() in {"", "NOT_REQUESTED"}
        ):
            log(f"skipped auto-continuable local approval job={job_id} pack={mission_pack}")
            notified.add(job_id)
            changed = True
            continue
        title, action, why = compact_action(job, mission)
        message = (
            "ULTRON ACTION REQUIRED\n"
            f"{title}\n"
            f"ACTION: {action}\n"
            f"WHY: {why}\n"
            f"DASHBOARD: {DASHBOARD_URL}\n"
            "AFTER: ULTRON continues other nonblocked cash work automatically."
        )
        sid = send_sms(message)
        log(f"sent WAITING_HUMAN job={job_id} twilio_sid={sid}")
        notified.add(job_id)
        changed = True

    state["waiting_human_notified"] = sorted(notified)[-500:]
    return changed


def alert_cash_events(token: str, state: dict) -> bool:
    changed = False

    try:
        cash = request_json("/api/cash-closer", token=token, timeout=10)
        seen = set(state.get("buyer_reply_notified") or [])
        for row in cash.get("replies") or []:
            rid = str(row.get("id") or row.get("reply_id") or "")
            if not rid or rid in seen:
                continue
            label = str(row.get("business_name") or row.get("prospect_name") or row.get("subject") or "buyer reply")
            sid = send_sms(
                "ULTRON BUYER REPLY\n"
                f"{label[:220]}\n"
                f"DASHBOARD: {DASHBOARD_URL}\n"
                "ULTRON will keep preparing the next safe action."
            )
            log(f"sent BUYER_REPLY id={rid} twilio_sid={sid}")
            seen.add(rid)
            changed = True
        state["buyer_reply_notified"] = sorted(seen)[-500:]
    except Exception as exc:
        log(f"cash event check skipped: {exc}")

    try:
        payments = request_json("/api/payment-router", token=token, timeout=10)
        seen = set(state.get("payment_notified") or [])
        for row in payments.get("paid") or []:
            rid = str(row.get("id") or row.get("payment_id") or row.get("case_id") or "")
            if not rid or rid in seen:
                continue
            amount = row.get("amount") or row.get("amount_paid") or row.get("value") or ""
            sid = send_sms(
                "ULTRON PAYMENT VERIFIED\n"
                f"Recorded paid event{': ' + str(amount) if amount != '' else ''}.\n"
                f"DASHBOARD: {DASHBOARD_URL}"
            )
            log(f"sent PAYMENT id={rid} twilio_sid={sid}")
            seen.add(rid)
            changed = True
        state["payment_notified"] = sorted(seen)[-500:]
    except Exception as exc:
        log(f"payment event check skipped: {exc}")

    try:
        direct = request_json("/api/direct-sales", token=token, timeout=10)
        seen = set(state.get("direct_sale_notified") or [])
        for row in direct.get("sales") or []:
            rid = str(row.get("payment_reference") or row.get("id") or "")
            if not rid or rid in seen:
                continue
            amount = row.get("amount") or ""
            label = str(row.get("offer_label") or "direct product sale")
            sid = send_sms(
                "ULTRON DIRECT SALE VERIFIED\n"
                f"{label[:180]}{': $' + str(amount) if amount != '' else ''}\n"
                f"DASHBOARD: {DASHBOARD_URL}\n"
                "Stripe reported a live paid session; delivery redirect was configured."
            )
            log(f"sent DIRECT_SALE ref={rid} twilio_sid={sid}")
            seen.add(rid)
            changed = True
        state["direct_sale_notified"] = sorted(seen)[-500:]
    except Exception as exc:
        log(f"direct sale event check skipped: {exc}")

    return changed


def main() -> None:
    if not acquire_singleton():
        return
    log("SMS watcher starting")
    ready, missing = twilio_ready()
    if not ready:
        log("SMS watcher not armed; missing " + ",".join(missing))
        return

    state = load_state()
    while True:
        try:
            token = get_token()
            if not token:
                raise RuntimeError("ULTRON bootstrap returned no API token")
            changed = alert_waiting_human(token, state)
            changed = alert_cash_events(token, state) or changed
            if changed:
                save_state(state)
        except Exception as exc:
            log(f"watch loop error: {type(exc).__name__}: {exc}")
        time.sleep(max(15, POLL_SECONDS))


if __name__ == "__main__":
    main()