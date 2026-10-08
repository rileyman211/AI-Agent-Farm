from __future__ import annotations

import hashlib
import json
import shutil
import sqlite3
import threading
import uuid
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from .sqlite_utils import connect


class ShortVideoPublishError(ValueError):
    pass


PLATFORM_HOSTS = {
    "youtube_shorts": ("youtube.com", "youtu.be"),
    "tiktok": ("tiktok.com",),
    "instagram_reels": ("instagram.com",),
    "facebook_reels": ("facebook.com", "fb.watch"),
}
PLATFORM_LABELS = {
    "youtube_shorts": "YouTube Shorts",
    "tiktok": "TikTok",
    "instagram_reels": "Instagram Reels",
    "facebook_reels": "Facebook Reels",
}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _int_metric(value: Any, name: str) -> int | None:
    if value in (None, ""):
        return None
    if isinstance(value, bool):
        raise ShortVideoPublishError(f"{name} must be a whole nonnegative number")
    if isinstance(value, str) and value.isascii() and value.isdigit():
        value = int(value)
    if not isinstance(value, int) or value < 0 or value > 10**12:
        raise ShortVideoPublishError(f"{name} must be a whole nonnegative number")
    return value


class ShortVideoPublishDesk:
    """Local publishing handoff + observed-performance ledger.

    This desk never uploads or publishes. It prepares operator-ready files, records
    operator-confirmed public URLs, stores observed metrics, and derives bounded
    learning for the next batch.
    """

    def __init__(self, path: Path, review_root: Path, upload_root: Path, automation=None):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.review_root = Path(review_root)
        self.upload_root = Path(upload_root)
        self.upload_root.mkdir(parents=True, exist_ok=True)
        self.automation = automation
        self.lock = threading.RLock()
        with closing(self.db()) as c, c:
            c.executescript(
                """
                CREATE TABLE IF NOT EXISTS video_approvals(
                  id TEXT PRIMARY KEY, mission_id TEXT NOT NULL, video_id TEXT NOT NULL,
                  platforms_json TEXT NOT NULL, note TEXT NOT NULL, approved_at TEXT NOT NULL,
                  review_fingerprint TEXT NOT NULL,
                  UNIQUE(mission_id,video_id)
                );
                CREATE TABLE IF NOT EXISTS upload_packages(
                  id TEXT PRIMARY KEY, mission_id TEXT NOT NULL, video_id TEXT NOT NULL,
                  platform TEXT NOT NULL, folder TEXT NOT NULL, manifest_sha256 TEXT NOT NULL,
                  created_at TEXT NOT NULL,
                  UNIQUE(mission_id,video_id,platform)
                );
                CREATE TABLE IF NOT EXISTS publications(
                  id TEXT PRIMARY KEY, mission_id TEXT NOT NULL, video_id TEXT NOT NULL,
                  platform TEXT NOT NULL, url TEXT NOT NULL, published_at TEXT NOT NULL,
                  reported_at TEXT NOT NULL, verified_live INTEGER NOT NULL DEFAULT 0,
                  UNIQUE(mission_id,video_id,platform,url)
                );
                CREATE TABLE IF NOT EXISTS metric_snapshots(
                  id TEXT PRIMARY KEY, publication_id TEXT NOT NULL, start_at TEXT NOT NULL,
                  end_at TEXT NOT NULL, views INTEGER, likes INTEGER, comments INTEGER,
                  shares INTEGER, saves INTEGER, avg_watch_seconds REAL,
                  completion_rate_percent REAL, profile_visits INTEGER, link_clicks INTEGER,
                  sales INTEGER, evidence TEXT NOT NULL, recorded_at TEXT NOT NULL,
                  UNIQUE(publication_id,start_at,end_at)
                );
                CREATE TABLE IF NOT EXISTS feedback_briefs(
                  mission_id TEXT PRIMARY KEY, data TEXT NOT NULL, updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS next_batch_jobs(
                  source_mission_id TEXT PRIMARY KEY, job_id TEXT NOT NULL, created_at TEXT NOT NULL
                );
                """
            )

    def db(self):
        c = connect(self.path)
        c.row_factory = sqlite3.Row
        return c

    def _review_receipt(self, mission_id: str) -> dict[str, Any]:
        mission_id = str(mission_id or "").strip()
        if not mission_id or len(mission_id) > 100 or not mission_id.replace("-", "").isalnum():
            raise ShortVideoPublishError("invalid mission id")
        path = self.review_root / mission_id / "review_receipt.json"
        if not path.is_file():
            raise ShortVideoPublishError("READY_FOR_REVIEW receipt not found")
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception as exc:
            raise ShortVideoPublishError("invalid review receipt") from exc
        if data.get("status") != "READY_FOR_REVIEW":
            raise ShortVideoPublishError("review bundle is not READY_FOR_REVIEW")
        if data.get("external_publish_authorized") is not False:
            raise ShortVideoPublishError("review receipt may not pre-authorize publishing")
        return data

    @staticmethod
    def _video_row(receipt: dict[str, Any], video_id: str) -> dict[str, Any]:
        row = next((x for x in receipt.get("videos") or [] if x.get("video_id") == video_id), None)
        if not row:
            raise ShortVideoPublishError("video not found in review bundle")
        return row

    def approve_video(self, data: dict[str, Any]) -> dict[str, Any]:
        if data.get("confirm") != "APPROVE VIDEO FOR MANUAL UPLOAD":
            raise ShortVideoPublishError('confirm must equal "APPROVE VIDEO FOR MANUAL UPLOAD"')
        mission_id = str(data.get("mission_id") or "").strip()
        video_id = str(data.get("video_id") or "").strip()
        platforms = data.get("platforms") or list(PLATFORM_HOSTS)
        if not isinstance(platforms, list) or not platforms:
            raise ShortVideoPublishError("choose at least one platform")
        platforms = list(dict.fromkeys(str(x or "").strip() for x in platforms))
        if any(x not in PLATFORM_HOSTS for x in platforms):
            raise ShortVideoPublishError("unsupported platform")
        note = str(data.get("note") or "").strip()[:1000]
        receipt = self._review_receipt(mission_id)
        self._video_row(receipt, video_id)
        row = {
            "id": uuid.uuid4().hex,
            "mission_id": mission_id,
            "video_id": video_id,
            "platforms": platforms,
            "note": note,
            "approved_at": _now(),
            "review_fingerprint": str(receipt.get("fingerprint") or ""),
            "external_publish_authorized": False,
            "state": "APPROVED_FOR_MANUAL_UPLOAD_PREP",
        }
        with self.lock, closing(self.db()) as c, c:
            existing = c.execute(
                "SELECT * FROM video_approvals WHERE mission_id=? AND video_id=?",
                (mission_id, video_id),
            ).fetchone()
            if existing:
                prior = dict(existing)
                if prior["review_fingerprint"] != row["review_fingerprint"]:
                    raise ShortVideoPublishError("review bundle changed; re-approve this video")
                prior["platforms"] = json.loads(prior.pop("platforms_json"))
                prior["external_publish_authorized"] = False
                prior["state"] = "APPROVED_FOR_MANUAL_UPLOAD_PREP"
                row = prior
            else:
                c.execute(
                    "INSERT INTO video_approvals VALUES(?,?,?,?,?,?,?)",
                    (
                        row["id"], mission_id, video_id, json.dumps(platforms), note,
                        row["approved_at"], row["review_fingerprint"],
                    ),
                )

        packages = []
        package_errors = []
        for platform in row["platforms"]:
            try:
                packages.append(self.prepare_upload({
                    "mission_id": mission_id,
                    "video_id": video_id,
                    "platform": platform,
                }))
            except Exception as exc:
                package_errors.append({"platform": platform, "error": str(exc)[:500]})
        row["upload_packages"] = packages
        row["package_errors"] = package_errors
        row["state"] = "READY_FOR_MANUAL_UPLOAD" if packages and not package_errors else row["state"]
        return row

    def _approval(self, mission_id: str, video_id: str) -> dict[str, Any]:
        with closing(self.db()) as c:
            row = c.execute(
                "SELECT * FROM video_approvals WHERE mission_id=? AND video_id=?",
                (mission_id, video_id),
            ).fetchone()
        if not row:
            raise ShortVideoPublishError("video has not been individually approved")
        out = dict(row)
        out["platforms"] = json.loads(out.pop("platforms_json"))
        return out

    def prepare_upload(self, data: dict[str, Any]) -> dict[str, Any]:
        mission_id = str(data.get("mission_id") or "").strip()
        video_id = str(data.get("video_id") or "").strip()
        platform = str(data.get("platform") or "").strip()
        if platform not in PLATFORM_HOSTS:
            raise ShortVideoPublishError("unsupported platform")
        receipt = self._review_receipt(mission_id)
        video = self._video_row(receipt, video_id)
        approval = self._approval(mission_id, video_id)
        if platform not in approval["platforms"]:
            raise ShortVideoPublishError("platform was not included in individual video approval")
        if approval["review_fingerprint"] != str(receipt.get("fingerprint") or ""):
            raise ShortVideoPublishError("review bundle changed; re-approve this video")

        source = self.review_root / mission_id / str(video["folder"])
        mp4 = source / str(video["mp4"])
        srt = source / str(video["captions"])
        caption_packet = source / "platform_caption_packet.md"
        if not mp4.is_file() or mp4.stat().st_size <= 0 or not srt.is_file() or not caption_packet.is_file():
            raise ShortVideoPublishError("review assets are incomplete")

        target = self.upload_root / mission_id / video_id / platform
        target.mkdir(parents=True, exist_ok=True)
        for src in (mp4, srt, caption_packet):
            shutil.copy2(src, target / src.name)

        manifest = {
            "version": 1,
            "mission_id": mission_id,
            "video_id": video_id,
            "title": video.get("title"),
            "platform": platform,
            "platform_label": PLATFORM_LABELS[platform],
            "files": {
                mp4.name: _sha256(target / mp4.name),
                srt.name: _sha256(target / srt.name),
                caption_packet.name: _sha256(target / caption_packet.name),
            },
            "state": "READY_FOR_MANUAL_UPLOAD",
            "external_publish_authorized": False,
            "instructions": [
                "Open the destination platform account.",
                "Upload the MP4 manually or through a separately authorized connector.",
                "Use the caption packet and captions as appropriate for that platform.",
                "After the post is truly public, report the exact public URL back to ULTRON.",
            ],
            "truth_boundary": "upload package != uploaded post != public URL != view != sale != payout",
        }
        manifest_path = target / "upload_manifest.json"
        manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
        mh = _sha256(manifest_path)
        with self.lock, closing(self.db()) as c, c:
            existing = c.execute(
                "SELECT * FROM upload_packages WHERE mission_id=? AND video_id=? AND platform=?",
                (mission_id, video_id, platform),
            ).fetchone()
            if not existing:
                c.execute(
                    "INSERT INTO upload_packages VALUES(?,?,?,?,?,?,?)",
                    (uuid.uuid4().hex, mission_id, video_id, platform, str(target), mh, _now()),
                )
            elif existing["manifest_sha256"] != mh:
                c.execute(
                    "UPDATE upload_packages SET folder=?,manifest_sha256=?,created_at=? WHERE id=?",
                    (str(target), mh, _now(), existing["id"]),
                )
        return {**manifest, "folder": str(target), "manifest_sha256": mh}

    @staticmethod
    def _public_url(platform: str, url: str) -> str:
        if platform not in PLATFORM_HOSTS:
            raise ShortVideoPublishError("unsupported platform")
        value = str(url or "").strip()
        if len(value) > 2000:
            raise ShortVideoPublishError("URL is too long")
        parsed = urlparse(value)
        host = (parsed.hostname or "").lower()
        if parsed.scheme != "https" or not host or parsed.username or parsed.password:
            raise ShortVideoPublishError("use a public HTTPS URL without credentials")
        allowed = PLATFORM_HOSTS[platform]
        if not any(host == x or host.endswith("." + x) for x in allowed):
            raise ShortVideoPublishError(f"URL host does not match {PLATFORM_LABELS[platform]}")
        return value

    def report_publication(self, data: dict[str, Any]) -> dict[str, Any]:
        if data.get("confirmed_public") is not True:
            raise ShortVideoPublishError("confirm that the post is actually public")
        mission_id = str(data.get("mission_id") or "").strip()
        video_id = str(data.get("video_id") or "").strip()
        platform = str(data.get("platform") or "").strip()
        url = self._public_url(platform, data.get("url"))
        published_at = str(data.get("published_at") or "").strip()
        try:
            stamp = datetime.fromisoformat(published_at.replace("Z", "+00:00"))
        except Exception as exc:
            raise ShortVideoPublishError("published_at must be ISO date/time with timezone") from exc
        if stamp.tzinfo is None or stamp.utcoffset() is None:
            raise ShortVideoPublishError("published_at timezone is required")
        if stamp.astimezone(timezone.utc) > datetime.now(timezone.utc):
            raise ShortVideoPublishError("published_at cannot be in the future")
        self._approval(mission_id, video_id)
        with closing(self.db()) as c:
            pkg = c.execute(
                "SELECT 1 FROM upload_packages WHERE mission_id=? AND video_id=? AND platform=?",
                (mission_id, video_id, platform),
            ).fetchone()
        if not pkg:
            raise ShortVideoPublishError("prepare the platform upload package before reporting publication")

        result = {
            "id": uuid.uuid4().hex,
            "mission_id": mission_id,
            "video_id": video_id,
            "platform": platform,
            "url": url,
            "published_at": stamp.astimezone(timezone.utc).isoformat(),
            "reported_at": _now(),
            "verified_live": False,
            "state": "PUBLICATION_REPORTED",
        }
        with self.lock, closing(self.db()) as c, c:
            prior = c.execute(
                "SELECT * FROM publications WHERE mission_id=? AND video_id=? AND platform=? AND url=?",
                (mission_id, video_id, platform, url),
            ).fetchone()
            if prior:
                return dict(prior)
            c.execute(
                "INSERT INTO publications VALUES(?,?,?,?,?,?,?,?)",
                (
                    result["id"], mission_id, video_id, platform, url,
                    result["published_at"], result["reported_at"], 0,
                ),
            )
        return result

    def record_connector_publication(self, data: dict[str, Any]) -> dict[str, Any]:
        """Record a platform-confirmed public post from the social connector desk."""
        mission_id = str(data.get("mission_id") or "").strip()
        video_id = str(data.get("video_id") or "").strip()
        platform = str(data.get("platform") or "").strip()
        url = self._public_url(platform, data.get("url"))
        connector_receipt_id = str(data.get("connector_receipt_id") or "").strip()
        platform_ref = str(data.get("platform_ref") or "").strip()
        if not connector_receipt_id or not platform_ref:
            raise ShortVideoPublishError("connector receipt id and platform reference are required")
        self._approval(mission_id, video_id)
        with closing(self.db()) as c:
            pkg = c.execute(
                "SELECT 1 FROM upload_packages WHERE mission_id=? AND video_id=? AND platform=?",
                (mission_id, video_id, platform),
            ).fetchone()
        if not pkg:
            raise ShortVideoPublishError("prepare the platform upload package before connector publication")

        published_at = str(data.get("published_at") or _now())
        try:
            stamp = datetime.fromisoformat(published_at.replace("Z", "+00:00"))
        except Exception as exc:
            raise ShortVideoPublishError("connector published_at must be ISO date/time") from exc
        if stamp.tzinfo is None or stamp.utcoffset() is None:
            raise ShortVideoPublishError("connector published_at timezone is required")
        result = {
            "id": uuid.uuid4().hex,
            "mission_id": mission_id,
            "video_id": video_id,
            "platform": platform,
            "url": url,
            "published_at": stamp.astimezone(timezone.utc).isoformat(),
            "reported_at": _now(),
            "verified_live": True,
            "state": "PUBLICATION_CONFIRMED_BY_CONNECTOR",
            "connector_receipt_id": connector_receipt_id,
            "platform_ref": platform_ref,
        }
        with self.lock, closing(self.db()) as c, c:
            prior = c.execute(
                "SELECT * FROM publications WHERE mission_id=? AND video_id=? AND platform=? AND url=?",
                (mission_id, video_id, platform, url),
            ).fetchone()
            if prior:
                existing = dict(prior)
                existing["verified_live"] = bool(existing["verified_live"])
                existing["state"] = "PUBLICATION_CONFIRMED_BY_CONNECTOR"
                existing["connector_receipt_id"] = connector_receipt_id
                existing["platform_ref"] = platform_ref
                return existing
            c.execute(
                "INSERT INTO publications VALUES(?,?,?,?,?,?,?,?)",
                (
                    result["id"], mission_id, video_id, platform, url,
                    result["published_at"], result["reported_at"], 1,
                ),
            )
        return result

    def record_metrics(self, data: dict[str, Any]) -> dict[str, Any]:
        if data.get("confirmed_observed") is not True:
            raise ShortVideoPublishError("confirm these are observed platform measurements")
        publication_id = str(data.get("publication_id") or "").strip()
        start_at = str(data.get("start_at") or "").strip()
        end_at = str(data.get("end_at") or "").strip()
        try:
            start = datetime.fromisoformat(start_at.replace("Z", "+00:00"))
            end = datetime.fromisoformat(end_at.replace("Z", "+00:00"))
        except Exception as exc:
            raise ShortVideoPublishError("start_at/end_at must be ISO date/time values") from exc
        if start.tzinfo is None or end.tzinfo is None:
            raise ShortVideoPublishError("metric timestamps require timezones")
        start = start.astimezone(timezone.utc)
        end = end.astimezone(timezone.utc)
        if end <= start or end > datetime.now(timezone.utc):
            raise ShortVideoPublishError("metric interval must be completed and end after start")
        evidence = str(data.get("evidence") or "").strip()
        if not evidence or len(evidence) > 2000:
            raise ShortVideoPublishError("describe the measurement source")

        counts = {
            name: _int_metric(data.get(name), name)
            for name in (
                "views", "likes", "comments", "shares", "saves",
                "profile_visits", "link_clicks", "sales",
            )
        }
        avg_watch = data.get("avg_watch_seconds")
        completion = data.get("completion_rate_percent")
        for name, value, high in (
            ("avg_watch_seconds", avg_watch, 3600.0),
            ("completion_rate_percent", completion, 100.0),
        ):
            if value in (None, ""):
                continue
            try:
                value = float(value)
            except Exception as exc:
                raise ShortVideoPublishError(f"{name} must be numeric") from exc
            if value < 0 or value > high:
                raise ShortVideoPublishError(f"{name} is outside its valid range")
            if name == "avg_watch_seconds":
                avg_watch = value
            else:
                completion = value

        with self.lock, closing(self.db()) as c, c:
            pub = c.execute("SELECT * FROM publications WHERE id=?", (publication_id,)).fetchone()
            if not pub:
                raise ShortVideoPublishError("publication not found")
            overlap = c.execute(
                "SELECT 1 FROM metric_snapshots WHERE publication_id=? AND start_at<? AND end_at>?",
                (publication_id, end.isoformat(), start.isoformat()),
            ).fetchone()
            if overlap:
                raise ShortVideoPublishError("overlapping metric interval; use a new non-overlapping period")
            result = {
                "id": uuid.uuid4().hex,
                "publication_id": publication_id,
                "mission_id": pub["mission_id"],
                "video_id": pub["video_id"],
                "platform": pub["platform"],
                "url": pub["url"],
                "start_at": start.isoformat(),
                "end_at": end.isoformat(),
                **counts,
                "avg_watch_seconds": avg_watch if avg_watch not in ("", None) else None,
                "completion_rate_percent": completion if completion not in ("", None) else None,
                "evidence": evidence,
                "recorded_at": _now(),
                "verified": False,
            }
            c.execute(
                """INSERT INTO metric_snapshots
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    result["id"], publication_id, result["start_at"], result["end_at"],
                    result["views"], result["likes"], result["comments"], result["shares"],
                    result["saves"], result["avg_watch_seconds"], result["completion_rate_percent"],
                    result["profile_visits"], result["link_clicks"], result["sales"],
                    result["evidence"], result["recorded_at"],
                ),
            )
        feedback = self.build_feedback(result["mission_id"])
        auto_next = None
        if feedback.get("ready_for_next_batch"):
            try:
                auto_next = self._queue_next_batch_from_brief(result["mission_id"], feedback)
            except Exception as exc:
                auto_next = {"state": "DEFERRED", "error": str(exc)[:500]}
        result["feedback"] = feedback
        result["next_batch"] = auto_next
        return result

    def build_feedback(self, mission_id: str) -> dict[str, Any]:
        with self.lock, closing(self.db()) as c:
            pubs = [dict(x) for x in c.execute(
                "SELECT * FROM publications WHERE mission_id=? ORDER BY reported_at,id", (mission_id,)
            )]
            metrics = [dict(x) for x in c.execute(
                """SELECT m.*,p.video_id,p.platform,p.url
                   FROM metric_snapshots m
                   JOIN publications p ON p.id=m.publication_id
                   WHERE p.mission_id=? ORDER BY m.end_at,m.id""",
                (mission_id,),
            )]

        per_video: dict[str, dict[str, Any]] = {}
        for row in metrics:
            key = row["video_id"]
            agg = per_video.setdefault(
                key,
                {
                    "video_id": key,
                    "platforms": set(),
                    "views": 0,
                    "likes": 0,
                    "comments": 0,
                    "shares": 0,
                    "saves": 0,
                    "profile_visits": 0,
                    "link_clicks": 0,
                    "sales": 0,
                    "completion_samples": [],
                    "watch_samples": [],
                    "metric_intervals": 0,
                },
            )
            agg["platforms"].add(row["platform"])
            agg["metric_intervals"] += 1
            for name in ("views","likes","comments","shares","saves","profile_visits","link_clicks","sales"):
                agg[name] += int(row[name] or 0)
            if row["completion_rate_percent"] is not None:
                agg["completion_samples"].append(float(row["completion_rate_percent"]))
            if row["avg_watch_seconds"] is not None:
                agg["watch_samples"].append(float(row["avg_watch_seconds"]))

        scored = []
        for row in per_video.values():
            views = row["views"]
            engagement = row["likes"] + 2 * row["comments"] + 3 * row["shares"] + 2 * row["saves"]
            row["engagement_rate_percent"] = round(engagement / views * 100, 3) if views else None
            row["click_rate_percent"] = round(row["link_clicks"] / views * 100, 3) if views else None
            row["avg_completion_rate_percent"] = (
                round(sum(row["completion_samples"]) / len(row["completion_samples"]), 2)
                if row["completion_samples"] else None
            )
            row["avg_watch_seconds"] = (
                round(sum(row["watch_samples"]) / len(row["watch_samples"]), 2)
                if row["watch_samples"] else None
            )
            row["platforms"] = sorted(row["platforms"])
            row.pop("completion_samples", None)
            row.pop("watch_samples", None)
            score = (
                (row["avg_completion_rate_percent"] or 0) * 0.5
                + (row["engagement_rate_percent"] or 0) * 2
                + (row["click_rate_percent"] or 0) * 3
            )
            row["learning_score"] = round(score, 3)
            scored.append(row)

        scored.sort(key=lambda x: (-x["learning_score"], -x["views"], x["video_id"]))
        observed_videos = len(scored)
        total_views = sum(x["views"] for x in scored)
        ready = observed_videos >= 2 and len(metrics) >= 2 and total_views >= 20
        top = scored[:3]
        avoid = list(reversed(scored[-2:])) if len(scored) >= 3 else []
        brief = {
            "version": 1,
            "mission_id": mission_id,
            "publication_count": len(pubs),
            "metric_interval_count": len(metrics),
            "observed_video_count": observed_videos,
            "total_observed_views": total_views,
            "ready_for_next_batch": ready,
            "minimum_evidence_rule": "at least 2 videos with non-overlapping observed metrics and at least 20 combined observed views",
            "top_performers": top,
            "lowest_observed": avoid,
            "next_batch_guidance": (
                [
                    "Keep the same channel promise; vary hooks and pacing before changing niche.",
                    "Reuse characteristics of top performers, not copied scripts.",
                    "Do not infer causation from one small sample; treat this as iteration evidence.",
                    "Keep publish cadence bounded; do not automatically increase volume solely because views rose.",
                ]
                if ready else
                ["Collect more real post performance before changing the next batch based on metrics."]
            ),
            "truth_boundary": "observed platform metrics are user-reported evidence, not independently verified; correlation is not causation",
            "updated_at": _now(),
        }
        with self.lock, closing(self.db()) as c, c:
            c.execute(
                "INSERT OR REPLACE INTO feedback_briefs VALUES(?,?,?)",
                (mission_id, json.dumps(brief), brief["updated_at"]),
            )
        return brief

    def _queue_next_batch_from_brief(self, mission_id: str, brief: dict[str, Any]) -> dict[str, Any]:
        if not brief.get("ready_for_next_batch"):
            raise ShortVideoPublishError("not enough observed evidence for a performance-informed next batch")
        if self.automation is None:
            raise ShortVideoPublishError("automation queue is unavailable")
        with self.lock, closing(self.db()) as c:
            existing = c.execute(
                "SELECT * FROM next_batch_jobs WHERE source_mission_id=?", (mission_id,)
            ).fetchone()
        if existing:
            return {
                "source_mission_id": mission_id,
                "job_id": existing["job_id"],
                "state": "REUSED",
                "feedback": brief,
            }

        concise_feedback = json.dumps(
            {
                "top_performers": brief["top_performers"],
                "lowest_observed": brief["lowest_observed"],
                "guidance": brief["next_batch_guidance"],
                "evidence_counts": {
                    "videos": brief["observed_video_count"],
                    "intervals": brief["metric_interval_count"],
                    "views": brief["total_observed_views"],
                },
            },
            separators=(",", ":"),
        )
        job = self.automation.enqueue(
            "short_video_media_farm",
            {
                "channel_angle": "AI Agent Farm / build in public: AI agents, automations, useful workflows, transparent experiments",
                "platforms": "YouTube Shorts, TikTok, Instagram Reels, Facebook Reels",
                "batch_size": "7",
                "primary_cta": "Build toward an owned digital product or toolkit with approved direct checkout; affiliates only after approval",
                "notes": "Use observed performance only as bounded iteration evidence. Do fresh research. Do not copy old scripts, chase unrelated viral niches, or increase posting volume automatically.",
                "performance_feedback": concise_feedback,
            },
            [],
            priority=78,
            idempotency_key=f"short-video-next-batch:{mission_id}",
        )
        with self.lock, closing(self.db()) as c, c:
            c.execute(
                "INSERT INTO next_batch_jobs VALUES(?,?,?)",
                (mission_id, str(job.get("id") or ""), _now()),
            )
        return {
            "source_mission_id": mission_id,
            "job_id": job.get("id"),
            "state": job.get("state"),
            "feedback": brief,
        }

    def queue_next_batch(self, data: dict[str, Any]) -> dict[str, Any]:
        mission_id = str(data.get("mission_id") or "").strip()
        if data.get("confirm") != "QUEUE NEXT VIDEO BATCH":
            raise ShortVideoPublishError('confirm must equal "QUEUE NEXT VIDEO BATCH"')
        brief = self.build_feedback(mission_id)
        return self._queue_next_batch_from_brief(mission_id, brief)

    def _review_inventory(self) -> list[dict[str, Any]]:
        batches = []
        if not self.review_root.exists():
            return batches
        for receipt_path in sorted(
            self.review_root.glob("*/review_receipt.json"),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )[:50]:
            try:
                receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
            except Exception:
                continue
            if receipt.get("status") != "READY_FOR_REVIEW":
                continue
            mission_id = str(receipt.get("mission_id") or receipt_path.parent.name)
            videos = []
            with closing(self.db()) as db:
                approved = {
                    row["video_id"]: dict(row)
                    for row in db.execute(
                        "SELECT * FROM video_approvals WHERE mission_id=?",
                        (mission_id,),
                    )
                }
            for row in receipt.get("videos") or []:
                video_id = str(row.get("video_id") or "")
                videos.append({
                    "video_id": video_id,
                    "title": row.get("title"),
                    "duration_seconds": row.get("duration_seconds"),
                    "approved": video_id in approved,
                    "review_folder": str(receipt_path.parent / str(row.get("folder") or "")),
                })
            batches.append({
                "mission_id": mission_id,
                "fingerprint": receipt.get("fingerprint"),
                "video_count": len(videos),
                "videos": videos,
                "review_folder": str(receipt_path.parent),
            })
        return batches

    def snapshot(self) -> dict[str, Any]:
        with self.lock, closing(self.db()) as c:
            approvals = [dict(x) for x in c.execute(
                "SELECT * FROM video_approvals ORDER BY approved_at DESC LIMIT 100"
            )]
            for row in approvals:
                row["platforms"] = json.loads(row.pop("platforms_json"))
            packages = [dict(x) for x in c.execute(
                "SELECT * FROM upload_packages ORDER BY created_at DESC LIMIT 200"
            )]
            publications = [dict(x) for x in c.execute(
                "SELECT * FROM publications ORDER BY reported_at DESC LIMIT 200"
            )]
            metrics = [dict(x) for x in c.execute(
                "SELECT * FROM metric_snapshots ORDER BY recorded_at DESC LIMIT 300"
            )]
            feedback = [json.loads(x["data"]) for x in c.execute(
                "SELECT data FROM feedback_briefs ORDER BY updated_at DESC LIMIT 50"
            )]
            next_jobs = [dict(x) for x in c.execute(
                "SELECT * FROM next_batch_jobs ORDER BY created_at DESC LIMIT 50"
            )]
        return {
            "review_batches": self._review_inventory(),
            "approvals": approvals,
            "upload_packages": packages,
            "publications": publications,
            "metrics": metrics,
            "feedback": feedback,
            "next_batch_jobs": next_jobs,
            "platforms": [{"id": k, "label": PLATFORM_LABELS[k]} for k in PLATFORM_HOSTS],
            "external_publish_enabled": False,
            "truth_boundary": "prepared != uploaded; reported URL != independently verified live; metrics are observed/user-reported; next-batch feedback is evidence-bounded",
        }
