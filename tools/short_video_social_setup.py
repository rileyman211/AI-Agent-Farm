#!/usr/bin/env python3
from __future__ import annotations

import argparse
import getpass
import json
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "config" / "social_connectors.json"


def _load():
    raw = json.loads(CONFIG.read_text(encoding="utf-8"))
    return {row["id"]: row for row in raw.get("connectors", [])}


def _set_user_env(name: str, value: str) -> None:
    if sys.platform != "win32":
        raise SystemExit("This setup helper is for Windows.")
    import winreg
    with winreg.OpenKey(
        winreg.HKEY_CURRENT_USER,
        "Environment",
        0,
        winreg.KEY_SET_VALUE,
    ) as key:
        winreg.SetValueEx(key, name, 0, winreg.REG_SZ, value)
    os.environ[name] = value


def _ask(prompt: str, *, secret: bool = False, required: bool = True) -> str:
    while True:
        value = (getpass.getpass(prompt) if secret else input(prompt)).strip()
        if value or not required:
            return value
        print("A value is required.")


def _yes(prompt: str) -> bool:
    return input(prompt + " [y/N]: ").strip().lower() in {"y", "yes"}


def _expires_at_from_seconds(value: str) -> str:
    raw = str(value or "").strip()
    if not raw:
        return ""
    try:
        seconds = max(1, int(raw))
    except Exception as exc:
        raise SystemExit("expires_in must be a whole number of seconds") from exc
    return (datetime.now(timezone.utc) + timedelta(seconds=seconds)).isoformat()


def _optional_secret(prompt: str) -> str:
    return getpass.getpass(prompt).strip()


def _platform_status(platform: str, cfg: dict) -> dict:
    envs = []
    for key in (
        "access_token_env",
        "refresh_token_env",
        "client_id_env",
        "client_secret_env",
        "client_key_env",
        "user_id_env",
        "page_id_env",
        "graph_version_env",
        "access_token_expires_at_env",
        "refresh_token_expires_at_env",
    ):
        name = str(cfg.get(key) or "").strip()
        if name and name not in envs:
            envs.append(name)
    enable_env = {
        "youtube_shorts": "ULTRON_SOCIAL_ENABLE_YOUTUBE",
        "tiktok": "ULTRON_SOCIAL_ENABLE_TIKTOK",
        "instagram_reels": "ULTRON_SOCIAL_ENABLE_INSTAGRAM",
        "facebook_reels": "ULTRON_SOCIAL_ENABLE_FACEBOOK",
    }[platform]
    return {
        "platform": platform,
        "enable_env": enable_env,
        "enabled_by_env": os.environ.get(enable_env, "").strip().lower() in {"1", "true", "yes", "on"},
        "credential_envs": envs,
        "present": {name: bool(os.environ.get(name, "").strip()) for name in envs},
        "secret_values_printed": False,
    }


