"""Scope-bound internal qualification and local-evidence discussion briefs.

Operator reports and fixture evidence never verify buyer demand, account access,
real AI, a sale or permission to send/start delivery. No model or connector runs.
"""
from __future__ import annotations

from datetime import date
import hashlib
import json
from pathlib import Path
import re

from .price_marketing_discovery import _hash
from .price_marketing_enquiries import EnquiryConflict, EnquiryError, _now, _positive_int, _text
from .price_marketing_opportunities import SELECT, _today
from price_marketing_proof import snapshot as proof_snapshot, _read as read_proof, _pairs, _reject_constant

ROOT = Path(__file__).resolve().parents[1]
DECISIONS = {"NEEDS_DISCOVERY", "WEBSITE_ONLY", "AI_CANDIDATE", "WEBSITE_AND_AI_CANDIDATE", "NOT_A_FIT", "PAUSED"}
SIGNALS = ("website_need", "repeatable_task", "source_access", "destination_access", "provider_permission", "data_permission", "scope_fits", "commercial_interest")
DETAILS = {"decision_contact": 240, "source_system": 240, "destination_system": 240, "provider": 240,
           "review_owner": 240, "manual_fallback": 1500, "open_questions": 1500}
RESTRICTED_ACTIONS = {"AUTONOMOUS_QUOTES_BOOKINGS", "PAYMENT_HANDLING", "BULK_OUTREACH", "SENSITIVE_DECISIONS", "UNBOUNDED_SCOPE"}
BASELINE_FIELDS = {"mode", "start_date", "end_date", "enquiry_count", "median_human_response_minutes", "unowned_count", "reference"}
LIMITS = "Local recorded technical evidence only. Does not establish real model behavior, a live client system, buyer demand, sale, public deployment, client acceptance or measured outcomes."
PROOF_SOURCES = {
    "enquiry_review": dict(title="Recorded local enquiry/review recovery evidence", path="business_setup/verification/enquiry-recovery-local.json",
        establishes="Recorded local fixture/HTTP/browser technical evidence for enquiry review and controlled recovery.", limits=LIMITS),
    "website_capture": dict(title="Recorded local website-to-owner evidence", path="business_setup/verification/connected-preview-session-local.json",
        establishes="Recorded local fixture/HTTP/browser technical evidence for the connected website-to-draft-project route.", limits=LIMITS),
    "client_site_starter": dict(title="Recorded local reusable website starter evidence", path="business_setup/verification/client-website-starter-local.json",
        establishes="Recorded local fixture/HTTP/browser technical evidence for a bounded fictional client-site build and capture.", limits=LIMITS),
    "website_delivery_qa": dict(title="Recorded local generated-website QA evidence", path="business_setup/verification/website-delivery-qa-local.json",
        establishes="Recorded local checks of fictional generated pages: navigation, mobile layout, form controls and enquiry handoff. These are limited checks, not a complete accessibility audit.", limits=LIMITS),
    "scoped_ai_delivery": dict(title="Recorded local scripted AI-workflow rehearsal evidence", path="business_setup/verification/scoped-ai-delivery-local.json",
        establishes="Recorded nine local scripted workflow exercises for owner review, opt-out, duplicates, outages, reopening and manual fallback. AI responses and owner decisions were scripted fixtures; real model quality remains untested.", limits=LIMITS),
    "delivery_costing": dict(title="Recorded local internal-costing evidence", path="business_setup/verification/offer-economics-local.json",
        establishes="Recorded local fixture/HTTP/browser technical evidence for internal offer estimates and hypothetical capacity.", limits=LIMITS),
}


def _integer(value, name, low=0, high=1000000):
    if type(value) is not int or not low <= value <= high:
        raise EnquiryError(f"{name} must be an integer between {low} and {high}.")
    return value


