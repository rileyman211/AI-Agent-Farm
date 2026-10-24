"""Local, durable enquiry intake and owner review. No model or network calls.

This is the first connected Price Marketing implementation slice. Source/event
identifiers provide idempotency, not proof of an authenticated live connector.
"""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from .sqlite_utils import connect


class EnquiryError(ValueError):
    pass


class EnquiryConflict(EnquiryError):
    pass


FIELDS = {
    "source", "event_id", "business_name", "contact_name", "email", "message",
    "contact_permission", "sensitive_data", "data_kind",
}
STATUSES = {"AWAITING_REVIEW", "NEEDS_INFORMATION", "READY_FOR_DISCOVERY", "CLOSED"}
TRUTH = "Local intake/review; model fields describe attributed runs only. No live connector, send, payment or client acceptance is verified."


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _text(value: object, field: str, limit: int, *, required: bool = False,
          multiline: bool = False) -> str:
    if not isinstance(value, str) or len(value) > limit:
        raise EnquiryError(f"{field} must be text of at most {limit} characters")
    allowed_controls = "\n\r\t" if multiline else ""
    if any((ord(ch) < 32 or ord(ch) == 127) and ch not in allowed_controls for ch in value):
        raise EnquiryError(f"{field} contains unsupported control characters")
    value = value.strip()
    if required and not value:
        raise EnquiryError(f"{field} is required")
    return value


def _positive_int(value: object, field: str) -> int:
    if type(value) is not int or value < 1:
        raise EnquiryError(f"{field} must be a positive integer")
    return value


def _validate(payload: object) -> tuple[dict, list[str], str]:
    if not isinstance(payload, dict) or set(payload) - FIELDS:
        raise EnquiryError("enquiry must be an object containing only supported fields")
    out = {}
    for field, limit in (("source", 80), ("event_id", 200)):
        value = _text(payload.get(field), field, limit, required=True)
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:/-]*", value):
            raise EnquiryError(f"{field} must be a stable identifier without spaces")
        out[field] = value
    for field, limit in (("business_name", 240), ("contact_name", 240), ("email", 320), ("message", 10000)):
        out[field] = _text(payload.get(field, ""), field, limit, multiline=field == "message")
    out["email"] = out["email"].casefold()
    for field in ("contact_permission", "sensitive_data"):
        if type(payload.get(field)) is not bool:
            raise EnquiryError(f"{field} must be explicitly true or false")
        out[field] = payload[field]
    kind = payload.get("data_kind", "LOCAL_UNVERIFIED")
    if not isinstance(kind, str) or kind not in {"SYNTHETIC", "LOCAL_UNVERIFIED"}:
        raise EnquiryError("data_kind must be SYNTHETIC or LOCAL_UNVERIFIED")
    out["data_kind"] = kind
    issues = ["missing_" + field for field in ("business_name", "contact_name", "email", "message") if not out[field]]
    if out["email"] and not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", out["email"]):
        issues.append("invalid_email")
    if not out["contact_permission"]:
        issues.append("contact_permission_not_recorded")
    if out["sensitive_data"]:
        issues.append("sensitive_data_review_required")
    route = ("SENSITIVE_DATA_REVIEW" if out["sensitive_data"] else
             "CONTACT_PERMISSION_REQUIRED" if not out["contact_permission"] else
             "MISSING_INFORMATION" if issues else "STANDARD_REVIEW")
    return out, issues, route


