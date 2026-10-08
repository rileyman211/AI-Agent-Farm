from __future__ import annotations

import json
import os
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent
BASE = os.environ.get("ULTRON_BASE_URL", "http://127.0.0.1:8765").rstrip("/")
CONFIG_PATH = ROOT / "config" / "direct_sales.json"
EXPECTED_CURRENCY = "usd"
POLL_SECONDS = int(os.environ.get("ULTRON_STRIPE_POLL_SECONDS", "300") or 300)
STATE_PATH = ROOT / "data" / "stripe_direct_sales_watcher.json"
LOG_PATH = ROOT / "data" / "stripe_direct_sales_watcher.log"

# Backward-compatible aliases for the original $29 watcher/tests.
PAYMENT_LINK_ID = "plink_1UNxA8IVP6IwaaNgI4mDu5oC"
PRODUCT_ID = "restaurant_starter_29"
EXPECTED_AMOUNT_CENTS = 2900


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


def _load_json(path: Path, default: Any) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except Exception:
        return default


def load_offers(path: Path = CONFIG_PATH) -> list[dict]:
    config = _load_json(path, {})
    currency = str(config.get("currency") or "USD").strip().lower()
    offers = []
    for raw in config.get("offers") or []:
        if not isinstance(raw, dict):
            continue
        payment_link_id = str(raw.get("stripe_payment_link_id") or "").strip()
        offer_id = str(raw.get("offer_id") or "").strip()
        amount = int(raw.get("expected_amount_cents") or 0)
        if not payment_link_id or not offer_id or amount <= 0:
            continue
        offer = dict(raw)
        offer["_currency"] = currency
        offers.append(offer)
    return offers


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


