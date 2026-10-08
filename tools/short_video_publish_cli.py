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
        with urllib.request.urlopen(r, timeout=15) as resp:
            return json.loads(resp.read().decode("utf-8") or "{}")
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise SystemExit(f"ULTRON HTTP {exc.code}: {detail}")


def token():
    value = req("/api/bootstrap").get("token")
    if not value:
        raise SystemExit("ULTRON is not running on 127.0.0.1:8765")
    return value


def main():
    p = argparse.ArgumentParser(description="ULTRON short-video publish/feedback desk")
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("status")

    a = sub.add_parser("approve")
    a.add_argument("mission_id")
    a.add_argument("video_id")
    a.add_argument("--platforms", default="youtube_shorts,tiktok,instagram_reels,facebook_reels")
    a.add_argument("--note", default="Approved after reviewing the rendered local MP4.")

    r = sub.add_parser("report")
    r.add_argument("mission_id")
    r.add_argument("video_id")
    r.add_argument("platform")
    r.add_argument("url")
    r.add_argument("published_at", help="ISO timestamp with timezone, e.g. 2026-10-07T23:00:00-04:00")

    m = sub.add_parser("metrics")
    m.add_argument("publication_id")
    m.add_argument("start_at")
    m.add_argument("end_at")
    m.add_argument("--views", type=int)
    m.add_argument("--likes", type=int)
    m.add_argument("--comments", type=int)
    m.add_argument("--shares", type=int)
    m.add_argument("--saves", type=int)
    m.add_argument("--avg-watch-seconds", type=float)
    m.add_argument("--completion-rate-percent", type=float)
    m.add_argument("--profile-visits", type=int)
    m.add_argument("--link-clicks", type=int)
    m.add_argument("--sales", type=int)
    m.add_argument("--evidence", required=True)

    n = sub.add_parser("next-batch")
    n.add_argument("mission_id")

    args = p.parse_args()
    t = token()

    if args.cmd == "status":
        snap = req("/api/short-video/publishing", token=t)
        print(json.dumps(snap, indent=2))
        return
    if args.cmd == "approve":
        out = req("/api/short-video/approve", method="POST", token=t, body={
            "mission_id": args.mission_id,
            "video_id": args.video_id,
            "platforms": [x.strip() for x in args.platforms.split(",") if x.strip()],
            "note": args.note,
            "confirm": "APPROVE VIDEO FOR MANUAL UPLOAD",
        })
    elif args.cmd == "report":
        out = req("/api/short-video/publication", method="POST", token=t, body={
            "mission_id": args.mission_id,
            "video_id": args.video_id,
            "platform": args.platform,
            "url": args.url,
            "published_at": args.published_at,
            "confirmed_public": True,
        })
    elif args.cmd == "metrics":
        out = req("/api/short-video/metrics", method="POST", token=t, body={
            "publication_id": args.publication_id,
            "start_at": args.start_at,
            "end_at": args.end_at,
            "views": args.views,
            "likes": args.likes,
            "comments": args.comments,
            "shares": args.shares,
            "saves": args.saves,
            "avg_watch_seconds": args.avg_watch_seconds,
            "completion_rate_percent": args.completion_rate_percent,
            "profile_visits": args.profile_visits,
            "link_clicks": args.link_clicks,
            "sales": args.sales,
            "evidence": args.evidence,
            "confirmed_observed": True,
        })
    else:
        out = req("/api/short-video/next-batch", method="POST", token=t, body={
            "mission_id": args.mission_id,
            "confirm": "QUEUE NEXT VIDEO BATCH",
        })
    print(json.dumps(out, indent=2))


if __name__ == "__main__":
    main()
