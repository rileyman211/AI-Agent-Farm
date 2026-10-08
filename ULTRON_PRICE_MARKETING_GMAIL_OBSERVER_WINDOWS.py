from __future__ import annotations

import email
import imaplib
import json
import os
import re
import time
import urllib.request
from datetime import datetime, timedelta, timezone
from email.utils import getaddresses
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent
BASE = os.environ.get("ULTRON_BASE_URL", "http://127.0.0.1:8765").rstrip("/")
POLL_SECONDS = max(30, int(os.environ.get("ULTRON_PRICE_MARKETING_OBSERVER_POLL_SECONDS", "60") or 60))
IMAP_HOST = os.environ.get("PRICE_MARKETING_IMAP_HOST", "imap.gmail.com").strip()
IMAP_PORT = int(os.environ.get("PRICE_MARKETING_IMAP_PORT", "993") or 993)
SENT_FOLDER = os.environ.get("PRICE_MARKETING_IMAP_SENT_FOLDER", "[Gmail]/Sent Mail").strip()
ALL_MAIL_FOLDER = os.environ.get("PRICE_MARKETING_IMAP_ALL_MAIL_FOLDER", "[Gmail]/All Mail").strip()
STATE_PATH = ROOT / "data" / "price_marketing_gmail_observer.json"
LOG_PATH = ROOT / "data" / "price_marketing_gmail_observer.log"

_INTERNALDATE_RE = re.compile(rb'INTERNALDATE "([^"]+)"')
_XGM_MSGID_RE = re.compile(rb'X-GM-MSGID (\d+)')
_XGM_THRID_RE = re.compile(rb'X-GM-THRID (\d+)')


def utcnow() -> str:
    return datetime.now(timezone.utc).isoformat()


def log(message: str) -> None:
    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    with LOG_PATH.open("a", encoding="utf-8") as f:
        f.write(f"{utcnow()} {message}\n")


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


def request_json(url: str, *, method: str = "GET", headers=None, payload=None, timeout: int = 20) -> dict:
    body = None if payload is None else json.dumps(payload).encode("utf-8")
    hdrs = {"Accept": "application/json", **(headers or {})}
    if payload is not None:
        hdrs["Content-Type"] = "application/json"
    req = urllib.request.Request(url, headers=hdrs, data=body, method=method)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8") or "{}")


def ultron_token() -> str:
    return str(request_json(BASE + "/api/bootstrap", timeout=5).get("token") or "")


def save_state(state: dict) -> None:
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = STATE_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")
    tmp.replace(STATE_PATH)


def api_hex_to_gmail_decimal(value: str) -> str:
    raw = str(value or "").strip().lower()
    if not raw:
        return ""
    return str(int(raw, 16))


def gmail_decimal_to_api_hex(value: str | bytes) -> str:
    raw = value.decode("ascii", "ignore") if isinstance(value, bytes) else str(value or "")
    raw = raw.strip()
    if not raw:
        return ""
    return format(int(raw), "x")


def parse_observe_not_before(value: str) -> datetime | None:
    raw = str(value or "").strip()
    if not raw:
        return None
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except Exception:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    # Small grace window prevents a fast provider event from being missed if
    # ULTRON writes the local state just after Gmail's server timestamp.
    return dt.astimezone(timezone.utc) - timedelta(minutes=10)


def parse_internaldate(metadata: bytes) -> datetime | None:
    match = _INTERNALDATE_RE.search(metadata or b"")
    if not match:
        return None
    raw = match.group(1).decode("ascii", "ignore")
    try:
        return datetime.strptime(raw, "%d-%b-%Y %H:%M:%S %z").astimezone(timezone.utc)
    except Exception:
        return None


def _addresses(message, fields: tuple[str, ...]) -> set[str]:
    values = []
    for field in fields:
        values.extend(message.get_all(field, []))
    return {addr.strip().lower() for _, addr in getaddresses(values) if addr.strip()}


def _decode_fragment(value: bytes, limit: int = 3000) -> str:
    text = value.decode("utf-8", "ignore")
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text[:limit]


def classify_reply(text: str) -> str:
    raw = str(text or "").lower()
    lowered = " " + re.sub(r"[^a-z0-9?']+", " ", raw) + " "
    decline_terms = (
        " not interested ", " no thanks ", " no thank you ", " remove me ",
        " unsubscribe ", " stop emailing ", " don't contact ", " do not contact ",
    )
    no_fit_terms = (
        " not a fit ", " not a good fit ", " don't need ", " do not need ",
        " already have someone ", " already have a marketing ", " not looking ",
    )
    positive_terms = (
        " interested ", " sounds good ", " yes please ", " let's do it ",
        " lets do it ", " send me ", " how do i pay ", " how can i pay ",
        " move forward ", " get started ",
    )
    if any(term in lowered for term in decline_terms):
        return "decline"
    if any(term in lowered for term in no_fit_terms):
        return "no_fit"
    if "?" in str(text or ""):
        return "question"
    if any(term in lowered for term in positive_terms):
        return "positive"
    return "neutral"