def stripe_sessions(api_key: str, payment_link_id: str) -> list[dict]:
    headers = {"Authorization": f"Bearer {api_key}"}
    sessions = []
    starting_after = ""
    for _ in range(10):
        params = {
            "payment_link": payment_link_id,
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


def _field_value(field: dict) -> str:
    for kind in ("text", "numeric", "dropdown"):
        value = (field.get(kind) or {}).get("value")
        if value is not None and str(value).strip():
            return str(value).strip()
    value = field.get("value")
    return "" if value is None else str(value).strip()


def extract_intake(session: dict) -> dict[str, str]:
    intake: dict[str, str] = {}
    for field in session.get("custom_fields") or []:
        if not isinstance(field, dict):
            continue
        key = str(field.get("key") or "").strip()[:80]
        value = _field_value(field)[:1000]
        if key and value:
            intake[key] = value

    collected = session.get("collected_information") or {}
    if isinstance(collected, dict):
        business = str(
            collected.get("business_name")
            or collected.get("business")
            or ""
        ).strip()
        if business:
            intake.setdefault("business", business[:1000])
    return intake


def payment_reference(session: dict) -> str:
    sid = str(session.get("id") or "").strip()
    payment_intent = str(session.get("payment_intent") or "").strip()
    if payment_intent:
        return f"stripe-payment-intent:{payment_intent}"
    if sid:
        return f"stripe-checkout-session:{sid}"
    return ""


def record_paid_session(token: str, session: dict, offer: dict | None = None) -> dict | None:
    if offer is None:
        offer = {
            "offer_id": PRODUCT_ID,
            "stripe_payment_link_id": PAYMENT_LINK_ID,
            "expected_amount_cents": EXPECTED_AMOUNT_CENTS,
            "_currency": EXPECTED_CURRENCY,
        }

    expected_link = str(offer.get("stripe_payment_link_id") or "").strip()
    expected_offer = str(offer.get("offer_id") or "").strip()
    expected_amount = int(offer.get("expected_amount_cents") or 0)
    expected_currency = str(offer.get("_currency") or EXPECTED_CURRENCY).strip().lower()

    if session.get("livemode") is not True:
        return None
    if str(session.get("payment_status") or "").lower() != "paid":
        return None
    if str(session.get("payment_link") or "") != expected_link:
        return None
    if int(session.get("amount_total") or 0) != expected_amount:
        return None
    if str(session.get("currency") or "").lower() != expected_currency:
        return None

    metadata = session.get("metadata") or {}
    if metadata:
        metadata_offer = str(
            metadata.get("ultron_offer")
            or metadata.get("ultron_product_id")
            or ""
        ).strip()
        if metadata_offer and metadata_offer != expected_offer:
            return None

    sid = str(session.get("id") or "").strip()
    payment_ref = payment_reference(session)
    if not sid or not payment_ref:
        return None

    intake = extract_intake(session)
    details = session.get("customer_details") or {}
    collected = session.get("collected_information") or {}
    business_name = ""
    if isinstance(collected, dict):
        business_name = str(
            collected.get("business_name")
            or collected.get("business")
            or ""
        ).strip()
    buyer = str(
        business_name
        or intake.get("business")
        or details.get("name")
        or "Direct Stripe buyer"
    )[:240]
    email = str(details.get("email") or "")[:320]

    created_raw = session.get("created")
    provider_event_at = ""
    try:
        if created_raw is not None:
            provider_event_at = datetime.fromtimestamp(int(created_raw), timezone.utc).isoformat()
    except Exception:
        provider_event_at = ""

    payload = {
        "confirm": "RECONCILE VERIFIED LIVE STRIPE SALE",
        "livemode": True,
        "payment_status": "paid",
        "payment_link_id": expected_link,
        "payment_reference": payment_ref,
        "amount_cents": expected_amount,
        "currency": expected_currency,
        "buyer": buyer,
        "customer_email": email,
        "checkout_session_id": sid,
        "provider_event_at": provider_event_at,
        "provider_event_kind": "stripe_checkout_session_created",
        "intake": intake,
    }
    return request_json(
        BASE + "/api/price-marketing-reconciliation/stripe-sale",
        method="POST",
        headers={"X-ULTRON-Token": token},
        payload=payload,
        timeout=20,
    )


def main() -> int:
    prior = _load_json(STATE_PATH, {})
    observed = {
        str(x)
        for x in prior.get("observed_payment_references") or []
        if str(x).strip()
    }
    state = {
        **(prior if isinstance(prior, dict) else {}),
        "active": True,
        "mode": "MULTI_OFFER_DIRECT_SALES",
        "poll_seconds": POLL_SECONDS,
        "started_at": prior.get("started_at") or utcnow(),
        "key_present": False,
        "last_poll_at": "",
        "new_sales_last_poll": 0,
        "last_error": "",
        "observed_payment_references": sorted(observed)[-1000:],
    }
    save_state(state)
    log("Stripe multi-offer direct-sales watcher started")

    while True:
        try:
            offers = load_offers()
            state["offers"] = [
                {
                    "offer_id": x.get("offer_id"),
                    "payment_link_id": x.get("stripe_payment_link_id"),
                    "expected_amount_cents": int(x.get("expected_amount_cents") or 0),
                }
                for x in offers
            ]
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
            per_offer = {}
            for offer in offers:
                offer_id = str(offer.get("offer_id") or "")
                sessions = stripe_sessions(key, str(offer.get("stripe_payment_link_id") or ""))
                recorded = 0
                for session in sessions:
                    ref = payment_reference(session)
                    result = record_paid_session(token, session, offer)
                    if result:
                        recorded += 1
                        if ref and ref not in observed:
                            observed.add(ref)
                            new_count += 1
                per_offer[offer_id] = {
                    "complete_sessions_seen": len(sessions),
                    "recorded_or_confirmed": recorded,
                }

            state["new_sales_last_poll"] = new_count
            state["per_offer"] = per_offer
            state["observed_payment_references"] = sorted(observed)[-1000:]
            state["last_error"] = ""
            save_state(state)
            log(f"poll complete new_sales={new_count} offers={len(offers)}")
        except Exception as exc:
            state["last_poll_at"] = utcnow()
            state["last_error"] = f"{type(exc).__name__}: {exc}"[:1000]
            save_state(state)
            log("poll error: " + state["last_error"])
        time.sleep(max(60, POLL_SECONDS))


if __name__ == "__main__":
    raise SystemExit(main())
