from __future__ import annotations

import json
import os
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
BASE = os.environ.get("ULTRON_BASE_URL", "http://127.0.0.1:8765").rstrip("/")
PAYMENT_LINK_ID = "plink_1UNxA8IVP6IwaaNgI4mDu5oC"
PRODUCT_ID = "restaurant_starter_29"
EXPECTED_AMOUNT_CENTS = 2900
EXPECTED_CURRENCY = "usd"
POLL_SECONDS = int(os.environ.get("ULTRON_STRIPE_POLL_SECONDS", "300") or 300)
STATE_PATH = ROOT / "data" / "stripe_direct_sales_watcher.json"
LOG_PATH = ROOT / "data" / "stripe_direct_sales_watcher.log"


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


def save_state(state: dict) -> None:
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = STATE_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")
    tmp.replace(STATE_PATH)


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


def stripe_sessions(api_key: str) -> list[dict]:
    headers = {"Authorization": f"Bearer {api_key}"}
    sessions = []
    starting_after = ""
    for _ in range(10):
        params = {
            "payment_link": PAYMENT_LINK_ID,
            "status": "complete",
            "limit": "100",
        }
        if starting_after:
            params["starting_after"] = starting_after
        url = "https://api.stripe.com/v1/checkout/sessions?" + urllib.parse.urlencode(params)
        page = request_json(url, headers=headers, timeout=30)
        rows = list(page.get("data") or [])
        sessions.extend(rows)
        if not page.get("has_more") or not rows:
            break
        starting_after = str(rows[-1].get("id") or "")
        if not starting_after:
            break
    return sessions


def record_paid_session(token: str, session: dict) -> dict | None:
    if session.get("livemode") is not True:
        return None
    if str(session.get("payment_status") or "").lower() != "paid":
        return None
    if str(session.get("payment_link") or "") != PAYMENT_LINK_ID:
        return None
    if int(session.get("amount_total") or 0) != EXPECTED_AMOUNT_CENTS:
        return None
    if str(session.get("currency") or "").lower() != EXPECTED_CURRENCY:
        return None
    metadata = session.get("metadata") or {}
    if metadata and str(metadata.get("ultron_product_id") or PRODUCT_ID) != PRODUCT_ID:
        return None

    sid = str(session.get("id") or "")
    payment_intent = str(session.get("payment_intent") or "")
    if not sid:
        return None
    payment_ref = f"stripe-payment-intent:{payment_intent}" if payment_intent else f"stripe-checkout-session:{sid}"
    details = session.get("customer_details") or {}
    buyer = str(details.get("name") or "Direct Stripe buyer")[:240]
    email = str(details.get("email") or "")[:320]

    payload = {
        "confirm": "RECORD VERIFIED LIVE DIRECT SALE",
        "livemode": True,
        "payment_status": "paid",
        "payment_link_id": PAYMENT_LINK_ID,
        "payment_reference": payment_ref,
        "amount_cents": EXPECTED_AMOUNT_CENTS,
        "currency": EXPECTED_CURRENCY,
        "buyer": buyer,
        "customer_email": email,
        "checkout_session_id": sid,
        "intake": {},
    }
    return request_json(
        BASE + "/api/direct-sales/receipt",
        method="POST",
        headers={"X-ULTRON-Token": token},
        payload=payload,
        timeout=20,
    )


def main() -> int:
    state = {
        "active": True,
        "product_id": PRODUCT_ID,
        "payment_link_id": PAYMENT_LINK_ID,
        "poll_seconds": POLL_SECONDS,
        "started_at": utcnow(),
        "key_present": False,
        "last_poll_at": "",
        "new_sales_last_poll": 0,
        "last_error": "",
    }
    save_state(state)
    log("Stripe direct-sales watcher started")

    while True:
        try:
            key = local_env("ULTRON_STRIPE_RESTRICTED_KEY")
            state["key_present"] = bool(key)
            state["last_poll_at"] = utcnow()
            state["new_sales_last_poll"] = 0
            if not key:
                state["last_error"] = "WAITING_LOCAL_RESTRICTED_KEY"
                save_state(state)
                time.sleep(max(60, POLL_SECONDS))
                continue

            token = ultron_token()
            if not token:
                raise RuntimeError("ULTRON bootstrap returned no token")

            new_count = 0
            for session in stripe_sessions(key):
                result = record_paid_session(token, session)
                if result:
                    new_count += 1
            state["new_sales_last_poll"] = new_count
            state["last_error"] = ""
            save_state(state)
            log(f"poll complete sessions_recorded_or_confirmed={new_count}")
        except Exception as exc:
            state["last_poll_at"] = utcnow()
            state["last_error"] = f"{type(exc).__name__}: {exc}"[:1000]
            save_state(state)
            log("poll error: " + state["last_error"])
        time.sleep(max(60, POLL_SECONDS))


if __name__ == "__main__":
    raise SystemExit(main())