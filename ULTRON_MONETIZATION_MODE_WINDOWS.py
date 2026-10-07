from __future__ import annotations
import json, subprocess, sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
MARKER = ROOT / "data" / "monetization_mode.json"

def main():
    MARKER.parent.mkdir(parents=True, exist_ok=True)
    now = datetime.now(timezone.utc).isoformat()
    try:
        current = json.loads(MARKER.read_text(encoding="utf-8-sig")) if MARKER.is_file() else {}
        if not isinstance(current, dict):
            current = {}
    except Exception:
        current = {}

    # Preserve every newer strategy/readiness field already written by the live
    # farm. Recovery is allowed to reaffirm monetization mode, never downgrade
    # the marker to an older schema or erase product-ladder state.
    current["version"] = max(int(current.get("version") or 0), 4)
    current["active"] = True
    current["mode"] = "MONETIZATION_MODE"
    current.setdefault("activated_at", now)
    current["updated_at"] = now
    current["allocation"] = {
        "conversion_existing_opportunities": 80,
        "live_direct_product_sales": 20,
        "new_discovery": 0,
    }
    locks = {
        "discovery_locked": True,
        "upwork_connects_locked": True,
        "etsy_paid_dependency_locked": True,
        "affiliate_first_locked": True,
        "paid_ads_locked": True,
        "new_paid_software_locked": True,
        "recurring_product_spawning_locked": True,
        "allow_current_in_progress_product_to_finish": True,
        "milestone_gate": "M6_FIRST_VERIFIED_PAYMENT",
        "prompt_path": "docs/MONETIZATION_MODE_PROMPT.md",
    }
    for key, value in locks.items():
        current[key] = value
    current["recurring_discovery_locked"] = True
    current["today_cash_marker"] = "data/today_cash_sprint.json"

    # Rehydrate product truth from the canonical Price Marketing ladder whenever
    # recovery reaffirms monetization mode. This lets the marker recover from an
    # older launcher that previously downgraded it.
    ladder_path = ROOT / "config" / "price_marketing_entry_ladder.json"
    try:
        ladder = json.loads(ladder_path.read_text(encoding="utf-8-sig"))
        if isinstance(ladder, dict):
            current["version"] = max(int(current.get("version") or 0), int(ladder.get("version") or 0), 4)
            current["product_strategy"] = "PRICE_MARKETING_ENTRY_LADDER"
            current["product_ladder_config"] = "config/price_marketing_entry_ladder.json"
            current["product_ladder_state"] = str(ladder.get("status") or "UNKNOWN")
            gate = ladder.get("readiness_gate") if isinstance(ladder.get("readiness_gate"), dict) else {}
            current["new_ladder_advertising_enabled"] = bool(gate.get("new_ladder_advertising_enabled"))
            current["starter_29_advertising_enabled"] = bool(gate.get("starter_29_advertising_enabled"))
            current["legacy_19_fallback_active"] = False
            tiers = ladder.get("tiers") if isinstance(ladder.get("tiers"), list) else []
            starter = next((x for x in tiers if isinstance(x, dict) and x.get("id") == "restaurant_starter_29"), None)
            if starter:
                current["live_direct_product"] = {
                    "product_id": starter.get("id"),
                    "name": starter.get("name"),
                    "price_usd": starter.get("price_usd"),
                    "status": starter.get("status"),
                    "checkout_url": starter.get("checkout_url"),
                    "stripe_payment_link_id": starter.get("stripe_payment_link_id"),
                    "delivery_url": starter.get("delivery_url"),
                    "fulfillment_verified": bool(starter.get("fulfillment_verified")),
                }
            current["disabled_tiers"] = [
                x.get("id") for x in tiers
                if isinstance(x, dict) and str(x.get("status") or "").upper().startswith("DISABLED")
            ]
    except Exception:
        pass

    MARKER.write_text(json.dumps(current, indent=2) + "\n", encoding="utf-8")

    result = subprocess.run(
        [sys.executable, str(ROOT / "ULTRON_FIRST_CASH_BRIDGE_WINDOWS.py")],
        cwd=str(ROOT),
    )
    raise SystemExit(result.returncode)

if __name__ == "__main__":
    main()