"""Exact, persistent customer-message preparation. No transport or model calls.

Templates ask questions; operator notes never become asserted customer facts.
Local review is not permission to send, a meeting, price or client acceptance.
"""
from __future__ import annotations

import json
import re

from .price_marketing_discovery import _hash
from .price_marketing_enquiries import EnquiryConflict, EnquiryError, _now, _positive_int, _text
from .price_marketing_qualification import _integer, load_proofs

KINDS = {"ENQUIRY_REPLY", "DISCOVERY_INVITATION"}
QUESTIONS = {
    "problem": "What would you like to improve, and how does the work happen today?",
    "owner": "Who would review enquiries and make decisions about this work?",
    "systems": "Where do enquiries arrive, and where should the owner review them?",
    "permissions": "Who can approve access and the data we would be allowed to use? Please do not email passwords or sensitive customer data.",
    "website": "Which pages and services would the website need to cover?",
    "workflow": "Which repeated task would you like help with, and what should stay with a person?",
    "baseline": "Do you have a recent enquiry count and response-time baseline? It is fine if these are unknown.",
    "timing": "What timing and budget would you like us to consider?",
}
PROOF_TOPICS = {"enquiry_review": "enquiry review and recovery", "website_capture": "website enquiry capture and owner handoff",
    "client_site_starter": "a fictional website starter", "delivery_costing": "internal delivery-cost calculations"}
PROOF_DESCRIPTIONS = {
    "website_delivery_qa": "Recorded local checks covered generated fictional website pages: navigation, mobile layout, form controls and an enquiry handoff. These are limited technical checks, not a complete accessibility audit.",
    "scoped_ai_delivery": "Recorded local AI-workflow rehearsal used nine scripted exercises for owner review, opt-out, duplicates, outages, reopening and manual fallback. AI responses and owner decisions were scripted fixtures; real model quality remains untested.",
}
DISPOSITIONS = {"REVIEWED_UNSENT", "REVISE_REQUIRED", "DISCARDED"}
TRUTH = "Unsent template for owner review. No recipient, buyer demand, meeting, price, live AI, sale or result is verified. Separate explicit authorization and verified access are required for any external use."


def validate_options(value, service_kind):
    if not isinstance(value, dict) or set(value) != {"kind", "question_ids", "include_local_proof"}:
        raise EnquiryError("Choose a message kind, question IDs and local proof option only; free text, recipients and send flags are not accepted.")
    if not isinstance(value["kind"], str) or value["kind"] not in KINDS:
        raise EnquiryError("Choose an enquiry reply or discovery invitation.")
    ids = value["question_ids"]
    if not isinstance(ids, list) or not 1 <= len(ids) <= 5 or any(not isinstance(key, str) or key not in QUESTIONS for key in ids) or len(set(ids)) != len(ids):
        raise EnquiryError("Select one to five distinct supported discovery questions.")
    if service_kind == "WEBSITE" and "workflow" in ids or service_kind == "AI_WORKFLOW" and "website" in ids:
        raise EnquiryError("Select questions relevant to the saved discovery service.")
    if type(value["include_local_proof"]) is not bool:
        raise EnquiryError("include_local_proof must be explicitly true or false.")
    return dict(kind=value["kind"], question_ids=[key for key in QUESTIONS if key in ids], include_local_proof=value["include_local_proof"])


