"""Operator-confirmed direct-employer application conversion ledger.

Read-only synchronization from BuyerScoutOS + automation; local-only operator
updates for review, submitted applications and subsequent outcomes. No outbound
action is ever performed from this module.
"""
from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

READY_FILES = (
    "output/application_brief.md",
    "output/resume_tailoring.md",
    "output/cover_letter_draft.md",
    "output/proof_project.md",
    "output/application_checklist.md",
)
CLOSED_ROLE_STATUSES = {"CLOSED", "CLOSED_OR_STALE", "STALE", "FILLED", "EXPIRED", "INACTIVE"}
CURRENT_ROLE_STATUSES = {"OPEN", "CURRENT", "CURRENT_OPEN", "ACTIVE", "OPEN_FOR_APPLICATIONS"}
OUTCOMES = {"INTERVIEW_REPORTED", "REJECTED_REPORTED", "OFFER_REPORTED", "WITHDRAWN_REPORTED"}
CONFIRM_REVIEW = "I_REVIEWED_THIS_APPLICATION"
CONFIRM_SUBMISSION = "I_SUBMITTED_THIS_APPLICATION"
CONFIRM_OUTCOME = "I_CONFIRM_THIS_OUTCOME"


class ApplicationConversionError(ValueError):
    pass


def canonical_url(value: str) -> str:
    raw = str(value or "").strip()
    parsed = urlsplit(raw)
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.hostname:
        return ""
    if parsed.username or parsed.password:
        return ""
    query = urlencode(
        sorted((k, v) for k, v in parse_qsl(parsed.query, keep_blank_values=True)
               if not k.lower().startswith("utm_") and k.lower() not in {"fbclid", "gclid"})
    )
    return urlunsplit((parsed.scheme.lower(), parsed.netloc.lower(), parsed.path.rstrip("/") or "/", query, ""))


def _parse_time(raw: str):
    try:
        parsed = datetime.fromisoformat(str(raw or "").replace("Z", "+00:00"))
        return parsed.replace(tzinfo=timezone.utc) if parsed.tzinfo is None else parsed.astimezone(timezone.utc)
    except (ValueError, TypeError):
        return None


def _utcnow():
    return datetime.now(timezone.utc).isoformat()