def connect_imap(username: str, password: str):
    client = imaplib.IMAP4_SSL(IMAP_HOST, IMAP_PORT)
    client.login(username, password)
    return client


def _search_thread(client, folder: str, api_thread_id: str) -> list[bytes]:
    typ, _ = client.select(folder, readonly=True)
    if typ != "OK":
        raise RuntimeError(f"cannot open Gmail folder: {folder}")
    decimal_thread = api_hex_to_gmail_decimal(api_thread_id)
    typ, data = client.uid("search", None, "X-GM-THRID", decimal_thread)
    if typ != "OK":
        raise RuntimeError("Gmail thread search failed")
    raw = (data or [b""])[0] or b""
    return [x for x in raw.split() if x]


def _fetch_message(client, uid: bytes, *, include_text: bool = False) -> dict:
    spec = "(X-GM-MSGID X-GM-THRID INTERNALDATE BODY.PEEK[HEADER.FIELDS (FROM TO CC SUBJECT MESSAGE-ID IN-REPLY-TO REFERENCES DATE)])"
    typ, data = client.uid("fetch", uid, spec)
    if typ != "OK":
        raise RuntimeError("Gmail message metadata fetch failed")
    metadata = b""
    header_bytes = b""
    for part in data or []:
        if isinstance(part, tuple) and len(part) >= 2:
            metadata += bytes(part[0] or b"")
            header_bytes += bytes(part[1] or b"")
    msg = email.message_from_bytes(header_bytes or b"")
    result = {
        "uid": uid.decode("ascii", "ignore"),
        "api_message_id": gmail_decimal_to_api_hex((_XGM_MSGID_RE.search(metadata) or [b"", b""])[1]),
        "api_thread_id": gmail_decimal_to_api_hex((_XGM_THRID_RE.search(metadata) or [b"", b""])[1]),
        "internaldate": parse_internaldate(metadata),
        "from": _addresses(msg, ("from",)),
        "to": _addresses(msg, ("to", "cc")),
        "subject": str(msg.get("subject") or "").strip(),
        "rfc_message_id": str(msg.get("message-id") or "").strip(),
    }
    if include_text:
        typ, parts = client.uid("fetch", uid, "(BODY.PEEK[TEXT]<0.4096>)")
        if typ == "OK":
            body = b""
            for part in parts or []:
                if isinstance(part, tuple) and len(part) >= 2:
                    body += bytes(part[1] or b"")
            result["text"] = _decode_fragment(body)
        else:
            result["text"] = ""
    return result


def _after_lower_bound(row: dict, payload: dict) -> bool:
    lower = parse_observe_not_before(payload.get("observe_not_before") or "")
    observed = row.get("internaldate")
    if not lower or not observed:
        return True
    return observed >= lower


def observe_send(client, job: dict, account: str) -> dict:
    payload = dict(job.get("payload") or {})
    thread_id = str(payload.get("gmail_thread_id") or "").strip()
    recipient = str(payload.get("recipient") or "").strip().lower()
    if not thread_id or not recipient:
        raise RuntimeError("send observation job is missing thread or recipient")

    rows = [_fetch_message(client, uid) for uid in _search_thread(client, SENT_FOLDER, thread_id)]
    candidates = [
        row for row in rows
        if recipient in row["to"]
        and (not account or account in row["from"])
        and row.get("api_thread_id") == thread_id.lower()
        and _after_lower_bound(row, payload)
    ]
    if not candidates:
        return {"found": False}
    candidates.sort(key=lambda x: x.get("internaldate") or datetime.min.replace(tzinfo=timezone.utc), reverse=True)
    chosen = candidates[0]
    if not chosen.get("api_message_id"):
        raise RuntimeError("Gmail sent observation has no X-GM-MSGID")
    return {
        "found": True,
        "sent_message_id": chosen["api_message_id"],
        "sent_thread_id": chosen["api_thread_id"],
        "observation_source": "gmail_imap_readonly",
        "provider_receipt_id": f"gmail-imap-sent:{chosen['api_message_id']}",
    }


def observe_reply(client, job: dict, account: str) -> dict:
    payload = dict(job.get("payload") or {})
    thread_id = str(payload.get("sent_thread_id") or "").strip()
    if not thread_id:
        raise RuntimeError("reply observation job is missing sent thread")

    rows = [_fetch_message(client, uid, include_text=True) for uid in _search_thread(client, ALL_MAIL_FOLDER, thread_id)]
    candidates = [
        row for row in rows
        if account in row["to"]
        and account not in row["from"]
        and row.get("api_thread_id") == thread_id.lower()
        and _after_lower_bound(row, payload)
    ]
    if not candidates:
        return {"found": False}
    candidates.sort(key=lambda x: x.get("internaldate") or datetime.min.replace(tzinfo=timezone.utc), reverse=True)
    chosen = candidates[0]
    if not chosen.get("api_message_id"):
        raise RuntimeError("Gmail reply observation has no X-GM-MSGID")
    summary = (chosen.get("text") or chosen.get("subject") or "Reply observed.").strip()[:3000]
    return {
        "found": True,
        "reply_message_id": chosen["api_message_id"],
        "reply_thread_id": chosen["api_thread_id"],
        "reply_summary": summary,
        "reply_outcome": classify_reply(summary),
        "observation_source": "gmail_imap_readonly",
        "provider_receipt_id": f"gmail-imap-reply:{chosen['api_message_id']}",
    }


