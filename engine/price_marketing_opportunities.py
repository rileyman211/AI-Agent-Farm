"""Local sales next actions, linked to explicitly reviewed enquiries.

No inference, outreach, proposal acceptance, payment or sale is performed here.
"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import date, datetime
from zoneinfo import ZoneInfo

from .price_marketing_enquiries import EnquiryConflict, EnquiryError, EnquiryStore, _now, _positive_int, _text

STAGES = {"DISCOVERY_TO_ARRANGE", "ON_HOLD", "CLOSED_NO_FIT"}
DUE_TIMEZONE = "America/New_York"
TRUTH = "Local opportunity and next-action records only. No buyer conversation, proposal approval, agreement, payment, sale or client acceptance is verified."
SELECT = """SELECT o.*, e.payload_json AS source_json, e.status AS source_status,
    e.version AS source_version, e.route AS source_route, e.issues_json AS source_issues
    FROM price_opportunities o JOIN price_enquiries e ON e.id=o.enquiry_id"""


def _today():
    return datetime.now(ZoneInfo(DUE_TIMEZONE)).date()


def _due(value):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        raise EnquiryError("next_action_due_date must be a YYYY-MM-DD calendar date")
    try:
        date.fromisoformat(value)
    except ValueError:
        raise EnquiryError("next_action_due_date is not a valid date") from None
    return value


def _ready(enquiry, status, route, issues):
    return (status == "READY_FOR_DISCOVERY" and route == "STANDARD_REVIEW" and not issues
            and enquiry["contact_permission"] and not enquiry["sensitive_data"])


class OpportunityStore:
    def __init__(self, store: EnquiryStore):
        self.store = store
        with store._db() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS price_opportunities(
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    enquiry_id INTEGER NOT NULL UNIQUE REFERENCES price_enquiries(id),
                    source_enquiry_version INTEGER NOT NULL,
                    creation_sha256 TEXT NOT NULL,
                    stage TEXT NOT NULL DEFAULT 'DISCOVERY_TO_ARRANGE'
                        CHECK(stage IN ('DISCOVERY_TO_ARRANGE','ON_HOLD','CLOSED_NO_FIT')),
                    owner TEXT NOT NULL,
                    next_action TEXT NOT NULL,
                    next_action_due_date TEXT NOT NULL,
                    note TEXT NOT NULL,
                    version INTEGER NOT NULL DEFAULT 1,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS price_opportunity_events(
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    opportunity_id INTEGER NOT NULL REFERENCES price_opportunities(id),
                    event TEXT NOT NULL,
                    actor TEXT NOT NULL,
                    detail_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS price_opportunities_due
                    ON price_opportunities(stage,next_action_due_date,id);
            """)

    @staticmethod
    def _public(row):
        result = dict(row)
        source = json.loads(result.pop("source_json"))
        issues = json.loads(result.pop("source_issues"))
        ready = _ready(source, result["source_status"], result["source_route"], issues)
        result.pop("creation_sha256")
        result["source_enquiry"] = {key: source[key] for key in
            ("business_name", "contact_name", "email", "data_kind", "contact_permission", "sensitive_data")}
        result["source_ready"] = bool(ready)
        result["source_review_issues"] = issues
        result["next_action_due_timezone"] = DUE_TIMEZONE
        result["overdue"] = (ready and result["stage"] == "DISCOVERY_TO_ARRANGE"
                             and date.fromisoformat(result["next_action_due_date"]) < _today())
        result.update(can_send=False, sale_verified=False, truth_boundary=TRUTH)
        return result

    @staticmethod
    def _event(db, opportunity_id, event, actor, detail, now):
        db.execute("INSERT INTO price_opportunity_events(opportunity_id,event,actor,detail_json,created_at) VALUES(?,?,?,?,?)",
                   (opportunity_id, event, actor, json.dumps(detail, sort_keys=True), now))

    @staticmethod
    def _values(owner, next_action, next_action_due_date, note):
        return dict(owner=_text(owner, "owner", 240, required=True),
                    next_action=_text(next_action, "next_action", 1000, required=True, multiline=True),
                    next_action_due_date=_due(next_action_due_date),
                    note=_text(note, "note", 2000, required=True, multiline=True))

    def create(self, enquiry_id: int, *, expected_enquiry_version: int, owner: str,
               next_action: str, next_action_due_date: str, note: str):
        enquiry_id = _positive_int(enquiry_id, "enquiry_id")
        expected_enquiry_version = _positive_int(expected_enquiry_version, "expected_enquiry_version")
        values = self._values(owner, next_action, next_action_due_date, note)
        request = dict(enquiry_id=enquiry_id, expected_enquiry_version=expected_enquiry_version, **values)
        digest = hashlib.sha256(json.dumps(request, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        now = _now()
        with self.store._db() as db:
            db.execute("BEGIN IMMEDIATE")
            existing = db.execute(SELECT + " WHERE o.enquiry_id=?", (enquiry_id,)).fetchone()
            if existing:
                if existing["creation_sha256"] != digest:
                    raise EnquiryConflict("This enquiry already has an opportunity. Reload it before making changes.")
                # Reconcile the original creation even if its source/stage later
                # changed. Replaying never restores old next actions or reopens it.
                return {"duplicate": True, "record": self._public(existing)}
            source = db.execute("SELECT * FROM price_enquiries WHERE id=?", (enquiry_id,)).fetchone()
            if not source:
                raise EnquiryError("enquiry not found")
            if source["version"] != expected_enquiry_version:
                raise EnquiryConflict("The source enquiry changed. Reload its review before creating an opportunity.")
            if not _ready(json.loads(source["payload_json"]), source["status"], source["route"], json.loads(source["issues_json"])):
                raise EnquiryError("A current READY_FOR_DISCOVERY review, complete details and contact permission are required; sensitive enquiries stay held.")
            cursor = db.execute("""INSERT INTO price_opportunities(enquiry_id,source_enquiry_version,creation_sha256,
                owner,next_action,next_action_due_date,note,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?)""",
                (enquiry_id, expected_enquiry_version, digest, values["owner"], values["next_action"],
                 values["next_action_due_date"], values["note"], now, now))
            opportunity_id = cursor.lastrowid
            self._event(db, opportunity_id, "OPPORTUNITY_CREATED", values["owner"],
                        dict(**request, stage="DISCOVERY_TO_ARRANGE", version=1), now)
            self.store._event(db, enquiry_id, "OPPORTUNITY_LINKED", values["owner"],
                              {"opportunity_id": opportunity_id, "note": values["note"]}, now)
            return {"duplicate": False, "record": self._public(db.execute(SELECT + " WHERE o.id=?", (opportunity_id,)).fetchone())}

    def get(self, opportunity_id: int):
        opportunity_id = _positive_int(opportunity_id, "opportunity_id")
        with self.store._db() as db:
            row = db.execute(SELECT + " WHERE o.id=?", (opportunity_id,)).fetchone()
            if not row:
                raise EnquiryError("opportunity not found")
            return self._public(row)

    def for_enquiry(self, enquiry_id: int):
        enquiry_id = _positive_int(enquiry_id, "enquiry_id")
        with self.store._db() as db:
            row = db.execute(SELECT + " WHERE o.enquiry_id=?", (enquiry_id,)).fetchone()
            return self._public(row) if row else None

    def queue(self, *, include_closed=False, limit=500):
        if type(include_closed) is not bool or type(limit) is not int or not 1 <= limit <= 500:
            raise EnquiryError("include_closed must be boolean and limit must be between 1 and 500")
        with self.store._db() as db:
            rows = db.execute(SELECT + " WHERE (? OR o.stage<>'CLOSED_NO_FIT') ORDER BY o.next_action_due_date,o.id LIMIT ?",
                              (include_closed, limit)).fetchall()
            return [self._public(row) for row in rows]

    def update(self, opportunity_id: int, *, expected_version: int, expected_enquiry_version: int,
               stage: str, owner: str, next_action: str, next_action_due_date: str, note: str):
        opportunity_id = _positive_int(opportunity_id, "opportunity_id")
        expected_version = _positive_int(expected_version, "expected_version")
        expected_enquiry_version = _positive_int(expected_enquiry_version, "expected_enquiry_version")
        if not isinstance(stage, str) or stage not in STAGES:
            raise EnquiryError("Unsupported stage. This handoff does not record discovery completion, agreement, payment or sale.")
        values = self._values(owner, next_action, next_action_due_date, note)
        now = _now()
        with self.store._db() as db:
            db.execute("BEGIN IMMEDIATE")
            prior = db.execute(SELECT + " WHERE o.id=?", (opportunity_id,)).fetchone()
            if not prior:
                raise EnquiryError("opportunity not found")
            if prior["version"] != expected_version or prior["source_version"] != expected_enquiry_version:
                raise EnquiryConflict("The opportunity or source enquiry changed. Reload both before saving.")
            if stage == "DISCOVERY_TO_ARRANGE" and not self._public(prior)["source_ready"]:
                raise EnquiryError("The source now needs review. Put the opportunity on hold or close it; do not arrange contact.")
            db.execute("""UPDATE price_opportunities SET stage=?,owner=?,next_action=?,next_action_due_date=?,
                note=?,version=version+1,updated_at=? WHERE id=?""", (stage, values["owner"], values["next_action"],
                values["next_action_due_date"], values["note"], now, opportunity_id))
            self._event(db, opportunity_id, "NEXT_ACTION_RECORDED", values["owner"],
                        dict(**values, stage=stage, from_stage=prior["stage"], version=expected_version + 1,
                             source_enquiry_version=expected_enquiry_version), now)
            return self._public(db.execute(SELECT + " WHERE o.id=?", (opportunity_id,)).fetchone())

    def history(self, opportunity_id: int):
        opportunity_id = _positive_int(opportunity_id, "opportunity_id")
        with self.store._db() as db:
            if not db.execute("SELECT 1 FROM price_opportunities WHERE id=?", (opportunity_id,)).fetchone():
                raise EnquiryError("opportunity not found")
            rows = db.execute("SELECT id,event,actor,detail_json,created_at FROM price_opportunity_events WHERE opportunity_id=? ORDER BY id",
                              (opportunity_id,)).fetchall()
            return [dict(id=row["id"], event=row["event"], actor=row["actor"],
                         detail=json.loads(row["detail_json"]), created_at=row["created_at"]) for row in rows]
