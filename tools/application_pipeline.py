from __future__ import annotations
import json
import os
import sqlite3
import threading
import time
import uuid
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "config" / "application_pipeline.json"
OUTPUT = ROOT / "data" / "application_pipeline_runtime.json"

def normalized_url(url):
    url = str(url or "").strip()
    if not url.startswith(("https://", "http://")):
        return ""
    p = urlsplit(url)
    return urlunsplit((p.scheme.lower(), p.netloc.lower(), p.path.rstrip("/"), "", ""))

def merge_prepared_packets(ledger, db=None):
    result = json.loads(json.dumps(ledger))
    existing = result.setdefault("applications", [])
    seen = {normalized_url(x.get("url")) for x in existing if normalized_url(x.get("url"))}
    db = Path(db) if db is not None else ROOT / "data" / "buyer_scout.sqlite3"
    if not db.is_file():
        return result
    # A malformed, initializing or temporarily locked scouting database is not
    # a reason to lose canonical user-confirmed application status. Preserve it
    # and surface a warning for the operator instead of re-throwing each hour.
    try:
        conn = sqlite3.connect(str(db), timeout=3)
        try:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                "SELECT buyer_name,public_contact_json,pack_job_id,updated_at "
                "FROM buyer_scout_candidates WHERE buyer_type='direct_employer_role' "
                "AND classification IN ('Qualified','Watchlist') "
                "ORDER BY updated_at DESC LIMIT 80"
            ).fetchall()
        finally:
            conn.close()
    except (sqlite3.DatabaseError, OSError) as exc:
        result.setdefault("sync_warnings", []).append(
            "buyer_scout_unavailable:" + type(exc).__name__
        )
        return result
    for row in rows:
        if not row["pack_job_id"]:
            continue
        try:
            contact = json.loads(row["public_contact_json"] or "{}")
        except (ValueError, TypeError):
            continue
        if not isinstance(contact, dict):
            continue
        url = str(contact.get("url") or "")
        key = normalized_url(url)
        if not key or key in seen:
            continue
        seen.add(key)
        existing.append({
            "id": "local_" + str(row["pack_job_id"])[:12],
            "employer": str(row["buyer_name"] or ""),
            "role": "Local application packet (role name unverified)",
            "status": "prepared_needs_reverification",
            "evidence": "local_buyer_scout_packet",
            "url": url,
            "updated_at": str(row["updated_at"] or ""),
        })
    return result

def sync(source=SOURCE, destination=OUTPUT, db=None):
    ledger = json.loads(Path(source).read_text(encoding="utf-8-sig"))
    result = merge_prepared_packets(ledger, db=db)
    result["runtime_refreshed_at"] = datetime.now(timezone.utc).isoformat()
    result["counts"] = dict(Counter(x["status"] for x in result["applications"]))
    dest = Path(destination)
    dest.parent.mkdir(parents=True, exist_ok=True)
    # Use a unique temporary file: Task Scheduler or a manual refresh may run
    # concurrently. Never let overlapping writers trample each other's temp.
    tmp = dest.with_name(
        dest.name + "." + str(os.getpid()) + "." +
        str(threading.get_ident()) + "." + uuid.uuid4().hex + ".tmp"
    )
    try:
        tmp.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
        for attempt in range(4):
            try:
                os.replace(tmp, dest)
                break
            except PermissionError:
                # Windows antivirus/file indexers can briefly hold the target.
                # Bound retry time, preserve old snapshot on final failure.
                if attempt == 3:
                    raise
                time.sleep(0.15 * (attempt + 1))
    finally:
        tmp.unlink(missing_ok=True)
    return result

if __name__ == "__main__":
    print(json.dumps(sync()["counts"]))
