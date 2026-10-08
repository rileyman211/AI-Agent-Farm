import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from engine.short_video_publish import ShortVideoPublishDesk, ShortVideoPublishError


class _Automation:
    def __init__(self):
        self.calls = []

    def enqueue(self, pack_id, params, inputs, **kwargs):
        self.calls.append((pack_id, params, inputs, kwargs))
        return {"id": "job-next-1", "state": "QUEUED", "pack_id": pack_id}


class ShortVideoPublishDeskTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.review_root = self.root / "reviews"
        self.upload_root = self.root / "uploads"
        self.automation = _Automation()
        self.desk = ShortVideoPublishDesk(
            self.root / "publish.sqlite3",
            self.review_root,
            self.upload_root,
            automation=self.automation,
        )
        self.mission = "mission-1"
        self.video_ids = ["video_001", "video_002"]
        mission_root = self.review_root / self.mission
        mission_root.mkdir(parents=True)
        videos = []
        for vid in self.video_ids:
            folder = mission_root / vid
            folder.mkdir()
            (folder / f"{vid}.mp4").write_bytes(b"fake-mp4-bytes")
            (folder / "captions.srt").write_text(
                "1\n00:00:00,000 --> 00:00:01,000\nTest caption\n", encoding="utf-8"
            )
            (folder / "platform_caption_packet.md").write_text(
                "# Captions\nYouTube Shorts: test\nTikTok: test\nInstagram Reels: test\nFacebook Reels: test\n",
                encoding="utf-8",
            )
            videos.append({
                "video_id": vid,
                "title": f"Title {vid}",
                "folder": vid,
                "mp4": f"{vid}.mp4",
                "captions": "captions.srt",
                "duration_seconds": 30,
                "bytes": 14,
                "narration": "none",
            })
        (mission_root / "review_receipt.json").write_text(
            json.dumps({
                "version": 1,
                "status": "READY_FOR_REVIEW",
                "mission_id": self.mission,
                "fingerprint": "fp-1",
                "video_count": 2,
                "videos": videos,
                "external_publish_authorized": False,
            }),
            encoding="utf-8",
        )

    def tearDown(self):
        self.tmp.cleanup()

    def _approve(self, video_id):
        return self.desk.approve_video({
            "mission_id": self.mission,
            "video_id": video_id,
            "platforms": ["youtube_shorts", "tiktok"],
            "confirm": "APPROVE VIDEO FOR MANUAL UPLOAD",
            "note": "Approved after watching local MP4.",
        })

    def _publish(self, video_id, platform, url):
        self.desk.prepare_upload({
            "mission_id": self.mission,
            "video_id": video_id,
            "platform": platform,
        })
        now = datetime.now(timezone.utc) - timedelta(hours=2)
        return self.desk.report_publication({
            "mission_id": self.mission,
            "video_id": video_id,
            "platform": platform,
            "url": url,
            "published_at": now.isoformat(),
            "confirmed_public": True,
        })

    def _metrics(self, publication_id, views, offset_hours):
        now = datetime.now(timezone.utc)
        start = now - timedelta(hours=offset_hours + 1)
        end = now - timedelta(hours=offset_hours)
        return self.desk.record_metrics({
            "publication_id": publication_id,
            "start_at": start.isoformat(),
            "end_at": end.isoformat(),
            "views": views,
            "likes": 5,
            "comments": 2,
            "shares": 1,
            "saves": 1,
            "avg_watch_seconds": 18.2,
            "completion_rate_percent": 61.5,
            "profile_visits": 3,
            "link_clicks": 2,
            "sales": 0,
            "evidence": "Observed in platform analytics screen.",
            "confirmed_observed": True,
        })

    def test_individual_approval_required_before_package(self):
        with self.assertRaisesRegex(ShortVideoPublishError, "individually approved"):
            self.desk.prepare_upload({
                "mission_id": self.mission,
                "video_id": "video_001",
                "platform": "youtube_shorts",
            })
        approval = self._approve("video_001")
        self.assertFalse(approval["external_publish_authorized"])
        package = self.desk.prepare_upload({
            "mission_id": self.mission,
            "video_id": "video_001",
            "platform": "youtube_shorts",
        })
        self.assertEqual(package["state"], "READY_FOR_MANUAL_UPLOAD")
        self.assertFalse(package["external_publish_authorized"])
        folder = Path(package["folder"])
        self.assertTrue((folder / "video_001.mp4").is_file())
        self.assertTrue((folder / "captions.srt").is_file())
        self.assertTrue((folder / "upload_manifest.json").is_file())

    def test_reported_url_must_match_platform(self):
        self._approve("video_001")
        self.desk.prepare_upload({
            "mission_id": self.mission,
            "video_id": "video_001",
            "platform": "youtube_shorts",
        })
        now = datetime.now(timezone.utc) - timedelta(hours=1)
        with self.assertRaisesRegex(ShortVideoPublishError, "does not match"):
            self.desk.report_publication({
                "mission_id": self.mission,
                "video_id": "video_001",
                "platform": "youtube_shorts",
                "url": "https://tiktok.com/@example/video/123",
                "published_at": now.isoformat(),
                "confirmed_public": True,
            })

    def test_metrics_create_feedback_and_queue_one_next_batch(self):
        self._approve("video_001")
        self._approve("video_002")
        p1 = self._publish("video_001", "youtube_shorts", "https://youtube.com/shorts/abc123")
        p2 = self._publish("video_002", "tiktok", "https://www.tiktok.com/@example/video/123456")
        self._metrics(p1["id"], 40, 4)
        self._metrics(p2["id"], 30, 2)

        brief = self.desk.build_feedback(self.mission)
        self.assertTrue(brief["ready_for_next_batch"])
        self.assertEqual(brief["observed_video_count"], 2)
        self.assertEqual(brief["total_observed_views"], 70)
        self.assertEqual(len(brief["top_performers"]), 2)

        self.assertEqual(len(self.automation.calls), 1)
        queued = self.desk.queue_next_batch({
            "mission_id": self.mission,
            "confirm": "QUEUE NEXT VIDEO BATCH",
        })
        self.assertEqual(queued["job_id"], "job-next-1")
        self.assertEqual(queued["state"], "REUSED")
        self.assertEqual(len(self.automation.calls), 1)
        pack_id, params, _, kwargs = self.automation.calls[0]
        self.assertEqual(pack_id, "short_video_media_farm")
        self.assertIn("top_performers", params["performance_feedback"])
        self.assertEqual(kwargs["idempotency_key"], f"short-video-next-batch:{self.mission}")

        reused = self.desk.queue_next_batch({
            "mission_id": self.mission,
            "confirm": "QUEUE NEXT VIDEO BATCH",
        })
        self.assertEqual(reused["state"], "REUSED")
        self.assertEqual(len(self.automation.calls), 1)

    def test_next_batch_is_blocked_without_minimum_evidence(self):
        self._approve("video_001")
        p1 = self._publish("video_001", "youtube_shorts", "https://youtu.be/abc123")
        self._metrics(p1["id"], 100, 2)
        brief = self.desk.build_feedback(self.mission)
        self.assertFalse(brief["ready_for_next_batch"])
        with self.assertRaisesRegex(ShortVideoPublishError, "not enough observed evidence"):
            self.desk.queue_next_batch({
                "mission_id": self.mission,
                "confirm": "QUEUE NEXT VIDEO BATCH",
            })
        self.assertEqual(len(self.automation.calls), 0)

    def test_metric_intervals_may_not_overlap(self):
        self._approve("video_001")
        pub = self._publish("video_001", "youtube_shorts", "https://youtube.com/shorts/overlap1")
        now = datetime.now(timezone.utc)
        payload = {
            "publication_id": pub["id"],
            "start_at": (now - timedelta(hours=3)).isoformat(),
            "end_at": (now - timedelta(hours=2)).isoformat(),
            "views": 20,
            "evidence": "Observed analytics.",
            "confirmed_observed": True,
        }
        self.desk.record_metrics(payload)
        payload["start_at"] = (now - timedelta(hours=2, minutes=30)).isoformat()
        payload["end_at"] = (now - timedelta(hours=1, minutes=30)).isoformat()
        with self.assertRaisesRegex(ShortVideoPublishError, "overlapping"):
            self.desk.record_metrics(payload)


if __name__ == "__main__":
    unittest.main()