def empty_assessment(service_kind):
    if not isinstance(service_kind, str) or service_kind not in {"WEBSITE", "AI_WORKFLOW", "WEBSITE_AND_AI"}:
        raise EnquiryError("Choose a supported discovery service.")
    return dict(decision="NEEDS_DISCOVERY", signals={key: "UNKNOWN" for key in SIGNALS},
        details={key: "" for key in DETAILS}, integration_count=None, page_count=None,
        restricted_actions=[], baseline=dict(mode="UNKNOWN", start_date="", end_date="", enquiry_count=None,
            median_human_response_minutes=None, unowned_count=None, reference=""), proof_ids=[])


def _positive_count(value):
    return type(value) is int and value > 0


def _passing_flags(value):
    return isinstance(value, dict) and bool(value) and all(item is True for item in value.values())


def _passing_browser(value):
    return (isinstance(value, dict) and _passing_flags(value.get("checks"))
            and value.get("javascript_errors") == []
            and value.get("unexpected_requests", []) == [])


def _passing_counted_suites(value):
    return (isinstance(value, list) and bool(value)
            and all(isinstance(row, dict) and _positive_count(row.get("passed")) for row in value))


def _supported_report(proof_id, value):
    """Recognize the named historical passing report, not merely JSON syntax.

    This checks recorded evidence shape and outcome only. A local report remains
    a historical record, never an independent certification of a live system.
    """
    if not isinstance(value, dict):
        return False
    if proof_id == "enquiry_review":
        checks = value.get("checks")
        return (value.get("scope") == "LOCAL_SYNTHETIC_RECOVERY_ACCEPTANCE"
            and value.get("workflow") == "enquiry_to_owner_review"
            and isinstance(checks, list) and bool(checks)
            and all(isinstance(row, dict) and row.get("passed") is True
                    and ("browser_checks" not in row or _passing_flags(row["browser_checks"])) for row in checks)
            and any(_positive_count(row.get("tests")) for row in checks))
    if proof_id == "client_site_starter":
        verification = value.get("verification")
        if not isinstance(verification, dict):
            return False
        suites, browser = verification.get("python"), verification.get("browser")
        return (value.get("workflow") == "client_website_starter"
            and value.get("status") == "LOCAL_STARTER_AND_CAPTURE_VERIFIED_REAL_CLIENT_RELEASE_BLOCKED"
            and _passing_counted_suites(suites)
            and _positive_count(verification.get("python_tests"))
            and verification["python_tests"] == sum(row["passed"] for row in suites)
            and _passing_browser(browser)
            and _positive_count(verification.get("browser_checks"))
            and verification["browser_checks"] == len(browser["checks"]))
    if proof_id == "delivery_costing":
        tests, browsers = value.get("python_tests"), value.get("browser_checks")
        if not isinstance(tests, dict) or not isinstance(browsers, dict):
            return False
        suites, browser_suites = tests.get("suites"), browsers.get("suites")
        return (value.get("scope") == "LOCAL_INTERNAL_OFFERS_AND_DELIVERY_ECONOMICS"
            and _passing_counted_suites(suites) and _positive_count(tests.get("passed"))
            and tests["passed"] == sum(row["passed"] for row in suites)
            and isinstance(browser_suites, dict) and bool(browser_suites)
            and all(_passing_browser(row) for row in browser_suites.values())
            and _positive_count(browsers.get("passed"))
            and browsers["passed"] == sum(len(row["checks"]) for row in browser_suites.values()))
    return False


SHARED_PROOF_IDS = {"website_capture": "website-capture", "website_delivery_qa": "website-checks", "scoped_ai_delivery": "ai-rehearsal"}


