from __future__ import annotations

import os
import sys
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import urlencode, urlparse


class CredentialRefreshError(RuntimeError):
    pass


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat()


def parse_expiry(value: str | None) -> datetime | None:
    raw = str(value or "").strip()
    if not raw:
        return None
    try:
        if raw.isdigit():
            return datetime.fromtimestamp(int(raw), tz=timezone.utc)
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            return None
        return dt.astimezone(timezone.utc)
    except Exception:
        return None


class EnvironmentCredentialStore:
    """Environment-backed credential store with Windows user persistence.

    Secrets never enter ULTRON's SQLite/Git state. On Windows, refreshed tokens are
    written to HKCU\\Environment so they survive restart. On non-Windows test hosts,
    only the current process environment is updated.
    """

    def get(self, name: str) -> str:
        return str(os.environ.get(str(name or ""), "") or "").strip()

    def set(self, name: str, value: str) -> None:
        name = str(name or "").strip()
        if not name:
            raise CredentialRefreshError("credential environment name is missing")
        value = str(value or "")
        os.environ[name] = value
        if sys.platform == "win32":
            import winreg
            with winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                "Environment",
                0,
                winreg.KEY_SET_VALUE,
            ) as key:
                winreg.SetValueEx(key, name, 0, winreg.REG_SZ, value)


