from __future__ import annotations

import json
import os
import subprocess
import time
import urllib.error
import urllib.request
import webbrowser
from pathlib import Path

BASE = "http://127.0.0.1:8765"
PROMPT = """BUILD REPEATABLE PASSIVE / SEMI-PASSIVE INCOME. Research current demand from opened public sources and choose one narrow buyer with observable commercial intent. Build one coherent two-product digital catalog for that same buyer plus a lead magnet, content flywheel, owned landing-page/storefront package and reusable fulfillment system. Reject generic AI-productivity/productivity-enthusiast/hobbyist positioning unless unusually strong current purchase evidence supports it. Build actual buyer-ready assets, not outlines. Never fabricate percentages, savings, subscriber counts, testimonials, guarantees, page counts, support promises, or provider-readiness claims. PRIMARY ROUTE: owned/direct landing page + the operator's existing live Stripe capability after approval; third-party storefronts are fallback only. Exclude Price Marketing services/storefront, Etsy, and Upwork dependency. Prefer $0 upfront. Do not create accounts, accept terms, spend, publish, charge, send, or claim sales. Continue all local research, production, packaging and QA until the existing human approval gate."""
EXPECTED = ["passive_income_factory"]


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
        raw = resp.read().decode("utf-8")
    return json.loads(raw or "{}")


def health_ok() -> bool:
    try:
        return bool(request_json("/api/health", timeout=3).get("ok"))
    except Exception:
        return False


def start_runtime(root: Path):
    if health_ok():
        return
    launcher = root / "ULTRON_LIVE_WINDOWS.bat"
    if not launcher.is_file():
        launcher = root / "ULTRON_START_WINDOWS.bat"
    if not launcher.is_file():
        raise RuntimeError("ULTRON launcher not found in this folder")
    subprocess.Popen(
        ["cmd.exe", "/c", "start", "", str(launcher)],
        cwd=str(root),
        creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0),
    )
    deadline = time.time() + 75
    while time.time() < deadline:
        if health_ok():
            return
        time.sleep(1.5)
    raise RuntimeError("ULTRON did not become healthy on 127.0.0.1:8765 within 75 seconds")


def validate_plan(plan: dict):
    jobs = list(plan.get("jobs") or [])
    ids = [str(j.get("pack_id") or "") for j in jobs]
    if ids != EXPECTED:
        raise RuntimeError(
            "Passive Income preflight refused to queue because Commander did not return exactly "
            f"{EXPECTED}. Actual: {ids or 'NO JOBS'}"
        )
    job = jobs[0]
    if int(job.get("priority") or 0) != 100:
        raise RuntimeError(
            "Passive Income preflight refused to queue because passive_income_factory priority is not 100"
        )
    params = job.get("params") or {}
    combined = " ".join(str(params.get(k) or "") for k in ("audience_hint", "product_constraints", "distribution_constraints")).lower()
    if "etsy" not in combined:
        raise RuntimeError("Passive Income route lost the no-Etsy constraint")
    if "price marketing" not in combined and "non-price" not in combined:
        raise RuntimeError("Passive Income route lost the non-Price-Marketing constraint")
    if "stripe" not in combined or "owned/direct" not in combined:
        raise RuntimeError("Passive Income route lost the owned/direct Stripe-first constraint")
    if "generic ai productivity" not in combined:
        raise RuntimeError("Passive Income route lost the narrow-buyer / no-generic-AI constraint")
    if "fabricated" not in combined and "no fabricated" not in combined:
        raise RuntimeError("Passive Income route lost the unsupported-claims constraint")
    return jobs


def main():
    root = Path(__file__).resolve().parent
    print("=" * 72)
    print("ULTRON // PASSIVE INCOME FARM // VERIFIED ONE-CLICK LAUNCH")
    print("=" * 72)

    print("[1/5] Checking local ULTRON runtime...")
    start_runtime(root)

    print("[2/5] Getting local API token...")
    token = str(request_json("/api/bootstrap").get("token") or "")
    if not token:
        raise RuntimeError("ULTRON bootstrap returned no API token")

    print("[3/5] Preflighting passive Commander routing (no jobs queued yet)...")
    plan = request_json(
        "/api/commander/plan",
        token=token,
        method="POST",
        payload={"prompt": PROMPT, "mode": "live_money"},
        timeout=45,
    )
    jobs = validate_plan(plan)
    print("      PASS: exactly 1 passive factory job")
    print(f"      {jobs[0].get('pack_id')} // priority {jobs[0].get('priority')}")

    print("[4/5] Queuing passive-income factory...")
    result = request_json(
        "/api/commander/run",
        token=token,
        method="POST",
        payload={"prompt": PROMPT, "mode": "live_money"},
        timeout=45,
    )
    queued = list(result.get("jobs") or [])
    qids = [str(j.get("pack_id") or "") for j in queued]
    if qids != EXPECTED:
        raise RuntimeError(f"Queue result changed after preflight. Actual: {qids}")
    for row in queued:
        print(
            f"      QUEUED: {row.get('pack_label') or row.get('pack_id')} "
            f"// priority {row.get('priority')} // job {str(row.get('job_id') or '')[:8]}"
        )

    print("[5/5] Passive Launch Desk handoff...")
    if str(os.environ.get('ULTRON_NO_BROWSER', '')).strip().lower() not in {'1','true','yes','on'}:
        try:
            webbrowser.open(BASE + "/?view=passive")
        except Exception:
            pass
    else:
        print("      Browser launch suppressed for background operation.")

    print()
    print("[SUCCESS] Passive Income Factory queued correctly.")
    print("          Do not resubmit the prompt. Let ULTRON research/build/package/QA.")
    print("          Your first real gate is the local product-package approval.")
    print("          After approved SHIPPING, storefront prep (priority 90) and same-audience content (priority 88) queue automatically.")
    print("          Account creation, terms, identity/tax, spending, publishing, charging, and payment claims remain gated.")


if __name__ == "__main__":
    try:
        main()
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