def lease_work(token: str) -> dict | None:
    out = request_json(
        BASE + "/api/price-marketing-outcome-observer/lease",
        method="POST",
        headers={"X-ULTRON-Token": token},
        payload={"worker": "windows-gmail-imap-readonly", "lease_seconds": 300},
        timeout=20,
    )
    return out.get("work")


def complete_work(token: str, job: dict, receipt: dict) -> dict:
    return request_json(
        BASE + "/api/price-marketing-outcome-observer/complete",
        method="POST",
        headers={"X-ULTRON-Token": token},
        payload={
            "id": job["id"],
            "lease_token": job["lease_token"],
            "receipt": receipt,
            "confirm": "RECORD READ ONLY OBSERVATION RECEIPT",
        },
        timeout=20,
    )


def fail_work(token: str, job: dict, exc: Exception) -> bool:
    """Record a failed read and allow only a small bounded automatic retry budget."""
    try:
        request_json(
            BASE + "/api/price-marketing-outcome-observer/fail",
            method="POST",
            headers={"X-ULTRON-Token": token},
            payload={
                "id": job["id"],
                "lease_token": job["lease_token"],
                "error": f"{type(exc).__name__}: {exc}"[:3000],
                "confirm": "RECORD OBSERVER FAILURE",
            },
            timeout=20,
        )
        attempts = int(job.get("attempts") or 0)
        if attempts < 3:
            request_json(
                BASE + "/api/price-marketing-outcome-observer/retry",
                method="POST",
                headers={"X-ULTRON-Token": token},
                payload={"id": job["id"], "confirm": "REQUEUE OBSERVER JOB"},
                timeout=20,
            )
            return True
        log(f"observer retry cap reached for job={job.get('id')} attempts={attempts}")
        return False
    except Exception as nested:
        log(f"observer failure reporting failed: {type(nested).__name__}: {nested}")
        return False


def main() -> int:
    prior = {}
    try:
        prior = json.loads(STATE_PATH.read_text(encoding="utf-8"))
    except Exception:
        prior = {}
    state = {
        **(prior if isinstance(prior, dict) else {}),
        "active": True,
        "mode": "READ_ONLY_GMAIL_OUTCOME_OBSERVER",
        "started_at": prior.get("started_at") or utcnow(),
        "last_poll_at": "",
        "last_status": "STARTING",
        "last_error": "",
        "observations_applied": int(prior.get("observations_applied") or 0),
        "no_change_checks": int(prior.get("no_change_checks") or 0),
    }
    save_state(state)
    log("Price Marketing Gmail read-only observer started")

    while True:
        job = None
        client = None
        token = ""
        try:
            username = local_env("PRICE_MARKETING_IMAP_USERNAME") or local_env("PRICE_MARKETING_SMTP_USERNAME")
            password = local_env("PRICE_MARKETING_IMAP_PASSWORD") or local_env("PRICE_MARKETING_SMTP_PASSWORD")
            state["last_poll_at"] = utcnow()
            state["credentials_present"] = bool(username and password)
            if not username or not password:
                state["last_status"] = "WAITING_GMAIL_CREDENTIALS"
                state["last_error"] = ""
                save_state(state)
                time.sleep(POLL_SECONDS)
                continue

            token = ultron_token()
            if not token:
                raise RuntimeError("ULTRON bootstrap returned no token")
            job = lease_work(token)
            if not job:
                state["last_status"] = "NO_OBSERVER_WORK"
                state["last_error"] = ""
                save_state(state)
                time.sleep(POLL_SECONDS)
                continue

            operation = str((job.get("payload") or {}).get("operation") or "")
            if operation not in {"observe_send", "observe_reply"}:
                raise RuntimeError(f"refusing non-read-only observer operation: {operation}")

            account = username.strip().lower()
            client = connect_imap(username, password)
            if operation == "observe_send":
                receipt = observe_send(client, job, account)
            else:
                receipt = observe_reply(client, job, account)

            complete_work(token, job, receipt)
            if receipt.get("found"):
                state["observations_applied"] += 1
                state["last_status"] = "OBSERVATION_APPLIED"
            else:
                state["no_change_checks"] += 1
                state["last_status"] = "NO_CHANGE"
            state["last_error"] = ""
            save_state(state)
        except KeyboardInterrupt:
            state["active"] = False
            state["last_status"] = "STOPPED"
            save_state(state)
            return 0
        except Exception as exc:
            state["last_error"] = f"{type(exc).__name__}: {exc}"[:1000]
            state["last_status"] = "ERROR"
            save_state(state)
            log(state["last_error"])
            if token and job:
                fail_work(token, job, exc)
        finally:
            try:
                if client is not None:
                    client.logout()
            except Exception:
                pass
        time.sleep(POLL_SECONDS)


if __name__ == "__main__":
    raise SystemExit(main())
