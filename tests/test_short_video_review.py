import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from engine.short_video_review import ShortVideoReviewBuilder, ShortVideoReviewError


class ShortVideoReviewBuilderTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.workspace = self.root / "runs" / "mission-1" / "workspace"
        (self.workspace / "output").mkdir(parents=True)
        (self.workspace / "meta").mkdir(parents=True)
        manifest = {
            "version": 1,
            "videos": [
                {
                    "id": "video_001",
                    "title": "The AI farm failed",
                    "width": 360,
                    "height": 640,
                    "fps": 24,
                    "scenes": [
                        {"duration_seconds": 1.0, "text": "It failed.", "voiceover": "It failed."},
                        {"duration_seconds": 1.0, "text": "Then I fixed it.", "voiceover": "Then I fixed it."}
                    ]
                }
            ]
        }
        (self.workspace / "output" / "render_manifest.json").write_text(
            json.dumps(manifest), encoding="utf-8"
        )
        (self.workspace / "output" / "platform_captions.md").write_text(
            "# Captions\nYouTube Shorts: failure loop demo", encoding="utf-8"
        )
        (self.workspace / "meta" / "quality_report.json").write_text(
            json.dumps({"decision": "PASS"}), encoding="utf-8"
        )
        self.mission = {
            "id": "mission-1",
            "workflow_pack": {"pack_id": "short_video_media_farm"},
            "host_quality": {"decision": "PASS"}
        }

    def tearDown(self):
        self.tmp.cleanup()

    def test_build_creates_mp4_captions_destinations_and_receipt(self):
        if not shutil.which("ffmpeg"):
            self.skipTest("ffmpeg unavailable")
        builder = ShortVideoReviewBuilder(self.root)
        with patch.object(builder, "_choose_narration", return_value="none"):
            receipt = builder.build(self.mission, self.workspace)
        review = self.root / "data" / "short_video_reviews" / "mission-1"
        video = review / "video_001"
        self.assertEqual(receipt["status"], "READY_FOR_REVIEW")
        self.assertEqual(receipt["video_count"], 1)
        self.assertTrue((video / "video_001.mp4").is_file())
        self.assertGreater((video / "video_001.mp4").stat().st_size, 0)
        self.assertTrue((video / "captions.srt").is_file())
        self.assertIn(
            "00:00:00,000 --> 00:00:01,000",
            (video / "captions.srt").read_text(encoding="utf-8")
        )
        destinations = json.loads((video / "destinations.json").read_text(encoding="utf-8"))
        self.assertEqual(len(destinations["destinations"]), 4)
        self.assertFalse(destinations["external_publish_authorized"])
        review_json = json.loads((video / "review.json").read_text(encoding="utf-8"))
        self.assertTrue(review_json["rendered"])
        self.assertFalse(review_json["published"])
        self.assertTrue(review_json["approval_required"])

    def test_same_fingerprint_reuses_existing_review(self):
        if not shutil.which("ffmpeg"):
            self.skipTest("ffmpeg unavailable")
        builder = ShortVideoReviewBuilder(self.root)
        with patch.object(builder, "_choose_narration", return_value="none"):
            first = builder.build(self.mission, self.workspace)
            second = builder.build(self.mission, self.workspace)
        self.assertFalse(first["reused"])
        self.assertTrue(second["reused"])
        self.assertEqual(first["fingerprint"], second["fingerprint"])

    def test_requires_host_quality_pass(self):
        builder = ShortVideoReviewBuilder(self.root)
        bad = dict(self.mission)
        bad["host_quality"] = {"decision": "REVISE"}
        with self.assertRaises(ShortVideoReviewError):
            builder.build(bad, self.workspace)


if __name__ == "__main__":
    unittest.main()
