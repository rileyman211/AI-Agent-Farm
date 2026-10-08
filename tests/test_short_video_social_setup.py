import unittest
from unittest.mock import patch

import tools.short_video_social_setup as setup


class ShortVideoSocialSetupTests(unittest.TestCase):
    def test_youtube_audit_gate_does_not_require_token_reentry(self):
        writes = []
        with patch.object(setup, "_yes", return_value=True), \
             patch.object(setup, "_set_user_env", side_effect=lambda k, v: writes.append((k, v))):
            setup.audit("youtube_shorts")
        self.assertEqual(writes, [("ULTRON_YOUTUBE_PUBLIC_UPLOAD_AUDITED", "1")])

    def test_tiktok_audit_gate_can_be_disabled(self):
        writes = []
        with patch.object(setup, "_yes", return_value=False), \
             patch.object(setup, "_set_user_env", side_effect=lambda k, v: writes.append((k, v))):
            setup.audit("tiktok")
        self.assertEqual(writes, [("ULTRON_TIKTOK_DIRECT_POST_AUDITED", "0")])

    def test_other_platforms_are_rejected(self):
        with self.assertRaises(SystemExit):
            setup.audit("instagram_reels")


if __name__ == "__main__":
    unittest.main()
