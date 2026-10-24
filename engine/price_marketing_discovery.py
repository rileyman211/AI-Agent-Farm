"""Versioned local discovery and internal scope drafts. No AI, sends or approvals."""
from __future__ import annotations

import hashlib
import json

from .price_marketing_enquiries import EnquiryConflict, EnquiryError, _now, _positive_int, _text
from .price_marketing_opportunities import OpportunityStore, SELECT, _due, _today

TEXT_FIELDS = {"problem": 2000, "current_process": 1500, "strengths": 1000, "desired_outcome": 1500,
               "baseline": 1000, "systems_permissions": 1500, "decision_budget_timing": 1000,
               "unknowns": 1500, "support_handoff": 1500}
LIST_FIELDS = {"deliverables", "exclusions", "acceptance", "client_inputs"}
FIELDS = set(TEXT_FIELDS) | LIST_FIELDS | {"service_kind", "evidence_kind", "evidence_reference", "conversation_date", "participant"}
SERVICES = {"WEBSITE": "Business website", "AI_WORKFLOW": "AI workflow pilot", "WEBSITE_AND_AI": "Website and AI workflow"}


def _hash(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def validate_discovery(value):
    if not isinstance(value, dict) or set(value) != FIELDS:
        raise EnquiryError("Discovery fields are missing or unsupported.")
    result = {key: _text(value[key], key, limit, multiline=True) for key, limit in TEXT_FIELDS.items()}
    for key in LIST_FIELDS:
        items = value[key]
        if not isinstance(items, list) or len(items) > 8:
            raise EnquiryError(key + " must contain at most 8 items")
        result[key] = [_text(item, key, 400, required=True, multiline=True) for item in items]
    kind = value["service_kind"]
    if not isinstance(kind, str) or kind not in SERVICES:
        raise EnquiryError("Choose a website, AI workflow or combined service.")
    evidence = value["evidence_kind"]
    if not isinstance(evidence, str) or evidence not in {"PREPARATION", "OPERATOR_NOTES"}:
        raise EnquiryError("Choose preparation or operator-recorded conversation notes.")
    result.update(service_kind=kind, evidence_kind=evidence,
        evidence_reference=_text(value["evidence_reference"], "evidence_reference", 1000, required=True, multiline=True),
        participant=_text(value["participant"], "participant", 240),
        conversation_date=_text(value["conversation_date"], "conversation_date", 10))
    if evidence == "PREPARATION":
        if result["conversation_date"] or result["participant"]:
            raise EnquiryError("Preparation cannot record conversation participants or a conversation date.")
    else:
        _text(result["participant"], "participant", 240, required=True)
        try:
            day = _due(result["conversation_date"])
        except EnquiryError:
            raise EnquiryError("conversation_date must be a valid YYYY-MM-DD calendar date") from None
        if day > _today().isoformat():
            raise EnquiryError("A recorded conversation date cannot be in the future (America/New_York).")
    if len(json.dumps(result, ensure_ascii=False).encode()) > 12000:
        raise EnquiryError("Discovery is too large; keep the structured record below 12,000 UTF-8 bytes.")
    return result


class DiscoveryStore:
    def __init__(self, opportunities: OpportunityStore):
        self.opportunities = opportunities
        self.store = opportunities.store
        with self.store._db() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS price_discovery_revisions(
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    opportunity_id INTEGER NOT NULL REFERENCES price_opportunities(id),
                    revision INTEGER NOT NULL,
                    opportunity_version INTEGER NOT NULL,
                    source_enquiry_version INTEGER NOT NULL,
                    owner TEXT NOT NULL,
                    request_sha256 TEXT NOT NULL,
                    discovery_json TEXT NOT NULL,
                    source_data_kind TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    UNIQUE(opportunity_id,revision)
                );
                CREATE TABLE IF NOT EXISTS price_proposal_drafts(
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    opportunity_id INTEGER NOT NULL REFERENCES price_opportunities(id),
                    discovery_revision INTEGER NOT NULL,
                    opportunity_version INTEGER NOT NULL,
                    source_enquiry_version INTEGER NOT NULL,
                    owner TEXT NOT NULL,
                    body_text TEXT NOT NULL,
                    body_sha256 TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    UNIQUE(opportunity_id,discovery_revision,opportunity_version,source_enquiry_version)
                );
            """)

    @staticmethod
    def _discovery(row):
        result = dict(row)
        result["discovery"] = json.loads(result.pop("discovery_json"))
        result.pop("request_sha256")
        result["evidence_mode"] = "SIMULATED_RECORD" if result["source_data_kind"] == "SYNTHETIC" else "OPERATOR_RECORDED_UNVERIFIED"
        result["conversation_verified"] = False
        return result

    @staticmethod
    def _versions(source, opportunity_version, enquiry_version):
        if source["version"] != opportunity_version or source["source_version"] != enquiry_version:
            raise EnquiryConflict("The opportunity or source changed. Reload before saving discovery or preparing a draft.")

    def save(self, opportunity_id, *, expected_revision, expected_opportunity_version,
             expected_enquiry_version, owner, discovery):
        opportunity_id = _positive_int(opportunity_id, "opportunity_id")
        if type(expected_revision) is not int or expected_revision < 0:
            raise EnquiryError("expected_revision must be zero or a positive integer")
        expected_opportunity_version = _positive_int(expected_opportunity_version, "expected_opportunity_version")
        expected_enquiry_version = _positive_int(expected_enquiry_version, "expected_enquiry_version")
        owner = _text(owner, "owner", 240, required=True)
        discovery = validate_discovery(discovery)
        digest = _hash(dict(opportunity_id=opportunity_id, expected_revision=expected_revision,
            opportunity_version=expected_opportunity_version, enquiry_version=expected_enquiry_version, owner=owner, discovery=discovery))
        with self.store._db() as db:
            db.execute("BEGIN IMMEDIATE")
            existing = db.execute("SELECT * FROM price_discovery_revisions WHERE opportunity_id=? AND revision=?",
                                  (opportunity_id, expected_revision + 1)).fetchone()
            if existing:
                if existing["request_sha256"] == digest:
                    return {"duplicate": True, "record": self._discovery(existing)}
                raise EnquiryConflict("That discovery revision already exists with different content. Reload before changing it.")
            source = db.execute(SELECT + " WHERE o.id=?", (opportunity_id,)).fetchone()
            if not source:
                raise EnquiryError("opportunity not found")
            self._versions(source, expected_opportunity_version, expected_enquiry_version)
            latest = db.execute("SELECT max(revision) FROM price_discovery_revisions WHERE opportunity_id=?", (opportunity_id,)).fetchone()[0] or 0
            if latest != expected_revision:
                raise EnquiryConflict("Discovery changed. Reload the current revision before saving.")
            now = _now()
            source_kind = json.loads(source["source_json"])["data_kind"]
            cursor = db.execute("""INSERT INTO price_discovery_revisions(opportunity_id,revision,opportunity_version,
                source_enquiry_version,owner,request_sha256,discovery_json,source_data_kind,created_at) VALUES(?,?,?,?,?,?,?,?,?)""",
                (opportunity_id, latest + 1, expected_opportunity_version, expected_enquiry_version, owner, digest,
                 json.dumps(discovery, ensure_ascii=False), source_kind, now))
            self.opportunities._event(db, opportunity_id, "DISCOVERY_REVISION_SAVED", owner,
                {"discovery_revision": latest + 1, "evidence_kind": discovery["evidence_kind"],
                 "note": "Local discovery revision saved; conversation not independently verified."}, now)
            return {"duplicate": False, "record": self._discovery(db.execute("SELECT * FROM price_discovery_revisions WHERE id=?", (cursor.lastrowid,)).fetchone())}

    @staticmethod
    def _render(source, discovery, revision):
        value = discovery["discovery"]
        customer = json.loads(source["source_json"])
        basis = "Preparation — no conversation recorded" if value["evidence_kind"] == "PREPARATION" else "Operator-recorded conversation notes"
        attribution = "Fictional / synthetic source" if customer["data_kind"] == "SYNTHETIC" else "Local source — unverified"
        lines = ["PRICE MARKETING — INTERNAL PROPOSAL DRAFT", "NOT APPROVED · NOT SENT · NOT AN AGREEMENT OR PAYMENT REQUEST", "",
            "Prepared for (source enquiry name, not verified legal identity): " + customer["business_name"],
            "Opportunity: " + str(source["id"]) + " | Discovery revision: " + str(revision),
            "Source attribution: " + attribution,
            "Discovery basis: " + basis + " | not independently verified",
            "Operator reference (not independently verified): " + value["evidence_reference"],
            "Service under review: " + SERVICES[value["service_kind"]], ""]
        if value["evidence_kind"] == "OPERATOR_NOTES":
            lines += ["Operator-recorded participant/date: " + value["participant"] + " / " + value["conversation_date"] + " (America/New_York)",
                      "This records the operator's notes; it does not independently verify that a conversation occurred.", ""]
        else:
            lines += ["PREPARATION ONLY. No buyer conversation is recorded by this draft.", ""]
        for title, key in (("Recorded problem", "problem"), ("Current process", "current_process"), ("Existing strengths", "strengths"),
                           ("Desired operational outcome (not guaranteed)", "desired_outcome"), ("Baseline and sample limits", "baseline"),
                           ("Systems and permitted data/actions to confirm", "systems_permissions"),
                           ("Operator notes on decision maker, buyer budget and timing (not an approved quote)", "decision_budget_timing")):
            lines += [title + " (operator supplied):", value[key] or "Not recorded; confirm during discovery.", ""]
        for title, key in (("Proposed deliverables", "deliverables"), ("Additional exclusions", "exclusions"),
                           ("Proposed acceptance checks", "acceptance"), ("Client inputs and responsibilities to confirm", "client_inputs")):
            lines += [title + ":"] + ([str(i) + ". " + item for i, item in enumerate(value[key], 1)] or ["None recorded; review the scope."]) + [""]
        lines += ["Support, handover and offboarding proposal:", value["support_handoff"], "",
            "Scope boundaries:", "Exact page count, systems, revisions, ownership, dates and support limits require explicit agreement.",
            "AI work is bounded to one workflow and up to two agreed client-owned integrations. Extra systems or channels need a separate scope.",
            "No bulk outreach, autonomous quotes/bookings, payment handling, medical/financial decisions or guaranteed commercial results.", "",
            "Fee and commercial terms:", "NOT QUOTED. No setup fee or monthly support price has been approved by this draft.",
            "Taxes, third-party costs, payment schedule, legal terms and proposal validity remain to be agreed.", "",
            "Open questions and assumptions:", value["unknowns"] or "No additional questions recorded; owner/client scope review is still required.", "",
            "Before customer use or delivery:", "Review the source facts, scope, capacity, permissions, acceptance and final pricing. Obtain the applicable authorization before sending.",
            "Agreement, observed payment, completed intake, real provider/system acceptance and client sign-off are separate gates."]
        return "\n".join(lines)

    def prepare(self, opportunity_id, *, expected_discovery_revision, expected_opportunity_version,
                expected_enquiry_version, owner):
        opportunity_id = _positive_int(opportunity_id, "opportunity_id")
        expected_discovery_revision = _positive_int(expected_discovery_revision, "expected_discovery_revision")
        expected_opportunity_version = _positive_int(expected_opportunity_version, "expected_opportunity_version")
        expected_enquiry_version = _positive_int(expected_enquiry_version, "expected_enquiry_version")
        owner = _text(owner, "owner", 240, required=True)
        with self.store._db() as db:
            db.execute("BEGIN IMMEDIATE")
            existing = db.execute("""SELECT * FROM price_proposal_drafts WHERE opportunity_id=? AND discovery_revision=?
                AND opportunity_version=? AND source_enquiry_version=?""", (opportunity_id, expected_discovery_revision,
                expected_opportunity_version, expected_enquiry_version)).fetchone()
            if existing:
                if existing["owner"] != owner:
                    raise EnquiryConflict("This draft snapshot already exists under another preparer. Inspect it before changing scope.")
                return {"duplicate": True, "record": self._draft(db, existing)}
            source = db.execute(SELECT + " WHERE o.id=?", (opportunity_id,)).fetchone()
            if not source:
                raise EnquiryError("opportunity not found")
            self._versions(source, expected_opportunity_version, expected_enquiry_version)
            if source["stage"] != "DISCOVERY_TO_ARRANGE" or not self.opportunities._public(source)["source_ready"]:
                raise EnquiryError("The opportunity/source is held or closed; review it before preparing a proposal draft.")
            latest = db.execute("SELECT * FROM price_discovery_revisions WHERE opportunity_id=? ORDER BY revision DESC LIMIT 1", (opportunity_id,)).fetchone()
            if not latest or latest["revision"] != expected_discovery_revision:
                raise EnquiryConflict("Discovery changed or is missing. Save/reload its current revision first.")
            if latest["opportunity_version"] != expected_opportunity_version or latest["source_enquiry_version"] != expected_enquiry_version:
                raise EnquiryConflict("Discovery was recorded against an earlier opportunity/source. Review and save a new revision first.")
            discovery = self._discovery(latest)
            value = discovery["discovery"]
            if not all(value[key] for key in ("deliverables", "acceptance", "client_inputs", "support_handoff")):
                raise EnquiryError("Add proposed deliverables, acceptance checks, client inputs and a support/handover scope before preparing a draft.")
            body = self._render(source, discovery, latest["revision"])
            now = _now()
            cursor = db.execute("""INSERT INTO price_proposal_drafts(opportunity_id,discovery_revision,opportunity_version,
                source_enquiry_version,owner,body_text,body_sha256,created_at) VALUES(?,?,?,?,?,?,?,?)""",
                (opportunity_id, expected_discovery_revision, expected_opportunity_version, expected_enquiry_version,
                 owner, body, hashlib.sha256(body.encode()).hexdigest(), now))
            self.opportunities._event(db, opportunity_id, "PROPOSAL_DRAFT_PREPARED", owner,
                {"draft_id": cursor.lastrowid, "discovery_revision": latest["revision"],
                 "note": "Deterministic internal scope draft prepared. Not approved, sent or priced."}, now)
            return {"duplicate": False, "record": self._draft(db, db.execute("SELECT * FROM price_proposal_drafts WHERE id=?", (cursor.lastrowid,)).fetchone())}

    def _draft(self, db, row):
        result = dict(row)
        source = db.execute(SELECT + " WHERE o.id=?", (row["opportunity_id"],)).fetchone()
        latest = db.execute("SELECT max(revision) FROM price_discovery_revisions WHERE opportunity_id=?", (row["opportunity_id"],)).fetchone()[0]
        result["stale"] = not (row["discovery_revision"] == latest and row["opportunity_version"] == source["version"]
            and row["source_enquiry_version"] == source["source_version"] and source["stage"] == "DISCOVERY_TO_ARRANGE"
            and self.opportunities._public(source)["source_ready"])
        result.update(generation_mode="DETERMINISTIC_SCOPE_TEMPLATE", approval_status="NOT_APPROVED", price_status="NOT_QUOTED",
                      can_send=False, conversation_verified=False, agreement_verified=False, payment_verified=False)
        return result

    def draft(self, draft_id):
        draft_id = _positive_int(draft_id, "draft_id")
        with self.store._db() as db:
            row = db.execute("SELECT * FROM price_proposal_drafts WHERE id=?", (draft_id,)).fetchone()
            if not row:
                raise EnquiryError("proposal draft not found")
            return self._draft(db, row)

    def bundle(self, opportunity_id):
        opportunity_id = _positive_int(opportunity_id, "opportunity_id")
        with self.store._db() as db:
            # One read snapshot keeps revision/current-draft attribution coherent.
            db.execute("BEGIN")
            if not db.execute("SELECT 1 FROM price_opportunities WHERE id=?", (opportunity_id,)).fetchone():
                raise EnquiryError("opportunity not found")
            revisions = db.execute("SELECT * FROM price_discovery_revisions WHERE opportunity_id=? ORDER BY revision DESC LIMIT 100", (opportunity_id,)).fetchall()
            drafts = db.execute("SELECT * FROM price_proposal_drafts WHERE opportunity_id=? ORDER BY id DESC LIMIT 100", (opportunity_id,)).fetchall()
            return {"latest_discovery": self._discovery(revisions[0]) if revisions else None,
                "discovery_history": [dict(revision=row["revision"], owner=row["owner"], created_at=row["created_at"],
                                           evidence_kind=json.loads(row["discovery_json"])["evidence_kind"]) for row in revisions],
                "latest_draft": self._draft(db, drafts[0]) if drafts else None,
                "draft_history": [dict(id=row["id"], discovery_revision=row["discovery_revision"], owner=row["owner"], created_at=row["created_at"]) for row in drafts]}