class SocialCredentialManager:
    REFRESH_MARGIN_SECONDS = 15 * 60

    def __init__(self, transport, *, store=None):
        self.transport = transport
        self.store = store or EnvironmentCredentialStore()

    @staticmethod
    def _env(cfg: dict[str, Any], key: str) -> str:
        return str(cfg.get(key) or "").strip()

    def _value(self, cfg: dict[str, Any], key: str) -> str:
        name = self._env(cfg, key)
        return self.store.get(name) if name else ""

    @staticmethod
    def _safe_token_url(url: str, platform: str) -> str:
        value = str(url or "").strip()
        p = urlparse(value)
        host = (p.hostname or "").lower()
        if platform == "youtube_shorts":
            allowed = {"oauth2.googleapis.com"}
        elif platform == "tiktok":
            allowed = {"open.tiktokapis.com"}
        else:
            raise CredentialRefreshError(f"automatic token refresh unsupported for {platform}")
        if p.scheme == "https" and host in allowed:
            return value
        if p.scheme == "http" and host in {"127.0.0.1", "localhost", "::1"}:
            return value
        raise CredentialRefreshError("OAuth token endpoint host is not allowlisted")

    def status(self, platform: str, cfg: dict[str, Any]) -> dict[str, Any]:
        access_env = self._env(cfg, "access_token_env")
        refresh_env = self._env(cfg, "refresh_token_env")
        expiry_env = self._env(cfg, "access_token_expires_at_env")
        refresh_expiry_env = self._env(cfg, "refresh_token_expires_at_env")
        access_present = bool(self.store.get(access_env)) if access_env else False
        refresh_present = bool(self.store.get(refresh_env)) if refresh_env else False
        expiry = parse_expiry(self.store.get(expiry_env)) if expiry_env else None
        refresh_expiry = (
            parse_expiry(self.store.get(refresh_expiry_env))
            if refresh_expiry_env
            else None
        )
        remaining = int((expiry - utcnow()).total_seconds()) if expiry else None
        refresh_remaining = (
            int((refresh_expiry - utcnow()).total_seconds())
            if refresh_expiry
            else None
        )
        refreshable = False
        if platform == "youtube_shorts":
            refreshable = bool(
                refresh_present
                and self._value(cfg, "client_id_env")
                and cfg.get("token_url")
            )
        elif platform == "tiktok":
            refreshable = bool(
                refresh_present
                and self._value(cfg, "client_key_env")
                and self._value(cfg, "client_secret_env")
                and cfg.get("token_url")
            )
        health = "READY"
        if not access_present:
            health = "REFRESH_AVAILABLE" if refreshable else "MISSING_ACCESS_TOKEN"
        elif expiry is None:
            health = "EXPIRY_UNKNOWN"
        elif remaining is not None and remaining <= 0:
            health = "REFRESH_DUE" if refreshable else "EXPIRED_REAUTH_REQUIRED"
        elif remaining is not None and remaining <= self.REFRESH_MARGIN_SECONDS:
            health = "REFRESH_DUE" if refreshable else "EXPIRING_REAUTH_REQUIRED"
        if refresh_expiry is not None and refresh_remaining is not None and refresh_remaining <= 0:
            refreshable = False
            if not access_present or (remaining is not None and remaining <= self.REFRESH_MARGIN_SECONDS):
                health = "REFRESH_EXPIRED_REAUTH_REQUIRED"
        return {
            "access_token_env": access_env or None,
            "access_present": access_present,
            "access_token_expires_at": iso(expiry) if expiry else None,
            "access_token_seconds_remaining": remaining,
            "refresh_token_env": refresh_env or None,
            "refresh_present": refresh_present,
            "refresh_token_expires_at": iso(refresh_expiry) if refresh_expiry else None,
            "refresh_token_seconds_remaining": refresh_remaining,
            "refreshable": refreshable,
            "health": health,
            "secrets_exposed": False,
        }

    def ensure_fresh(
        self,
        platform: str,
        cfg: dict[str, Any],
        *,
        force: bool = False,
    ) -> str:
        status = self.status(platform, cfg)
        access_env = self._env(cfg, "access_token_env")
        token = self.store.get(access_env) if access_env else ""
        remaining = status.get("access_token_seconds_remaining")
        due = (
            force
            or not token
            or (
                isinstance(remaining, int)
                and remaining <= self.REFRESH_MARGIN_SECONDS
            )
        )
        if due:
            if not status.get("refreshable"):
                if token and remaining is None and not force:
                    return token
                raise CredentialRefreshError(
                    f"{platform} access token needs refresh/re-authentication but refresh credentials are unavailable"
                )
            token = self.refresh(platform, cfg)
        if not token:
            raise CredentialRefreshError(f"{platform} access token is unavailable")
        return token

    def refresh(self, platform: str, cfg: dict[str, Any]) -> str:
        if platform == "youtube_shorts":
            return self._refresh_youtube(cfg)
        if platform == "tiktok":
            return self._refresh_tiktok(cfg)
        raise CredentialRefreshError(
            f"automatic token refresh is not configured for {platform}; re-authorize the account"
        )

    def _post_form(
        self,
        url: str,
        fields: dict[str, str],
    ) -> dict[str, Any]:
        body = urlencode(fields).encode("utf-8")
        response = self.transport.request(
            "POST",
            url,
            headers={
                "Content-Type": "application/x-www-form-urlencoded",
                "Cache-Control": "no-cache",
            },
            body=body,
        )
        data = response.json()
        if not isinstance(data, dict):
            raise CredentialRefreshError("OAuth token endpoint returned invalid JSON")
        return data

    def _persist_token_bundle(
        self,
        cfg: dict[str, Any],
        data: dict[str, Any],
        *,
        rotate_refresh: bool,
    ) -> str:
        access = str(data.get("access_token") or "").strip()
        if not access:
            raise CredentialRefreshError("OAuth refresh returned no access token")
        access_env = self._env(cfg, "access_token_env")
        self.store.set(access_env, access)

        expires_in = data.get("expires_in")
        if expires_in not in (None, ""):
            try:
                seconds = max(1, int(expires_in))
            except Exception as exc:
                raise CredentialRefreshError("OAuth refresh returned invalid expires_in") from exc
            expiry_env = self._env(cfg, "access_token_expires_at_env")
            if expiry_env:
                self.store.set(expiry_env, iso(utcnow() + timedelta(seconds=seconds)))

        if rotate_refresh:
            new_refresh = str(data.get("refresh_token") or "").strip()
            refresh_env = self._env(cfg, "refresh_token_env")
            if new_refresh and refresh_env:
                self.store.set(refresh_env, new_refresh)
            refresh_expires_in = data.get("refresh_expires_in")
            refresh_expiry_env = self._env(cfg, "refresh_token_expires_at_env")
            if refresh_expires_in not in (None, "") and refresh_expiry_env:
                try:
                    refresh_seconds = max(1, int(refresh_expires_in))
                except Exception as exc:
                    raise CredentialRefreshError(
                        "OAuth refresh returned invalid refresh_expires_in"
                    ) from exc
                self.store.set(
                    refresh_expiry_env,
                    iso(utcnow() + timedelta(seconds=refresh_seconds)),
                )
        return access

    def _refresh_youtube(self, cfg: dict[str, Any]) -> str:
        url = self._safe_token_url(str(cfg.get("token_url") or ""), "youtube_shorts")
        fields = {
            "client_id": self._value(cfg, "client_id_env"),
            "refresh_token": self._value(cfg, "refresh_token_env"),
            "grant_type": "refresh_token",
        }
        secret = self._value(cfg, "client_secret_env")
        if secret:
            fields["client_secret"] = secret
        if not fields["client_id"] or not fields["refresh_token"]:
            raise CredentialRefreshError("YouTube refresh credentials are incomplete")
        data = self._post_form(url, fields)
        return self._persist_token_bundle(cfg, data, rotate_refresh=False)

    def _refresh_tiktok(self, cfg: dict[str, Any]) -> str:
        url = self._safe_token_url(str(cfg.get("token_url") or ""), "tiktok")
        fields = {
            "client_key": self._value(cfg, "client_key_env"),
            "client_secret": self._value(cfg, "client_secret_env"),
            "grant_type": "refresh_token",
            "refresh_token": self._value(cfg, "refresh_token_env"),
        }
        if not all(fields.values()):
            raise CredentialRefreshError("TikTok refresh credentials are incomplete")
        data = self._post_form(url, fields)
        error = data.get("error")
        if isinstance(error, dict) and str(error.get("code") or "ok") != "ok":
            raise CredentialRefreshError(
                f"TikTok token refresh failed: {error.get('code')}: {error.get('message')}"
            )
        return self._persist_token_bundle(cfg, data, rotate_refresh=True)
