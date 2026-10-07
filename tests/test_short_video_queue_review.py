import threading
import unittest
from unittest.mock import patch
from unittest.mock import Mock

from engine.queueing import AutomationQueue


class _Store:
    def __init__(self, mission):
        self.lock = threading.RLock()
        self.state = {"missions": [mission]}
        self.events = []

    def save(self):
        return None

    def event(self, kind, message, mission_id=None, **kwargs):
        self.events.append({
            "kind": kind,
            "message": message,
            "mission_id": mission_id,
            **kwargs,
        })


class _Workspace:
    def __init__(self):
        self.audit = []

    def root(self, mission_id):
        from pathlib import Path
        return Path("/tmp") / mission_id / "workspace"

    def runtime_write_json(self, mission_id, rel, payload):
        row = {
            "tool": "runtime_write_json",
            "path": rel,
            "sha256": "abc123",
            "host_owned": True,
        }
        self.audit.append((mission_id, rel, payload))
        return row


class ShortVideoQueueReviewTests(unittest.TestCase):
    def _queue(self, mission):
        queue = AutomationQueue.__new__(AutomationQueue)
        queue.store = _Store(mission)
        queue.engine = type("Engine", (), {"workspace": _Workspace()})()
        queue._short_video_review_failures = set()
        queue._short_video_review_inflight = set()
        queue._short_video_review_lock = threading.RLock()
        queue.short_video_review = Mock()
        queue.short_video_review._fingerprint.return_value = "fingerprint-1"
        return queue

    def test_review_builder_runs_at_awaiting_approval(self):
        mission = {
            "id": "m1",
            "status": "AWAITING_APPROVAL",
            "workflow_pack": {"pack_id": "short_video_media_farm"},
            "host_quality": {"decision": "PASS"},
            "host_audit": [],
        }
        queue = self._queue(mission)
        queue.short_video_review.build.return_value = {
            "status": "READY_FOR_REVIEW",
            "fingerprint": "fingerprint-1",
            "video_count": 7,
            "review_root": "data/short_video_reviews/m1",
            "warnings": [],
            "external_publish_authorized": False,
            "reused": False,
        }

        with patch("engine.queueing.threading.Thread") as thread_cls:
            thread = thread_cls.return_value
            result = queue._ensure_short_video_review(mission)

        self.assertEqual(result["status"], "RENDERING")
        self.assertEqual(mission["status"], "AWAITING_APPROVAL")
        self.assertEqual(mission["short_video_review"]["status"], "RENDERING")
        self.assertFalse(mission["short_video_review"]["external_publish_authorized"])
        thread.start.assert_called_once()

        queue._short_video_review_worker("m1", "fingerprint-1", "m1:fingerprint-1")
        self.assertEqual(mission["short_video_review"]["status"], "READY_FOR_REVIEW")
        self.assertEqual(len(mission["host_audit"]), 1)
        self.assertTrue(any(e["kind"] == "SHORT_VIDEO_REVIEW" for e in queue.store.events))

    def test_render_failure_keeps_human_gate_and_is_bounded(self):
        mission = {
            "id": "m2",
            "status": "AWAITING_APPROVAL",
            "workflow_pack": {"pack_id": "short_video_media_farm"},
            "host_quality": {"decision": "PASS"},
            "host_audit": [],
        }
        queue = self._queue(mission)
        queue.short_video_review.build.side_effect = RuntimeError("ffmpeg unavailable")

        queue._short_video_review_worker("m2", "fingerprint-1", "m2:fingerprint-1")
        second = queue._ensure_short_video_review(mission)

        self.assertIsNone(second)
        self.assertEqual(mission["status"], "AWAITING_APPROVAL")
        self.assertEqual(mission["short_video_review"]["status"], "BLOCKED")
        self.assertIn("ffmpeg unavailable", mission["short_video_review"]["error"])
        self.assertEqual(queue.short_video_review.build.call_count, 1)
        self.assertEqual(len(queue._short_video_review_failures), 1)
        self.assertTrue(any(
            e["kind"] == "SHORT_VIDEO_REVIEW" and "blocked" in e["message"]
            for e in queue.store.events
        ))

    def test_non_video_missions_are_ignored(self):
        mission = {
            "id": "m3",
            "status": "AWAITING_APPROVAL",
            "workflow_pack": {"pack_id": "passive_income_factory"},
            "host_quality": {"decision": "PASS"},
        }
        queue = self._queue(mission)
        self.assertIsNone(queue._ensure_short_video_review(mission))
        queue.short_video_review.build.assert_not_called()


if __name__ == "__main__":
    unittest.main()