def configure(platform: str) -> None:
    configs = _load()
    if platform not in configs:
        raise SystemExit(f"Unknown platform: {platform}")
    cfg = configs[platform]

    if platform == "youtube_shorts":
        token = _ask("YouTube OAuth access token (hidden): ", secret=True)
        expires_in = _ask(
            "YouTube access-token expires_in seconds from OAuth response (blank if unknown): ",
            required=False,
        )
        refresh_token = _optional_secret(
            "YouTube refresh token for offline access (hidden, blank to skip auto-refresh): "
        )
        _set_user_env(cfg["access_token_env"], token)
        if expires_in:
            _set_user_env(
                cfg["access_token_expires_at_env"],
                _expires_at_from_seconds(expires_in),
            )
        if refresh_token:
            client_id = _ask("Google OAuth client ID: ")
            client_secret = _optional_secret(
                "Google OAuth client secret (hidden; blank if your client type does not use one): "
            )
            _set_user_env(cfg["refresh_token_env"], refresh_token)
            _set_user_env(cfg["client_id_env"], client_id)
            if client_secret:
                _set_user_env(cfg["client_secret_env"], client_secret)
        _set_user_env("ULTRON_SOCIAL_ENABLE_YOUTUBE", "1")
        audited = _yes(
            "Has this Google/YouTube API project cleared the review needed for non-private uploads?"
        )
        _set_user_env("ULTRON_YOUTUBE_PUBLIC_UPLOAD_AUDITED", "1" if audited else "0")

    elif platform == "tiktok":
        token = _ask(
            "TikTok user access token with Content Posting authorization (hidden): ",
            secret=True,
        )
        expires_in = _ask(
            "TikTok access-token expires_in seconds from OAuth response (blank if unknown): ",
            required=False,
        )
        refresh_token = _optional_secret(
            "TikTok refresh token (hidden, blank to skip automatic refresh): "
        )
        _set_user_env(cfg["access_token_env"], token)
        if expires_in:
            _set_user_env(
                cfg["access_token_expires_at_env"],
                _expires_at_from_seconds(expires_in),
            )
        if refresh_token:
            client_key = _ask("TikTok client key: ")
            client_secret = _ask("TikTok client secret (hidden): ", secret=True)
            refresh_expires_in = _ask(
                "TikTok refresh-token refresh_expires_in seconds (blank if unknown): ",
                required=False,
            )
            _set_user_env(cfg["refresh_token_env"], refresh_token)
            _set_user_env(cfg["client_key_env"], client_key)
            _set_user_env(cfg["client_secret_env"], client_secret)
            if refresh_expires_in:
                _set_user_env(
                    cfg["refresh_token_expires_at_env"],
                    _expires_at_from_seconds(refresh_expires_in),
                )
        _set_user_env("ULTRON_SOCIAL_ENABLE_TIKTOK", "1")
        audited = _yes(
            "Has the TikTok Direct Post client passed the audit required for public posting?"
        )
        _set_user_env("ULTRON_TIKTOK_DIRECT_POST_AUDITED", "1" if audited else "0")

    elif platform == "instagram_reels":
        token = _ask("Instagram/Meta access token (hidden): ", secret=True)
        expires_in = _ask(
            "Meta access-token expires_in seconds (blank if unknown): ",
            required=False,
        )
        user_id = _ask("Instagram professional account user ID: ")
        version = _ask("Meta Graph API version (format vNN.0): ")
        host = _ask(
            "Public HTTPS host that Meta may fetch rendered MP4s from (hostname only): "
        )
        _set_user_env(cfg["access_token_env"], token)
        if expires_in:
            _set_user_env(
                cfg["access_token_expires_at_env"],
                _expires_at_from_seconds(expires_in),
            )
        _set_user_env(cfg["user_id_env"], user_id)
        _set_user_env(cfg["graph_version_env"], version)
        _set_user_env("ULTRON_INSTAGRAM_ALLOWED_VIDEO_HOSTS", host)
        _set_user_env("ULTRON_SOCIAL_ENABLE_INSTAGRAM", "1")

    elif platform == "facebook_reels":
        token = _ask("Facebook Page access token (hidden): ", secret=True)
        expires_in = _ask(
            "Meta Page access-token expires_in seconds (blank if unknown): ",
            required=False,
        )
        page_id = _ask("Facebook Page ID: ")
        version = _ask("Meta Graph API version (format vNN.0): ")
        _set_user_env(cfg["access_token_env"], token)
        if expires_in:
            _set_user_env(
                cfg["access_token_expires_at_env"],
                _expires_at_from_seconds(expires_in),
            )
        _set_user_env(cfg["page_id_env"], page_id)
        _set_user_env(cfg["graph_version_env"], version)
        _set_user_env("ULTRON_SOCIAL_ENABLE_FACEBOOK", "1")

    print()
    print(f"{platform} local connector settings saved to the Windows user environment.")
    print("Token/secret values were not printed or written to the repository.")
    print("Restart ULTRON so the runtime receives the updated environment.")


def audit(platform: str) -> None:
    if platform == "youtube_shorts":
        ok = _yes("Has this Google/YouTube API project cleared the review needed for non-private uploads?")
        _set_user_env("ULTRON_YOUTUBE_PUBLIC_UPLOAD_AUDITED", "1" if ok else "0")
        print("YouTube public-upload audit gate " + ("enabled." if ok else "disabled."))
    elif platform == "tiktok":
        ok = _yes("Has the TikTok Direct Post client passed the audit required for public posting?")
        _set_user_env("ULTRON_TIKTOK_DIRECT_POST_AUDITED", "1" if ok else "0")
        print("TikTok public Direct Post audit gate " + ("enabled." if ok else "disabled."))
    else:
        raise SystemExit("Audit gate helper is only for youtube_shorts or tiktok.")
    print("Restart ULTRON so the running service inherits the updated audit gate.")


def status() -> None:
    configs = _load()
    rows = [_platform_status(pid, cfg) for pid, cfg in configs.items()]
    print(json.dumps(rows, indent=2))


def main():
    p = argparse.ArgumentParser(description="Configure ULTRON social connector credentials locally on Windows")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status")
    c = sub.add_parser("configure")
    c.add_argument(
        "platform",
        choices=["youtube_shorts", "tiktok", "instagram_reels", "facebook_reels"],
    )
    a = sub.add_parser("audit")
    a.add_argument("platform", choices=["youtube_shorts", "tiktok"])
    args = p.parse_args()
    if args.cmd == "status":
        status()
    elif args.cmd == "audit":
        audit(args.platform)
    else:
        configure(args.platform)


if __name__ == "__main__":
    main()
