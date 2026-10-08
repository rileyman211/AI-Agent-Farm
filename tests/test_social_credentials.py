import os
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

from engine.social_credentials import (
    CredentialRefreshError,
    EnvironmentCredentialStore,
    SocialCredentialManager,
    iso,
    utcnow,
)
from engine.short_video_social import HttpResponse
from engine.short_video_social_supervisor import ShortVideoSocialSupervisor


class FakeStore(EnvironmentCredentialStore):
    def __init__(self, values=None):
        self.values = dict(values or {})

    def get(self, name):
        return self.values.get(name, "")

    def set(self, name, value):
        self.values[name] = str(value)


class FakeTransport:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def request(self, method, url, *, headers=None, body=None):
        self.calls.append((method, url, headers or {}, body))
        if not self.responses:
            raise AssertionError("unexpected request")
        return self.responses.pop(0)


def J(data):
    import json
    return HttpResponse(200, {}, json.dumps(data).encode("utf-8"))


class SocialCredentialManagerTests(unittest.TestCase):
    def test_youtube_refreshes_before_expiry_without_exposing_secret(self):
        store = FakeStore({
            "YT_ACCESS": "old-access",
            "YT_REFRESH": "refresh-secret",
            "YT_CLIENT": "client-id",
            "YT_SECRET": "client-secret",
            "YT_EXP": iso(utcnow() + timedelta(seconds=60)),
        })
        transport = FakeTransport([J({
            "access_token": "new-access",
            "expires_in": 3600,
            "token_type": "Bearer",
        })])
        mgr = SocialCredentialManager(transport, store=store)
        cfg = {
            "id": "youtube_shorts",
            "access_token_env": "YT_ACCESS",
            "refresh_token_env": "YT_REFRESH",
            "client_id_env": "YT_CLIENT",
            "client_secret_env": "YT_SECRET",
            "access_token_expires_at_env": "YT_EXP",
            "token_url": "http://localhost/token",
        }

        token = mgr.ensure_fresh("youtube_shorts", cfg)

        self.assertEqual(token, "new-access")
        self.assertEqual(store.get("YT_ACCESS"), "new-access")
        self.assertEqual(store.get("YT_REFRESH"), "refresh-secret")
        status = mgr.status("youtube_shorts", cfg)
        self.assertEqual(status["health"], "READY")
        self.assertNotIn("new-access", str(status))
        self.assertNotIn("refresh-secret", str(status))
        self.assertIn("refresh_token", transport.calls[0][3].decode())

    def test_tiktok_refresh_rotates_refresh_token_and_expiry(self):
        store = FakeStore({
            "TT_ACCESS": "old",
            "TT_REFRESH": "old-refresh",
            "TT_KEY": "client-key",
            "TT_SECRET": "client-secret",
            "TT_EXP": iso(utcnow() - timedelta(seconds=5)),
            "TT_REFRESH_EXP": iso(utcnow() + timedelta(days=300)),
        })
        transport = FakeTransport([J({
            "access_token": "new-tt-access",
            "expires_in": 86400,
            "refresh_token": "rotated-refresh",
            "refresh_expires_in": 30000000,
            "token_type": "Bearer",
        })])
        mgr = SocialCredentialManager(transport, store=store)
        cfg = {
            "id": "tiktok",
            "access_token_env": "TT_ACCESS",
            "refresh_token_env": "TT_REFRESH",
            "refresh_token_expires_at_env": "TT_REFRESH_EXP",
            "client_key_env": "TT_KEY",
            "client_secret_env": "TT_SECRET",
            "access_token_expires_at_env": "TT_EXP",
            "token_url": "http://localhost/tiktok-token",
        }

        token = mgr.ensure_fresh("tiktok", cfg)

        self.assertEqual(token, "new-tt-access")
        self.assertEqual(store.get("TT_REFRESH"), "rotated-refresh")
        self.assertEqual(mgr.status("tiktok", cfg)["health"], "READY")

    def test_meta_expired_token_requires_reauthorization(self):
        store = FakeStore({
            "IG_ACCESS": "expired-token",
            "IG_EXP": iso(utcnow() - timedelta(minutes=1)),
        })
        mgr = SocialCredentialManager(FakeTransport([]), store=store)
        cfg = {
            "id": "instagram_reels",
            "access_token_env": "IG_ACCESS",
            "access_token_expires_at_env": "IG_EXP",
        }
        status = mgr.status("instagram_reels", cfg)
        self.assertEqual(status["health"], "EXPIRED_REAUTH_REQUIRED")
        with self.assertRaisesRegex(CredentialRefreshError, "refresh/re-authentication"):
            mgr.ensure_fresh("instagram_reels", cfg)

    def test_unknown_expiry_allows_existing_token_without_guessing(self):
        store = FakeStore({"ACCESS": "existing"})
        mgr = SocialCredentialManager(FakeTransport([]), store=store)
        cfg = {"id": "facebook_reels", "access_token_env": "ACCESS"}
        self.assertEqual(mgr.status("facebook_reels", cfg)["health"], "EXPIRY_UNKNOWN")
        self.assertEqual(mgr.ensure_fresh("facebook_reels", cfg), "existing")


class FakeDesk:
    def __init__(self):
        self.refresh_calls = 0
        self.reconcile_calls = 0
        self.publish_calls = 0

    def refresh_credentials(self):
        self.refresh_calls += 1
        return {"results": [{"platform": "tiktok", "refreshed": True}]}

    def reconcile_pending(self, **kwargs):
        self.reconcile_calls += 1
        return {
            "checked": 1,
            "reconciled": [{
                "plan_id": "p1",
                "from_state": "SUBMITTED_PROCESSING",
                "to_state": "PUBLISHED_CONFIRMED",
            }],
        }

    def plan(self, *args, **kwargs):
        self.publish_calls += 1
        raise AssertionError("supervisor may not create publish plans")

    def approve_and_execute(self, *args, **kwargs):
        self.publish_calls += 1
        raise AssertionError("supervisor may not dispatch uploads")


class ShortVideoSocialSupervisorTests(unittest.TestCase):
    def test_run_once_only_refreshes_credentials_and_pending_receipts(self):
        desk = FakeDesk()
        sup = ShortVideoSocialSupervisor(
            desk,
            tick_seconds=60,
            min_receipt_age_seconds=45,
        )
        snap = sup.run_once()
        self.assertEqual(desk.refresh_calls, 1)
        self.assertEqual(desk.reconcile_calls, 1)
        self.assertEqual(desk.publish_calls, 0)
        self.assertEqual(snap["new_publish_dispatches"], 0)
        self.assertEqual(snap["ticks"], 1)
        self.assertIn("cannot plan", sup.snapshot()["policy"])

    def test_start_is_idempotent_and_stop_clean(self):
        desk = FakeDesk()
        sup = ShortVideoSocialSupervisor(
            desk,
            tick_seconds=15,
            min_receipt_age_seconds=15,
        )
        with patch.object(sup, "run_once", return_value={}):
            sup.start()
            thread = sup.thread
            sup.start()
            self.assertIs(sup.thread, thread)
            sup.stop()
        self.assertFalse(sup.snapshot()["running"])


if __name__ == "__main__":
    unittest.main()
