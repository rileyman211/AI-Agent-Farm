from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import threading
import uuid
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlparse
from urllib.request import Request, build_opener, HTTPRedirectHandler

from .sqlite_utils import connect
from .social_credentials import CredentialRefreshError, SocialCredentialManager


class SocialConnectorError(RuntimeError):
    def __init__(self, message: str, *, uncertain: bool = False):
        super().__init__(message)
        self.uncertain = bool(uncertain)


def _utcnow() -> str:
    return datetime.now(timezone.utc).isoformat()


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


@dataclass
class HttpResponse:
    status: int
    headers: dict[str, str]
    body: bytes

    def json(self) -> dict[str, Any]:
        if not self.body:
            return {}
        try:
            data = json.loads(self.body.decode("utf-8", errors="replace"))
        except Exception as exc:
            raise SocialConnectorError("platform returned invalid JSON", uncertain=True) from exc
        return data if isinstance(data, dict) else {}


class UrllibTransport:
    def __init__(self, timeout: int = 30):
        self.timeout = max(3, min(int(timeout), 120))

    def request(
        self,
        method: str,
        url: str,
        *,
        headers: dict[str, str] | None = None,
        body: bytes | None = None,
    ) -> HttpResponse:
        req = Request(url, data=body, headers=headers or {}, method=method)
        opener = build_opener(_NoRedirect())
        try:
            with opener.open(req, timeout=self.timeout) as resp:
                payload = resp.read(256 * 1024)
                return HttpResponse(
                    status=int(resp.status),
                    headers={str(k).lower(): str(v) for k, v in resp.headers.items()},
                    body=payload,
                )
        except HTTPError as exc:
            payload = exc.read(128 * 1024)
            raise SocialConnectorError(
                f"platform HTTP {exc.code}: {payload.decode('utf-8', errors='replace')[:2000]}",
                uncertain=False,
            ) from exc
        except URLError as exc:
            raise SocialConnectorError(f"platform network result is uncertain: {exc}", uncertain=True) from exc


