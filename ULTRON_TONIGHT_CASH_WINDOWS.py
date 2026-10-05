from __future__ import annotations

import json
import sys
import urllib.error
import webbrowser
from pathlib import Path

from ULTRON_CHAT_CONTROL_WINDOWS import BUYER_PARAMS, request_json, start_runtime, token

ROOT = Path(__file__).resolve().parent


def main():
    print("=" * 68)
    print("ULTRON // LIFE-SCIENCE CASH SCOUT // ONE-CLICK LAUNCH")
    print("=" * 68)
    print("[1/4] Checking ULTRON runtime...")
    start_runtime()

    print("[2/4] Loading the life-science-only scout policy...")
    api_token = token()
    if str(BUYER_PARAMS.get("quantity")) != "30" or str(BUYER_PARAMS.get("auto_prepare_count")) != "15":
        raise RuntimeError("Life-science Buyer Scout must be configured for 30 found / 15 prepared.")

    print("[3/4] Queuing the life-science Buyer Scout...")
    job = request_json(
        "/api/automation/enqueue",
        token=api_token,
        method="POST",
        payload={
            "pack_id": "active_cash_buyer_scout",
            "params": BUYER_PARAMS,
            "inputs": [],
            "priority": 100,
        },
        timeout=45,
    )
    if str(job.get("pack_id") or "") != "active_cash_buyer_scout":
        raise RuntimeError(f"Unexpected queued pack: {job.get('pack_id')}")
    print(f"      QUEUED: Life-Science B2B Prospect Scout // priority 100 // job {str(job.get('id') or '')[:8]}")

    print("[4/4] Opening the Active Cash dashboard...")
    try:
        dashboard = ROOT / "active_cash" / "APPLY_NOW.html"
        if dashboard.is_file():
            webbrowser.open(dashboard.resolve().as_uri())
    except Exception:
        pass

    print()
    print("[SUCCESS] Life-science scout queued.")
    print("          Up to 30 prospects will be researched; up to 15 verified prospects may receive local preparation.")
    print("          Etsy, Price Marketing, Upwork/Fiverr and generic freelance hunting are not part of this launcher.")
    print("          External outreach, spending, account changes and payment actions remain human-gated.")
    return 0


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