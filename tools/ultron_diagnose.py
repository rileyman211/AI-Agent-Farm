#!/usr/bin/env python3
r"""Read-only ULTRON mission failure audit; no service start, no model, no network.

Run: python tools/ultron_diagnose.py --root F:\Documents\Ultron\ULTRON_CURRENT\src
Optionally --output PATH to save a new sanitized JSON report outside the source tree.
"""
from __future__ import annotations

import argparse
from collections import Counter
import json
from pathlib import Path
import re
import sqlite3
import sys

QA_ERROR = re.compile(r"qa|revision|watchdog|quality gate", re.I)


def summarize(root: Path, limit: int = 500):
    db = root / "data" / "automation.sqlite3"
    if not db.is_file():
        raise FileNotFoundError(f"read-only database not present: {db}")
    con = sqlite3.connect(db.resolve().as_uri() + "?mode=ro", uri=True)
    try:
        con.execute("PRAGMA query_only=ON")
        jobs = con.execute(
            "SELECT pack_id, mission_id, error FROM jobs "
            "WHERE state='FAILED' ORDER BY rowid DESC LIMIT ?", (limit,)
        ).fetchall()
    finally:
        con.close()

    physical = Counter()
    workflows = Counter()
    host_checks = Counter()
    watchdog_decisions = Counter()
    missing_manifests = 0
    examined = 0
    for pack, mission_id, error in jobs:
        if not QA_ERROR.search(error or ""):
            continue
        examined += 1
        workflows[str(pack or "unknown")[:90]] += 1
        folder = root / "runs" / str(mission_id)
        manifest = folder / "manifest.json"
        if not manifest.is_file():
            missing_manifests += 1
            continue
        try:
            mission = json.loads(manifest.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            missing_manifests += 1
            continue
        output = folder / "workspace" / "output"
        files = [p for p in output.rglob("*") if p.is_file()] if output.is_dir() else []
        if not files:
            physical["no_output_files"] += 1
        elif not any(p.stat().st_size for p in files):
            physical["only_empty_files"] += 1
        else:
            physical["nonempty_output_exists"] += 1

        qa_steps = [
            row for row in (mission.get("steps") or [])
            if row.get("stage_id") == "qa" or row.get("agent_id") == "watchdog"
        ]
        last = qa_steps[-1] if qa_steps else {}
        qa = last.get("qa") or {}
        watchdog_decisions[str(qa.get("decision") or "unknown").upper()] += 1
        gate = qa.get("host_gate") or mission.get("host_quality") or {}
        for check in gate.get("checks") or []:
            if check.get("ok") is False:
                host_checks[str(check.get("id") or "unknown")[:90]] += 1

    return {
        "version": 1,
        "mode": "READ_ONLY_NO_MODEL",
        "failed_jobs_examined": len(jobs),
        "qa_related_failed_jobs": examined,
        "missing_or_unreadable_manifests": missing_manifests,
        "physical_output": dict(physical),
        "workflows": dict(workflows.most_common()),
        "last_qa_decisions": dict(watchdog_decisions),
        "last_host_check_failures": dict(host_checks.most_common()),
        "notes": [
            "Counts reflect the latest saved files and may not represent their historical state.",
            "One mission may fail multiple checks; host-check counts are not disjoint.",
            "No model calls, network calls, job creation or service changes were performed.",
        ],
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--limit", type=int, default=500)
    parser.add_argument("--output", type=Path, default=None)
    args = parser.parse_args(argv)
    if not 1 <= args.limit <= 5000:
        parser.error("--limit must be between 1 and 5000")
    try:
        result = summarize(args.root, args.limit)
    except (FileNotFoundError, sqlite3.Error, OSError, ValueError) as exc:
        print(f"ULTRON_DIAGNOSTIC_ERROR: {exc}", file=sys.stderr)
        return 2
    rendered = json.dumps(result, indent=2, sort_keys=True)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(rendered + "\n", encoding="utf-8")
        print(f"Diagnostic saved: {args.output}")
    else:
        print(rendered)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
