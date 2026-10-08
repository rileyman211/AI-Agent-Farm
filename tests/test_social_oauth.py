import json
import tempfile
import unittest
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from engine.social_oauth import OAuthBootstrapError, SocialOAuthBootstrap


class FakeStore:
    def __init__(self, values=None):
        self.values = dict(values or {})

    def get(self, name):
        return self.values.get(name, "")

    def set(self, name, value):
        self.values[name] = str(value)


class FakeTransport:
    def __init__(self, response):
        self.response = response
        self.calls = []

    def post_form(self, url, fields):
        self.calls.append((url, dict(fields)))
        return dict(self.response)


class SocialOAuthBootstrapTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.config = self.root / "social_connectors.json"
        self.config.write_text(json.dumps({
            "version": 1,
            "connectors": [
                {
                    "id": "youtube_shorts",
                    "auth_url": "https://accounts.google.com/o/oauth2/v2/auth",
                    "token_url": "http://localhost/google-token",
                    "oauth_scopes": [
                        "https://www.googleapis.com/auth/youtube.upload",
                        "https://www.googleapis.com/auth/youtube.readonly",
                    ],
                    "access_token_env": "YT_ACCESS",
                    "refresh_token_env": "YT_REFRESH",
                    "client_id_env": "YT_CLIENT",
                    "client_secret_env": "YT_SECRET",
                    "access_token_expires_at_env": "YT_EXP",
                },
                {
                    "id": "tiktok",
                    "auth_url": "https://www.tiktok.com/v2/auth/authorize/",
                    "token_url": "http://localhost/tiktok-token",
                    "oauth_scopes": ["video.publish"],
                    "access_token_env": "TT_ACCESS",
                    "refresh_token_env": "TT_REFRESH",
                    "refresh_token_expires_at_env": "TT_REFRESH_EXP",
                    "client_key_env": "TT_KEY",
                    "client_secret_env": "TT_SECRET",
                    "access_token_expires_at_env": "TT_EXP",
                },
            ],
        }), encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def test_google_authorization_uses_loopback_pkce_offline_and_minimum_scopes(self):
        store = FakeStore({"YT_CLIENT": "google-client.apps.example"})
        oauth = SocialOAuthBootstrap(self.config, credential_store=store)
        req = oauth.build_authorization(
            "youtube_shorts",
            "http://127.0.0.1:45678/oauth2/callback",
            state="state-123",
            verifier="A" * 64,
        )
        parsed = urlparse(req["authorization_url"])
        qs = parse_qs(parsed.query)
        self.assertEqual(parsed.scheme, "https")
        self.assertEqual(parsed.hostname, "accounts.google.com")
        self.assertEqual(qs["client_id"], ["google-client.apps.example"])
        self.assertEqual(qs["state"], ["state-123"])
        self.assertEqual(qs["access_type"], ["offline"])
        self.assertEqual(qs["prompt"], ["consent"])
        self.assertEqual(qs["code_challenge_method"], ["S256"])
        self.assertNotEqual(qs["code_challenge"][0], "A" * 64)
        scopes = set(qs["scope"][0].split())
        self.assertEqual(scopes, {
            "https://www.googleapis.com/auth/youtube.upload",
            "https://www.googleapis.com/auth/youtube.readonly",
        })

    def test_google_exchange_and_persist_refresh_token(self):
        store = FakeStore({
            "YT_CLIENT": "google-client",
            "YT_SECRET": "google-secret",
        })
        transport = FakeTransport({
            "access_token": "access-1",
            "refresh_token": "refresh-1",
            "expires_in": 3600,
            "scope": (
                "https://www.googleapis.com/auth/youtube.upload "
                "https://www.googleapis.com/auth/youtube.readonly"
            ),
            "token_type": "Bearer",
        })
        oauth = SocialOAuthBootstrap(
            self.config,
            transport=transport,
            credential_store=store,
        )
        bundle = oauth.exchange_code(
            "youtube_shorts",
            code="auth-code",
            redirect_uri="http://127.0.0.1:45678/oauth2/callback",
            code_verifier="B" * 64,
        )
        self.assertEqual(bundle["access_token"], "access-1")
        url, fields = transport.calls[0]
        self.assertIn("/google-token", url)
        self.assertEqual(fields["grant_type"], "authorization_code")
        self.assertEqual(fields["code_verifier"], "B" * 64)
        self.assertEqual(fields["client_secret"], "google-secret")

        saved = oauth.persist_token_bundle("youtube_shorts", bundle)
        self.assertTrue(saved["authorized"])
        self.assertTrue(saved["refresh_token_present"])
        self.assertEqual(store.get("YT_ACCESS"), "access-1")
        self.assertEqual(store.get("YT_REFRESH"), "refresh-1")
        self.assertEqual(store.get("ULTRON_SOCIAL_ENABLE_YOUTUBE"), "1")
        self.assertTrue(store.get("YT_EXP"))
        self.assertNotIn("access-1", json.dumps(saved))
        self.assertNotIn("refresh-1", json.dumps(saved))

    def test_tiktok_authorization_uses_hex_pkce_and_video_publish_scope(self):
        store = FakeStore({"TT_KEY": "tt-client-key", "TT_SECRET": "tt-secret"})
        oauth = SocialOAuthBootstrap(self.config, credential_store=store)
        verifier = "C" * 64
        req = oauth.build_authorization(
            "tiktok",
            "http://127.0.0.1:45679/callback/",
            state="tt-state",
            verifier=verifier,
        )
        parsed = urlparse(req["authorization_url"])
        qs = parse_qs(parsed.query)
        self.assertEqual(parsed.hostname, "www.tiktok.com")
        self.assertEqual(qs["client_key"], ["tt-client-key"])
        self.assertEqual(qs["scope"], ["video.publish"])
        self.assertEqual(qs["state"], ["tt-state"])
        self.assertEqual(qs["code_challenge_method"], ["S256"])
        challenge = qs["code_challenge"][0]
        self.assertEqual(len(challenge), 64)
        int(challenge, 16)

    def test_tiktok_exchange_persists_rotatable_bundle(self):
        store = FakeStore({"TT_KEY": "tt-key", "TT_SECRET": "tt-secret"})
        transport = FakeTransport({
            "access_token": "tt-access",
            "refresh_token": "tt-refresh",
            "expires_in": 86400,
            "refresh_expires_in": 31536000,
            "scope": "video.publish",
            "token_type": "Bearer",
        })
        oauth = SocialOAuthBootstrap(
            self.config,
            transport=transport,
            credential_store=store,
        )
        bundle = oauth.exchange_code(
            "tiktok",
            code="tt-code",
            redirect_uri="http://127.0.0.1:45679/callback/",
            code_verifier="D" * 64,
        )
        _, fields = transport.calls[0]
        self.assertEqual(fields["client_key"], "tt-key")
        self.assertEqual(fields["client_secret"], "tt-secret")
        self.assertEqual(fields["grant_type"], "authorization_code")
        self.assertEqual(fields["code_verifier"], "D" * 64)
        saved = oauth.persist_token_bundle("tiktok", bundle)
        self.assertEqual(store.get("TT_ACCESS"), "tt-access")
        self.assertEqual(store.get("TT_REFRESH"), "tt-refresh")
        self.assertTrue(store.get("TT_EXP"))
        self.assertTrue(store.get("TT_REFRESH_EXP"))
        self.assertEqual(store.get("ULTRON_SOCIAL_ENABLE_TIKTOK"), "1")
        self.assertTrue(saved["refresh_token_present"])

    def test_required_scope_refusal_fails_closed(self):
        store = FakeStore()
        oauth = SocialOAuthBootstrap(self.config, credential_store=store)
        with self.assertRaisesRegex(OAuthBootstrapError, "required OAuth scope"):
            oauth.persist_token_bundle("tiktok", {
                "access_token": "token",
                "refresh_token": "refresh",
                "expires_in": 86400,
                "scope": "user.info.basic",
            })
        self.assertFalse(store.get("TT_ACCESS"))

    def test_callback_state_must_match(self):
        oauth = SocialOAuthBootstrap(self.config, credential_store=FakeStore())
        oauth.verify_callback_state("same", "same")
        with self.assertRaisesRegex(OAuthBootstrapError, "state mismatch"):
            oauth.verify_callback_state("expected", "wrong")


if __name__ == "__main__":
    unittest.main()
