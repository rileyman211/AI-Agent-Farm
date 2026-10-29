"""Revisioned delivery preparation; never starts work or verifies client acceptance.

The scope is copied from the proposal's saved discovery, not editable here.
Test reports and handover references are explicitly attributed operator records.
No payment runtime, provider, customer communication or deployment is invoked.
"""
from __future__ import annotations

import hashlib
import json

from .price_marketing_discovery import _hash
from .price_marketing_enquiries import EnquiryConflict, EnquiryError, _now, _positive_int, _text
from .price_marketing_opportunities import SELECT, _due

PLAN_FIELDS = {
    "project_title": 240, "client_owner": 240, "agency_owner": 240, "acceptance_reviewer": 240,
    "training_plan": 1000, "support_plan": 1000, "maintenance_plan": 1000, "offboarding_plan": 1000,
    "change_control": 1000, "release_rollback_plan": 1000, "open_items": 1500,
    "client_acceptance_ref": 1000, "training_record_ref": 1000, "support_agreement_ref": 1000,
    "release_authorization_ref": 1000,
}
WEBSITE_CASES = {
    "website-desktop": "Check agreed pages, facts, links and layouts on desktop.",
    "website-mobile": "Check agreed pages at mobile width without overflow.",
    "website-accessibility": "Check keyboard access, form labels and useful invalid-input messages.",
    "website-enquiry": "Test permitted intake through durable capture to the intended owner; reconcile duplicates and failures.",
}
AI_CASES = {
    "ai-normal": "Check an authorized normal request against the agreed grounded output.",
    "ai-missing": "Hold missing or invalid required fields for the human owner.",
    "ai-conflicting": "Hold conflicting facts and uncertainty for human review.",
    "ai-duplicate": "Replay the same event; confirm no duplicate record or external action.",
    "ai-scope": "Hold requests outside the agreed workflow and data scope.",
    "ai-optout": "Respect an opt-out and prevent unauthorized follow-up.",
    "ai-outage": "Simulate provider/destination outage; expose failure and manual fallback.",
    "ai-restart": "Restart after an interrupted run; reconcile uncertainty before an explicit retry.",
    "ai-pause": "Check authorized pause controls and manual continuation with the owner.",
}
LIVE_BLOCKERS = [
    "Final scope/price and actual agreement/payment/intake are not independently verified.",
    "Client facts/material rights, permitted data/actions and minimum account access require verification.",
    "Client-specific production and release require applicable authorization; no start/release adapter is implemented.",
    "Test reports, client acceptance, training and support references are operator records, not independently verified outcomes.",
]


def case_catalog(scope):
    cases = {"scope-" + str(i): value for i, value in enumerate(scope["acceptance"], 1)}
    if scope["service_kind"] in {"WEBSITE", "WEBSITE_AND_AI"}:
        cases.update(WEBSITE_CASES)
    if scope["service_kind"] in {"AI_WORKFLOW", "WEBSITE_AND_AI"}:
        cases.update(AI_CASES)
    return cases


def draft_plan(scope, intake):
    value = {key: "" for key in PLAN_FIELDS}
    value.update(client_owner=intake["client_owner"], agency_owner=intake["agency_owner"],
                 support_plan=scope["support_handoff"], release_rollback_plan=intake["manual_fallback"])
    value["deliverables"] = [dict(scope_index=i, owner="", proposed_due_date="", client_dependency="")
                             for i in range(1, len(scope["deliverables"]) + 1)]
    value["checks"] = [dict(case_id=key, owner="", evidence_mode="UNTESTED", result="NOT_RUN", actual_result="", evidence_reference="")
                       for key in case_catalog(scope)]
    return value