def _recipient_valid(value):
    # Intake permits a broader email shape. This preparation accepts one plain
    # ASCII mailbox only, never headers, display names, lists or arbitrary edits.
    if len(value) > 254 or value.count('@') != 1:
        return False
    local, domain = value.split('@')
    if not 1 <= len(local) <= 64 or not re.fullmatch(r"[A-Za-z0-9!#$%&'*+/=?^_`{|}~-]+(?:\.[A-Za-z0-9!#$%&'*+/=?^_`{|}~-]+)*", local):
        return False
    labels = domain.split('.')
    return (len(labels) >= 2 and bool(re.fullmatch(r"[A-Za-z]{2,63}", labels[-1]))
        and all(re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?", label) for label in labels))


def _compose(customer, service_kind, options, proof_snapshots):
    label = {"WEBSITE": "website", "AI_WORKFLOW": "AI workflow", "WEBSITE_AND_AI": "website and AI workflow"}[service_kind]
    subject = ("Your " + label + " enquiry" if options["kind"] == "ENQUIRY_REPLY" else "Discussing your " + label + " enquiry") + " — " + customer["business_name"]
    lines = ["Hi " + customer["contact_name"] + ",", "", "Thanks for your enquiry to Price Marketing.", ""]
    if options["kind"] == "DISCOVERY_INVITATION":
        lines += ["Would you like to arrange a short discovery conversation about the " + label + " work you are considering? If so, please suggest a time and your time zone. No meeting has been booked.", ""]
    else:
        lines += ["Before we suggest a scope for " + customer["business_name"] + ", could you help us with these questions?", ""]
    lines += ["- " + QUESTIONS[key] for key in options["question_ids"]]
    if options["include_local_proof"]:
        topics = [PROOF_TOPICS[row["id"]] for row in proof_snapshots if row["id"] in PROOF_TOPICS]
        lines += [""]
        if topics:
            lines += ["Our prepared demonstration material includes recorded local tests for " + ", ".join(topics) + "."]
        lines += [PROOF_DESCRIPTIONS[row["id"]] for row in proof_snapshots if row["id"] in PROOF_DESCRIPTIONS]
        lines += ["These use fictional inputs and local technical checks. They do not establish live model behavior, connected client accounts, a public deployment or verified customer results."]
        if any(row["id"] in PROOF_DESCRIPTIONS for row in proof_snapshots):
            lines += ["We can discuss a local walkthrough of this test material. No public demonstration link is provided here."]
    lines += ["", "We would confirm the scope, access, responsibilities and price with you before any delivery work. No price, delivery date or outcome is promised here."]
    if service_kind != "WEBSITE":
        lines += ["Any proposed AI work would need the chosen provider and permitted data checked first, with a person responsible for review and a manual fallback."]
    lines += ["", "If you prefer no follow-up, please let us know.", "", "Price Marketing"]
    return subject, "\n".join(lines)


class SalesMessageStore:
    def __init__(self, qualification):
        self.qualification = qualification
        self.store = qualification.store
        self.opportunities = qualification.opportunities
        with self.store._db() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS price_sales_messages(
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    opportunity_id INTEGER NOT NULL REFERENCES price_opportunities(id),
                    revision INTEGER NOT NULL,
                    basis_json TEXT NOT NULL,
                    qualification_json TEXT NOT NULL,
                    recipient TEXT NOT NULL,
                    source_data_kind TEXT NOT NULL,
                    options_json TEXT NOT NULL,
                    subject TEXT NOT NULL,
                    body_text TEXT NOT NULL,
                    body_sha256 TEXT NOT NULL,
                    owner TEXT NOT NULL,
                    request_sha256 TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    UNIQUE(opportunity_id,revision)
                );
                CREATE TABLE IF NOT EXISTS price_sales_message_reviews(
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    message_id INTEGER NOT NULL REFERENCES price_sales_messages(id),
                    revision INTEGER NOT NULL,
                    disposition TEXT NOT NULL,
                    owner TEXT NOT NULL,
                    note TEXT NOT NULL,
                    request_sha256 TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    UNIQUE(message_id,revision)
                );
            """)

    def _basis(self, db, opportunity_id, proof_hash):
        source, _scope, discovery_basis = self.qualification._basis(db, opportunity_id)
        row = db.execute("SELECT * FROM price_service_qualifications WHERE opportunity_id=? ORDER BY revision DESC LIMIT 1", (opportunity_id,)).fetchone()
        qualification = self.qualification._record(db, row, proof_hash) if row else None
        customer = json.loads(source["source_json"])
        holds = []
        if not self.opportunities._public(source)["source_ready"] or source["stage"] != "DISCOVERY_TO_ARRANGE":
            holds.append("Source is held, opted out, incomplete, sensitive or closed; no new message preparation.")
        if not _recipient_valid(customer["email"]):
            holds.append("Source needs one valid plain email address; recipients cannot be changed in a draft.")
        if not discovery_basis or discovery_basis["stale"]:
            holds.append("Review and save current discovery before preparing a message.")
        if not qualification or qualification["stale"]:
            holds.append("Review and save a current qualification before preparing a message.")
        if qualification and qualification["result"]["status"] in {"PAUSED", "NOT_A_FIT", "HOLD_FOR_REVIEW"}:
            holds.append("The saved qualification pauses or declines this work; resolve it before preparing a message.")
        binding = dict(opportunity_version=source["version"], enquiry_version=source["source_version"],
            discovery_revision=discovery_basis["discovery_revision"] if discovery_basis else None,
            qualification_revision=row["revision"] if row else None,
            qualification_sha256=_hash(dict(row)) if row else None, proof_sha256=proof_hash,
            recipient=customer["email"], service_kind=discovery_basis["service_kind"] if discovery_basis else None)
        return source, qualification, dict(**binding, binding_sha256=_hash(binding), holds=holds)

    @staticmethod
    def _review_record(row):
        if not row:
            return None
        value = dict(row);value.pop("request_sha256")
        value.update(can_send=False, messages_sent=0, authorization_status="NOT_AUTHORIZED")
        return value

    def _record(self, db, row, proof_hash):
        record = dict(row);record.pop("request_sha256")
        for key in ("basis", "qualification", "options"):
            record[key] = json.loads(record.pop(key + "_json"))
        _source, _qualification, basis = self._basis(db, row["opportunity_id"], proof_hash)
        record["stale"] = bool(basis["holds"] or basis["binding_sha256"] != record["basis"]["binding_sha256"])
        latest = db.execute("SELECT max(revision) FROM price_sales_messages WHERE opportunity_id=?", (row["opportunity_id"],)).fetchone()[0]
        record["superseded"] = row["revision"] != latest
        reviews = db.execute("SELECT * FROM price_sales_message_reviews WHERE message_id=? ORDER BY revision DESC LIMIT 100", (row["id"],)).fetchall()
        record["reviews"] = [self._review_record(item) for item in reviews]
        record["review_status"] = reviews[0]["disposition"] if reviews else "AWAITING_OWNER_REVIEW"
        record.update(can_send=False, messages_sent=0, model_calls=0, authorization_status="NOT_AUTHORIZED",
            status="DRAFT_NOT_SENT", template_version=1, truth_boundary=TRUTH,
            evidence_mode="SIMULATED_RECORD" if row["source_data_kind"] == "SYNTHETIC" else "LOCAL_UNVERIFIED")
        return record

    def prepare(self, opportunity_id, *, expected_revision, expected_binding_sha256, owner, options):
        opportunity_id = _positive_int(opportunity_id, "opportunity_id")
        expected_revision = _integer(expected_revision, "expected_revision")
        if not isinstance(expected_binding_sha256, str) or not re.fullmatch(r"[0-9a-f]{64}", expected_binding_sha256):
            raise EnquiryError("expected_binding_sha256 must identify current source, scope, qualification and proof.")
        owner = _text(owner, "owner", 240, required=True)
        _proofs, proof_hash = load_proofs(self.qualification.root)
        with self.store._db() as db:
            db.execute("BEGIN IMMEDIATE")
            prior = db.execute("SELECT * FROM price_sales_messages WHERE opportunity_id=? AND revision=?", (opportunity_id, expected_revision + 1)).fetchone()
            source, qualification, basis = self._basis(db, opportunity_id, proof_hash)
            service_kind = json.loads(prior["basis_json"])["service_kind"] if prior else basis["service_kind"]
            options = validate_options(options, service_kind)
            digest = _hash(dict(opportunity_id=opportunity_id, expected_revision=expected_revision,
                expected_binding_sha256=expected_binding_sha256, owner=owner, options=options))
            if prior:
                if prior["request_sha256"] != digest:
                    raise EnquiryConflict("That message revision already exists with different inputs. Reload saved messages.")
                return dict(duplicate=True, record=self._record(db, prior, proof_hash))
            if basis["holds"] or basis["binding_sha256"] != expected_binding_sha256:
                raise EnquiryConflict("Source, recipient, discovery, qualification or proof is held or changed. Reload before preparing a message.")
            latest = db.execute("SELECT max(revision) FROM price_sales_messages WHERE opportunity_id=?", (opportunity_id,)).fetchone()[0] or 0
            if latest != expected_revision:
                raise EnquiryConflict("Messages changed. Reload saved messages before preparing another revision.")
            if options["include_local_proof"] and not qualification["proof_snapshots"]:
                raise EnquiryError("No local proof was selected in the saved qualification. Leave proof off or review qualification first.")
            customer = json.loads(source["source_json"])
            subject, body = _compose(customer, service_kind, options, qualification["proof_snapshots"])
            body_hash = _hash(dict(recipient=customer["email"], subject=subject, body_text=body))
            now = _now()
            cursor = db.execute("""INSERT INTO price_sales_messages(opportunity_id,revision,basis_json,qualification_json,
                recipient,source_data_kind,options_json,subject,body_text,body_sha256,owner,request_sha256,created_at)
                VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""", (opportunity_id, latest + 1, json.dumps(basis), json.dumps(qualification, ensure_ascii=False),
                customer["email"], customer["data_kind"], json.dumps(options), subject, body, body_hash, owner, digest, now))
            self.opportunities._event(db, opportunity_id, "SALES_MESSAGE_PREPARED", owner,
                dict(message_revision=latest + 1, body_sha256=body_hash, qualification_revision=basis["qualification_revision"], messages_sent=0), now)
            row = db.execute("SELECT * FROM price_sales_messages WHERE id=?", (cursor.lastrowid,)).fetchone()
            return dict(duplicate=False, record=self._record(db, row, proof_hash))

    def review(self, opportunity_id, *, expected_message_revision, expected_review_revision, expected_body_sha256, disposition, owner, note):
        opportunity_id = _positive_int(opportunity_id, "opportunity_id")
        expected_message_revision = _positive_int(expected_message_revision, "expected_message_revision")
        expected_review_revision = _integer(expected_review_revision, "expected_review_revision")
        if not isinstance(disposition, str) or disposition not in DISPOSITIONS:
            raise EnquiryError("Choose reviewed unsent, revise required or discarded. A send approval is not accepted.")
        if not isinstance(expected_body_sha256, str) or not re.fullmatch(r"[0-9a-f]{64}", expected_body_sha256):
            raise EnquiryError("expected_body_sha256 must identify the exact saved recipient, subject and body.")
        owner = _text(owner, "owner", 240, required=True);note = _text(note, "note", 1500, required=True, multiline=True)
        digest = _hash(dict(opportunity_id=opportunity_id, expected_message_revision=expected_message_revision,
            expected_review_revision=expected_review_revision, expected_body_sha256=expected_body_sha256, disposition=disposition, owner=owner, note=note))
        _proofs, proof_hash = load_proofs(self.qualification.root)
        with self.store._db() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM price_sales_messages WHERE opportunity_id=? AND revision=?", (opportunity_id, expected_message_revision)).fetchone()
            if not row:
                raise EnquiryError("message revision not found")
            prior = db.execute("SELECT * FROM price_sales_message_reviews WHERE message_id=? AND revision=?", (row["id"], expected_review_revision + 1)).fetchone()
            if prior:
                if prior["request_sha256"] != digest:
                    raise EnquiryConflict("That message review already exists with different content. Reload saved messages.")
                return dict(duplicate=True, record=self._record(db, row, proof_hash))
            record = self._record(db, row, proof_hash)
            current_review = record["reviews"][0]["revision"] if record["reviews"] else 0
            if expected_body_sha256 != row["body_sha256"] or current_review != expected_review_revision:
                raise EnquiryConflict("Message or review changed. Reload saved messages before reviewing.")
            if record["review_status"] == "DISCARDED":
                raise EnquiryConflict("A discarded message remains in history. Prepare a new current revision instead.")
            if disposition == "REVIEWED_UNSENT" and (record["stale"] or record["superseded"]):
                raise EnquiryConflict("A stale or superseded message cannot be marked reviewed unsent. Prepare a current revision.")
            now = _now()
            db.execute("INSERT INTO price_sales_message_reviews(message_id,revision,disposition,owner,note,request_sha256,created_at) VALUES(?,?,?,?,?,?,?)",
                (row["id"], expected_review_revision + 1, disposition, owner, note, digest, now))
            self.opportunities._event(db, opportunity_id, "SALES_MESSAGE_REVIEWED", owner,
                dict(message_revision=expected_message_revision, review_revision=expected_review_revision + 1, disposition=disposition, messages_sent=0), now)
            return dict(duplicate=False, record=self._record(db, row, proof_hash))

    def bundle(self, opportunity_id):
        opportunity_id = _positive_int(opportunity_id, "opportunity_id")
        _proofs, proof_hash = load_proofs(self.qualification.root)
        with self.store._db() as db:
            db.execute("BEGIN")
            _source, _qualification, basis = self._basis(db, opportunity_id, proof_hash)
            rows = db.execute("SELECT * FROM price_sales_messages WHERE opportunity_id=? ORDER BY revision DESC LIMIT 100", (opportunity_id,)).fetchall()
            return dict(basis=basis, latest=self._record(db, rows[0], proof_hash) if rows else None,
                history=[dict(revision=row["revision"], owner=row["owner"], created_at=row["created_at"]) for row in rows],
                questions=[dict(id=key, text=value) for key, value in QUESTIONS.items() if not (key == "website" and basis["service_kind"] == "AI_WORKFLOW" or key == "workflow" and basis["service_kind"] == "WEBSITE")])

    def snapshot(self, opportunity_id, revision):
        opportunity_id = _positive_int(opportunity_id, "opportunity_id");revision = _positive_int(revision, "revision")
        _proofs, proof_hash = load_proofs(self.qualification.root)
        with self.store._db() as db:
            db.execute("BEGIN")
            row = db.execute("SELECT * FROM price_sales_messages WHERE opportunity_id=? AND revision=?", (opportunity_id, revision)).fetchone()
            if not row:
                raise EnquiryError("message revision not found")
            return self._record(db, row, proof_hash)