class ApplicationConversionDesk:
    def __init__(self, db_path: Path, buyer_scout, automation, store, runs_dir: Path):
        self.path = Path(db_path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.buyer_scout = buyer_scout
        self.automation = automation
        self.store = store
        self.runs_dir = Path(runs_dir)
        self.lock = threading.RLock()
        with closing(self._db()) as con, con:
            con.executescript("""
                CREATE TABLE IF NOT EXISTS applications(
                  role_key TEXT PRIMARY KEY,
                  scout_fingerprint TEXT NOT NULL,
                  employer TEXT NOT NULL,
                  role_title TEXT NOT NULL,
                  application_url TEXT NOT NULL,
                  qualification_score REAL NOT NULL DEFAULT 0,
                  pack_job_id TEXT,
                  pack_mission_id TEXT,
                  pack_state TEXT NOT NULL DEFAULT 'NOT_QUEUED',
                  evidence_status TEXT NOT NULL DEFAULT 'NOT_VERIFIED',
                  last_source_check TEXT,
                  operator_state TEXT NOT NULL DEFAULT 'UNREVIEWED',
                  review_confirmed_at TEXT,
                  submission_confirmed_at TEXT,
                  submission_reference TEXT,
                  follow_up_due_at TEXT,
                  last_follow_up_at TEXT,
                  outcome_note TEXT,
                  created_at TEXT NOT NULL,
                  updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS application_events(
                  id INTEGER PRIMARY KEY AUTOINCREMENT,
                  role_key TEXT NOT NULL,
                  kind TEXT NOT NULL,
                  detail TEXT NOT NULL,
                  created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS application_events_role ON application_events(role_key,id);
            """)

    def _db(self):
        con = sqlite3.connect(str(self.path), timeout=10)
        con.row_factory = sqlite3.Row
        con.execute("PRAGMA busy_timeout=10000")
        return con

    def _role_evidence(self, mission_id: str) -> dict:
        if not mission_id:
            return {}
        path = self.runs_dir / mission_id / "workspace" / "intelligence" / "role_evidence.json"
        try:
            data = json.loads(path.read_text(encoding="utf-8-sig"))
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def _physical_pack_valid(self, mission_id: str, mission: dict, role_key: str) -> bool:
        if not mission_id or not mission:
            return False
        qa = mission.get("host_quality") or mission.get("host_quality_report") or {}
        if str(qa.get("decision") or "").upper() != "PASS":
            return False
        root = self.runs_dir / mission_id / "workspace"
        if not all((root / name).is_file() and (root / name).stat().st_size > 30 for name in READY_FILES):
            return False
        role = self._role_evidence(mission_id)
        actual = canonical_url(role.get("application_url") or role.get("source_url"))
        return actual == role_key and str(role.get("current_status") or "").upper() in CURRENT_ROLE_STATUSES and bool(role.get("host_fetch_receipts"))

    def reconcile(self) -> dict:
        scout = self.buyer_scout.snapshot()
        jobs = self.automation.snapshot(job_limit=300).get("jobs") or []
        job_map = {str(j.get("id")): j for j in jobs if j.get("id")}
        state_lock = getattr(self.store, "lock", None)
        if state_lock:
            with state_lock:
                missions = list((self.store.state or {}).get("missions") or [])
        else:
            missions = list((self.store.state or {}).get("missions") or [])
        missions_by_id = {str(m.get("id")): m for m in missions if m.get("id")}
        updated = 0
        now = _utcnow()
        for candidate in scout.get("qualified") or []:
            if str(candidate.get("offer_id") or "") != "direct_employer_application":
                continue
            contact = candidate.get("public_contact") or {}
            sources = candidate.get("sources") or []
            url = (contact.get("url") if isinstance(contact, dict) else "") or ""
            if not url and sources and isinstance(sources[0], dict):
                url = sources[0].get("url") or ""
            role_key = canonical_url(url)
            if not role_key:
                continue
            pack_job_id = str(candidate.get("pack_job_id") or "")
            job = job_map.get(pack_job_id) or {}
            mission_id = str(job.get("mission_id") or "")
            mission = missions_by_id.get(mission_id) or {}
            evidence = self._role_evidence(mission_id)
            raw_status = str(evidence.get("current_status") or "").upper()
            checked_at = str(evidence.get("checked_at") or "")
            host_receipts = evidence.get("host_fetch_receipts") or []
            source_verified = bool(
                raw_status in CURRENT_ROLE_STATUSES
                and isinstance(host_receipts, list) and host_receipts
                and canonical_url(evidence.get("application_url") or evidence.get("source_url")) == role_key
            )
            if raw_status in CLOSED_ROLE_STATUSES:
                evidence_status = "CLOSED"
            elif source_verified:
                last_check = _parse_time(checked_at)
                age = datetime.now(timezone.utc) - last_check if last_check else None
                evidence_status = (
                    "RECENTLY_VERIFIED"
                    if age is not None and -timedelta(minutes=5) <= age <= timedelta(hours=48)
                    else "RECHECK_REQUIRED"
                )
            else:
                evidence_status = "NOT_VERIFIED"
            pack_state = str(job.get("state") or ("QUEUED" if pack_job_id else "NOT_QUEUED")).upper()
            if pack_state == "COMPLETE" and not self._physical_pack_valid(mission_id, mission, role_key):
                pack_state = "REVIEW_INCOMPLETE"
            employer = str(candidate.get("buyer_name") or "Unknown employer")[:180]
            title = str(evidence.get("role_title") or candidate.get("need_statement") or candidate.get("public_need_statement") or "Role to review")[:220]
            score = max(0, min(100, float(candidate.get("cash_fit_score") or 0)))
            with self.lock, closing(self._db()) as con, con:
                con.execute("""
                    INSERT INTO applications(
                      role_key,scout_fingerprint,employer,role_title,application_url,
                      qualification_score,pack_job_id,pack_mission_id,pack_state,
                      evidence_status,last_source_check,created_at,updated_at
                    ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)
                    ON CONFLICT(role_key) DO UPDATE SET
                      scout_fingerprint=excluded.scout_fingerprint,
                      employer=excluded.employer,role_title=excluded.role_title,
                      qualification_score=excluded.qualification_score,
                      pack_job_id=CASE WHEN excluded.pack_job_id<>'' THEN excluded.pack_job_id ELSE applications.pack_job_id END,
                      pack_mission_id=CASE WHEN excluded.pack_mission_id<>'' THEN excluded.pack_mission_id ELSE applications.pack_mission_id END,
                      pack_state=CASE WHEN excluded.pack_job_id<>'' THEN excluded.pack_state ELSE applications.pack_state END,
                      evidence_status=excluded.evidence_status,
                      last_source_check=CASE WHEN excluded.last_source_check<>'' THEN excluded.last_source_check ELSE applications.last_source_check END,
                      updated_at=excluded.updated_at
                """, (
                    role_key, str(candidate.get("fingerprint") or ""), employer, title,
                    role_key, score, pack_job_id, mission_id, pack_state,
                    evidence_status, checked_at, now, now,
                ))
            updated += 1
        return {"synced": updated}

    def _public(self, row: dict) -> dict:
        item = dict(row)
        operator_state = item["operator_state"]
        if operator_state in OUTCOMES:
            next_action = "OUTCOME_RECORDED"
        elif operator_state == "SUBMITTED_REPORTED":
            due = _parse_time(item.get("follow_up_due_at"))
            next_action = "FOLLOW_UP_DUE" if due and due <= datetime.now(timezone.utc) else "WAIT_FOR_FOLLOW_UP"
        elif item["evidence_status"] in {"CLOSED", "RECHECK_REQUIRED", "NOT_VERIFIED"}:
            next_action = "VERIFY_ROLE_IS_STILL_OPEN"
        elif item["pack_state"] != "COMPLETE":
            next_action = "FINISH_AND_QA_APPLICATION_PACK"
        elif operator_state == "REVIEWED":
            next_action = "OPERATOR_SUBMITS_APPLICATION"
        else:
            next_action = "OPERATOR_REVIEW_REQUIRED"
        item["next_action"] = next_action
        item["reviewable_pack"] = item["pack_state"] == "COMPLETE"
        score = item["qualification_score"]
        if item["evidence_status"] == "RECENTLY_VERIFIED":
            score += 15
        if item["pack_state"] == "COMPLETE":
            score += 12
        if operator_state == "REVIEWED":
            score += 8
        item["priority_score"] = round(score, 1)
        item["submitted_is_operator_reported"] = operator_state in (
            {"SUBMITTED_REPORTED"} | OUTCOMES
        )
        return item

    def snapshot(self, *, sync: bool = True) -> dict:
        if sync:
            self.reconcile()
        with closing(self._db()) as con:
            rows = [self._public(dict(r)) for r in con.execute("SELECT * FROM applications ORDER BY qualification_score DESC, updated_at DESC LIMIT 300")]
        actionables = [x for x in rows if x["operator_state"] not in OUTCOMES]
        actionables.sort(key=lambda x: (-int(x["next_action"] == "FOLLOW_UP_DUE"), -x["priority_score"], x["employer"]))
        summary = {
            "discovered_roles": len(rows),
            "pack_reviewable": sum(x["reviewable_pack"] for x in rows),
            "operator_reviewed": sum(x["operator_state"] == "REVIEWED" for x in rows),
            "operator_reported_submitted": sum(x["submitted_is_operator_reported"] for x in rows),
            "follow_ups_due": sum(x["next_action"] == "FOLLOW_UP_DUE" for x in rows),
            "interviews_reported": sum(x["operator_state"] == "INTERVIEW_REPORTED" for x in rows),
            "offers_reported": sum(x["operator_state"] == "OFFER_REPORTED" for x in rows),
            "externally_verified_submissions": None,
        }
        return {
            "version": 4,
            "summary": summary,
            "review_queue": actionables[:100],
            "history": [x for x in rows if x["operator_state"] in OUTCOMES],
            "truth_boundary": (
                "All application submissions, interviews and offers are operator-reported, "
                "not externally verified. This ledger only records explicit operator actions. "
                "No applications, messages, follow-ups or payments are sent automatically."
            ),
        }

    def action(self, request: dict) -> dict:
        if not isinstance(request, dict):
            raise ApplicationConversionError("request must be an object")
        if str(request.get("action") or "").strip().lower() == "reviewed":
            # Re-evaluate physical role and QA evidence at the time of the operator action.
            # A failed refresh must fail closed; an old READY flag is not authorization.
            self.reconcile()
        role_key = canonical_url(request.get("role_key") or "")
        verb = str(request.get("action") or "").strip().lower()
        confirmation = str(request.get("confirm") or "")
        reference = str(request.get("reference") or "").strip()[:500]
        note = str(request.get("note") or "").strip()[:1500]
        due = str(request.get("follow_up_due_at") or "").strip()
        with self.lock, closing(self._db()) as con, con:
            row = con.execute("SELECT * FROM applications WHERE role_key=?", (role_key,)).fetchone()
            if not row:
                raise ApplicationConversionError("role not found in verified scout queue")
            current = dict(row)
            state = current["operator_state"]
            now = _utcnow()
            if verb == "reviewed":
                if confirmation != CONFIRM_REVIEW:
                    raise ApplicationConversionError("explicit operator review confirmation required")
                if current["pack_state"] != "COMPLETE" or current["evidence_status"] != "RECENTLY_VERIFIED":
                    raise ApplicationConversionError("current verified role and QA-complete pack required before review confirmation")
                if state != "UNREVIEWED":
                    raise ApplicationConversionError("role already reviewed or has later status")
                update = ("operator_state='REVIEWED',review_confirmed_at=?", [now])
            elif verb == "submitted":
                if confirmation != CONFIRM_SUBMISSION:
                    raise ApplicationConversionError("explicit operator submission confirmation required")
                if state != "REVIEWED":
                    raise ApplicationConversionError("review must be confirmed before recording submission")
                if len(reference) < 4:
                    raise ApplicationConversionError("provide real application confirmation reference or exact submitted-application URL")
                update = ("operator_state='SUBMITTED_REPORTED',submission_confirmed_at=?,submission_reference=?", [now, reference])
            elif verb == "follow_up":
                if confirmation != "I_RECORDED_THIS_FOLLOW_UP":
                    raise ApplicationConversionError("explicit operator confirmation required")
                if state not in ({"SUBMITTED_REPORTED"} | OUTCOMES):
                    raise ApplicationConversionError("follow-ups can only be reported after submission")
                # Clear the acknowledged reminder to prevent a permanently overdue task.
                update = ("last_follow_up_at=?,follow_up_due_at=NULL", [now])
            elif verb == "schedule_follow_up":
                if confirmation != "I_SCHEDULED_THIS_FOLLOW_UP":
                    raise ApplicationConversionError("explicit operator confirmation required")
                if state not in ({"SUBMITTED_REPORTED"} | OUTCOMES):
                    raise ApplicationConversionError("follow-up is available only after submission")
                parsed = _parse_time(due)
                if not parsed or parsed <= datetime.now(timezone.utc):
                    raise ApplicationConversionError("follow-up time must be a future ISO 8601 date-time")
                update = ("follow_up_due_at=?", [parsed.isoformat()])
            elif verb == "outcome":
                if confirmation != CONFIRM_OUTCOME:
                    raise ApplicationConversionError("explicit operator outcome confirmation required")
                outcome = str(request.get("outcome") or "").upper()
                if outcome not in OUTCOMES:
                    raise ApplicationConversionError("unsupported outcome")
                if state not in ({"SUBMITTED_REPORTED"} | OUTCOMES):
                    raise ApplicationConversionError("outcome requires a previously reported submission")
                # Terminal outcomes should not keep an obsolete reminder pending.
                update = ("operator_state=?,follow_up_due_at=CASE WHEN ? IN (\'REJECTED_REPORTED\',\'WITHDRAWN_REPORTED\') THEN NULL ELSE follow_up_due_at END", [outcome, outcome])
            else:
                raise ApplicationConversionError("unsupported local-only application action")
            assignments, args = update
            con.execute(
                f"UPDATE applications SET {assignments},outcome_note=?,updated_at=? WHERE role_key=?",
                (*args, note or current.get("outcome_note"), now, role_key),
            )
            con.execute(
                "INSERT INTO application_events(role_key,kind,detail,created_at) VALUES(?,?,?,?)",
                (role_key, verb, json.dumps({
                    "reference": reference if verb == "submitted" else "",
                    "follow_up_due_at": due if verb == "schedule_follow_up" else "",
                    "outcome": str(request.get("outcome") or "").upper() if verb == "outcome" else "",
                    "note": note,
                }), now),
            )
            result = con.execute("SELECT * FROM applications WHERE role_key=?", (role_key,)).fetchone()
        return self._public(dict(result))
