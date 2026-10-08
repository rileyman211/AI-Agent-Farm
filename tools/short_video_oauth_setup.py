#!/usr/bin/env python3
from __future__ import annotations

import argparse
import getpass
import json
import os
import sys
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "config" / "social_connectors.json"
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine.social_credentials import EnvironmentCredentialStore
from engine.social_oauth import OAuthBootstrapError, SocialOAuthBootstrap


def _ask(prompt: str, *, secret: bool = False, required: bool = True) -> str:
    while True:
        value = (getpass.getpass(prompt) if secret else input(prompt)).strip()
        if value or not required:
            return value
        print("A value is required.")


def _load_configs():
    raw = json.loads(CONFIG.read_text(encoding="utf-8"))
    return {row["id"]: row for row in raw.get("connectors", [])}


def _ensure_client_config(platform: str, store: EnvironmentCredentialStore) -> None:
    cfg = _load_configs()[platform]
    if platform == "youtube_shorts":
        client_id_env = cfg["client_id_env"]
        client_secret_env = cfg["client_secret_env"]
        if not store.get(client_id_env):
            store.set(client_id_env, _ask("Google OAuth Desktop client ID: "))
        if not store.get(client_secret_env):
            secret = _ask(
                "Google OAuth client secret (hidden; blank if your desktop client has none): ",
                secret=True,
                required=False,
            )
            if secret:
                store.set(client_secret_env, secret)
    elif platform == "tiktok":
        key_env = cfg["client_key_env"]
        secret_env = cfg["client_secret_env"]
        if not store.get(key_env):
            store.set(key_env, _ask("TikTok Desktop app client key: "))
        if not store.get(secret_env):
            store.set(
                secret_env,
                _ask("TikTok Desktop app client secret (hidden): ", secret=True),
            )


class _CallbackServer:
    def __init__(self, path: str):
        self.path = path
        self.result = None
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, fmt, *args):
                return

            def do_GET(self):
                parsed = urlparse(self.path)
                if parsed.path != owner.path:
                    self.send_response(404)
                    self.end_headers()
                    return
                query = parse_qs(parsed.query)
                owner.result = {
                    "code": (query.get("code") or [""])[0],
                    "state": (query.get("state") or [""])[0],
                    "error": (query.get("error") or [""])[0],
                    "error_description": (query.get("error_description") or [""])[0],
                    "scopes": (query.get("scopes") or [""])[0],
                }
                body = (
                    b"<html><body><h2>ULTRON authorization received.</h2>"
                    b"<p>You can close this tab and return to ULTRON.</p></body></html>"
                )
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(body)

        self.server = HTTPServer(("127.0.0.1", 0), Handler)
        self.server.timeout = 1.0

    @property
    def port(self):
        return int(self.server.server_address[1])

    def wait(self, timeout_seconds: int = 300):
        deadline = time.monotonic() + max(30, int(timeout_seconds))
        while time.monotonic() < deadline and self.result is None:
            self.server.handle_request()
        self.server.server_close()
        if self.result is None:
            raise OAuthBootstrapError("OAuth browser authorization timed out")
        return self.result


def authorize(platform: str, *, force: bool = False, no_browser: bool = False) -> dict:
    store = EnvironmentCredentialStore()
    _ensure_client_config(platform, store)
    configs = _load_configs()
    cfg = configs[platform]
    refresh_env = str(cfg.get("refresh_token_env") or "")
    if refresh_env and store.get(refresh_env) and not force:
        raise OAuthBootstrapError(
            "a refresh token is already stored; use the existing authorization or rerun with --force only if you intentionally want to re-authorize"
        )

    bootstrap = SocialOAuthBootstrap(CONFIG, credential_store=store)
    redirect_path = str(cfg.get("oauth_redirect_path") or "/callback")
    callback = _CallbackServer(redirect_path)
    redirect_uri = f"http://127.0.0.1:{callback.port}{redirect_path}"
    request = bootstrap.build_authorization(platform, redirect_uri)

    print()
    print(f"Opening {platform} authorization in your browser...")
    if platform == "tiktok":
        hint = str(cfg.get("oauth_redirect_registration_hint") or "")
        if hint:
            print(f"TikTok app redirect URI should be registered as: {hint}")
    opened = False
    if not no_browser:
        try:
            opened = bool(webbrowser.open(request["authorization_url"], new=2))
        except Exception:
            opened = False
    if no_browser or not opened:
        print("Open this authorization URL in your browser:")
        print(request["authorization_url"])

    result = callback.wait()
    if result.get("error"):
        raise OAuthBootstrapError(
            "authorization was not completed: "
            + (result.get("error_description") or result.get("error"))
        )
    bootstrap.verify_callback_state(request["state"], result.get("state") or "")
    bundle = bootstrap.exchange_code(
        platform,
        code=result.get("code") or "",
        redirect_uri=redirect_uri,
        code_verifier=request["code_verifier"],
    )
    saved = bootstrap.persist_token_bundle(platform, bundle)
    print()
    print(f"{platform} authorization saved to the Windows user environment.")
    print("Access/refresh token values were not printed or written to GitHub.")
    print("Restart ULTRON so the running service inherits the new credentials.")
    return saved


def status() -> list[dict]:
    store = EnvironmentCredentialStore()
    bootstrap = SocialOAuthBootstrap(CONFIG, credential_store=store)
    configs = _load_configs()
    rows = []
    for platform in ("youtube_shorts", "tiktok"):
        client = bootstrap.client_status(platform)
        cfg = configs[platform]
        rows.append({
            **client,
            "access_token_present": bool(store.get(cfg["access_token_env"])),
            "refresh_token_present": bool(store.get(cfg["refresh_token_env"])),
            "enabled_by_env": bool(store.get({
                "youtube_shorts": "ULTRON_SOCIAL_ENABLE_YOUTUBE",
                "tiktok": "ULTRON_SOCIAL_ENABLE_TIKTOK",
            }[platform])),
            "secrets_exposed": False,
        })
    return rows


def main():
    parser = argparse.ArgumentParser(
        description="One-click browser OAuth bootstrap for ULTRON short-video connectors"
    )
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status")
    auth = sub.add_parser("authorize")
    auth.add_argument("platform", choices=["youtube_shorts", "tiktok"])
    auth.add_argument("--force", action="store_true")
    auth.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()

    try:
        if args.cmd == "status":
            print(json.dumps(status(), indent=2))
        else:
            result = authorize(
                args.platform,
                force=args.force,
                no_browser=args.no_browser,
            )
            print(json.dumps(result, indent=2))
    except OAuthBootstrapError as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, indent=2), file=sys.stderr)
        raise SystemExit(2)


if __name__ == "__main__":
    main()