class ShortVideoSocialDesk:
    """Separate-approval social publishing layer for prepared short-video packages.

    Secrets are environment-only. Plans are hash-bound to the upload manifest and
    connector configuration. Dispatch is durably marked STARTED before network I/O.
    A restart during dispatch becomes UNCERTAIN and is never replayed automatically.
    """

    SUPPORTED = {"youtube_shorts", "tiktok", "instagram_reels", "facebook_reels"}

    def __init__(
        self,
        config_path: Path,
        db_path: Path,
        upload_root: Path,
        *,
        transport=None,
        publication_recorder=None,
    ):
        self.config_path = Path(config_path)
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.upload_root = Path(upload_root)
        self.transport = transport or UrllibTransport()
        self.publication_recorder = publication_recorder
        self.credentials = SocialCredentialManager(self.transport)
        self.lock = threading.RLock()
        self.connectors = self._load_config()
        with closing(self.db()) as c, c:
            c.executescript(
                """
                CREATE TABLE IF NOT EXISTS social_publish_plans(
                  id TEXT PRIMARY KEY,
                  mission_id TEXT NOT NULL,
                  video_id TEXT NOT NULL,
                  platform TEXT NOT NULL,
                  package_manifest_sha256 TEXT NOT NULL,
                  connector_hash TEXT NOT NULL,
                  title TEXT NOT NULL,
                  caption TEXT NOT NULL,
                  privacy TEXT,
                  source_url TEXT,
                  ai_generated INTEGER NOT NULL,
                  plan_hash TEXT NOT NULL UNIQUE,
                  state TEXT NOT NULL,
                  created_at TEXT NOT NULL,
                  approved_at TEXT
                );
                CREATE TABLE IF NOT EXISTS social_publish_receipts(
                  id TEXT PRIMARY KEY,
                  plan_id TEXT NOT NULL UNIQUE,
                  platform TEXT NOT NULL,
                  state TEXT NOT NULL,
                  platform_ref TEXT,
                  public_url TEXT,
                  details_json TEXT NOT NULL,
                  started_at TEXT NOT NULL,
                  updated_at TEXT NOT NULL,
                  completed_at TEXT
                );
                CREATE TABLE IF NOT EXISTS social_publish_audit(
                  id INTEGER PRIMARY KEY AUTOINCREMENT,
                  ts TEXT NOT NULL,
                  event TEXT NOT NULL,
                  plan_id TEXT,
                  message TEXT NOT NULL
                );
                """
            )
        self._recover_uncertain()

    def db(self):
        c = connect(self.db_path)
        c.row_factory = sqlite3.Row
        return c

    def _load_config(self) -> dict[str, dict[str, Any]]:
        if not self.config_path.exists():
            return {}
        raw = json.loads(self.config_path.read_text(encoding="utf-8-sig"))
        out: dict[str, dict[str, Any]] = {}
        for row in raw.get("connectors", []) if isinstance(raw, dict) else []:
            if not isinstance(row, dict):
                continue
            cid = str(row.get("id") or "").strip()
            if cid in self.SUPPORTED:
                out[cid] = dict(row)
        return out

    def reload(self) -> None:
        self.connectors = self._load_config()

    def _recover_uncertain(self) -> None:
        with self.lock, closing(self.db()) as c, c:
            rows = c.execute(
                "SELECT * FROM social_publish_receipts WHERE state='STARTED'"
            ).fetchall()
            for row in rows:
                details = json.loads(row["details_json"] or "{}")
                details["uncertain_reason"] = (
                    "runtime restarted after platform dispatch began; automatic replay refused"
                )
                c.execute(
                    """UPDATE social_publish_receipts
                       SET state='UNCERTAIN',details_json=?,updated_at=?
                       WHERE id=?""",
                    (json.dumps(details), _utcnow(), row["id"]),
                )
                c.execute(
                    "INSERT INTO social_publish_audit(ts,event,plan_id,message) VALUES(?,?,?,?)",
                    (_utcnow(), "RECOVER_UNCERTAIN", row["plan_id"], details["uncertain_reason"]),
                )

    @staticmethod
    def _truthy_env(name: str) -> bool:
        return str(os.environ.get(name, "") or "").strip().lower() in {"1", "true", "yes", "on"}

    def _effective_cfg(self, cid: str) -> dict[str, Any]:
        cfg = dict(self.connectors.get(cid) or {"id": cid, "enabled": False})
        enable_envs = {
            "youtube_shorts": "ULTRON_SOCIAL_ENABLE_YOUTUBE",
            "tiktok": "ULTRON_SOCIAL_ENABLE_TIKTOK",
            "instagram_reels": "ULTRON_SOCIAL_ENABLE_INSTAGRAM",
            "facebook_reels": "ULTRON_SOCIAL_ENABLE_FACEBOOK",
        }
        enable_env = enable_envs.get(cid)
        if enable_env and self._truthy_env(enable_env):
            cfg["enabled"] = True
        if cid == "youtube_shorts" and self._truthy_env("ULTRON_YOUTUBE_PUBLIC_UPLOAD_AUDITED"):
            cfg["public_upload_audited"] = True
        if cid == "tiktok" and self._truthy_env("ULTRON_TIKTOK_DIRECT_POST_AUDITED"):
            cfg["direct_post_audited"] = True
        if cid == "instagram_reels":
            raw_hosts = str(os.environ.get("ULTRON_INSTAGRAM_ALLOWED_VIDEO_HOSTS", "") or "").strip()
            if raw_hosts:
                hosts = []
                for part in raw_hosts.replace(";", ",").split(","):
                    host = part.strip().lower()
                    if host and host not in hosts:
                        hosts.append(host)
                cfg["allowed_video_url_hosts"] = hosts
        return cfg

    @staticmethod
    def _env_names(cfg: dict[str, Any]) -> list[str]:
        names = []
        for key in (
            "access_token_env",
            "user_id_env",
            "page_id_env",
            "graph_version_env",
        ):
            value = str(cfg.get(key) or "").strip()
            if value:
                names.append(value)
        return names

    def connector_status(self) -> list[dict[str, Any]]:
        rows = []
        for cid in sorted(self.SUPPORTED):
            cfg = self._effective_cfg(cid)
            envs = self._env_names(cfg)
            present = {name: bool(os.environ.get(name, "").strip()) for name in envs}
            enabled = bool(cfg.get("enabled"))
            credential = self.credentials.status(cid, cfg)
            extra_blockers = []
            if cid == "instagram_reels" and not (cfg.get("allowed_video_url_hosts") or []):
                extra_blockers.append("configure at least one allowed_video_url_host")
            non_access_envs = [
                name for name in envs
                if name != str(cfg.get("access_token_env") or "").strip()
            ]
            identity_ready = all(present.get(name, False) for name in non_access_envs)
            credential_ready = credential.get("health") in {
                "READY",
                "EXPIRY_UNKNOWN",
                "REFRESH_AVAILABLE",
                "REFRESH_DUE",
            }
            if credential.get("health") in {
                "EXPIRED_REAUTH_REQUIRED",
                "EXPIRING_REAUTH_REQUIRED",
                "REFRESH_EXPIRED_REAUTH_REQUIRED",
                "MISSING_ACCESS_TOKEN",
            }:
                extra_blockers.append(str(credential.get("health")))
            ready = enabled and identity_ready and credential_ready and not extra_blockers
            rows.append(
                {
                    "id": cid,
                    "kind": cfg.get("kind"),
                    "enabled": enabled,
                    "ready": ready,
                    "credential_envs": envs,
                    "credentials_present": present,
                    "credential_health": credential,
                    "blockers": extra_blockers,
                    "secrets_persisted": False,
                }
            )
        return rows

    def _connector(self, platform: str, *, require_ready: bool = False) -> dict[str, Any]:
        platform = str(platform or "").strip()
        if platform not in self.connectors:
            raise SocialConnectorError(f"unknown social connector: {platform}")
        cfg = self._effective_cfg(platform)
        if not cfg.get("enabled"):
            raise SocialConnectorError(f"social connector disabled: {platform}")
        if require_ready:
            status = next(x for x in self.connector_status() if x["id"] == platform)
            if not status["ready"]:
                missing = [k for k, v in status["credentials_present"].items() if not v]
                reasons = list(status["blockers"])
                if missing:
                    reasons.append("missing env: " + ", ".join(missing))
                raise SocialConnectorError(
                    f"social connector not ready: {platform}"
                    + (f" ({'; '.join(reasons)})" if reasons else "")
                )
        return dict(cfg)

    @staticmethod
    def _connector_hash(cfg: dict[str, Any]) -> str:
        safe = {
            k: v
            for k, v in cfg.items()
            if k not in {"notes"}
        }
        return _sha256_bytes(_canonical(safe).encode("utf-8"))

    def _package(self, mission_id: str, video_id: str, platform: str) -> tuple[Path, dict[str, Any], str]:
        if platform not in self.SUPPORTED:
            raise SocialConnectorError("unsupported platform")
        root = (
            self.upload_root
            / str(mission_id or "").strip()
            / str(video_id or "").strip()
            / platform
        )
        manifest_path = root / "upload_manifest.json"
        if not manifest_path.is_file():
            raise SocialConnectorError(
                "platform upload package is missing; approve the rendered video first"
            )
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except Exception as exc:
            raise SocialConnectorError("invalid upload manifest") from exc
        if manifest.get("state") != "READY_FOR_MANUAL_UPLOAD":
            raise SocialConnectorError("upload package is not ready")
        if manifest.get("external_publish_authorized") is not False:
            raise SocialConnectorError("upload package may not pre-authorize external publishing")
        if manifest.get("mission_id") != mission_id or manifest.get("video_id") != video_id:
            raise SocialConnectorError("upload package identity mismatch")
        mp4s = [p for p in root.glob("*.mp4") if p.is_file()]
        if len(mp4s) != 1 or mp4s[0].stat().st_size <= 0:
            raise SocialConnectorError("upload package must contain exactly one non-empty MP4")
        return root, manifest, _sha256_file(manifest_path)

    @staticmethod
    def _safe_https_url(value: str, *, allowed_hosts: list[str] | None = None) -> str:
        value = str(value or "").strip()
        parsed = urlparse(value)
        host = (parsed.hostname or "").lower()
        if parsed.scheme != "https" or not host or parsed.username or parsed.password:
            raise SocialConnectorError("source_url must be a public HTTPS URL without credentials")
        if allowed_hosts:
            allowed = [str(x or "").strip().lower() for x in allowed_hosts if str(x or "").strip()]
            if not any(host == x or host.endswith("." + x) for x in allowed):
                raise SocialConnectorError("source_url host is not operator-allowlisted")
        return value

    def plan(self, data: dict[str, Any]) -> dict[str, Any]:
        mission_id = str(data.get("mission_id") or "").strip()
        video_id = str(data.get("video_id") or "").strip()
        platform = str(data.get("platform") or "").strip()
        cfg = self._connector(platform, require_ready=False)
        root, manifest, manifest_hash = self._package(mission_id, video_id, platform)

        title = str(data.get("title") or manifest.get("title") or video_id).strip()[:180]
        caption = str(data.get("caption") or title).strip()[:2200]
        if not title:
            raise SocialConnectorError("title is required")

        privacy = str(data.get("privacy") or cfg.get("default_privacy") or "").strip()
        if platform == "youtube_shorts":
            if privacy not in {"private", "unlisted", "public"}:
                raise SocialConnectorError("YouTube privacy must be private, unlisted, or public")
            if privacy != "private" and not bool(cfg.get("public_upload_audited")):
                raise SocialConnectorError(
                    "YouTube public/unlisted publishing is blocked until public_upload_audited=true"
                )
        elif platform == "tiktok":
            if privacy not in {
                "PUBLIC_TO_EVERYONE",
                "MUTUAL_FOLLOW_FRIENDS",
                "FOLLOWER_OF_CREATOR",
                "SELF_ONLY",
            }:
                raise SocialConnectorError("unsupported TikTok privacy level")
            if privacy == "PUBLIC_TO_EVERYONE" and not bool(cfg.get("direct_post_audited")):
                raise SocialConnectorError(
                    "TikTok public direct posting is blocked until direct_post_audited=true"
                )
        else:
            privacy = ""

        source_url = str(data.get("source_url") or "").strip()
        if platform == "instagram_reels":
            if not source_url:
                raise SocialConnectorError(
                    "Instagram requires source_url for the reviewed MP4 because the official Reel flow fetches the video from a public URL"
                )
            source_url = self._safe_https_url(
                source_url,
                allowed_hosts=list(cfg.get("allowed_video_url_hosts") or []),
            )
        elif source_url:
            source_url = self._safe_https_url(source_url)

        ai_generated = bool(
            data.get("ai_generated")
            if "ai_generated" in data
            else cfg.get("ai_generated_default", True)
        )
        material = {
            "mission_id": mission_id,
            "video_id": video_id,
            "platform": platform,
            "package_manifest_sha256": manifest_hash,
            "connector_hash": self._connector_hash(cfg),
            "title": title,
            "caption": caption,
            "privacy": privacy,
            "source_url": source_url,
            "ai_generated": ai_generated,
        }
        plan_hash = _sha256_bytes(_canonical(material).encode("utf-8"))
        row = {
            "id": uuid.uuid4().hex,
            **material,
            "plan_hash": plan_hash,
            "state": "AWAITING_PUBLISH_APPROVAL",
            "created_at": _utcnow(),
            "approved_at": None,
            "connector_ready": next(
                x["ready"] for x in self.connector_status() if x["id"] == platform
            ),
            "mp4_path": str(next(root.glob("*.mp4"))),
            "policy": "separate explicit publish approval required; plan is bound to package+connector hashes",
        }
        with self.lock, closing(self.db()) as c, c:
            existing = c.execute(
                "SELECT * FROM social_publish_plans WHERE plan_hash=?", (plan_hash,)
            ).fetchone()
            if existing:
                out = dict(existing)
                out["connector_ready"] = row["connector_ready"]
                out["mp4_path"] = row["mp4_path"]
                out["policy"] = row["policy"]
                return out
            c.execute(
                """INSERT INTO social_publish_plans
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    row["id"], mission_id, video_id, platform, manifest_hash,
                    row["connector_hash"], title, caption, privacy, source_url,
                    1 if ai_generated else 0, plan_hash, row["state"],
                    row["created_at"], None,
                ),
            )
            c.execute(
                "INSERT INTO social_publish_audit(ts,event,plan_id,message) VALUES(?,?,?,?)",
                (_utcnow(), "PLAN", row["id"], f"publish plan created for {platform}"),
            )
        return row

    def _load_plan(self, plan_id: str) -> dict[str, Any]:
        with closing(self.db()) as c:
            row = c.execute(
                "SELECT * FROM social_publish_plans WHERE id=?", (str(plan_id or ""),)
            ).fetchone()
        if not row:
            raise SocialConnectorError("publish plan not found")
        return dict(row)

    def _receipt(self, plan_id: str) -> dict[str, Any] | None:
        with closing(self.db()) as c:
            row = c.execute(
                "SELECT * FROM social_publish_receipts WHERE plan_id=?", (plan_id,)
            ).fetchone()
        if not row:
            return None
        out = dict(row)
        out["details"] = json.loads(out.pop("details_json") or "{}")
        return out

    def _verify_binding(self, plan: dict[str, Any]) -> tuple[dict[str, Any], Path]:
        cfg = self._connector(plan["platform"], require_ready=True)
        if self._connector_hash(cfg) != plan["connector_hash"]:
            raise SocialConnectorError("connector configuration changed; create a new publish plan")
        root, manifest, current_hash = self._package(
            plan["mission_id"], plan["video_id"], plan["platform"]
        )
        if current_hash != plan["package_manifest_sha256"]:
            raise SocialConnectorError("upload package changed; create a new publish plan")
        return cfg, next(root.glob("*.mp4"))

    def approve_and_execute(self, data: dict[str, Any]) -> dict[str, Any]:
        if data.get("confirm") != "PUBLISH THIS APPROVED VIDEO":
            raise SocialConnectorError(
                'confirm must equal "PUBLISH THIS APPROVED VIDEO"'
            )
        plan = self._load_plan(str(data.get("plan_id") or ""))
        existing = self._receipt(plan["id"])
        if existing:
            if existing["state"] in {
                "PUBLISHED_CONFIRMED",
                "PUBLISHED_CONFIRMED_PRIVATE",
                "UPLOADED_PRIVATE",
                "SUBMITTED_PROCESSING",
                "API_ACCEPTED",
                "UNCERTAIN",
            }:
                return dict(existing, duplicate_suppressed=True)

        cfg, mp4 = self._verify_binding(plan)
        approved_at = _utcnow()
        receipt_id = uuid.uuid4().hex
        details = {
            "platform": plan["platform"],
            "plan_hash": plan["plan_hash"],
            "package_manifest_sha256": plan["package_manifest_sha256"],
            "connector_hash": plan["connector_hash"],
            "secret_values_stored": False,
            "truth_boundary": "dispatch started != API accepted != processed != publicly viewable",
        }
        with self.lock, closing(self.db()) as c, c:
            c.execute(
                "UPDATE social_publish_plans SET state='APPROVED',approved_at=? WHERE id=?",
                (approved_at, plan["id"]),
            )
            c.execute(
                """INSERT OR REPLACE INTO social_publish_receipts
                   VALUES(?,?,?,?,?,?,?,?,?,?)""",
                (
                    receipt_id, plan["id"], plan["platform"], "STARTED", None,
                    None, json.dumps(details), approved_at, approved_at, None,
                ),
            )
            c.execute(
                "INSERT INTO social_publish_audit(ts,event,plan_id,message) VALUES(?,?,?,?)",
                (_utcnow(), "APPROVE_EXECUTE", plan["id"], "Commander publish approval received; platform dispatch started"),
            )

        try:
            result = self._dispatch(plan, cfg, mp4)
        except Exception as exc:
            uncertain = bool(getattr(exc, "uncertain", True))
            state = "UNCERTAIN" if uncertain else "FAILED"
            details["error"] = str(exc)[:2000]
            if uncertain:
                details["uncertain_reason"] = (
                    "platform may have received the dispatch; automatic replay refused"
                )
            with self.lock, closing(self.db()) as c, c:
                c.execute(
                    """UPDATE social_publish_receipts
                       SET state=?,details_json=?,updated_at=? WHERE plan_id=?""",
                    (state, json.dumps(details), _utcnow(), plan["id"]),
                )
                c.execute(
                    "UPDATE social_publish_plans SET state=? WHERE id=?",
                    (state, plan["id"]),
                )
                c.execute(
                    "INSERT INTO social_publish_audit(ts,event,plan_id,message) VALUES(?,?,?,?)",
                    (_utcnow(), state, plan["id"], details["error"]),
                )
            return self._receipt(plan["id"]) or {}

        return self._save_result(plan, result)

    def _save_result(self, plan: dict[str, Any], result: dict[str, Any]) -> dict[str, Any]:
        state = str(result.get("state") or "API_ACCEPTED")
        platform_ref = str(result.get("platform_ref") or "") or None
        public_url = str(result.get("public_url") or "") or None
        details = dict(result.get("details") or {})
        details.update(
            {
                "plan_hash": plan["plan_hash"],
                "package_manifest_sha256": plan["package_manifest_sha256"],
                "connector_hash": plan["connector_hash"],
                "secret_values_stored": False,
            }
        )
        completed_at = _utcnow() if state in {
            "PUBLISHED_CONFIRMED",
            "PUBLISHED_CONFIRMED_PRIVATE",
            "UPLOADED_PRIVATE",
            "FAILED",
        } else None
        with self.lock, closing(self.db()) as c, c:
            c.execute(
                """UPDATE social_publish_receipts
                   SET state=?,platform_ref=?,public_url=?,details_json=?,
                       updated_at=?,completed_at=?
                   WHERE plan_id=?""",
                (
                    state, platform_ref, public_url, json.dumps(details),
                    _utcnow(), completed_at, plan["id"],
                ),
            )
            c.execute(
                "UPDATE social_publish_plans SET state=? WHERE id=?",
                (state, plan["id"]),
            )
            c.execute(
                "INSERT INTO social_publish_audit(ts,event,plan_id,message) VALUES(?,?,?,?)",
                (_utcnow(), "RECEIPT", plan["id"], f"platform state: {state}"),
            )
        receipt = self._receipt(plan["id"]) or {}
        if (
            state == "PUBLISHED_CONFIRMED"
            and public_url
            and self.publication_recorder is not None
        ):
            try:
                publication = self.publication_recorder({
                    "mission_id": plan["mission_id"],
                    "video_id": plan["video_id"],
                    "platform": plan["platform"],
                    "url": public_url,
                    "platform_ref": platform_ref,
                    "connector_receipt_id": receipt.get("id"),
                    "published_at": receipt.get("completed_at") or _utcnow(),
                })
                receipt["publication_ledger"] = publication
            except Exception as exc:
                receipt["publication_ledger_error"] = str(exc)[:1000]
        return receipt

    def refresh(self, data: dict[str, Any]) -> dict[str, Any]:
        plan = self._load_plan(str(data.get("plan_id") or ""))
        receipt = self._receipt(plan["id"])
        if not receipt:
            raise SocialConnectorError("publish has not been executed")
        if receipt["state"] in {
            "PUBLISHED_CONFIRMED",
            "PUBLISHED_CONFIRMED_PRIVATE",
            "UPLOADED_PRIVATE",
            "FAILED",
            "UNCERTAIN",
        }:
            return receipt
        cfg, _ = self._verify_binding(plan)
        result = self._refresh_platform(plan, cfg, receipt)
        return self._save_result(plan, result)

    def _auth(self, cfg: dict[str, Any]) -> str:
        platform = str(cfg.get("id") or "").strip()
        try:
            return self.credentials.ensure_fresh(platform, cfg)
        except CredentialRefreshError as exc:
            raise SocialConnectorError(str(exc), uncertain=False) from exc

    def refresh_credentials(self) -> dict[str, Any]:
        results = []
        for platform in sorted(self.SUPPORTED):
            cfg = self._effective_cfg(platform)
            if not cfg.get("enabled"):
                continue
            before = self.credentials.status(platform, cfg)
            row = {
                "platform": platform,
                "before": before.get("health"),
                "after": before.get("health"),
                "refreshed": False,
            }
            if platform in {"youtube_shorts", "tiktok"} and before.get("health") in {
                "REFRESH_AVAILABLE",
                "REFRESH_DUE",
            }:
                try:
                    self.credentials.ensure_fresh(platform, cfg)
                    after = self.credentials.status(platform, cfg)
                    row["after"] = after.get("health")
                    row["refreshed"] = True
                except Exception as exc:
                    row["error"] = str(exc)[:500]
            results.append(row)
        return {"results": results, "secret_values_stored_in_ledger": False}

    def reconcile_pending(
        self,
        *,
        min_age_seconds: int = 45,
        limit: int = 8,
    ) -> dict[str, Any]:
        now = datetime.now(timezone.utc)
        with closing(self.db()) as db:
            rows = [
                dict(x)
                for x in db.execute(
                    """SELECT r.plan_id,r.state,r.updated_at
                       FROM social_publish_receipts r
                       WHERE r.state IN ('SUBMITTED_PROCESSING','API_ACCEPTED')
                       ORDER BY r.updated_at ASC
                       LIMIT ?""",
                    (max(1, min(int(limit), 25)),),
                )
            ]
        results = []
        for row in rows:
            try:
                updated = datetime.fromisoformat(
                    str(row.get("updated_at") or "").replace("Z", "+00:00")
                )
                if updated.tzinfo is None:
                    updated = updated.replace(tzinfo=timezone.utc)
                age = (now - updated.astimezone(timezone.utc)).total_seconds()
            except Exception:
                age = float(min_age_seconds)
            if age < max(15, int(min_age_seconds)):
                continue
            try:
                receipt = self.refresh({"plan_id": row["plan_id"]})
                results.append({
                    "plan_id": row["plan_id"],
                    "from_state": row["state"],
                    "to_state": receipt.get("state"),
                    "public_url": receipt.get("public_url"),
                })
            except Exception as exc:
                results.append({
                    "plan_id": row["plan_id"],
                    "from_state": row["state"],
                    "to_state": row["state"],
                    "deferred_error": str(exc)[:500],
                })
        return {
            "checked": len(rows),
            "reconciled": results,
            "policy": "poll pending receipts only; never replay FAILED or UNCERTAIN dispatches",
        }

    def _json_request(
        self,
        method: str,
        url: str,
        *,
        token: str | None = None,
        payload: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
    ) -> HttpResponse:
        h = dict(headers or {})
        if token:
            h["Authorization"] = "Bearer " + token
        body = None
        if payload is not None:
            h["Content-Type"] = "application/json; charset=UTF-8"
            body = json.dumps(payload).encode("utf-8")
        return self.transport.request(method, url, headers=h, body=body)

    @staticmethod
    def _require_exact_api_host(url: str, allowed: set[str], *, localhost_ok: bool = True) -> None:
        p = urlparse(url)
        host = (p.hostname or "").lower()
        if p.scheme == "https" and host in allowed:
            return
        if localhost_ok and p.scheme == "http" and host in {"127.0.0.1", "localhost", "::1"}:
            return
        raise SocialConnectorError("connector API host is not allowlisted")

    def _dispatch(self, plan: dict[str, Any], cfg: dict[str, Any], mp4: Path) -> dict[str, Any]:
        platform = plan["platform"]
        if platform == "youtube_shorts":
            return self._dispatch_youtube(plan, cfg, mp4)
        if platform == "tiktok":
            return self._dispatch_tiktok(plan, cfg, mp4)
        if platform == "instagram_reels":
            return self._dispatch_instagram(plan, cfg)
        if platform == "facebook_reels":
            return self._dispatch_facebook(plan, cfg, mp4)
        raise SocialConnectorError("unsupported platform")

    def _refresh_platform(
        self,
        plan: dict[str, Any],
        cfg: dict[str, Any],
        receipt: dict[str, Any],
    ) -> dict[str, Any]:
        if plan["platform"] == "youtube_shorts":
            return self._refresh_youtube(plan, cfg, receipt)
        if plan["platform"] == "tiktok":
            return self._refresh_tiktok(plan, cfg, receipt)
        if plan["platform"] == "instagram_reels":
            return self._refresh_instagram(plan, cfg, receipt)
        if plan["platform"] == "facebook_reels":
            return self._refresh_facebook(plan, cfg, receipt)
        raise SocialConnectorError("unsupported platform")

    def _dispatch_youtube(self, plan, cfg, mp4):
        token = self._auth(cfg)
        base = str(cfg.get("api_base") or "https://www.googleapis.com").rstrip("/")
        self._require_exact_api_host(base, {"www.googleapis.com"})
        meta = {
            "snippet": {
                "title": plan["title"][:100],
                "description": plan["caption"][:5000],
                "categoryId": "22",
            },
            "status": {"privacyStatus": plan["privacy"]},
        }
        url = (
            base
            + "/upload/youtube/v3/videos?"
            + urlencode(
                {
                    "uploadType": "resumable",
                    "part": "snippet,status",
                    "notifySubscribers": "false",
                }
            )
        )
        init = self._json_request(
            "POST",
            url,
            token=token,
            payload=meta,
            headers={
                "X-Upload-Content-Type": "video/mp4",
                "X-Upload-Content-Length": str(mp4.stat().st_size),
            },
        )
        location = init.headers.get("location")
        if not location:
            raise SocialConnectorError("YouTube did not return resumable upload location", uncertain=True)
        self._require_exact_api_host(location, {"www.googleapis.com"})
        raw = mp4.read_bytes()
        uploaded = self.transport.request(
            "PUT",
            location,
            headers={
                "Authorization": "Bearer " + token,
                "Content-Type": "video/mp4",
                "Content-Length": str(len(raw)),
            },
            body=raw,
        )
        data = uploaded.json()
        video_id = str(data.get("id") or "")
        if not video_id:
            raise SocialConnectorError("YouTube upload returned no video id", uncertain=True)
        provisional = {
            "state": "SUBMITTED_PROCESSING",
            "platform_ref": video_id,
            "public_url": None,
            "details": {"youtube_video_id": video_id, "requested_privacy": plan["privacy"]},
        }
        return self._refresh_youtube(plan, cfg, {"details": provisional["details"], "platform_ref": video_id})

    def _refresh_youtube(self, plan, cfg, receipt):
        token = self._auth(cfg)
        base = str(cfg.get("api_base") or "https://www.googleapis.com").rstrip("/")
        self._require_exact_api_host(base, {"www.googleapis.com"})
        details = dict(receipt.get("details") or {})
        video_id = str(receipt.get("platform_ref") or details.get("youtube_video_id") or "")
        if not video_id:
            raise SocialConnectorError("YouTube receipt is missing video id")
        url = base + "/youtube/v3/videos?" + urlencode(
            {"part": "status,processingDetails", "id": video_id}
        )
        resp = self._json_request("GET", url, token=token)
        data = resp.json()
        items = data.get("items") or []
        if not items:
            return {
                "state": "SUBMITTED_PROCESSING",
                "platform_ref": video_id,
                "details": {**details, "status_check": "video not yet returned"},
            }
        item = items[0]
        status = item.get("status") or {}
        processing = item.get("processingDetails") or {}
        upload_status = str(status.get("uploadStatus") or "")
        processing_status = str(processing.get("processingStatus") or "")
        privacy = str(status.get("privacyStatus") or "")
        details.update(
            {
                "youtube_video_id": video_id,
                "upload_status": upload_status,
                "processing_status": processing_status,
                "actual_privacy": privacy,
            }
        )
        if upload_status in {"failed", "rejected", "deleted"} or processing_status == "failed":
            return {"state": "FAILED", "platform_ref": video_id, "details": details}
        if upload_status == "processed" or processing_status == "succeeded":
            if privacy == "private":
                return {
                    "state": "UPLOADED_PRIVATE",
                    "platform_ref": video_id,
                    "details": details,
                }
            return {
                "state": "PUBLISHED_CONFIRMED",
                "platform_ref": video_id,
                "public_url": f"https://youtu.be/{video_id}",
                "details": details,
            }
        return {
            "state": "SUBMITTED_PROCESSING",
            "platform_ref": video_id,
            "details": details,
        }

    @staticmethod
    def _tiktok_chunks(size: int) -> tuple[int, int]:
        mib = 1024 * 1024
        if size <= 128 * mib:
            return min(size, 64 * mib), 1
        chunk = 64 * mib
        return chunk, max(1, size // chunk)

    def _dispatch_tiktok(self, plan, cfg, mp4):
        token = self._auth(cfg)
        base = str(cfg.get("api_base") or "https://open.tiktokapis.com").rstrip("/")
        self._require_exact_api_host(base, {"open.tiktokapis.com"})
        creator = self._json_request(
            "POST",
            base + "/v2/post/publish/creator_info/query/",
            token=token,
            payload={},
        ).json()
        info = creator.get("data") or {}
        options = list(info.get("privacy_level_options") or [])
        if plan["privacy"] not in options:
            raise SocialConnectorError("requested TikTok privacy is not currently allowed for this creator")
        max_duration = int(info.get("max_video_post_duration_sec") or 0)
        size = mp4.stat().st_size
        chunk_size, count = self._tiktok_chunks(size)
        payload = {
            "post_info": {
                "title": plan["caption"][:2200],
                "privacy_level": plan["privacy"],
                "disable_duet": bool(info.get("duet_disabled", False)),
                "disable_comment": bool(info.get("comment_disabled", False)),
                "disable_stitch": bool(info.get("stitch_disabled", False)),
                "is_aigc": bool(plan["ai_generated"]),
            },
            "source_info": {
                "source": "FILE_UPLOAD",
                "video_size": size,
                "chunk_size": chunk_size,
                "total_chunk_count": count,
            },
        }
        init = self._json_request(
            "POST",
            base + "/v2/post/publish/video/init/",
            token=token,
            payload=payload,
        ).json()
        err = init.get("error") or {}
        if err and str(err.get("code") or "ok") != "ok":
            raise SocialConnectorError(f"TikTok init failed: {err.get('code')}: {err.get('message')}")
        init_data = init.get("data") or {}
        publish_id = str(init_data.get("publish_id") or "")
        upload_url = str(init_data.get("upload_url") or "")
        if not publish_id or not upload_url:
            raise SocialConnectorError("TikTok init returned incomplete upload coordinates", uncertain=True)
        self._require_exact_api_host(
            upload_url,
            {"open-upload.tiktokapis.com"},
        )
        total = size
        with mp4.open("rb") as fh:
            first = 0
            for idx in range(count):
                if idx == count - 1:
                    payload_bytes = fh.read()
                else:
                    payload_bytes = fh.read(chunk_size)
                if not payload_bytes:
                    raise SocialConnectorError("TikTok upload chunk unexpectedly empty", uncertain=True)
                last = first + len(payload_bytes) - 1
                self.transport.request(
                    "PUT",
                    upload_url,
                    headers={
                        "Content-Type": "video/mp4",
                        "Content-Length": str(len(payload_bytes)),
                        "Content-Range": f"bytes {first}-{last}/{total}",
                    },
                    body=payload_bytes,
                )
                first = last + 1
        provisional = {
            "platform_ref": publish_id,
            "details": {
                "publish_id": publish_id,
                "creator_username": info.get("creator_username"),
                "privacy": plan["privacy"],
                "max_video_post_duration_sec": max_duration,
                "is_aigc": bool(plan["ai_generated"]),
            },
        }
        return self._refresh_tiktok(plan, cfg, provisional)

    def _refresh_tiktok(self, plan, cfg, receipt):
        token = self._auth(cfg)
        base = str(cfg.get("api_base") or "https://open.tiktokapis.com").rstrip("/")
        self._require_exact_api_host(base, {"open.tiktokapis.com"})
        details = dict(receipt.get("details") or {})
        publish_id = str(receipt.get("platform_ref") or details.get("publish_id") or "")
        if not publish_id:
            raise SocialConnectorError("TikTok receipt is missing publish_id")
        data = self._json_request(
            "POST",
            base + "/v2/post/publish/status/fetch/",
            token=token,
            payload={"publish_id": publish_id},
        ).json()
        err = data.get("error") or {}
        if err and str(err.get("code") or "ok") != "ok":
            raise SocialConnectorError(f"TikTok status failed: {err.get('code')}: {err.get('message')}")
        state = data.get("data") or {}
        status = str(state.get("status") or "")
        post_ids = list(state.get("publicaly_available_post_id") or [])
        details.update(
            {
                "publish_id": publish_id,
                "tiktok_status": status,
                "fail_reason": state.get("fail_reason"),
                "public_post_ids": post_ids,
                "uploaded_bytes": state.get("uploaded_bytes"),
            }
        )
        if status == "FAILED":
            return {"state": "FAILED", "platform_ref": publish_id, "details": details}
        if status == "PUBLISH_COMPLETE":
            if post_ids:
                post_id = str(post_ids[0])
                username = str(details.get("creator_username") or "").lstrip("@")
                url = (
                    f"https://www.tiktok.com/@{username}/video/{post_id}"
                    if username
                    else None
                )
                return {
                    "state": "PUBLISHED_CONFIRMED",
                    "platform_ref": publish_id,
                    "public_url": url,
                    "details": details,
                }
            return {
                "state": "PUBLISHED_CONFIRMED_PRIVATE",
                "platform_ref": publish_id,
                "details": details,
            }
        return {
            "state": "SUBMITTED_PROCESSING",
            "platform_ref": publish_id,
            "details": details,
        }

    def _meta_coordinates(self, cfg, id_env_key):
        token = self._auth(cfg)
        version_env = str(cfg.get("graph_version_env") or "").strip()
        graph_version = os.environ.get(version_env, "").strip()
        object_env = str(cfg.get(id_env_key) or "").strip()
        object_id = os.environ.get(object_env, "").strip()
        if not graph_version or not object_id:
            raise SocialConnectorError("Meta connector coordinates are incomplete")
        if not graph_version.startswith("v") or "." not in graph_version:
            raise SocialConnectorError("ULTRON_META_GRAPH_VERSION must look like vNN.0")
        base = str(cfg.get("api_base") or "https://graph.facebook.com").rstrip("/")
        self._require_exact_api_host(base, {"graph.facebook.com"})
        return token, base, graph_version, object_id

    def _form_request(self, method, url, *, token, fields):
        body = urlencode(fields).encode("utf-8")
        return self.transport.request(
            method,
            url,
            headers={
                "Authorization": "Bearer " + token,
                "Content-Type": "application/x-www-form-urlencoded",
            },
            body=body,
        )

    def _dispatch_instagram(self, plan, cfg):
        token, base, version, ig_id = self._meta_coordinates(cfg, "user_id_env")
        source_url = self._safe_https_url(
            plan["source_url"],
            allowed_hosts=list(cfg.get("allowed_video_url_hosts") or []),
        )
        data = self._form_request(
            "POST",
            f"{base}/{version}/{ig_id}/media",
            token=token,
            fields={
                "media_type": "REELS",
                "video_url": source_url,
                "caption": plan["caption"][:2200],
                "share_to_feed": "true" if cfg.get("share_to_feed", True) else "false",
            },
        ).json()
        container = str(data.get("id") or "")
        if not container:
            raise SocialConnectorError("Instagram did not return a media container id", uncertain=True)
        provisional = {
            "platform_ref": container,
            "details": {
                "container_id": container,
                "ig_user_id": ig_id,
                "source_url_sha256": _sha256_bytes(source_url.encode("utf-8")),
                "media_id": None,
            },
        }
        return self._refresh_instagram(plan, cfg, provisional)

    def _refresh_instagram(self, plan, cfg, receipt):
        token, base, version, ig_id = self._meta_coordinates(cfg, "user_id_env")
        details = dict(receipt.get("details") or {})
        media_id = str(details.get("media_id") or "")
        if media_id:
            resp = self.transport.request(
                "GET",
                f"{base}/{version}/{media_id}?{urlencode({'fields':'permalink'})}",
                headers={"Authorization": "Bearer " + token},
            ).json()
            permalink = str(resp.get("permalink") or "")
            return {
                "state": "PUBLISHED_CONFIRMED" if permalink else "API_ACCEPTED",
                "platform_ref": media_id,
                "public_url": permalink or None,
                "details": details,
            }

        container = str(receipt.get("platform_ref") or details.get("container_id") or "")
        if not container:
            raise SocialConnectorError("Instagram receipt is missing container id")
        status = self.transport.request(
            "GET",
            f"{base}/{version}/{container}?{urlencode({'fields':'status_code,status'})}",
            headers={"Authorization": "Bearer " + token},
        ).json()
        status_code = str(status.get("status_code") or "")
        details.update(
            {
                "container_id": container,
                "container_status_code": status_code,
                "container_status": status.get("status"),
            }
        )
        if status_code in {"ERROR", "EXPIRED"}:
            return {"state": "FAILED", "platform_ref": container, "details": details}
        if status_code != "FINISHED":
            return {
                "state": "SUBMITTED_PROCESSING",
                "platform_ref": container,
                "details": details,
            }

        published = self._form_request(
            "POST",
            f"{base}/{version}/{ig_id}/media_publish",
            token=token,
            fields={"creation_id": container},
        ).json()
        media_id = str(published.get("id") or "")
        if not media_id:
            raise SocialConnectorError("Instagram media_publish returned no media id", uncertain=True)
        details["media_id"] = media_id
        return {
            "state": "API_ACCEPTED",
            "platform_ref": media_id,
            "details": details,
        }

    def _dispatch_facebook(self, plan, cfg, mp4):
        token, base, version, page_id = self._meta_coordinates(cfg, "page_id_env")
        start = self._form_request(
            "POST",
            f"{base}/{version}/{page_id}/video_reels",
            token=token,
            fields={"upload_phase": "start"},
        ).json()
        video_id = str(start.get("video_id") or "")
        upload_url = str(start.get("upload_url") or "")
        if not video_id or not upload_url:
            raise SocialConnectorError("Facebook Reel start returned incomplete upload coordinates", uncertain=True)
        self._require_exact_api_host(upload_url, {"rupload.facebook.com"})
        raw = mp4.read_bytes()
        self.transport.request(
            "POST",
            upload_url,
            headers={
                "Authorization": "OAuth " + token,
                "Content-Type": "application/octet-stream",
                "file_size": str(len(raw)),
            },
            body=raw,
        )
        finished = self._form_request(
            "POST",
            f"{base}/{version}/{page_id}/video_reels",
            token=token,
            fields={
                "video_id": video_id,
                "upload_phase": "finish",
                "video_state": "PUBLISHED",
                "description": plan["caption"][:5000],
                "title": plan["title"][:255],
            },
        ).json()
        if finished.get("success") is not True:
            raise SocialConnectorError("Facebook did not confirm Reel publish request", uncertain=True)
        provisional = {
            "platform_ref": video_id,
            "details": {"facebook_video_id": video_id, "page_id": page_id},
        }
        return self._refresh_facebook(plan, cfg, provisional)

    def _refresh_facebook(self, plan, cfg, receipt):
        token, base, version, page_id = self._meta_coordinates(cfg, "page_id_env")
        details = dict(receipt.get("details") or {})
        video_id = str(receipt.get("platform_ref") or details.get("facebook_video_id") or "")
        if not video_id:
            raise SocialConnectorError("Facebook receipt is missing video id")
        url = f"{base}/{version}/{video_id}?{urlencode({'fields':'status,permalink_url'})}"
        data = self.transport.request(
            "GET",
            url,
            headers={"Authorization": "Bearer " + token},
        ).json()
        permalink = str(data.get("permalink_url") or "")
        status = data.get("status")
        details.update({"facebook_video_id": video_id, "status": status, "page_id": page_id})
        if isinstance(status, dict):
            video_status = str(status.get("video_status") or status.get("processing_phase") or "")
            if video_status.lower() in {"error", "failed"}:
                return {"state": "FAILED", "platform_ref": video_id, "details": details}
        if permalink:
            return {
                "state": "PUBLISHED_CONFIRMED",
                "platform_ref": video_id,
                "public_url": permalink,
                "details": details,
            }
        return {
            "state": "API_ACCEPTED",
            "platform_ref": video_id,
            "details": details,
        }

    def snapshot(self) -> dict[str, Any]:
        with self.lock, closing(self.db()) as c:
            plans = [dict(x) for x in c.execute(
                "SELECT * FROM social_publish_plans ORDER BY created_at DESC LIMIT 200"
            )]
            receipts = []
            for row in c.execute(
                "SELECT * FROM social_publish_receipts ORDER BY updated_at DESC LIMIT 200"
            ):
                item = dict(row)
                item["details"] = json.loads(item.pop("details_json") or "{}")
                receipts.append(item)
            audit = [dict(x) for x in c.execute(
                "SELECT ts,event,plan_id,message FROM social_publish_audit ORDER BY id DESC LIMIT 200"
            )]
        for p in plans:
            p["ai_generated"] = bool(p["ai_generated"])
        return {
            "connectors": self.connector_status(),
            "plans": plans,
            "receipts": receipts,
            "audit": audit,
            "ready_for_live_publish": any(x["ready"] for x in self.connector_status()),
            "secrets_persisted": False,
            "policy": "separate plan + explicit Commander publish approval; pending receipts may auto-reconcile; uncertain dispatches never auto-replay",
            "truth_boundary": "planned != approved != dispatched != API accepted != processed != publicly viewable",
        }
