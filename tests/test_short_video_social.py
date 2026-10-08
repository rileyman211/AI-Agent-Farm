import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from engine.short_video_social import HttpResponse, ShortVideoSocialDesk, SocialConnectorError


class FakeTransport:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def request(self, method, url, *, headers=None, body=None):
        self.calls.append({
            "method": method,
            "url": url,
            "headers": dict(headers or {}),
            "body": body,
        })
        if not self.responses:
            raise AssertionError(f"unexpected request: {method} {url}")
        expected_method, contains, response = self.responses.pop(0)
        if method != expected_method:
            raise AssertionError(f"expected {expected_method}, got {method}")
        if contains not in url:
            raise AssertionError(f"expected URL containing {contains!r}, got {url!r}")
        return response


def J(data, status=200, headers=None):
    return HttpResponse(
        status=status,
        headers={str(k).lower(): str(v) for k, v in (headers or {}).items()},
        body=json.dumps(data).encode("utf-8"),
    )


class ShortVideoSocialDeskTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.upload_root = self.root / "uploads"
        self.mission = "mission-1"
        self.video = "video-1"
        self.config = self.root / "social_connectors.json"

    def tearDown(self):
        self.tmp.cleanup()

    def _write_config(self, connectors):
        self.config.write_text(
            json.dumps({"version": 1, "connectors": connectors}),
            encoding="utf-8",
        )

    def _package(self, platform):
        root = self.upload_root / self.mission / self.video / platform
        root.mkdir(parents=True, exist_ok=True)
        (root / f"{self.video}.mp4").write_bytes(b"video-bytes" * 100)
        (root / "captions.srt").write_text("1\n00:00:00,000 --> 00:00:01,000\nhi\n", encoding="utf-8")
        (root / "platform_caption_packet.md").write_text("# captions\n", encoding="utf-8")
        manifest = {
            "version": 1,
            "mission_id": self.mission,
            "video_id": self.video,
            "title": "ULTRON test video",
            "platform": platform,
            "state": "READY_FOR_MANUAL_UPLOAD",
            "external_publish_authorized": False,
        }
        (root / "upload_manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
        return root

    def _desk(self, responses):
        return ShortVideoSocialDesk(
            self.config,
            self.root / "social.sqlite3",
            self.upload_root,
            transport=FakeTransport(responses),
        )

    def test_youtube_private_upload_receipt_and_duplicate_suppression(self):
        self._write_config([{
            "id": "youtube_shorts",
            "kind": "youtube_data_api",
            "enabled": True,
            "api_base": "http://localhost",
            "access_token_env": "TEST_YT_TOKEN",
            "default_privacy": "private",
            "public_upload_audited": False,
        }])
        self._package("youtube_shorts")
        responses = [
            ("POST", "/upload/youtube/v3/videos", J({}, headers={"Location": "http://localhost/youtube-upload"})),
            ("PUT", "/youtube-upload", J({"id": "yt123"})),
            ("GET", "/youtube/v3/videos", J({
                "items": [{
                    "status": {"uploadStatus": "processed", "privacyStatus": "private"},
                    "processingDetails": {"processingStatus": "succeeded"},
                }]
            })),
        ]
        with patch.dict(os.environ, {"TEST_YT_TOKEN": "secret-token"}, clear=False):
            desk = self._desk(responses)
            plan = desk.plan({
                "mission_id": self.mission,
                "video_id": self.video,
                "platform": "youtube_shorts",
                "caption": "A private test upload.",
            })
            self.assertEqual(plan["state"], "AWAITING_PUBLISH_APPROVAL")
            receipt = desk.approve_and_execute({
                "plan_id": plan["id"],
                "confirm": "PUBLISH THIS APPROVED VIDEO",
            })
            self.assertEqual(receipt["state"], "UPLOADED_PRIVATE")
            self.assertEqual(receipt["platform_ref"], "yt123")
            self.assertIsNone(receipt["public_url"])
            self.assertNotIn("secret-token", json.dumps(desk.snapshot()))

            calls_before = len(desk.transport.calls)
            repeat = desk.approve_and_execute({
                "plan_id": plan["id"],
                "confirm": "PUBLISH THIS APPROVED VIDEO",
            })
            self.assertTrue(repeat["duplicate_suppressed"])
            self.assertEqual(len(desk.transport.calls), calls_before)

    def test_youtube_public_blocked_without_api_project_audit_flag(self):
        self._write_config([{
            "id": "youtube_shorts",
            "kind": "youtube_data_api",
            "enabled": True,
            "api_base": "http://localhost",
            "access_token_env": "TEST_YT_TOKEN",
            "default_privacy": "private",
            "public_upload_audited": False,
        }])
        self._package("youtube_shorts")
        with patch.dict(os.environ, {"TEST_YT_TOKEN": "secret-token"}, clear=False):
            desk = self._desk([])
            with self.assertRaisesRegex(SocialConnectorError, "public_upload_audited"):
                desk.plan({
                    "mission_id": self.mission,
                    "video_id": self.video,
                    "platform": "youtube_shorts",
                    "privacy": "public",
                })

    def test_tiktok_public_direct_post_requires_audit_and_confirms_public_id(self):
        base_cfg = {
            "id": "tiktok",
            "kind": "tiktok_content_posting",
            "enabled": True,
            "api_base": "http://localhost",
            "access_token_env": "TEST_TT_TOKEN",
            "default_privacy": "SELF_ONLY",
            "direct_post_audited": False,
            "ai_generated_default": True,
        }
        self._write_config([base_cfg])
        self._package("tiktok")
        with patch.dict(os.environ, {"TEST_TT_TOKEN": "tt-secret"}, clear=False):
            desk = self._desk([])
            with self.assertRaisesRegex(SocialConnectorError, "direct_post_audited"):
                desk.plan({
                    "mission_id": self.mission,
                    "video_id": self.video,
                    "platform": "tiktok",
                    "privacy": "PUBLIC_TO_EVERYONE",
                })

        base_cfg["direct_post_audited"] = True
        self._write_config([base_cfg])
        responses = [
            ("POST", "/creator_info/query/", J({
                "data": {
                    "creator_username": "ultronfarm",
                    "privacy_level_options": ["PUBLIC_TO_EVERYONE", "SELF_ONLY"],
                    "comment_disabled": False,
                    "duet_disabled": False,
                    "stitch_disabled": False,
                    "max_video_post_duration_sec": 300,
                },
                "error": {"code": "ok", "message": ""},
            })),
            ("POST", "/video/init/", J({
                "data": {
                    "publish_id": "pub-1",
                    "upload_url": "http://localhost/tiktok-upload",
                },
                "error": {"code": "ok", "message": ""},
            })),
            ("PUT", "/tiktok-upload", J({})),
            ("POST", "/status/fetch/", J({
                "data": {
                    "status": "PUBLISH_COMPLETE",
                    "publicaly_available_post_id": [987654321],
                    "uploaded_bytes": 1100,
                },
                "error": {"code": "ok", "message": ""},
            })),
        ]
        with patch.dict(os.environ, {"TEST_TT_TOKEN": "tt-secret"}, clear=False):
            desk = self._desk(responses)
            plan = desk.plan({
                "mission_id": self.mission,
                "video_id": self.video,
                "platform": "tiktok",
                "privacy": "PUBLIC_TO_EVERYONE",
                "caption": "AI farm experiment",
                "ai_generated": True,
            })
            receipt = desk.approve_and_execute({
                "plan_id": plan["id"],
                "confirm": "PUBLISH THIS APPROVED VIDEO",
            })
            self.assertEqual(receipt["state"], "PUBLISHED_CONFIRMED")
            self.assertEqual(
                receipt["public_url"],
                "https://www.tiktok.com/@ultronfarm/video/987654321",
            )
            self.assertTrue(receipt["details"]["is_aigc"])

    def test_instagram_requires_allowlisted_public_url_and_refreshes_permalink(self):
        self._write_config([{
            "id": "instagram_reels",
            "kind": "instagram_graph_reels",
            "enabled": True,
            "api_base": "http://localhost",
            "access_token_env": "TEST_IG_TOKEN",
            "user_id_env": "TEST_IG_USER",
            "graph_version_env": "TEST_META_VERSION",
            "allowed_video_url_hosts": ["cdn.example.com"],
            "share_to_feed": True,
        }])
        self._package("instagram_reels")
        env = {
            "TEST_IG_TOKEN": "ig-secret",
            "TEST_IG_USER": "ig-user-1",
            "TEST_META_VERSION": "v99.0",
        }
        with patch.dict(os.environ, env, clear=False):
            desk = self._desk([])
            with self.assertRaisesRegex(SocialConnectorError, "requires source_url"):
                desk.plan({
                    "mission_id": self.mission,
                    "video_id": self.video,
                    "platform": "instagram_reels",
                })

        responses = [
            ("POST", "/ig-user-1/media", J({"id": "container-1"})),
            ("GET", "/container-1?", J({"status_code": "FINISHED", "status": "ready"})),
            ("POST", "/ig-user-1/media_publish", J({"id": "ig-media-1"})),
            ("GET", "/ig-media-1?", J({"permalink": "https://www.instagram.com/reel/ABC123/"})),
        ]
        with patch.dict(os.environ, env, clear=False):
            desk = self._desk(responses)
            plan = desk.plan({
                "mission_id": self.mission,
                "video_id": self.video,
                "platform": "instagram_reels",
                "source_url": "https://cdn.example.com/video-1.mp4",
                "caption": "Rendered locally, hosted for Instagram fetch.",
            })
            first = desk.approve_and_execute({
                "plan_id": plan["id"],
                "confirm": "PUBLISH THIS APPROVED VIDEO",
            })
            self.assertEqual(first["state"], "API_ACCEPTED")
            refreshed = desk.refresh({"plan_id": plan["id"]})
            self.assertEqual(refreshed["state"], "PUBLISHED_CONFIRMED")
            self.assertEqual(refreshed["public_url"], "https://www.instagram.com/reel/ABC123/")

    def test_facebook_local_reel_upload_confirms_permalink(self):
        self._write_config([{
            "id": "facebook_reels",
            "kind": "facebook_graph_reels",
            "enabled": True,
            "api_base": "http://localhost",
            "access_token_env": "TEST_FB_TOKEN",
            "page_id_env": "TEST_FB_PAGE",
            "graph_version_env": "TEST_META_VERSION",
        }])
        self._package("facebook_reels")
        responses = [
            ("POST", "/page-1/video_reels", J({
                "video_id": "fb-video-1",
                "upload_url": "http://localhost/facebook-upload",
            })),
            ("POST", "/facebook-upload", J({"success": True})),
            ("POST", "/page-1/video_reels", J({"success": True})),
            ("GET", "/fb-video-1?", J({
                "status": {"video_status": "ready"},
                "permalink_url": "https://www.facebook.com/reel/123456",
            })),
        ]
        env = {
            "TEST_FB_TOKEN": "fb-secret",
            "TEST_FB_PAGE": "page-1",
            "TEST_META_VERSION": "v99.0",
        }
        recorded = []
        with patch.dict(os.environ, env, clear=False):
            desk = ShortVideoSocialDesk(
                self.config,
                self.root / "social.sqlite3",
                self.upload_root,
                transport=FakeTransport(responses),
                publication_recorder=lambda row: recorded.append(dict(row)) or {"id": "pub-ledger-1"},
            )
            plan = desk.plan({
                "mission_id": self.mission,
                "video_id": self.video,
                "platform": "facebook_reels",
                "caption": "ULTRON build in public.",
            })
            receipt = desk.approve_and_execute({
                "plan_id": plan["id"],
                "confirm": "PUBLISH THIS APPROVED VIDEO",
            })
            self.assertEqual(receipt["state"], "PUBLISHED_CONFIRMED")
            self.assertEqual(receipt["public_url"], "https://www.facebook.com/reel/123456")
            self.assertEqual(len(recorded), 1)
            self.assertEqual(recorded[0]["platform"], "facebook_reels")
            self.assertEqual(recorded[0]["url"], "https://www.facebook.com/reel/123456")
            self.assertEqual(receipt["publication_ledger"]["id"], "pub-ledger-1")


    def test_environment_override_can_enable_without_editing_tracked_config(self):
        self._write_config([{
            "id": "youtube_shorts",
            "kind": "youtube_data_api",
            "enabled": False,
            "api_base": "http://localhost",
            "access_token_env": "TEST_YT_TOKEN",
            "default_privacy": "private",
            "public_upload_audited": False,
        }])
        env = {
            "TEST_YT_TOKEN": "local-secret",
            "ULTRON_SOCIAL_ENABLE_YOUTUBE": "1",
        }
        with patch.dict(os.environ, env, clear=False):
            desk = self._desk([])
            status = next(x for x in desk.connector_status() if x["id"] == "youtube_shorts")
            self.assertTrue(status["enabled"])
            self.assertTrue(status["ready"])
            self.assertNotIn("local-secret", json.dumps(status))

    def test_audit_and_instagram_host_overrides_are_environment_only(self):
        self._write_config([
            {
                "id": "tiktok",
                "kind": "tiktok_content_posting",
                "enabled": False,
                "api_base": "http://localhost",
                "access_token_env": "TEST_TT_TOKEN",
                "default_privacy": "SELF_ONLY",
                "direct_post_audited": False,
            },
            {
                "id": "instagram_reels",
                "kind": "instagram_graph_reels",
                "enabled": False,
                "api_base": "http://localhost",
                "access_token_env": "TEST_IG_TOKEN",
                "user_id_env": "TEST_IG_USER",
                "graph_version_env": "TEST_META_VERSION",
                "allowed_video_url_hosts": [],
            },
        ])
        env = {
            "TEST_TT_TOKEN": "tt",
            "ULTRON_SOCIAL_ENABLE_TIKTOK": "1",
            "ULTRON_TIKTOK_DIRECT_POST_AUDITED": "1",
            "TEST_IG_TOKEN": "ig",
            "TEST_IG_USER": "ig1",
            "TEST_META_VERSION": "v99.0",
            "ULTRON_SOCIAL_ENABLE_INSTAGRAM": "1",
            "ULTRON_INSTAGRAM_ALLOWED_VIDEO_HOSTS": "cdn.example.com;media.example.com",
        }
        with patch.dict(os.environ, env, clear=False):
            desk = self._desk([])
            tt = desk._connector("tiktok")
            ig = desk._connector("instagram_reels")
            self.assertTrue(tt["direct_post_audited"])
            self.assertEqual(
                ig["allowed_video_url_hosts"],
                ["cdn.example.com", "media.example.com"],
            )

    def test_disabled_connector_exposes_required_env_names_without_secrets(self):
        self._write_config([{
            "id": "youtube_shorts",
            "kind": "youtube_data_api",
            "enabled": False,
            "access_token_env": "ULTRON_YOUTUBE_ACCESS_TOKEN",
        }])
        desk = self._desk([])
        status = next(x for x in desk.connector_status() if x["id"] == "youtube_shorts")
        self.assertFalse(status["enabled"])
        self.assertFalse(status["ready"])
        self.assertIn("ULTRON_YOUTUBE_ACCESS_TOKEN", status["credential_envs"])
        self.assertFalse(status["secrets_persisted"])


if __name__ == "__main__":
    unittest.main()
