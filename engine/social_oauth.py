from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
from datetime import timedelta
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlparse
from urllib.request import Request, build_opener, HTTPRedirectHandler

from .social_credentials import EnvironmentCredentialStore, iso, utcnow


class OAuthBootstrapError(RuntimeError):
    pass


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class OAuthTransport:
    def __init__(self, timeout: int = 30):
        self.timeout = max(3, min(int(timeout), 120))

    def post_form(self, url: str, fields: dict[str, str]) -> dict[str, Any]:
        req = Request(
            url,
            data=urlencode(fields).encode("utf-8"),
            headers={
                "Content-Type": "application/x-www-form-urlencoded",
                "Cache-Control": "no-cache",
            },
            method="POST",
        )
        opener = build_opener(_NoRedirect())
        try:
            with opener.open(req, timeout=self.timeout) as resp:
                raw = resp.read(256 * 1024)
        except HTTPError as exc:
            raw = exc.read(64 * 1024)
            try:
                data = json.loads(raw.decode("utf-8", errors="replace") or "{}")
            except Exception:
                data = {}
            message = (
                data.get("error_description")
                or data.get("error")
                or f"HTTP {exc.code}"
            )
            raise OAuthBootstrapError(f"OAuth token exchange failed: {message}") from exc
        except URLError as exc:
            raise OAuthBootstrapError(f"OAuth token exchange network error: {exc}") from exc
        try:
            data = json.loads(raw.decode("utf-8", errors="replace") or "{}")
        except Exception as exc:
            raise OAuthBootstrapError("OAuth token endpoint returned invalid JSON") from exc
        if not isinstance(data, dict):
            raise OAuthBootstrapError("OAuth token endpoint returned invalid response")
        if data.get("error"):
            message = data.get("error_description") or data.get("error")
            raise OAuthBootstrapError(f"OAuth token exchange failed: {message}")
        return data