class EnquiryStore:
    """One SQLite file is one local owner's review workspace, not a public CRM."""

    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._db() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript("""
                CREATE TABLE IF NOT EXISTS price_enquiries(
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    source TEXT NOT NULL,
                    event_id TEXT NOT NULL,
                    payload_sha256 TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    route TEXT NOT NULL,
                    issues_json TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'AWAITING_REVIEW'
                        CHECK(status IN ('AWAITING_REVIEW','NEEDS_INFORMATION','READY_FOR_DISCOVERY','CLOSED')),
                    owner TEXT NOT NULL,
                    review_note TEXT NOT NULL DEFAULT '',
                    version INTEGER NOT NULL DEFAULT 1,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    UNIQUE(source,event_id)
                );
                CREATE TABLE IF NOT EXISTS price_enquiry_events(
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    enquiry_id INTEGER NOT NULL REFERENCES price_enquiries(id),
                    event TEXT NOT NULL,
                    actor TEXT NOT NULL,
                    detail_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS price_enquiries_queue
                    ON price_enquiries(status,id);
            """)
            # Upgrade existing local intake databases without replacing records.
            db.execute("BEGIN IMMEDIATE")
            columns = {row["name"] for row in db.execute("PRAGMA table_info(price_enquiries)")}
            for name, declaration in (
                ("model_status", "TEXT NOT NULL DEFAULT 'NOT_RUN'"),
                ("model_run_id", "INTEGER"),
                ("model_proposal_json", "TEXT NOT NULL DEFAULT 'null'"),
            ):
                if name not in columns:
                    db.execute(f"ALTER TABLE price_enquiries ADD COLUMN {name} {declaration}")

    def _db(self):
        db = connect(self.path, timeout=5)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        return db

    @staticmethod
    def _public(row) -> dict:
        item = dict(row)
        item["enquiry"] = json.loads(item.pop("payload_json"))
        item["review_issues"] = json.loads(item.pop("issues_json"))
        item["model_proposal"] = json.loads(item.pop("model_proposal_json"))
        item.update(can_send=False, truth_boundary=TRUTH)
        return item

    @staticmethod
    def _event(db, enquiry_id: int, event: str, actor: str, detail: dict, now: str):
        db.execute(
            "INSERT INTO price_enquiry_events(enquiry_id,event,actor,detail_json,created_at) VALUES(?,?,?,?,?)",
            (enquiry_id, event, actor, json.dumps(detail, sort_keys=True), now),
        )

    def ingest(self, payload: object, *, owner: str = "Riley / Price Marketing") -> dict:
        enquiry, issues, route = _validate(payload)
        owner = _text(owner, "owner", 240, required=True)
        encoded = json.dumps(enquiry, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        digest = hashlib.sha256(encoded.encode("utf-8")).hexdigest()
        now = _now()
        with self._db() as db:
            db.execute("BEGIN IMMEDIATE")
            prior = db.execute(
                "SELECT * FROM price_enquiries WHERE source=? AND event_id=?",
                (enquiry["source"], enquiry["event_id"]),
            ).fetchone()
            if prior:
                if prior["payload_sha256"] != digest:
                    raise EnquiryConflict("source/event_id was already recorded with different content; inspect the original before resolving")
                return {"duplicate": True, "record": self._public(prior)}
            cursor = db.execute(
                """INSERT INTO price_enquiries(source,event_id,payload_sha256,payload_json,route,
                   issues_json,owner,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?)""",
                (enquiry["source"], enquiry["event_id"], digest, encoded, route,
                 json.dumps(issues), owner, now, now),
            )
            enquiry_id = cursor.lastrowid
            self._event(db, enquiry_id, "INTAKE_RECORDED", "local_intake", {"route": route}, now)
            row = db.execute("SELECT * FROM price_enquiries WHERE id=?", (enquiry_id,)).fetchone()
            return {"duplicate": False, "record": self._public(row)}

    def get(self, enquiry_id: int) -> dict:
        enquiry_id = _positive_int(enquiry_id, "enquiry_id")
        with self._db() as db:
            row = db.execute("SELECT * FROM price_enquiries WHERE id=?", (enquiry_id,)).fetchone()
            if not row:
                raise EnquiryError("enquiry not found")
            return self._public(row)

    def queue(self, *, include_closed: bool = False, limit: int = 100) -> list[dict]:
        if type(include_closed) is not bool or type(limit) is not int or not 1 <= limit <= 500:
            raise EnquiryError("include_closed must be boolean and limit must be between 1 and 500")
        with self._db() as db:
            rows = db.execute(
                "SELECT * FROM price_enquiries WHERE (? OR status<>'CLOSED') ORDER BY id LIMIT ?",
                (include_closed, limit),
            ).fetchall()
            return [self._public(row) for row in rows]

    def review(self, enquiry_id: int, *, expected_version: int, disposition: str,
               owner: str, note: str) -> dict:
        enquiry_id = _positive_int(enquiry_id, "enquiry_id")
        expected_version = _positive_int(expected_version, "expected_version")
        if not isinstance(disposition, str) or disposition not in STATUSES:
            raise EnquiryError("unsupported review disposition")
        owner = _text(owner, "owner", 240, required=True)
        note = _text(note, "note", 2000, required=True, multiline=True)
        now = _now()
        with self._db() as db:
            db.execute("BEGIN IMMEDIATE")
            prior = db.execute("SELECT * FROM price_enquiries WHERE id=?", (enquiry_id,)).fetchone()
            if not prior:
                raise EnquiryError("enquiry not found")
            if prior["version"] != expected_version:
                raise EnquiryConflict("review changed since it was read; reload before recording a decision")
            db.execute(
                "UPDATE price_enquiries SET status=?,owner=?,review_note=?,version=version+1,updated_at=? WHERE id=?",
                (disposition, owner, note, now, enquiry_id),
            )
            self._event(db, enquiry_id, "REVIEW_RECORDED", owner,
                        {"from": prior["status"], "to": disposition, "version": expected_version + 1, "note": note}, now)
            return self._public(db.execute("SELECT * FROM price_enquiries WHERE id=?", (enquiry_id,)).fetchone())

    def history(self, enquiry_id: int) -> list[dict]:
        enquiry_id = _positive_int(enquiry_id, "enquiry_id")
        with self._db() as db:
            if not db.execute("SELECT 1 FROM price_enquiries WHERE id=?", (enquiry_id,)).fetchone():
                raise EnquiryError("enquiry not found")
            rows = db.execute(
                "SELECT id,event,actor,detail_json,created_at FROM price_enquiry_events WHERE enquiry_id=? ORDER BY id",
                (enquiry_id,),
            ).fetchall()
            return [dict(id=row["id"], event=row["event"], actor=row["actor"],
                         detail=json.loads(row["detail_json"]), created_at=row["created_at"]) for row in rows]