def load_proofs(root=ROOT):
    """Read six named historical records; export fixed copy and safe metadata only.

    Website capture/QA and AI rehearsal use the same strict recognizer as the
    public projection. Adding the catalog entries intentionally makes saved old
    catalog bindings stale; original qualifications/messages remain immutable.
    """
    root = Path(root).absolute()
    if root.resolve() != root or not root.is_dir():
        raise EnquiryError("Proof root must be an ordinary source/package directory.")
    shared = {row["id"]: row for row in proof_snapshot(root)}
    proofs = []
    for proof_id, definition in PROOF_SOURCES.items():
        row = dict(id=proof_id, **definition, sha256=None, status="UNAVAILABLE")
        if proof_id in SHARED_PROOF_IDS:
            recognized = shared[SHARED_PROOF_IDS[proof_id]]
            if recognized["state"] == "RECORDED_LOCAL_TESTS":
                row.update(sha256=recognized["record_sha256"], status="AVAILABLE_LOCAL_RECORD")
        else:
            try:
                raw = read_proof(root / definition["path"])
                row["sha256"] = hashlib.sha256(raw).hexdigest()
                if _supported_report(proof_id, json.loads(raw, object_pairs_hook=_pairs, parse_constant=_reject_constant)):
                    row["status"] = "AVAILABLE_LOCAL_RECORD"
            except (OSError, UnicodeError, ValueError, TypeError, KeyError, RecursionError):
                pass
        proofs.append(row)
    return proofs, _hash(proofs)


def _baseline(value, source_kind):
    if not isinstance(value, dict) or set(value) != BASELINE_FIELDS:
        raise EnquiryError("Baseline fields are missing or unsupported; measured-result flags are not accepted.")
    mode = value["mode"]
    if not isinstance(mode, str) or mode not in {"UNKNOWN", "OPERATOR_RECORDED_UNVERIFIED", "SIMULATED_FIXTURE"}:
        raise EnquiryError("Choose unknown, unverified operator record or simulated fixture baseline.")
    out = dict(mode=mode, start_date=_text(value["start_date"], "baseline start", 10),
        end_date=_text(value["end_date"], "baseline end", 10), reference=_text(value["reference"], "baseline reference", 1000, multiline=True))
    for key in ("enquiry_count", "median_human_response_minutes", "unowned_count"):
        out[key] = None if value[key] is None else _integer(value[key], key)
    if mode == "UNKNOWN":
        if out["start_date"] or out["end_date"] or out["reference"] or any(out[key] is not None for key in ("enquiry_count", "median_human_response_minutes", "unowned_count")):
            raise EnquiryError("An unknown baseline must leave its dates, metrics and reference empty.")
        return out
    if source_kind == "SYNTHETIC" and mode != "SIMULATED_FIXTURE":
        raise EnquiryError("Fictional source baselines must be labeled SIMULATED_FIXTURE.")
    days = []
    for key in ("start_date", "end_date"):
        try:
            if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", out[key]):
                raise ValueError()
            days.append(date.fromisoformat(out[key]))
        except ValueError:
            raise EnquiryError("Recorded baseline dates must be valid YYYY-MM-DD dates.") from None
    if days[0] > days[1] or days[1] > _today():
        raise EnquiryError("Baseline dates must be ordered and not in the future (America/New_York).")
    if not out["reference"] or out["enquiry_count"] is None:
        raise EnquiryError("A recorded baseline needs its source reference and explicit enquiry count.")
    if out["unowned_count"] is not None and out["unowned_count"] > out["enquiry_count"]:
        raise EnquiryError("Unowned enquiries cannot exceed the recorded enquiry count.")
    if out["enquiry_count"] == 0 and out["median_human_response_minutes"] is not None:
        raise EnquiryError("A zero-enquiry baseline cannot record a median response time.")
    return out