class SocialOAuthBootstrap:
    SUPPORTED = {"youtube_shorts", "tiktok"}

    def __init__(
        self,
        config_path: Path,
        *,
        transport=None,
        credential_store=None,
    ):
        self.config_path = Path(config_path)
        self.transport = transport or OAuthTransport()
        self.store = credential_store or EnvironmentCredentialStore()
        self.connectors = self._load_config()

    def _load_config(self) -> dict[str, dict[str, Any]]:
        raw = json.loads(self.config_path.read_text(encoding="utf-8-sig"))
        return {
            str(row.get("id") or ""): dict(row)
            for row in raw.get("connectors", [])
            if isinstance(row, dict)
            and str(row.get("id") or "") in self.SUPPORTED
        }

    def _cfg(self, platform: str) -> dict[str, Any]:
        cfg = self.connectors.get(str(platform or ""))
        if not cfg:
            raise OAuthBootstrapError(f"OAuth bootstrap unsupported for {platform}")
        return dict(cfg)

    @staticmethod
    def _safe_endpoint(url: str, allowed_host: str, *, localhost_ok: bool = True) -> str:
        value = str(url or "").strip()
        p = urlparse(value)
        host = (p.hostname or "").lower()
        if p.scheme == "https" and host == allowed_host:
            return value
        if localhost_ok and p.scheme == "http" and host in {"127.0.0.1", "localhost", "::1"}:
            return value
        raise OAuthBootstrapError("OAuth endpoint host is not allowlisted")

    @staticmethod
    def _pkce_verifier() -> str:
        # 64 URL-safe characters, inside RFC 7636's 43-128 range.
        return secrets.token_urlsafe(48).rstrip("=")

    @staticmethod
    def _google_challenge(verifier: str) -> str:
        digest = hashlib.sha256(verifier.encode("ascii")).digest()
        return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")

    @staticmethod
    def _tiktok_challenge(verifier: str) -> str:
        # TikTok desktop Login Kit specifies the SHA256 hex digest.
        return hashlib.sha256(verifier.encode("ascii")).hexdigest()

    def _client_value(self, cfg: dict[str, Any], key: str) -> str:
        env = str(cfg.get(key) or "").strip()
        return self.store.get(env) if env else ""

    def client_status(self, platform: str) -> dict[str, Any]:
        cfg = self._cfg(platform)
        if platform == "youtube_shorts":
            fields = {
                "client_id": self._client_value(cfg, "client_id_env"),
                "client_secret": self._client_value(cfg, "client_secret_env"),
            }
            ready = bool(fields["client_id"])
        else:
            fields = {
                "client_key": self._client_value(cfg, "client_key_env"),
                "client_secret": self._client_value(cfg, "client_secret_env"),
            }
            ready = bool(fields["client_key"] and fields["client_secret"])
        return {
            "platform": platform,
            "client_ready": ready,
            "client_fields_present": {k: bool(v) for k, v in fields.items()},
            "secret_values_exposed": False,
        }

    def build_authorization(
        self,
        platform: str,
        redirect_uri: str,
        *,
        state: str | None = None,
        verifier: str | None = None,
    ) -> dict[str, str]:
        cfg = self._cfg(platform)
        state = state or secrets.token_urlsafe(32)
        verifier = verifier or self._pkce_verifier()
        if len(verifier) < 43 or len(verifier) > 128:
            raise OAuthBootstrapError("PKCE verifier must be 43-128 characters")
        scopes = list(cfg.get("oauth_scopes") or [])
        if not scopes:
            raise OAuthBootstrapError("OAuth scopes are missing from connector config")
        auth_url = str(cfg.get("auth_url") or "")

        if platform == "youtube_shorts":
            auth_url = self._safe_endpoint(auth_url, "accounts.google.com", localhost_ok=False)
            client_id = self._client_value(cfg, "client_id_env")
            if not client_id:
                raise OAuthBootstrapError("YouTube OAuth client ID is not configured")
            params = {
                "client_id": client_id,
                "redirect_uri": redirect_uri,
                "response_type": "code",
                "scope": " ".join(scopes),
                "state": state,
                "code_challenge": self._google_challenge(verifier),
                "code_challenge_method": "S256",
                "access_type": "offline",
                "prompt": "consent",
                "include_granted_scopes": "true",
            }
        else:
            auth_url = self._safe_endpoint(auth_url, "www.tiktok.com", localhost_ok=False)
            client_key = self._client_value(cfg, "client_key_env")
            if not client_key:
                raise OAuthBootstrapError("TikTok client key is not configured")
            params = {
                "client_key": client_key,
                "redirect_uri": redirect_uri,
                "response_type": "code",
                "scope": ",".join(scopes),
                "state": state,
                "code_challenge": self._tiktok_challenge(verifier),
                "code_challenge_method": "S256",
                "disable_auto_auth": "1",
            }

        return {
            "platform": platform,
            "state": state,
            "code_verifier": verifier,
            "authorization_url": auth_url + "?" + urlencode(params),
            "redirect_uri": redirect_uri,
        }

    def exchange_code(
        self,
        platform: str,
        *,
        code: str,
        redirect_uri: str,
        code_verifier: str,
    ) -> dict[str, Any]:
        cfg = self._cfg(platform)
        code = str(code or "").strip()
        if not code:
            raise OAuthBootstrapError("authorization code is missing")
        token_url = str(cfg.get("token_url") or "")
        if platform == "youtube_shorts":
            token_url = self._safe_endpoint(token_url, "oauth2.googleapis.com", localhost_ok=True)
            client_id = self._client_value(cfg, "client_id_env")
            fields = {
                "client_id": client_id,
                "code": code,
                "code_verifier": code_verifier,
                "grant_type": "authorization_code",
                "redirect_uri": redirect_uri,
            }
            client_secret = self._client_value(cfg, "client_secret_env")
            if client_secret:
                fields["client_secret"] = client_secret
        else:
            token_url = self._safe_endpoint(token_url, "open.tiktokapis.com", localhost_ok=True)
            fields = {
                "client_key": self._client_value(cfg, "client_key_env"),
                "client_secret": self._client_value(cfg, "client_secret_env"),
                "code": code,
                "code_verifier": code_verifier,
                "grant_type": "authorization_code",
                "redirect_uri": redirect_uri,
            }
        if any(not str(v or "").strip() for v in fields.values()):
            raise OAuthBootstrapError("OAuth client configuration is incomplete")
        return self.transport.post_form(token_url, fields)

    @staticmethod
    def _scopes(value: Any) -> set[str]:
        raw = str(value or "")
        return {
            part.strip()
            for part in raw.replace(",", " ").split()
            if part.strip()
        }

    def persist_token_bundle(
        self,
        platform: str,
        bundle: dict[str, Any],
    ) -> dict[str, Any]:
        cfg = self._cfg(platform)
        access = str(bundle.get("access_token") or "").strip()
        refresh = str(bundle.get("refresh_token") or "").strip()
        if not access:
            raise OAuthBootstrapError("OAuth response did not include an access token")
        granted = self._scopes(bundle.get("scope"))
        required = set(cfg.get("oauth_scopes") or [])
        missing = required - granted if granted else set()
        if missing:
            raise OAuthBootstrapError(
                "required OAuth scope(s) were not granted: " + ", ".join(sorted(missing))
            )

        access_env = str(cfg.get("access_token_env") or "").strip()
        refresh_env = str(cfg.get("refresh_token_env") or "").strip()
        self.store.set(access_env, access)
        if refresh and refresh_env:
            self.store.set(refresh_env, refresh)

        expires_in = bundle.get("expires_in")
        if expires_in not in (None, ""):
            try:
                seconds = max(1, int(expires_in))
            except Exception as exc:
                raise OAuthBootstrapError("OAuth response expires_in is invalid") from exc
            expiry_env = str(cfg.get("access_token_expires_at_env") or "").strip()
            if expiry_env:
                self.store.set(
                    expiry_env,
                    iso(utcnow() + timedelta(seconds=seconds)),
                )

        refresh_expires_in = bundle.get("refresh_expires_in")
        if refresh_expires_in not in (None, ""):
            try:
                seconds = max(1, int(refresh_expires_in))
            except Exception as exc:
                raise OAuthBootstrapError(
                    "OAuth response refresh_expires_in is invalid"
                ) from exc
            expiry_env = str(cfg.get("refresh_token_expires_at_env") or "").strip()
            if expiry_env:
                self.store.set(
                    expiry_env,
                    iso(utcnow() + timedelta(seconds=seconds)),
                )

        enable_env = {
            "youtube_shorts": "ULTRON_SOCIAL_ENABLE_YOUTUBE",
            "tiktok": "ULTRON_SOCIAL_ENABLE_TIKTOK",
        }[platform]
        self.store.set(enable_env, "1")

        return {
            "platform": platform,
            "authorized": True,
            "refresh_token_present": bool(refresh or (refresh_env and self.store.get(refresh_env))),
            "granted_scopes": sorted(granted),
            "secrets_exposed": False,
            "restart_required": True,
        }

    def verify_callback_state(self, expected: str, returned: str) -> None:
        if not expected or not returned or not hmac.compare_digest(expected, returned):
            raise OAuthBootstrapError("OAuth callback state mismatch; authorization refused")