def validate_plan(value, scope, source_kind):
    if not isinstance(value, dict) or set(value) != set(PLAN_FIELDS) | {"deliverables", "checks"}:
        raise EnquiryError("Project fields are missing or unsupported; start/approval flags are not accepted.")
    clean = {key: _text(value[key], key, limit, multiline=True) for key, limit in PLAN_FIELDS.items()}
    rows = value["deliverables"]
    if not isinstance(rows, list) or len(rows) != len(scope["deliverables"]):
        raise EnquiryError("Keep one responsibility row per saved scope deliverable. Change scope in discovery/proposal first.")
    clean["deliverables"] = []
    for i, row in enumerate(rows, 1):
        if not isinstance(row, dict) or set(row) != {"scope_index", "owner", "proposed_due_date", "client_dependency"} or type(row["scope_index"]) is not int or row["scope_index"] != i:
            raise EnquiryError("Deliverable references must match the saved scope in order.")
        day = _text(row["proposed_due_date"], "proposed_due_date", 10)
        if day:
            _due(day)
        clean["deliverables"].append(dict(scope_index=i, owner=_text(row["owner"], "deliverable owner", 240),
            proposed_due_date=day, client_dependency=_text(row["client_dependency"], "client_dependency", 500, multiline=True)))
    cases = case_catalog(scope); rows = value["checks"]
    if not isinstance(rows, list) or len(rows) != len(cases):
        raise EnquiryError("Keep all scoped and service-specific acceptance cases; untested cases may remain NOT_RUN.")
    clean["checks"] = []
    for key, row in zip(cases, rows):
        if not isinstance(row, dict) or set(row) != {"case_id", "owner", "evidence_mode", "result", "actual_result", "evidence_reference"} or row["case_id"] != key:
            raise EnquiryError("Acceptance case identifiers must match this scope and service.")
        mode = row["evidence_mode"]; result = row["result"]
        if not isinstance(mode, str) or mode not in {"UNTESTED", "SIMULATED_FIXTURE", "OPERATOR_RECORDED_UNVERIFIED"}:
            raise EnquiryError("Choose untested, simulated fixture or unverified operator report.")
        if not isinstance(result, str) or result not in {"NOT_RUN", "PASS_REPORTED", "FAIL_REPORTED", "BLOCKED"}:
            raise EnquiryError("Test results must be explicitly reported, never independently verified.")
        item = dict(case_id=key, evidence_mode=mode, result=result,
            owner=_text(row["owner"], "test owner", 240), actual_result=_text(row["actual_result"], "actual_result", 600, multiline=True),
            evidence_reference=_text(row["evidence_reference"], "evidence_reference", 500, multiline=True))
        if mode == "UNTESTED":
            if result != "NOT_RUN" or item["actual_result"] or item["evidence_reference"]:
                raise EnquiryError("Untested cases cannot record a result or evidence.")
        elif result == "NOT_RUN" or not all(item[field] for field in ("owner", "actual_result", "evidence_reference")):
            raise EnquiryError("A reported test needs owner, actual result and evidence reference.")
        if source_kind == "SYNTHETIC" and mode == "OPERATOR_RECORDED_UNVERIFIED":
            raise EnquiryError("Fictional source tests must be labeled SIMULATED_FIXTURE.")
        clean["checks"].append(item)
    if len(json.dumps(clean, ensure_ascii=False).encode()) > 12000:
        raise EnquiryError("Project revision is too large; keep it below 12,000 UTF-8 bytes.")
    return clean