def validate_assessment(value, source_kind):
    fields = {"decision", "signals", "details", "integration_count", "page_count", "restricted_actions", "baseline", "proof_ids"}
    if not isinstance(value, dict) or set(value) != fields:
        raise EnquiryError("Qualification fields are missing or unsupported; verified/approval flags are not accepted.")
    if not isinstance(value["decision"], str) or value["decision"] not in DECISIONS:
        raise EnquiryError("Choose an owner-recorded internal decision.")
    signals = value["signals"]
    if not isinstance(signals, dict) or set(signals) != set(SIGNALS) or any(not isinstance(item, str) or item not in {"UNKNOWN", "REPORTED_YES", "REPORTED_NO"} for item in signals.values()):
        raise EnquiryError("Keep each signal explicitly unknown, reported yes or reported no.")
    details = value["details"]
    if not isinstance(details, dict) or set(details) != set(DETAILS):
        raise EnquiryError("Qualification detail fields are missing or unsupported.")
    out = dict(decision=value["decision"], signals=dict(signals),
        details={key: _text(details[key], key, limit, multiline=key in {"manual_fallback", "open_questions"}) for key, limit in DETAILS.items()},
        integration_count=None if value["integration_count"] is None else _integer(value["integration_count"], "integration_count", 1, 10),
        page_count=None if value["page_count"] is None else _integer(value["page_count"], "page_count", 1, 100), baseline=_baseline(value["baseline"], source_kind))
    for key, allowed in (("restricted_actions", RESTRICTED_ACTIONS), ("proof_ids", set(PROOF_SOURCES))):
        rows = value[key]
        if not isinstance(rows, list) or len(rows) > len(allowed) or any(not isinstance(item, str) or item not in allowed for item in rows) or len(set(rows)) != len(rows):
            raise EnquiryError(key + " contains unsupported or repeated choices.")
        out[key] = sorted(rows)
    if len(json.dumps(out, ensure_ascii=False).encode()) > 12000:
        raise EnquiryError("Qualification is too large; keep it below 12,000 UTF-8 bytes.")
    return out


def assess_fit(discovery, assessment):
    """Evaluate gaps in reports, without treating those reports as verified facts."""
    a = assessment
    decision = a["decision"]
    gaps, holds = [], []
    website = decision in {"WEBSITE_ONLY", "WEBSITE_AND_AI_CANDIDATE"}
    ai = decision in {"AI_CANDIDATE", "WEBSITE_AND_AI_CANDIDATE"}
    if not discovery["problem"]:
        gaps.append("Record the buyer problem in the saved discovery scope.")
    required_details = ("decision_contact", "source_system", "destination_system", "review_owner", "manual_fallback")
    for key in required_details:
        if not a["details"][key]:
            gaps.append("Confirm " + key.replace("_", " ") + ".")
    required_signals = ["source_access", "destination_access", "data_permission", "scope_fits"]
    if website:
        required_signals.append("website_need")
        if a["page_count"] is None:
            gaps.append("Record the proposed page count.")
        elif a["page_count"] > 4:
            holds.append("The proposed page count exceeds the four-page starting option; review a separate scope.")
    if ai:
        required_signals.extend(("repeatable_task", "provider_permission"))
        if not a["details"]["provider"]:
            gaps.append("Confirm the proposed provider without starting it or sharing data.")
        if a["integration_count"] is None:
            gaps.append("Record the named-system integration count.")
        elif a["integration_count"] > 2:
            holds.append("The proposed integration count exceeds the two-system AI pilot; review a separate scope.")
    for key in required_signals:
        if a["signals"][key] == "UNKNOWN":
            gaps.append("Confirm " + key.replace("_", " ") + "; it is unknown.")
        elif a["signals"][key] == "REPORTED_NO":
            holds.append(key.replace("_", " ").capitalize() + " is reported no; hold for owner review.")
    compatible = {"WEBSITE_ONLY": {"WEBSITE", "WEBSITE_AND_AI"}, "AI_CANDIDATE": {"AI_WORKFLOW", "WEBSITE_AND_AI"},
                  "WEBSITE_AND_AI_CANDIDATE": {"WEBSITE_AND_AI"}}
    if decision in compatible and discovery["service_kind"] not in compatible[decision]:
        holds.append("The chosen decision differs from the saved discovery service; review and save scope first.")
    if a["signals"]["commercial_interest"] == "REPORTED_NO":
        holds.append("Commercial interest is reported declined; no outreach or demand is inferred.")
    if a["restricted_actions"]:
        holds.append("Restricted actions are reported outside the starting offers: " + ", ".join(a["restricted_actions"]) + ".")
    warnings = ["Internal owner-recorded assessment only; reported permission, fit and interest remain unverified.",
        "No real model behavior, account access, buyer demand, price, sale, client acceptance or result is verified.",
        "Local demonstration evidence is technical preparation, not a client case study or commercial proof."]
    if a["baseline"]["mode"] == "UNKNOWN":
        warnings.append("Baseline is unknown; no response-time, volume, ROI or time-saving claim can be made.")
    else:
        warnings.append("Baseline is " + a["baseline"]["mode"] + "; its period, count and limitations are recorded, not independently verified.")
    if a["signals"]["commercial_interest"] == "UNKNOWN":
        warnings.append("Buyer interest is unknown; an internal candidate does not establish demand or willingness to pay.")
    if decision in {"PAUSED", "NOT_A_FIT"}:
        status = decision
    elif holds:
        status = "HOLD_FOR_REVIEW"
    elif decision == "NEEDS_DISCOVERY" or gaps:
        status = "NEEDS_DISCOVERY"
    else:
        status = "CANDIDATE_UNVERIFIED"
    return dict(status=status, gaps=gaps + holds, warnings=warnings, decision=decision,
        local_candidate_only=True, buyer_verified=False, live_readiness_verified=False,
        price_approved=False, can_send=False, can_start_delivery=False)


