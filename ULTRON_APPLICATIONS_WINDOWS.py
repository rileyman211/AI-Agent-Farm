"""Local operator CLI for ULTRON direct-employer application records.

This client records explicit operator statements through the authenticated local
ULTRON API. It does NOT submit applications, send emails or use browser automation.
"""
from __future__ import annotations

import argparse
import json
import sys

from ULTRON_CHAT_CONTROL_WINDOWS import request_json, token


CONFIRMATIONS = {
    "reviewed": "I_REVIEWED_THIS_APPLICATION",
    "submitted": "I_SUBMITTED_THIS_APPLICATION",
    "follow_up": "I_RECORDED_THIS_FOLLOW_UP",
    "schedule_follow_up": "I_SCHEDULED_THIS_FOLLOW_UP",
    "outcome": "I_CONFIRM_THIS_OUTCOME",
}


def build_parser():
    parser = argparse.ArgumentParser(description="ULTRON operator-confirmed application tracker")
    subs = parser.add_subparsers(dest="action", required=True)
    subs.add_parser("list", help="Show ranked roles and recorded follow-ups")
    subs.add_parser("followthrough", help="Show prioritized next actions and local-only follow-up drafts")
    for action in CONFIRMATIONS:
        sub = subs.add_parser(action, help=f"Record operator-confirmed {action}")
        sub.add_argument("role_url", help="Exact application URL from the ULTRON application queue")
        sub.add_argument("--confirm", required=True, help="Explicit action-specific confirmation phrase")
        sub.add_argument("--note", default="", help="Optional operator note")
        if action == "submitted":
            sub.add_argument("--reference", required=True, help="Real ATS confirmation ID or submitted-application link")
        if action == "schedule_follow_up":
            sub.add_argument("--due", required=True, help="Future ISO 8601 date-time with timezone")
        if action == "outcome":
            sub.add_argument("--outcome", required=True, choices=[
                "INTERVIEW_REPORTED", "REJECTED_REPORTED", "OFFER_REPORTED", "WITHDRAWN_REPORTED",
            ])
    return parser


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    try:
        secret = token()
        if args.action == "list":
            result = request_json("/api/application-conversion", token=secret)
        elif args.action == "followthrough":
            result = request_json("/api/application-followthrough", token=secret)
        else:
            expected = CONFIRMATIONS[args.action]
            if args.confirm != expected:
                raise ValueError(f"Use exact confirmation phrase: {expected}")
            body = {
                "action": args.action,
                "role_key": args.role_url,
                "confirm": args.confirm,
                "note": args.note,
            }
            if args.action == "submitted":
                body["reference"] = args.reference
            if args.action == "schedule_follow_up":
                body["follow_up_due_at"] = args.due
            if args.action == "outcome":
                body["outcome"] = args.outcome
            result = request_json(
                "/api/application-conversion/action",
                token=secret, method="POST", payload=body,
            )
        print(json.dumps({"ok": True, "result": result}, ensure_ascii=False, indent=2))
        return 0
    except Exception as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False, indent=2), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
