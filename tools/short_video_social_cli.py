#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import urllib.error
import urllib.request


BASE = "http://127.0.0.1:8765"


def req(path, *, method="GET", body=None, token=None):
    headers = {"Accept": "application/json"}
    data = None
    if token:
        headers["X-ULTRON-Token"] = token
    if body is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(body).encode("utf-8")
    r = urllib.request.Request(BASE + path, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(r, timeout=30) as resp:
            return json.loads(resp.read().decode("utf-8") or "{}")
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise SystemExit(f"ULTRON HTTP {exc.code}: {detail}")


def token():
    data = req("/api/bootstrap")
    value = data.get("token")
    if not value:
        raise SystemExit("ULTRON is not running on 127.0.0.1:8765")
    return value


def main():
    p = argparse.ArgumentParser(description="ULTRON short-video social connector desk")
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("status")
    sub.add_parser("reconcile")

    plan = sub.add_parser("plan")
    plan.add_argument("mission_id")
    plan.add_argument("video_id")
    plan.add_argument("platform", choices=["youtube_shorts","tiktok","instagram_reels","facebook_reels"])
    plan.add_argument("--title")
    plan.add_argument("--caption")
    plan.add_argument("--privacy")
    plan.add_argument("--source-url")
    plan.add_argument("--ai-generated", choices=["true","false"])

    approve = sub.add_parser("approve")
    approve.add_argument("plan_id")

    refresh = sub.add_parser("refresh")
    refresh.add_argument("plan_id")

    args = p.parse_args()
    t = token()

    if args.cmd == "status":
        out = req("/api/short-video/social", token=t)
    elif args.cmd == "reconcile":
        out = req("/api/short-video/social/reconcile", method="POST", token=t, body={})
    elif args.cmd == "plan":
        body = {
            "mission_id": args.mission_id,
            "video_id": args.video_id,
            "platform": args.platform,
        }
        if args.title is not None:
            body["title"] = args.title
        if args.caption is not None:
            body["caption"] = args.caption
        if args.privacy is not None:
            body["privacy"] = args.privacy
        if args.source_url is not None:
            body["source_url"] = args.source_url
        if args.ai_generated is not None:
            body["ai_generated"] = args.ai_generated == "true"
        out = req("/api/short-video/social/plan", method="POST", token=t, body=body)
    elif args.cmd == "approve":
        out = req("/api/short-video/social/approve", method="POST", token=t, body={
            "plan_id": args.plan_id,
            "confirm": "PUBLISH THIS APPROVED VIDEO",
        })
    else:
        out = req("/api/short-video/social/refresh", method="POST", token=t, body={
            "plan_id": args.plan_id,
        })
    print(json.dumps(out, indent=2))


if __name__ == "__main__":
    main()