def _brief(source, discovery, assessment, result, proofs, owner):
    customer = json.loads(source["source_json"])
    lines = ["PRICE MARKETING — INTERNAL DISCOVERY BRIEF", "NOT SENT / NO VERIFIED BUYER DEMAND / NO LIVE AI OR SALE", "",
        "Source business (unverified): " + customer["business_name"], "Recorded by: " + owner,
        "Source attribution: " + customer["data_kind"], "Saved discovery service: " + discovery["service_kind"],
        "Saved problem (operator supplied): " + (discovery["problem"] or "Unknown; discovery required."),
        "Owner decision: " + assessment["decision"] + " | " + result["status"], ""]
    lines += ["Reported signals — not independent validation:"]
    lines += [key.replace("_", " ") + ": " + assessment["signals"][key] for key in SIGNALS]
    lines += ["", "Reported details:"] + [key.replace("_", " ") + ": " + (assessment["details"][key] or "Unknown") for key in DETAILS]
    lines += ["Reported page count: " + str(assessment["page_count"] if assessment["page_count"] is not None else "Unknown"),
        "Reported integration count: " + str(assessment["integration_count"] if assessment["integration_count"] is not None else "Unknown"),
        "Reported restricted actions: " + (", ".join(assessment["restricted_actions"]) or "None selected; absence is not verified."), "",
        "Baseline — no independently verified result:", json.dumps(assessment["baseline"], sort_keys=True, ensure_ascii=False), "",
        "Gaps / owner review:"] + (result["gaps"] or ["No structured gaps recorded; real client validation remains required."])
    lines += ["", "Existing opportunity next action (recorded, not an executed task):",
        source["owner"] + " | " + source["next_action"] + " | due " + source["next_action_due_date"] + " America/New_York", "",
        "Selected local proof records — historical technical preparation only:"]
    for proof in proofs:
        lines += [proof["title"], proof["establishes"], "Source: " + proof["path"] + " | SHA256: " + proof["sha256"], proof["limits"], ""]
    if not proofs:
        lines.append("No local proof selected. Do not invent a demonstration, client example or result.")
    lines += ["", *result["warnings"], "No message, quote, booking, charge, paid provider or live client action is authorized by this brief."]
    return "\n".join(lines)


