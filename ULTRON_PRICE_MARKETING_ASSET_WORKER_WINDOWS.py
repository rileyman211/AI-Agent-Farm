"""ULTRON Price Marketing: non-sending, non-duplicating hourly asset queue worker.

Can be run headlessly on the canonical Windows install. The scout import hook
stages new Strong Lead requests; Forge must first save a source-backed spec JSON
and an existing authorized photo. This runner does not invent either.
"""
from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path


def main():
    root=Path(__file__).resolve().parent
    if str(root) not in sys.path:
        sys.path.insert(0,str(root))
    from tools.price_asset_handoff import run_ready_batch
    handoff=root/"data"/"price_asset_handoff"
    request_dir=handoff/"requests"
    spec_dir=handoff/"specs"
    out=handoff/"finished"
    for folder in (request_dir,spec_dir,out):
        folder.mkdir(parents=True,exist_ok=True)
    state=run_ready_batch(request_dir,spec_dir,out,limit=8)
    summary={
        "checked_at":datetime.now(timezone.utc).isoformat(),
        "requests_seen":state["requests_seen"],
        "created_pdf_packs":state["built"],
        "held_for_evidence_or_qa":len(state["held"]),
        "external_emails_sent":0,
        "gmail_drafts_created":0,
        "owner_review_required":True,
        "status":state["status"],
    }
    print(json.dumps(summary,indent=2))
    return 0


if __name__=="__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(json.dumps({"ok":False,"error":str(exc),"emails_sent":0}))
        raise SystemExit(2)
