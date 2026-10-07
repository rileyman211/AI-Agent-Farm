import threading
import unittest

from engine.runner import WorkflowEngine


class _Store:
    def __init__(self, mission):
        self.lock = threading.RLock()
        self.state = {
            "missions": [mission],
            "metrics": {
                "approvals": 0,
                "approval_stale": 0,
            },
        }
        self.events = []

    def save(self):
        return None

    def event(self, kind, message, mission_id=None, **kwargs):
        self.events.append((kind, message, mission_id, kwargs))


class _Workspace:
    def list_files(self, mission_id, include_preview=False):
        return [
            {"path": "output/render_manifest.json", "size": 100, "sha256": "renderhash"},
            {"path": "output/platform_captions.md", "size": 100, "sha256": "captionhash"},
        ]

    def current_hash(self, mission_id, rel):
        return "hash-" + rel.replace("/", "-")

    def runtime_write_json(self, mission_id, rel, payload):
        return {
            "tool": "runtime_write_json",
            "path": rel,
            "sha256": "receipt-sha",
            "host_owned": True,
        }


class ShortVideoApprovalGateTests(unittest.TestCase):
    def _engine(self, review=None):
        mission = {
            "id": "video-mission",
            "status": "AWAITING_APPROVAL",
            "run_mode": "manual",
            "host_quality": {"decision": "PASS"},
            "workflow_pack": {"pack_id": "short_video_media_farm"},
            "short_video_review": review or {},
            "host_audit": [],
            "approval": {"status": "NOT_REQUESTED"},
            "approval_history": [],
        }
        engine = WorkflowEngine.__new__(WorkflowEngine)
        engine.store = _Store(mission)
        engine.workspace = _Workspace()
        engine._workers = {}
        return engine, mission

    def test_cannot_approve_before_rendered_review_ready(self):
        engine, mission = self._engine({"status": "RENDERING", "external_publish_authorized": False})
        with self.assertRaisesRegex(RuntimeError, "READY_FOR_REVIEW"):
            engine.approve(mission["id"])
        self.assertEqual(mission["status"], "AWAITING_APPROVAL")
        self.assertEqual(engine.store.state["metrics"]["approvals"], 0)

    def test_ready_review_can_be_approved_without_publish_authorization(self):
        engine, mission = self._engine({
            "status": "READY_FOR_REVIEW",
            "external_publish_authorized": False,
            "video_count": 7,
        })
        result = engine.approve(mission["id"], note="Reviewed local MP4 batch.")
        self.assertEqual(result["approval"]["status"], "APPROVED")
        self.assertEqual(result["status"], "PAUSED")
        self.assertEqual(result["next_stage_id"], "ship")
        self.assertEqual(engine.store.state["metrics"]["approvals"], 1)

    def test_review_packet_may_not_pre_authorize_publishing(self):
        engine, mission = self._engine({
            "status": "READY_FOR_REVIEW",
            "external_publish_authorized": True,
        })
        with self.assertRaisesRegex(RuntimeError, "may not pre-authorize"):
            engine.approve(mission["id"])


if __name__ == "__main__":
    unittest.main()
