import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import tools.short_video_batch_launcher as launcher


class ShortVideoBatchLauncherTests(unittest.TestCase):
    def test_find_open_job_reuses_only_open_video_lane(self):
        snap = {
            "jobs": [
                {"id": "other", "pack_id": "passive_income_factory", "state": "RUNNING"},
                {"id": "done", "pack_id": launcher.PACK_ID, "state": "COMPLETE"},
                {"id": "video", "pack_id": launcher.PACK_ID, "state": "WAITING_HUMAN"},
            ]
        }
        self.assertEqual(launcher.find_open_job(snap)["id"], "video")

    def test_existing_open_job_is_not_duplicated(self):
        calls = []
        def fake_request(path, **kwargs):
            calls.append((path, kwargs))
            if path == "/api/bootstrap":
                return {"token": "x" * 32}
            if path == "/api/packs":
                return {"packs": [{"id": launcher.PACK_ID, "enabled": True}]}
            if path == "/api/automation":
                return {"jobs": [{"id": "job-1", "pack_id": launcher.PACK_ID, "state": "RUNNING"}]}
            raise AssertionError(path)

        with patch.object(launcher, "ensure_runtime", return_value={"ok": True, "mode": "ollama", "model": "qwen3:8b"}),              patch.object(launcher, "_request_json", side_effect=fake_request):
            result = launcher.queue_first_batch(start_if_needed=False)

        self.assertEqual(result["action"], "REUSED_OPEN_JOB")
        self.assertEqual(result["job"]["id"], "job-1")
        self.assertFalse(any(path == "/api/automation/enqueue" for path, _ in calls))

    def test_new_batch_posts_expected_pack_and_priority(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "config").mkdir()
            (root / "config" / "short_video_seed_topics.json").write_text(
                json.dumps({"topics": [{"id": "sv-001"}]}), encoding="utf-8"
            )
            bodies = []
            def fake_request(path, **kwargs):
                if path == "/api/bootstrap":
                    return {"token": "y" * 32}
                if path == "/api/packs":
                    return {"packs": [{"id": launcher.PACK_ID, "enabled": True}]}
                if path == "/api/automation":
                    return {"jobs": []}
                if path == "/api/automation/enqueue":
                    bodies.append(kwargs["body"])
                    return {"id": "new-job", "pack_id": launcher.PACK_ID, "state": "QUEUED", "mission_id": None}
                raise AssertionError(path)

            with patch.object(launcher, "ROOT", root),                  patch.object(launcher, "ensure_runtime", return_value={"ok": True, "mode": "ollama", "model": "qwen3:8b"}),                  patch.object(launcher, "_request_json", side_effect=fake_request):
                result = launcher.queue_first_batch(start_if_needed=False, priority=78)

            self.assertEqual(result["action"], "QUEUED_NEW_BATCH")
            self.assertEqual(result["seed_topic_count"], 1)
            self.assertEqual(bodies[0]["pack_id"], launcher.PACK_ID)
            self.assertEqual(bodies[0]["params"]["batch_size"], "7")
            self.assertEqual(bodies[0]["priority"], 78)
            state = json.loads((root / "data" / "short_video" / "first_batch_launch.json").read_text(encoding="utf-8"))
            self.assertEqual(state["job_id"], "new-job")
            self.assertIn("queued != researched", state["truth_boundary"])


if __name__ == "__main__":
    unittest.main()