class QualificationStore:
    def __init__(self, discovery, root=ROOT):
        self.discovery = discovery
        self.opportunities = discovery.opportunities
        self.store = discovery.store
        self.root = Path(root).absolute()
        load_proofs(self.root)
        with self.store._db() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS price_service_qualifications(
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    opportunity_id INTEGER NOT NULL REFERENCES price_opportunities(id),
                    revision INTEGER NOT NULL,
                    opportunity_version INTEGER NOT NULL,
                    source_enquiry_version INTEGER NOT NULL,
                    discovery_revision INTEGER NOT NULL,
                    discovery_sha256 TEXT NOT NULL,
                    discovery_json TEXT NOT NULL,
                    proof_sha256 TEXT NOT NULL,
                    proof_snapshots_json TEXT NOT NULL,
                    assessment_json TEXT NOT NULL,
                    result_json TEXT NOT NULL,
                    brief_text TEXT NOT NULL,
                    owner TEXT NOT NULL,
                    source_data_kind TEXT NOT NULL,
                    request_sha256 TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    UNIQUE(opportunity_id,revision)
                );
            """)

    def _basis(self, db, opportunity_id):
        source = db.execute(SELECT + " WHERE o.id=?", (opportunity_id,)).fetchone()
        if not source:
            raise EnquiryError("opportunity not found")
        scope = db.execute("SELECT * FROM price_discovery_revisions WHERE opportunity_id=? ORDER BY revision DESC LIMIT 1", (opportunity_id,)).fetchone()
        if not scope:
            return source, None, None
        value = json.loads(scope["discovery_json"])
        stale = (scope["opportunity_version"] != source["version"] or scope["source_enquiry_version"] != source["source_version"]
            or source["stage"] != "DISCOVERY_TO_ARRANGE" or not self.opportunities._public(source)["source_ready"])
        return source, scope, dict(opportunity_version=source["version"], enquiry_version=source["source_version"],
            discovery_revision=scope["revision"], discovery_sha256=_hash(value), service_kind=value["service_kind"], stale=stale)

    def _record(self, db, row, proof_sha256):
        record = dict(row)
        record.pop("request_sha256")
        for key in ("assessment", "result", "discovery", "proof_snapshots"):
            record[key] = json.loads(record.pop(key + "_json"))
        _source, _scope, basis = self._basis(db, row["opportunity_id"])
        record["stale"] = (not basis or basis["stale"] or row["proof_sha256"] != proof_sha256 or
            row["discovery_revision"] != basis["discovery_revision"] or row["discovery_sha256"] != basis["discovery_sha256"] or
            row["opportunity_version"] != basis["opportunity_version"] or row["source_enquiry_version"] != basis["enquiry_version"])
        record.update(can_send=False, buyer_verified=False, price_approved=False, can_start_delivery=False,
            evidence_mode="SIMULATED_RECORD" if row["source_data_kind"] == "SYNTHETIC" else "OPERATOR_RECORDED_UNVERIFIED", policy_version=1)
        return record

    def save(self, opportunity_id, *, expected_revision, expected_opportunity_version, expected_enquiry_version,
             expected_discovery_revision, expected_proof_sha256, owner, assessment):
        opportunity_id = _positive_int(opportunity_id, "opportunity_id")
        expected_revision = _integer(expected_revision, "expected_revision")
        expected_opportunity_version = _positive_int(expected_opportunity_version, "expected_opportunity_version")
        expected_enquiry_version = _positive_int(expected_enquiry_version, "expected_enquiry_version")
        expected_discovery_revision = _positive_int(expected_discovery_revision, "expected_discovery_revision")
        if not isinstance(expected_proof_sha256, str) or not re.fullmatch(r"[0-9a-f]{64}", expected_proof_sha256):
            raise EnquiryError("expected_proof_sha256 must identify the available local proof records.")
        owner = _text(owner, "owner", 240, required=True)
        proofs, proof_hash = load_proofs(self.root)
        with self.store._db() as db:
            db.execute("BEGIN IMMEDIATE")
            prior = db.execute("SELECT * FROM price_service_qualifications WHERE opportunity_id=? AND revision=?", (opportunity_id, expected_revision + 1)).fetchone()
            source, scope, basis = self._basis(db, opportunity_id)
            source_kind = prior["source_data_kind"] if prior else json.loads(source["source_json"])["data_kind"]
            try:
                assessment = validate_assessment(assessment, source_kind)
            except EnquiryError:
                if prior:
                    raise EnquiryConflict("That qualification revision already exists with different content. Reload before saving.") from None
                raise
            digest = _hash(dict(opportunity_id=opportunity_id, expected_revision=expected_revision,
                expected_opportunity_version=expected_opportunity_version, expected_enquiry_version=expected_enquiry_version,
                expected_discovery_revision=expected_discovery_revision, expected_proof_sha256=expected_proof_sha256, owner=owner, assessment=assessment))
            if prior:
                if prior["request_sha256"] != digest:
                    raise EnquiryConflict("That qualification revision already exists with different content. Reload before saving.")
                return dict(duplicate=True, record=self._record(db, prior, proof_hash))
            if not basis or basis["stale"]:
                raise EnquiryConflict("Current saved discovery/source is missing or stale. Review and save the current scope before qualifying.")
            if (basis["opportunity_version"] != expected_opportunity_version or basis["enquiry_version"] != expected_enquiry_version or
                basis["discovery_revision"] != expected_discovery_revision or proof_hash != expected_proof_sha256):
                raise EnquiryConflict("Discovery, source or local proof changed. Reload before saving qualification.")
            latest = db.execute("SELECT max(revision) FROM price_service_qualifications WHERE opportunity_id=?", (opportunity_id,)).fetchone()[0] or 0
            if latest != expected_revision:
                raise EnquiryConflict("Qualification changed. Reload the current revision before saving.")
            selected = [row for row in proofs if row["id"] in assessment["proof_ids"]]
            if any(row["status"] != "AVAILABLE_LOCAL_RECORD" for row in selected):
                raise EnquiryError("A selected local proof record is unavailable; inspect the evidence before selecting it.")
            discovery = json.loads(scope["discovery_json"])
            result = assess_fit(discovery, assessment)
            brief = _brief(source, discovery, assessment, result, selected, owner)
            now = _now()
            values = (opportunity_id, latest + 1, expected_opportunity_version, expected_enquiry_version, expected_discovery_revision,
                basis["discovery_sha256"], json.dumps(discovery, ensure_ascii=False), proof_hash,
                json.dumps(selected, ensure_ascii=False), json.dumps(assessment, ensure_ascii=False), json.dumps(result, ensure_ascii=False),
                brief, owner, source_kind, digest, now)
            cursor = db.execute("""INSERT INTO price_service_qualifications(opportunity_id,revision,opportunity_version,
                source_enquiry_version,discovery_revision,discovery_sha256,discovery_json,proof_sha256,proof_snapshots_json,
                assessment_json,result_json,brief_text,owner,source_data_kind,request_sha256,created_at)
                VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""", values)
            self.opportunities._event(db, opportunity_id, "SERVICE_QUALIFICATION_SAVED", owner,
                dict(qualification_revision=latest + 1, discovery_revision=expected_discovery_revision,
                     note="Internal owner assessment and local evidence brief saved; buyer, price and live readiness unverified."), now)
            row = db.execute("SELECT * FROM price_service_qualifications WHERE id=?", (cursor.lastrowid,)).fetchone()
            return dict(duplicate=False, record=self._record(db, row, proof_hash))

    def bundle(self, opportunity_id):
        opportunity_id = _positive_int(opportunity_id, "opportunity_id")
        proofs, proof_hash = load_proofs(self.root)
        with self.store._db() as db:
            db.execute("BEGIN")
            _source, _scope, basis = self._basis(db, opportunity_id)
            rows = db.execute("SELECT * FROM price_service_qualifications WHERE opportunity_id=? ORDER BY revision DESC LIMIT 100", (opportunity_id,)).fetchall()
            return dict(basis=basis, latest=self._record(db, rows[0], proof_hash) if rows else None,
                history=[dict(revision=row["revision"], owner=row["owner"], created_at=row["created_at"]) for row in rows],
                proofs=proofs, proof_sha256=proof_hash)

    def snapshot(self, opportunity_id, revision):
        opportunity_id = _positive_int(opportunity_id, "opportunity_id")
        revision = _positive_int(revision, "revision")
        _proofs, proof_hash = load_proofs(self.root)
        with self.store._db() as db:
            db.execute("BEGIN")
            row = db.execute("SELECT * FROM price_service_qualifications WHERE opportunity_id=? AND revision=?", (opportunity_id, revision)).fetchone()
            if not row:
                raise EnquiryError("qualification revision not found")
            return self._record(db, row, proof_hash)
