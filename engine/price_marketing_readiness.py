"""Proposal-bound local readiness. No charge, signature, send or delivery action.

Browser-entered references are claims. The default evidence port is disconnected;
fixture observations can verify a local scenario only. Live adapters/release remain
unimplemented until the intended systems, account access and actions are approved.
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import asdict, dataclass
from typing import Protocol

from .price_marketing_enquiries import EnquiryConflict, EnquiryError, _now, _positive_int, _text
from .price_marketing_opportunities import SELECT
from .price_marketing_discovery import _hash

COMMERCIAL_TEXT = {"legal_name":240, "client_approver":240, "pricing_review_ref":1000, "terms_ref":1000,
                   "agreement_ref":1000, "payment_ref":1000, "payment_terms":1000}
MONEY_FIELDS = {"setup_fee_cents", "monthly_support_cents", "amount_due_cents"}
INTAKE_TEXT = {"client_owner":240, "agency_owner":240, "objective":1000, "baseline":1000,
               "business_facts_ref":1000, "material_rights_ref":1000, "data_scope_ref":1000,
               "access_ref":1000, "retention":1000, "manual_fallback":1000, "support_ref":1000, "intake_ref":1000}
INTAKE_LISTS = {"allowed_data_categories", "excluded_data_categories"}


@dataclass(frozen=True)
class EvidenceObservation:
    gate: str
    reference: str
    binding_sha256: str
    status: str
    mode: str = "NOT_CONNECTED"
    source: str = "No verified evidence source configured"
    amount_cents: int | None = None
    currency: str = ""


class EvidencePort(Protocol):
    def observe(self, gate: str, reference: str, binding_sha256: str) -> EvidenceObservation: ...


class DisconnectedEvidence:
    def observe(self, gate, reference, binding_sha256):
        return EvidenceObservation(gate, reference, binding_sha256, "UNAVAILABLE")


def validate_readiness(value):
    if not isinstance(value, dict) or set(value) != {"commercial", "intake", "unresolved_items"}:
        raise EnquiryError("Readiness fields are missing or unsupported.")
    commercial, intake = value["commercial"], value["intake"]
    if not isinstance(commercial, dict) or set(commercial) != set(COMMERCIAL_TEXT) | MONEY_FIELDS | {"currency"}:
        raise EnquiryError("Commercial fields are missing or unsupported; approval/payment flags are not accepted.")
    if not isinstance(intake, dict) or set(intake) != set(INTAKE_TEXT) | INTAKE_LISTS:
        raise EnquiryError("Intake fields are missing or unsupported; typed verification flags are not accepted.")
    clean_commercial = {key:_text(commercial[key], key, limit, multiline=True) for key,limit in COMMERCIAL_TEXT.items()}
    for key in MONEY_FIELDS:
        amount = commercial[key]
        if amount is not None and (type(amount) is not int or amount < (0 if key == "monthly_support_cents" else 1) or amount > 100000000):
            raise EnquiryError(key + " must be an integer number of cents, or null while undecided")
        clean_commercial[key] = amount
    currency = commercial["currency"]
    if not isinstance(currency, str) or not re.fullmatch(r"[A-Z]{3}", currency):
        raise EnquiryError("currency must be a three-letter uppercase code")
    clean_commercial["currency"] = currency
    clean_intake = {key:_text(intake[key], key, limit, multiline=True) for key,limit in INTAKE_TEXT.items()}
    for key in INTAKE_LISTS:
        items = intake[key]
        if not isinstance(items, list) or len(items) > 8:
            raise EnquiryError(key + " must contain at most eight categories")
        clean_intake[key] = [_text(item,key,200,required=True) for item in items]
    result = dict(commercial=clean_commercial, intake=clean_intake,
                  unresolved_items=_text(value["unresolved_items"],"unresolved_items",1500,multiline=True))
    if len(json.dumps(result,ensure_ascii=False).encode()) > 12000:
        raise EnquiryError("Readiness is too large; keep it below 12,000 UTF-8 bytes.")
    return result


class ReadinessStore:
    def __init__(self, discovery):
        self.discovery = discovery; self.opportunities = discovery.opportunities; self.store = discovery.store
        with self.store._db() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS price_sales_readiness(
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    opportunity_id INTEGER NOT NULL REFERENCES price_opportunities(id),
                    revision INTEGER NOT NULL,
                    proposal_id INTEGER NOT NULL REFERENCES price_proposal_drafts(id),
                    proposal_sha256 TEXT NOT NULL,
                    commercial_sha256 TEXT NOT NULL,
                    intake_sha256 TEXT NOT NULL,
                    opportunity_version INTEGER NOT NULL,
                    source_enquiry_version INTEGER NOT NULL,
                    owner TEXT NOT NULL,
                    request_sha256 TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    UNIQUE(opportunity_id,revision)
                );
                CREATE TABLE IF NOT EXISTS price_readiness_checks(
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    check_key TEXT NOT NULL UNIQUE,
                    request_sha256 TEXT NOT NULL,
                    readiness_id INTEGER NOT NULL REFERENCES price_sales_readiness(id),
                    owner TEXT NOT NULL,
                    context_sha256 TEXT NOT NULL,
                    status TEXT NOT NULL,
                    result_json TEXT NOT NULL DEFAULT '{}',
                    created_at TEXT NOT NULL,
                    completed_at TEXT NOT NULL DEFAULT ''
                );
            """)

    def _context(self, db, opportunity_id):
        source = db.execute(SELECT + " WHERE o.id=?",(opportunity_id,)).fetchone()
        if not source:
            raise EnquiryError("opportunity not found")
        latest_discovery = db.execute("SELECT max(revision) FROM price_discovery_revisions WHERE opportunity_id=?",(opportunity_id,)).fetchone()[0]
        latest_draft = db.execute("SELECT max(id) FROM price_proposal_drafts WHERE opportunity_id=?",(opportunity_id,)).fetchone()[0]
        latest_readiness = db.execute("SELECT max(revision) FROM price_sales_readiness WHERE opportunity_id=?",(opportunity_id,)).fetchone()[0]
        return _hash(dict(opportunity_version=source["version"],source_version=source["source_version"],source_status=source["source_status"],
                          stage=source["stage"],discovery=latest_discovery,draft=latest_draft,readiness=latest_readiness))

    def _public(self, db, row):
        result = dict(row); result["readiness"] = json.loads(result.pop("payload_json")); result.pop("request_sha256")
        draft = db.execute("SELECT * FROM price_proposal_drafts WHERE id=?",(row["proposal_id"],)).fetchone()
        source = db.execute(SELECT + " WHERE o.id=?",(row["opportunity_id"],)).fetchone()
        latest = db.execute("SELECT max(revision) FROM price_sales_readiness WHERE opportunity_id=?",(row["opportunity_id"],)).fetchone()[0]
        result["stale"] = (row["revision"] != latest or self.discovery._draft(db,draft)["stale"]
            or row["opportunity_version"] != source["version"] or row["source_enquiry_version"] != source["source_version"])
        value = result["readiness"]
        missing = ["commercial."+key for key in COMMERCIAL_TEXT if not value["commercial"][key]]
        missing += ["commercial."+key for key in MONEY_FIELDS if value["commercial"][key] is None]
        missing += ["intake."+key for key in INTAKE_TEXT if not value["intake"][key]]
        if value["unresolved_items"]:
            missing.append("unresolved_items")
        result.update(missing_fields=sorted(missing), evidence_mode="OPERATOR_ENTERED_UNVERIFIED",
                      can_start_delivery=False, payment_verified=False, agreement_verified=False, intake_verified=False)
        return result

    def save(self, opportunity_id, *, expected_revision, expected_opportunity_version, expected_enquiry_version,
             proposal_id, proposal_sha256, owner, readiness):
        opportunity_id = _positive_int(opportunity_id,"opportunity_id"); proposal_id = _positive_int(proposal_id,"proposal_id")
        if type(expected_revision) is not int or expected_revision < 0:
            raise EnquiryError("expected_revision must be zero or a positive integer")
        expected_opportunity_version = _positive_int(expected_opportunity_version,"expected_opportunity_version")
        expected_enquiry_version = _positive_int(expected_enquiry_version,"expected_enquiry_version")
        if not isinstance(proposal_sha256,str) or not re.fullmatch(r"[0-9a-f]{64}",proposal_sha256):
            raise EnquiryError("proposal_sha256 must match the saved draft")
        owner = _text(owner,"owner",240,required=True); value = validate_readiness(readiness)
        digest = _hash(dict(opportunity_id=opportunity_id,expected_revision=expected_revision,opportunity_version=expected_opportunity_version,
            source_version=expected_enquiry_version,proposal_id=proposal_id,proposal_sha256=proposal_sha256,owner=owner,readiness=value))
        commercial = {key:item for key,item in value["commercial"].items() if key not in {"agreement_ref","payment_ref"}}
        commercial_sha = _hash(dict(proposal_sha256=proposal_sha256,commercial=commercial))
        intake_sha = _hash(dict(commercial_sha256=commercial_sha,intake=value["intake"]))
        with self.store._db() as db:
            db.execute("BEGIN IMMEDIATE")
            existing = db.execute("SELECT * FROM price_sales_readiness WHERE opportunity_id=? AND revision=?",(opportunity_id,expected_revision+1)).fetchone()
            if existing:
                if existing["request_sha256"] == digest:
                    return {"duplicate":True,"record":self._public(db,existing)}
                raise EnquiryConflict("That readiness revision already has different content. Reload before changing it.")
            source = db.execute(SELECT+" WHERE o.id=?",(opportunity_id,)).fetchone()
            if not source:
                raise EnquiryError("opportunity not found")
            self.discovery._versions(source,expected_opportunity_version,expected_enquiry_version)
            latest = db.execute("SELECT max(revision) FROM price_sales_readiness WHERE opportunity_id=?",(opportunity_id,)).fetchone()[0] or 0
            if latest != expected_revision:
                raise EnquiryConflict("Readiness changed. Reload its latest revision.")
            draft = db.execute("SELECT * FROM price_proposal_drafts WHERE id=? AND opportunity_id=?",(proposal_id,opportunity_id)).fetchone()
            if not draft or draft["body_sha256"] != proposal_sha256 or hashlib.sha256(draft["body_text"].encode()).hexdigest() != proposal_sha256:
                raise EnquiryConflict("The draft or its hash does not match this opportunity.")
            now = _now()
            cursor = db.execute("""INSERT INTO price_sales_readiness(opportunity_id,revision,proposal_id,proposal_sha256,commercial_sha256,
                intake_sha256,opportunity_version,source_enquiry_version,owner,request_sha256,payload_json,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
                (opportunity_id,latest+1,proposal_id,proposal_sha256,commercial_sha,intake_sha,expected_opportunity_version,
                 expected_enquiry_version,owner,digest,json.dumps(value,ensure_ascii=False),now))
            self.opportunities._event(db,opportunity_id,"READINESS_REVISION_SAVED",owner,
                {"readiness_revision":latest+1,"proposal_id":proposal_id,"note":"Local commercial/intake references recorded; none independently verified."},now)
            return {"duplicate":False,"record":self._public(db,db.execute("SELECT * FROM price_sales_readiness WHERE id=?",(cursor.lastrowid,)).fetchone())}

    def _check_public(self, db, row):
        result = dict(row); result.pop("request_sha256"); result["result"] = json.loads(result.pop("result_json"))
        readiness = db.execute("SELECT * FROM price_sales_readiness WHERE id=?",(row["readiness_id"],)).fetchone()
        newest = db.execute("""SELECT max(c.id) FROM price_readiness_checks c JOIN price_sales_readiness r ON r.id=c.readiness_id
            WHERE r.opportunity_id=?""",(readiness["opportunity_id"],)).fetchone()[0]
        result["stale"] = row["id"] != newest or row["context_sha256"] != self._context(db,readiness["opportunity_id"]) or self._public(db,readiness)["stale"]
        result["simulation_complete"] = bool(result["result"].get("simulation_complete") and not result["stale"])
        result.update(can_start_delivery=False,payment_verified=False,agreement_verified=False,intake_verified=False)
        return result

    def check(self, opportunity_id, *, expected_revision, owner, check_key, observer: EvidencePort | None = None):
        opportunity_id = _positive_int(opportunity_id,"opportunity_id"); expected_revision = _positive_int(expected_revision,"expected_revision")
        owner = _text(owner,"owner",240,required=True)
        if not isinstance(check_key,str) or not re.fullmatch(r"[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}",check_key):
            raise EnquiryError("check_key must be a UUIDv4 identifier")
        digest = _hash(dict(opportunity_id=opportunity_id,expected_revision=expected_revision,owner=owner,check_key=check_key))
        with self.store._db() as db:
            db.execute("BEGIN IMMEDIATE")
            existing = db.execute("SELECT * FROM price_readiness_checks WHERE check_key=?",(check_key,)).fetchone()
            if existing:
                if existing["request_sha256"] != digest:
                    raise EnquiryConflict("This evidence check identifier has different content.")
                return {"duplicate":True,"record":self._check_public(db,existing)}
            row = db.execute("SELECT * FROM price_sales_readiness WHERE opportunity_id=? ORDER BY revision DESC LIMIT 1",(opportunity_id,)).fetchone()
            if not row or row["revision"] != expected_revision:
                raise EnquiryConflict("Readiness is missing or changed. Reload before checking evidence.")
            current = self._public(db,row); context = self._context(db,opportunity_id)
            cursor = db.execute("""INSERT INTO price_readiness_checks(check_key,request_sha256,readiness_id,owner,context_sha256,status,created_at)
                VALUES(?,?,?,?,?,'RUNNING',?)""",(check_key,digest,row["id"],owner,context,_now()))
            check_id = cursor.lastrowid
        # No database transaction is held across an evidence source call. Each
        # explicit check is dispatched once; interrupted claims are never retried.
        port = observer or DisconnectedEvidence(); value = current["readiness"]; receipts=[]; gates={}
        for gate,reference,binding,status in (
            ("agreement",value["commercial"]["agreement_ref"],row["commercial_sha256"],"ACCEPTED"),
            ("payment",value["commercial"]["payment_ref"],row["commercial_sha256"],"RECEIVED"),
            ("intake",value["intake"]["intake_ref"],row["intake_sha256"],"COMPLETE")):
            try:
                observation = port.observe(gate,reference,binding) if reference else EvidenceObservation(gate,"",binding,"MISSING_REFERENCE")
                if not isinstance(observation,EvidenceObservation) or observation.mode not in {"NOT_CONNECTED","SIMULATED_FIXTURE"}:
                    raise ValueError("unsupported evidence mode")
                receipt = asdict(observation)
                match = (observation.gate == gate and observation.reference == reference and observation.binding_sha256 == binding
                         and observation.mode == "SIMULATED_FIXTURE" and bool(observation.source) and observation.status == status)
                if gate == "payment":
                    match = match and type(observation.amount_cents) is int and observation.amount_cents == value["commercial"]["amount_due_cents"] and observation.currency == value["commercial"]["currency"]
                gates[gate] = "SIMULATED_MATCH" if match else "BLOCKED_UNVERIFIED_OR_MISMATCHED"
            except Exception:
                receipt = asdict(EvidenceObservation(gate,reference,binding,"EVIDENCE_SOURCE_ERROR")); gates[gate] = "BLOCKED_SOURCE_ERROR"
            receipts.append(receipt)
        result = {"gates":gates,"observations":receipts,"missing_fields":current["missing_fields"],
            "simulation_complete":not current["stale"] and not current["missing_fields"] and all(state=="SIMULATED_MATCH" for state in gates.values()),
            "live_blockers":["Approved final scope/price and independently verified agreement are missing.",
                             "No selected, verified payment account/observation adapter is connected.",
                             "Client intake/rights/data/access evidence is not independently verified.",
                             "Delivery requires separate applicable authorization and client/system acceptance."],
            "evidence_mode":"SIMULATED_FIXTURE" if any(item["mode"]=="SIMULATED_FIXTURE" for item in receipts) else "NOT_CONNECTED"}
        with self.store._db() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("UPDATE price_readiness_checks SET status='COMPLETED',result_json=?,completed_at=? WHERE id=? AND status='RUNNING'",
                       (json.dumps(result,ensure_ascii=False),_now(),check_id))
            self.opportunities._event(db,opportunity_id,"READINESS_CHECK_RECORDED",owner,
                {"check_id":check_id,"note":"Evidence check recorded; live delivery/payment/agreement gates remain blocked."},_now())
            return {"duplicate":False,"record":self._check_public(db,db.execute("SELECT * FROM price_readiness_checks WHERE id=?",(check_id,)).fetchone())}

    def bundle(self, opportunity_id):
        opportunity_id = _positive_int(opportunity_id,"opportunity_id")
        with self.store._db() as db:
            db.execute("BEGIN")
            if not db.execute("SELECT 1 FROM price_opportunities WHERE id=?",(opportunity_id,)).fetchone():
                raise EnquiryError("opportunity not found")
            rows = db.execute("SELECT * FROM price_sales_readiness WHERE opportunity_id=? ORDER BY revision DESC LIMIT 100",(opportunity_id,)).fetchall()
            checks = db.execute("""SELECT c.* FROM price_readiness_checks c JOIN price_sales_readiness r ON r.id=c.readiness_id
                WHERE r.opportunity_id=? ORDER BY c.id DESC LIMIT 100""",(opportunity_id,)).fetchall()
            return {"latest":self._public(db,rows[0]) if rows else None,
                "history":[dict(id=row["id"],revision=row["revision"],proposal_id=row["proposal_id"],owner=row["owner"],created_at=row["created_at"]) for row in rows],
                "latest_check":self._check_public(db,checks[0]) if checks else None,
                "check_history":[dict(id=row["id"],status=row["status"],owner=row["owner"],created_at=row["created_at"]) for row in checks],
                "live_release_enabled":False}
