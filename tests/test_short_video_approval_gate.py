import unittest

from engine.short_video_review import validate_short_video_review_for_approval


class ShortVideoApprovalGateTests(unittest.TestCase):
    def test_cannot_approve_before_rendered_review_ready(self):
        mission = {
            "workflow_pack": {"pack_id": "short_video_media_farm"},
            "short_video_review": {
                "status": "RENDERING",
                "external_publish_authorized": False,
            },
        }
        with self.assertRaisesRegex(RuntimeError, "READY_FOR_REVIEW"):
            validate_short_video_review_for_approval(mission)

    def test_ready_review_passes_without_publish_authorization(self):
        mission = {
            "workflow_pack": {"pack_id": "short_video_media_farm"},
            "short_video_review": {
                "status": "READY_FOR_REVIEW",
                "external_publish_authorized": False,
                "video_count": 7,
            },
        }
        validate_short_video_review_for_approval(mission)

    def test_review_packet_may_not_pre_authorize_publishing(self):
        mission = {
            "workflow_pack": {"pack_id": "short_video_media_farm"},
            "short_video_review": {
                "status": "READY_FOR_REVIEW",
                "external_publish_authorized": True,
            },
        }
        with self.assertRaisesRegex(RuntimeError, "may not pre-authorize"):
            validate_short_video_review_for_approval(mission)

    def test_non_video_mission_is_unchanged(self):
        mission = {
            "workflow_pack": {"pack_id": "passive_income_factory"},
            "short_video_review": {},
        }
        validate_short_video_review_for_approval(mission)


if __name__ == "__main__":
    unittest.main()