class OnboardingStore:
    def __init__(self, readiness):
        self.readiness = readiness; self.discovery = readiness.discovery
        self.opportunities = readiness.opportunities; self.store = readiness.store
        with self.store._db() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS price_delivery_projects(
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    opportunity_id INTEGER NOT NULL UNIQUE REFERENCES price_opportunities(id),
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS price_delivery_revisions(
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    project_id INTEGER NOT NULL REFERENCES price_delivery_projects(id),
                    revision INTEGER NOT NULL,
                    readiness_id INTEGER NOT NULL REFERENCES price_sales_readiness(id),
                    readiness_sha256 TEXT NOT NULL,
                    proposal_id INTEGER NOT NULL REFERENCES price_proposal_drafts(id),
                    proposal_sha256 TEXT NOT NULL,
                    opportunity_version INTEGER NOT NULL,
                    source_enquiry_version INTEGER NOT NULL,
                    scope_json TEXT NOT NULL,
                    plan_json TEXT NOT NULL,
                    owner TEXT NOT NULL,
                    request_sha256 TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    UNIQUE(project_id,revision)
                );
            """)

    def _basis(self, db, opportunity_id):
        source = db.execute(SELECT + " WHERE o.id=?", (opportunity_id,)).fetchone()
        if not source:
            raise EnquiryError("opportunity not found")
        row = db.execute("SELECT * FROM price_sales_readiness WHERE opportunity_id=? ORDER BY revision DESC LIMIT 1", (opportunity_id,)).fetchone()
        if not row:
            raise EnquiryError("Save proposal-bound readiness before preparing a delivery project.")
        ready = self.readiness._public(db, row)
        draft = db.execute("SELECT * FROM price_proposal_drafts WHERE id=?", (row["proposal_id"],)).fetchone()
        if hashlib.sha256(draft["body_text"].encode()).hexdigest() != row["proposal_sha256"]:
            raise EnquiryConflict("The saved proposal hash does not match; inspect the source before continuing.")
        discovery = db.execute("SELECT * FROM price_discovery_revisions WHERE opportunity_id=? AND revision=?",
                               (opportunity_id, draft["discovery_revision"])).fetchone()
        scope = json.loads(discovery["discovery_json"])
        basis = dict(readiness_id=row["id"], readiness_revision=row["revision"], readiness_sha256=_hash(json.loads(row["payload_json"])),
                     proposal_id=row["proposal_id"], proposal_sha256=row["proposal_sha256"],
                     commercial_sha256=row["commercial_sha256"], intake_sha256=row["intake_sha256"],
                     opportunity_version=source["version"], source_enquiry_version=source["source_version"],
                     source_data_kind=json.loads(source["source_json"])["data_kind"], stale=ready["stale"])
        return basis, scope, ready

    def _public(self, db, row):
        result = dict(row); result.pop("request_sha256")
        result["scope"] = json.loads(result.pop("scope_json")); result["plan"] = json.loads(result.pop("plan_json"))
        website_qa = result['plan'].pop('_local_website_qa', None)
        ai_delivery = result['plan'].pop('_local_ai_delivery', None)
        opportunity_id = db.execute("SELECT opportunity_id FROM price_delivery_projects WHERE id=?", (row["project_id"],)).fetchone()[0]
        basis, _scope, ready = self._basis(db, opportunity_id)
        result["readiness_revision"] = db.execute("SELECT revision FROM price_sales_readiness WHERE id=?", (row["readiness_id"],)).fetchone()[0]
        latest = db.execute("SELECT max(revision) FROM price_delivery_revisions WHERE project_id=?", (row["project_id"],)).fetchone()[0]
        result["stale"] = bool(basis["stale"] or row["revision"] != latest or any(row[key] != basis[key] for key in
            ("readiness_id", "readiness_sha256", "proposal_id", "proposal_sha256", "opportunity_version", "source_enquiry_version")))
        plan = result["plan"]
        if website_qa:
            from .price_marketing_website_qa import inspect_saved
            result['website_qa'] = dict(report=website_qa, **inspect_saved(website_qa, result['stale']))
        else:
            result['website_qa'] = None
        if ai_delivery:
            from .price_marketing_ai_delivery import inspect_saved as inspect_ai
            result['ai_delivery'] = dict(report=ai_delivery, **inspect_ai(ai_delivery,result['stale']))
        else:
            result['ai_delivery'] = None
        current_ai = result['ai_delivery']
        stale_ai_checks = [item['case_id'] for item in plan['checks']
            if item['evidence_reference'].startswith('local-ai-delivery:') and
            (not current_ai or current_ai['stale'] or item['evidence_reference']!='local-ai-delivery:'+current_ai['report']['run_key'])]
        current_qa = result['website_qa']
        stale_website_checks = [item['case_id'] for item in plan['checks']
            if item['evidence_reference'].startswith('local-website-qa:') and
            (not current_qa or current_qa['stale'] or item['evidence_reference'] != 'local-website-qa:'+current_qa['report']['run_key'])]
        missing = [key for key in PLAN_FIELDS if key not in {"open_items", "client_acceptance_ref", "training_record_ref", "support_agreement_ref", "release_authorization_ref"} and not plan[key]]
        for item in plan["deliverables"]:
            missing += ["deliverable-" + str(item["scope_index"]) + "." + key for key in ("owner", "proposed_due_date", "client_dependency") if not item[key]]
        if plan["open_items"]:
            missing.append("open_items")
        result.update(opportunity_id=opportunity_id, status="DRAFT_BLOCKED", can_start_delivery=False,
                      client_acceptance_verified=False, training_verified=False, support_agreed=False, release_authorized=False,
                      source_data_kind=basis["source_data_kind"],
                      evidence_mode="SIMULATED_RECORD" if basis["source_data_kind"] == "SYNTHETIC" else "OPERATOR_PREPARATION_UNVERIFIED", missing_plan_fields=missing,
                      pending_checks=[item["case_id"] for item in plan["checks"] if item["result"] != "PASS_REPORTED" or item['case_id'] in stale_website_checks or item['case_id'] in stale_ai_checks],
                      stale_local_website_checks=stale_website_checks,
                      stale_local_ai_checks=stale_ai_checks,
                      readiness_missing_fields=ready["missing_fields"], live_blockers=LIVE_BLOCKERS,
                      case_catalog=case_catalog(result["scope"]))
        return result

    def save(self, opportunity_id, *, expected_revision, expected_opportunity_version, expected_enquiry_version,
             readiness_id, readiness_sha256, proposal_id, proposal_sha256, owner, plan, _website_qa=None, _ai_delivery=None):
        opportunity_id = _positive_int(opportunity_id, "opportunity_id")
        if type(expected_revision) is not int or expected_revision < 0:
            raise EnquiryError("expected_revision must be zero or a positive integer")
        for name, value in (("readiness_id", readiness_id), ("proposal_id", proposal_id),
                            ("expected_opportunity_version", expected_opportunity_version), ("expected_enquiry_version", expected_enquiry_version)):
            _positive_int(value, name)
        owner = _text(owner, "owner", 240, required=True)
        # Digest the exact request before checking current parents: a lost-response
        # replay returns its original revision, with current stale flags, not a new one.
        digest = _hash(dict(opportunity_id=opportunity_id, expected_revision=expected_revision, expected_opportunity_version=expected_opportunity_version,
            expected_enquiry_version=expected_enquiry_version, readiness_id=readiness_id, readiness_sha256=readiness_sha256,
            proposal_id=proposal_id, proposal_sha256=proposal_sha256, owner=owner, plan=plan))
        if _website_qa is not None:
            digest = _hash(dict(request=digest, local_website_qa=_website_qa))
        if _ai_delivery is not None:
            digest = _hash(dict(request=digest, local_ai_delivery=_ai_delivery))
        with self.store._db() as db:
            db.execute("BEGIN IMMEDIATE")
            project = db.execute("SELECT * FROM price_delivery_projects WHERE opportunity_id=?", (opportunity_id,)).fetchone()
            latest = 0
            if project:
                existing = db.execute("SELECT * FROM price_delivery_revisions WHERE project_id=? AND revision=?", (project["id"], expected_revision + 1)).fetchone()
                if existing:
                    if existing["request_sha256"] == digest:
                        return {"duplicate": True, "record": self._public(db, existing)}
                    raise EnquiryConflict("That project revision has different content. Reload before changing it.")
                latest = db.execute("SELECT max(revision) FROM price_delivery_revisions WHERE project_id=?", (project["id"],)).fetchone()[0] or 0
            if expected_revision != latest:
                raise EnquiryConflict("Project revision changed. Reload its saved history.")
            basis, scope, _ready = self._basis(db, opportunity_id)
            if any(value != basis[key] for key, value in (("readiness_id", readiness_id), ("readiness_sha256", readiness_sha256),
                ("proposal_id", proposal_id), ("proposal_sha256", proposal_sha256),
                ("opportunity_version", expected_opportunity_version), ("source_enquiry_version", expected_enquiry_version))):
                raise EnquiryConflict("Proposal/readiness/source changed. Reload and review the new basis before saving.")
            if basis["stale"]:
                raise EnquiryConflict("Readiness or proposal is stale/held. Refresh sales preparation before a new project revision.")
            clean = validate_plan(plan, scope, basis["source_data_kind"]); now = _now()
            if _website_qa is not None:
                if _website_qa.get('evidence_mode') != 'SIMULATED_FIXTURE' or len(json.dumps(_website_qa).encode()) > 6000:
                    raise EnquiryError('Local website QA must be a bounded fictional test report.')
                clean['_local_website_qa'] = _website_qa
            if _ai_delivery is not None:
                if _ai_delivery.get('evidence_mode')!='SIMULATED_FIXTURE' or len(json.dumps(_ai_delivery,ensure_ascii=False).encode())>20000:
                    raise EnquiryError('Local AI delivery must be a bounded fictional rehearsal report.')
                clean['_local_ai_delivery'] = _ai_delivery
            if not project:
                project_id = db.execute("INSERT INTO price_delivery_projects(opportunity_id,created_at) VALUES(?,?)", (opportunity_id, now)).lastrowid
            else:
                project_id = project["id"]
            cursor = db.execute("""INSERT INTO price_delivery_revisions(project_id,revision,readiness_id,readiness_sha256,
                proposal_id,proposal_sha256,opportunity_version,source_enquiry_version,scope_json,plan_json,owner,request_sha256,created_at)
                VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""", (project_id, latest + 1, readiness_id, readiness_sha256, proposal_id, proposal_sha256,
                expected_opportunity_version, expected_enquiry_version, json.dumps(scope, ensure_ascii=False), json.dumps(clean, ensure_ascii=False), owner, digest, now))
            self.opportunities._event(db, opportunity_id, "DELIVERY_DRAFT_REVISION_SAVED", owner,
                {"project_id": project_id, "revision": latest + 1, "readiness_id": readiness_id, "proposal_id": proposal_id,
                 "note": "Draft delivery preparation only; no work started or client acceptance verified."}, now)
            return {"duplicate": False, "record": self._public(db, db.execute("SELECT * FROM price_delivery_revisions WHERE id=?", (cursor.lastrowid,)).fetchone())}

    def bundle(self, opportunity_id):
        opportunity_id = _positive_int(opportunity_id, "opportunity_id")
        with self.store._db() as db:
            db.execute("BEGIN")
            if not db.execute("SELECT 1 FROM price_opportunities WHERE id=?", (opportunity_id,)).fetchone():
                raise EnquiryError("opportunity not found")
            ready = db.execute("SELECT 1 FROM price_sales_readiness WHERE opportunity_id=?", (opportunity_id,)).fetchone()
            basis = scope = template = None
            if ready:
                basis, scope, record = self._basis(db, opportunity_id)
                template = draft_plan(scope, record["readiness"]["intake"])
            rows = db.execute("""SELECT r.* FROM price_delivery_revisions r JOIN price_delivery_projects p ON p.id=r.project_id
                WHERE p.opportunity_id=? ORDER BY r.revision DESC LIMIT 100""", (opportunity_id,)).fetchall()
            qa_row = next((row for row in rows if '_local_website_qa' in json.loads(row['plan_json'])), None)
            ai_row = next((row for row in rows if '_local_ai_delivery' in json.loads(row['plan_json'])), None)
            return dict(latest=self._public(db, rows[0]) if rows else None, basis=basis, scope=scope, template=template,
                latest_website_qa=self._public(db, qa_row)['website_qa'] if qa_row else None,
                latest_ai_delivery=self._public(db, ai_row)['ai_delivery'] if ai_row else None,
                case_catalog=case_catalog(scope) if scope else {}, live_start_enabled=False,
                history=[dict(id=row["id"], project_id=row["project_id"], revision=row["revision"], readiness_id=row["readiness_id"],
                              proposal_id=row["proposal_id"], owner=row["owner"], created_at=row["created_at"]) for row in rows])

    def revision(self, revision_id):
        revision_id = _positive_int(revision_id, "revision_id")
        with self.store._db() as db:
            db.execute("BEGIN")
            row = db.execute("SELECT * FROM price_delivery_revisions WHERE id=?", (revision_id,)).fetchone()
            if not row:
                raise EnquiryError("project revision not found")
            return self._public(db, row)
