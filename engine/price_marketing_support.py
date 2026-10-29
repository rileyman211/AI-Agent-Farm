"""Local support records and review preparation; no sends, SLA or live control.

Operator reports/fixtures never establish independently verified client outcomes,
resolution, renewal or cancellation. All external references remain unverified.
"""
from __future__ import annotations

import json
import re
from decimal import Decimal

from .price_marketing_discovery import _hash
from .price_marketing_enquiries import EnquiryConflict, EnquiryError, _now, _positive_int, _text
from .price_marketing_opportunities import _due, _today
from .price_marketing_onboarding import WEBSITE_CASES, AI_CASES

CASE_TEXT = {"title":240,"affected_system":240,"impact":1200,"owner":240,"next_action":1000,
             "manual_fallback":1200,"report_reference":1000,"actions_needing_authorization":1000,
             "uncertain_action_reference":1000,"reconciliation_reference":1000,"resolution_summary":1000,
             "verification_reference":1000,"client_confirmation_reference":1000}
REVIEW_TEXT = {"outcome_goal":1000,"work_and_incidents":1500,"interpretation_limits":1500,
               "client_feedback_reference":1000,"next_priorities":1500,"renewal_owner":240,
               "renewal_terms_reference":1000,"decision_reference":1000,"offboarding_plan":1200,"unresolved_items":1200}
CASE_STATES = {"OPEN","ON_HOLD","RESOLUTION_REPORTED"}
CASE_SEVERITIES = {"CRITICAL","HIGH","NORMAL","CHANGE_REQUEST"}
MODES = {"SIMULATED_FIXTURE","OPERATOR_RECORDED_UNVERIFIED"}
TRUTH = "Local attributed preparation only. No live incident, SLA, resolution, client confirmation, measured outcome, renewal or cancellation is independently verified. No external action is authorized."
HANDOFF_KEY = '_delivery_handoff'
HANDOFF_LIMITS = 'Draft-project technical evidence only. Website checks are limited, not a full accessibility audit. AI responses and owner decisions are scripted fixtures; real model quality is untested. Scope fit, training, support coverage, client acceptance and release remain unverified.'


def _technical_evidence(value, kind):
    """Project finite report identity/outcomes; never arbitrary report prose/config."""
    out = dict(state='NOT_RECORDED', reference='', report_sha256='', checks=[])
    if value is None:
        return out
    out['state'] = 'UNSUPPORTED'
    if not isinstance(value, dict) or not isinstance(value.get('report'), dict):
        return out
    try:
        report = value['report']
        raw = json.dumps(report, sort_keys=True, ensure_ascii=False, allow_nan=False).encode()
        if len(raw) > 32000:
            return out
        out['report_sha256'] = _hash(report)
        expected = WEBSITE_CASES if kind == 'website' else AI_CASES
        checks = report['checks']
        if (type(report.get('schema')) is not int or report['schema'] != 1 or report.get('evidence_mode') != 'SIMULATED_FIXTURE'
                or report.get('scope_mapping') != 'OPERATOR_SELECTED_UNVERIFIED'
                or report.get('client_acceptance_verified') is not False or report.get('public_deployment') is not False
                or type(report.get('real_model_calls')) is not int or report['real_model_calls'] != 0
                or type(report.get('customer_messages_sent')) is not int or report['customer_messages_sent'] != 0
                or not isinstance(checks, list) or len(checks) != len(expected)
                or any(not isinstance(c, dict) or c.get('case_id') != case or c.get('result') not in {'PASS_REPORTED','FAIL_REPORTED','BLOCKED'} for case,c in zip(expected,checks))
                or not isinstance(report.get('run_key'), str) or not re.fullmatch(r'[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}', report['run_key'])
                or type(value.get('stale')) is not bool):
            return out
        out['reference'] = ('local-website-qa:' if kind == 'website' else 'local-ai-delivery:') + report['run_key']
        out['checks'] = [dict(case_id=c['case_id'], result=c['result']) for c in checks]
        out['state'] = ('STALE_OR_UNAVAILABLE' if value['stale'] else
                        'RECORDED_LOCAL_PASS' if all(c['result']=='PASS_REPORTED' for c in checks) else 'RECORDED_LOCAL_FAILURE')
    except (TypeError, ValueError, KeyError, RecursionError):
        pass
    return out


def delivery_handoff(project):
    """Current read-only handover snapshot. Its digest is part of support binding."""
    website = _technical_evidence(project.get('website_qa'), 'website')
    ai = _technical_evidence(project.get('ai_delivery'), 'ai')
    return dict(version=1, scope='LOCAL_DRAFT_TECHNICAL_HANDOFF_ONLY', project_revision_id=project['id'],
        website=website, ai=ai, pending_checks=list(project['pending_checks']),
        source_or_project_stale=bool(project['stale']),
        technical_hold=any(r['state'] in {'STALE_OR_UNAVAILABLE','UNSUPPORTED','RECORDED_LOCAL_FAILURE'} for r in (website,ai)),
        manual_fallback=project['plan']['release_rollback_plan'], support_plan=project['plan']['support_plan'],
        steps=['Inspect the original project scope, pending checks and exact saved technical reports.',
               'Keep uncertain outcomes on hold; compare original source and receipts before any separately authorized retry.',
               'Review the proposed manual fallback with the named owner. No fallback or system change is executed here.',
               'Confirm actual client coverage, training, acceptance and release authority separately.'],
        limits=HANDOFF_LIMITS, client_acceptance_verified=False, training_verified=False,
        coverage_verified=False, measured_outcomes_verified=False, release_authorized=False)


def _sha256(value, field):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{64}", value):
        raise EnquiryError(field + " must be a lowercase SHA256 reference.")
    return value


def _request_hash(value):
    try:
        return _hash(value)
    except (TypeError, ValueError, RecursionError):
        raise EnquiryError("Support fields must contain supported JSON values.") from None


def _choice(value, allowed, field):
    if not isinstance(value,str) or value not in allowed:
        raise EnquiryError("Unsupported " + field + ".")
    return value


def _date(value, field, *, optional=False, past=False):
    if optional and value == "":
        return ""
    day = _due(value)
    if past and day > _today().isoformat():
        raise EnquiryError(field + " cannot be in the future (America/New_York).")
    return day


def _mode(value, source_kind):
    _choice(value, MODES, "evidence mode")
    if source_kind == "SYNTHETIC" and value != "SIMULATED_FIXTURE":
        raise EnquiryError("Fictional support inputs must remain SIMULATED_FIXTURE.")
    return value


def _bounded(value):
    if len(json.dumps(value,ensure_ascii=False).encode()) > 12000:
        raise EnquiryError("Keep the structured support record below 12,000 UTF-8 bytes.")
    return value


def validate_case(value, source_kind):
    extra = {"reported_date","next_action_due_date","severity","state","scope_relation","uncertain_action","evidence_mode"}
    if not isinstance(value,dict) or set(value) != set(CASE_TEXT)|extra:
        raise EnquiryError("Support case fields are missing or unsupported; live action/verification flags are not accepted.")
    required = {"title","affected_system","impact","owner","next_action","manual_fallback","report_reference"}
    clean = {key:_text(value[key],key,limit,required=key in required,multiline=key not in {"title","affected_system","owner"}) for key,limit in CASE_TEXT.items()}
    clean.update(reported_date=_date(value["reported_date"],"reported_date",past=True),
        next_action_due_date=_date(value["next_action_due_date"],"next_action_due_date"),
        severity=_choice(value["severity"],CASE_SEVERITIES,"severity"),state=_choice(value["state"],CASE_STATES,"case state"),
        scope_relation=_choice(value["scope_relation"],{"UNKNOWN","IN_SCOPE_REPORTED","CHANGE_REQUEST"},"scope relation"),
        uncertain_action=_choice(value["uncertain_action"],{"NONE_REPORTED","UNCERTAIN","RECONCILED_REPORTED"},"uncertain action"),
        evidence_mode=_mode(value["evidence_mode"],source_kind))
    if clean["next_action_due_date"] < clean["reported_date"]:
        raise EnquiryError("The next action date cannot precede the reported incident date.")
    if (clean["severity"] == "CHANGE_REQUEST" or clean["scope_relation"] == "CHANGE_REQUEST") and not clean["actions_needing_authorization"]:
        raise EnquiryError("A change request needs the scope/action authorization still required; this record cannot approve it.")
    if clean["uncertain_action"] != "NONE_REPORTED" and not clean["uncertain_action_reference"]:
        raise EnquiryError("An uncertain action needs an outcome-check reference, never an automatic retry.")
    if clean["uncertain_action"] == "RECONCILED_REPORTED" and not clean["reconciliation_reference"]:
        raise EnquiryError("Reported reconciliation requires its evidence reference.")
    if clean["state"] == "RESOLUTION_REPORTED":
        if clean["uncertain_action"] == "UNCERTAIN":
            raise EnquiryError("Reconcile the uncertain action before reporting resolution.")
        if not clean["resolution_summary"] or not clean["verification_reference"]:
            raise EnquiryError("Reported resolution requires a summary and scoped verification reference.")
    return _bounded(clean)


def _count(value, field):
    if value is not None and (type(value) is not int or not 0 <= value <= 1000000000):
        raise EnquiryError(field + " must be a nonnegative integer count, or null when not measured.")
    return value


def validate_review(value, source_kind):
    extra = {"period_start","period_end","renewal_decision_due_date","renewal_preparation","metrics"}
    if not isinstance(value,dict) or set(value) != set(REVIEW_TEXT)|extra:
        raise EnquiryError("Review fields are missing or unsupported; renewal/payment/verified flags are not accepted.")
    clean = {key:_text(value[key],key,limit,multiline=key!="renewal_owner") for key,limit in REVIEW_TEXT.items()}
    clean.update(period_start=_date(value["period_start"],"period_start",past=True),period_end=_date(value["period_end"],"period_end",past=True),
        renewal_decision_due_date=_date(value["renewal_decision_due_date"],"renewal_decision_due_date",optional=True),
        renewal_preparation=_choice(value["renewal_preparation"],{"UNDECIDED","PROPOSE_RENEWAL","PROPOSE_CHANGE","PROPOSE_OFFBOARDING"},"renewal preparation"))
    if clean["period_start"] > clean["period_end"]:
        raise EnquiryError("The reporting period ends before it starts.")
    if clean["renewal_preparation"] != "UNDECIDED" and (not clean["renewal_owner"] or not clean["renewal_decision_due_date"]):
        raise EnquiryError("Renewal/offboarding preparation needs an owner and proposed decision date.")
    if clean["renewal_decision_due_date"] and clean["renewal_decision_due_date"] < clean["period_end"]:
        raise EnquiryError("The proposed decision date cannot precede the reporting period end.")
    if clean["renewal_preparation"] in {"PROPOSE_RENEWAL","PROPOSE_CHANGE"} and not clean["renewal_terms_reference"]:
        raise EnquiryError("A proposed renewal/change needs its proposed terms reference; no agreement is inferred.")
    if clean["renewal_preparation"] == "PROPOSE_OFFBOARDING" and not clean["offboarding_plan"]:
        raise EnquiryError("Proposed offboarding needs a scoped handover/access plan; no cancellation is executed.")
    rows = value["metrics"]
    if not isinstance(rows,list) or len(rows)>8:
        raise EnquiryError("Keep at most eight explicitly sourced metrics.")
    clean["metrics"]=[]
    labels=set()
    metric_fields={"label","kind","baseline_numerator","baseline_denominator","current_numerator","current_denominator",
                   "baseline_start","baseline_end","baseline_reference","current_reference","limits","evidence_mode"}
    for row in rows:
        if not isinstance(row,dict) or set(row)!=metric_fields:
            raise EnquiryError("Metric fields are missing or unsupported.")
        item={key:_text(row[key],key,500,required=key=="label",multiline=True) for key in ("label","baseline_reference","current_reference","limits")}
        if item["label"].casefold() in labels:
            raise EnquiryError("Keep distinct metric labels so the source counts cannot be duplicated in the review.")
        labels.add(item["label"].casefold())
        item["kind"]=_choice(row["kind"],{"COUNT","RATE"},"metric kind")
        for key in ("baseline_numerator","baseline_denominator","current_numerator","current_denominator"):
            item[key]=_count(row[key],key)
        measured=any(item[key] is not None for key in ("baseline_numerator","baseline_denominator","current_numerator","current_denominator"))
        if measured and (not item["limits"] or not clean["interpretation_limits"]):
            raise EnquiryError("Reported metrics need their own limits and the review interpretation limits; counts never verify outcomes.")
        item["evidence_mode"]=_mode(row["evidence_mode"],source_kind) if measured else _choice(row["evidence_mode"],{"NOT_MEASURED"},"unmeasured metric attribution")
        item["baseline_start"]=_date(row["baseline_start"],"baseline_start",optional=True,past=True)
        item["baseline_end"]=_date(row["baseline_end"],"baseline_end",optional=True,past=True)
        if bool(item["baseline_start"]) != bool(item["baseline_end"]) or item["baseline_start"]>item["baseline_end"]:
            raise EnquiryError("Baseline dates must be a complete ordered period.")
        for prefix in ("baseline","current"):
            num,den=item[prefix+"_numerator"],item[prefix+"_denominator"]
            if item["kind"]=="COUNT" and den is not None:
                raise EnquiryError("Count metrics do not have denominators.")
            if item["kind"]=="RATE" and ((num is None)!=(den is None) or (num is not None and num>den)):
                raise EnquiryError("Rates need matching numerator/denominator counts with numerator no greater than denominator.")
            if num is not None and not item[prefix+"_reference"]:
                raise EnquiryError("Every measured count needs its source reference.")
            if num is None and item[prefix+"_reference"]:
                raise EnquiryError("An unmeasured " + prefix + " cannot carry a measurement reference.")
        if item["baseline_numerator"] is not None and not item["baseline_start"]:
            raise EnquiryError("Baseline measurements need their source period.")
        if item["baseline_numerator"] is None and (item["baseline_start"] or item["baseline_end"]):
            raise EnquiryError("An unmeasured baseline cannot carry measurement dates.")
        if item["baseline_end"] and item["baseline_end"] >= clean["period_start"]:
            raise EnquiryError("The baseline source period must end before the current reporting period starts.")
        if not measured and (item["baseline_reference"] or item["current_reference"] or item["baseline_start"] or item["baseline_end"]):
            raise EnquiryError("Not-measured rows cannot carry measurement references or periods.")
        clean["metrics"].append(item)
    return _bounded(clean)


def metric_values(row):
    values={}
    for prefix in ("baseline","current"):
        num,den=row[prefix+"_numerator"],row[prefix+"_denominator"]
        if num is None:
            values[prefix]=dict(display="Not measured",status="NOT_MEASURED")
        elif row["kind"]=="RATE":
            values[prefix]=dict(display=(str((Decimal(num)*100/Decimal(den)).quantize(Decimal("0.01")))+"%" if den else "No eligible events; rate unavailable"),
                                status="REPORTED" if den else "NO_ELIGIBLE_EVENTS",numerator=num,denominator=den)
        else:
            values[prefix]=dict(display=str(num),status="REPORTED",count=num)
    return values


class SupportStore:
    def __init__(self, projects):
        self.projects=projects;self.store=projects.store;self.opportunities=projects.opportunities
        with self.store._db() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS price_support_cases(
                    id INTEGER PRIMARY KEY AUTOINCREMENT,case_key TEXT NOT NULL UNIQUE,
                    opportunity_id INTEGER NOT NULL REFERENCES price_opportunities(id),created_at TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS price_support_revisions(
                    id INTEGER PRIMARY KEY AUTOINCREMENT,case_id INTEGER NOT NULL REFERENCES price_support_cases(id),
                    revision INTEGER NOT NULL,project_revision_id INTEGER NOT NULL REFERENCES price_delivery_revisions(id),
                    project_sha256 TEXT NOT NULL,owner TEXT NOT NULL,request_sha256 TEXT NOT NULL,
                    payload_json TEXT NOT NULL,created_at TEXT NOT NULL,UNIQUE(case_id,revision));
                CREATE TABLE IF NOT EXISTS price_support_reviews(
                    id INTEGER PRIMARY KEY AUTOINCREMENT,opportunity_id INTEGER NOT NULL REFERENCES price_opportunities(id),
                    revision INTEGER NOT NULL,project_revision_id INTEGER NOT NULL REFERENCES price_delivery_revisions(id),
                    project_sha256 TEXT NOT NULL,support_sha256 TEXT NOT NULL,case_snapshot_json TEXT NOT NULL,
                    owner TEXT NOT NULL,request_sha256 TEXT NOT NULL,payload_json TEXT NOT NULL,created_at TEXT NOT NULL,
                    UNIQUE(opportunity_id,revision));
            """)

    @staticmethod
    def _expected(value):
        if type(value) is not int or not 0 <= value <= 1000000:
            raise EnquiryError("expected_revision must be an integer between zero and 1,000,000")

    def _project(self,db,opportunity_id,revision_id):
        row=db.execute("""SELECT r.* FROM price_delivery_revisions r JOIN price_delivery_projects p ON p.id=r.project_id
            WHERE r.id=? AND p.opportunity_id=?""",(revision_id,opportunity_id)).fetchone()
        if not row:
            raise EnquiryConflict("Project revision does not belong to this opportunity.")
        public=self.projects._public(db,row)
        public['delivery_handoff']=delivery_handoff(public)
        digest=_hash(dict(binding_version=2, project=dict(row), delivery_handoff=public['delivery_handoff']))
        return public,digest

    def _case_public(self,db,row):
        result=dict(row);result.pop("request_sha256");result["case"]=json.loads(result.pop("payload_json"))
        original=result['case'].pop(HANDOFF_KEY, None)
        case=db.execute("SELECT * FROM price_support_cases WHERE id=?",(row["case_id"],)).fetchone()
        project,digest=self._project(db,case["opportunity_id"],row["project_revision_id"])
        latest=db.execute("SELECT max(revision) FROM price_support_revisions WHERE case_id=?",(row["case_id"],)).fetchone()[0]
        result.update(case_key=case["case_key"],opportunity_id=case["opportunity_id"],project_stale=project["stale"] or digest!=row["project_sha256"],
            superseded=row["revision"]!=latest,overdue=result["case"]["next_action_due_date"]<_today().isoformat() and result["case"]["state"]!="RESOLUTION_REPORTED",
            project_scope=project["scope"],sla_verified=False,resolution_verified=False,client_confirmation_verified=False,
            can_send=False,can_control_system=False,external_actions=0,truth_boundary=TRUTH)
        result.update(delivery_handoff=original,current_delivery_handoff=project['delivery_handoff'],
                      handoff_changed=original!=project['delivery_handoff'],legacy_binding=original is None)
        return result

    def save_case(self,opportunity_id,*,case_key,expected_revision,project_revision_id,project_sha256,owner,case):
        opportunity_id=_positive_int(opportunity_id,"opportunity_id");project_revision_id=_positive_int(project_revision_id,"project_revision_id");self._expected(expected_revision)
        owner=_text(owner,"owner",240,required=True)
        _sha256(project_sha256,"project_sha256")
        if not isinstance(case_key,str) or not re.fullmatch(r"[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}",case_key):
            raise EnquiryError("case_key must be a UUIDv4 identifier")
        digest=_request_hash(dict(opportunity_id=opportunity_id,case_key=case_key,expected_revision=expected_revision,project_revision_id=project_revision_id,project_sha256=project_sha256,owner=owner,case=case))
        with self.store._db() as db:
            db.execute("BEGIN IMMEDIATE")
            header=db.execute("SELECT * FROM price_support_cases WHERE case_key=?",(case_key,)).fetchone()
            latest=0
            if header:
                if header["opportunity_id"]!=opportunity_id:
                    raise EnquiryConflict("Case identifier belongs to another opportunity.")
                row=db.execute("SELECT * FROM price_support_revisions WHERE case_id=? AND revision=?",(header["id"],expected_revision+1)).fetchone()
                if row:
                    if row["request_sha256"]==digest:return dict(duplicate=True,record=self._case_public(db,row))
                    raise EnquiryConflict("This case revision has different content. Reload saved support.")
                latest=db.execute("SELECT max(revision) FROM price_support_revisions WHERE case_id=?",(header["id"],)).fetchone()[0] or 0
            if latest!=expected_revision:raise EnquiryConflict("Case changed. Reload saved support.")
            project,binding=self._project(db,opportunity_id,project_revision_id)
            clean=validate_case(case,project["source_data_kind"])
            handoff=project['delivery_handoff']
            if binding!=project_sha256:
                # Preserve the existing manual path: an ON_HOLD update may stay
                # explicitly on its last saved scope/evidence, never progress or
                # silently rebind to newer evidence. New cases need current input.
                previous=db.execute('SELECT * FROM price_support_revisions WHERE case_id=? AND revision=?',
                                    (header['id'],latest)).fetchone() if header else None
                if (clean['state']!='ON_HOLD' or not previous or previous['project_revision_id']!=project_revision_id
                        or previous['project_sha256']!=project_sha256):
                    raise EnquiryConflict("Project/evidence hash changed. Reload and inspect the exact handover.")
                handoff=json.loads(previous['payload_json']).get(HANDOFF_KEY)
            if (project["stale"] or project['delivery_handoff']['technical_hold']) and clean["state"]!="ON_HOLD":
                raise EnquiryConflict("Stale project or held technical evidence permits an ON_HOLD incident record only. Review current scope and handover before reporting progress.")
            clean[HANDOFF_KEY]=handoff
            now=_now();case_id=header["id"] if header else db.execute("INSERT INTO price_support_cases(case_key,opportunity_id,created_at) VALUES(?,?,?)",(case_key,opportunity_id,now)).lastrowid
            cursor=db.execute("""INSERT INTO price_support_revisions(case_id,revision,project_revision_id,project_sha256,owner,request_sha256,payload_json,created_at)
                VALUES(?,?,?,?,?,?,?,?)""",(case_id,latest+1,project_revision_id,project_sha256,owner,digest,json.dumps(clean,ensure_ascii=False),now))
            self.opportunities._event(db,opportunity_id,"SUPPORT_CASE_REVISION_SAVED",owner,{"case_id":case_id,"revision":latest+1,"state":clean["state"],"note":"Local attributed support report; no external action or resolution verified."},now)
            return dict(duplicate=False,record=self._case_public(db,db.execute("SELECT * FROM price_support_revisions WHERE id=?",(cursor.lastrowid,)).fetchone()))

    def _case_rows(self,db,opportunity_id):
        return db.execute("""SELECT r.* FROM price_support_revisions r JOIN price_support_cases c ON c.id=r.case_id
            WHERE c.opportunity_id=? AND r.revision=(SELECT max(r2.revision) FROM price_support_revisions r2 WHERE r2.case_id=c.id)
            ORDER BY c.id""",(opportunity_id,)).fetchall()

    def _snapshot(self,db,opportunity_id):
        snapshot=[dict(case_id=row["case_id"],revision=row["revision"],project_revision_id=row["project_revision_id"],record_sha256=_hash(dict(row)),
                       state=json.loads(row["payload_json"])["state"],severity=json.loads(row["payload_json"])["severity"]) for row in self._case_rows(db,opportunity_id)]
        return snapshot,_hash(snapshot)

    def _review_public(self,db,row):
        result=dict(row);result.pop("request_sha256");result["review"]=json.loads(result.pop("payload_json"));result["case_snapshot"]=json.loads(result.pop("case_snapshot_json"))
        original=result['review'].pop(HANDOFF_KEY, None)
        project,binding=self._project(db,row["opportunity_id"],row["project_revision_id"])
        _snapshot,support_hash=self._snapshot(db,row["opportunity_id"])
        latest=db.execute("SELECT max(revision) FROM price_support_reviews WHERE opportunity_id=?",(row["opportunity_id"],)).fetchone()[0]
        result.update(stale=project["stale"] or binding!=row["project_sha256"] or support_hash!=row["support_sha256"] or latest!=row["revision"],
            project_scope=project["scope"],metric_values=[metric_values(item) for item in result["review"]["metrics"]],
            measured_outcomes_verified=False,renewal_executed=False,cancellation_verified=False,
            can_send=False,can_control_system=False,external_actions=0,truth_boundary=TRUTH)
        result.update(delivery_handoff=original,current_delivery_handoff=project['delivery_handoff'],
                      handoff_changed=original!=project['delivery_handoff'],legacy_binding=original is None)
        return result

    def save_review(self,opportunity_id,*,expected_revision,project_revision_id,project_sha256,support_sha256,owner,review):
        opportunity_id=_positive_int(opportunity_id,"opportunity_id");project_revision_id=_positive_int(project_revision_id,"project_revision_id");self._expected(expected_revision)
        owner=_text(owner,"owner",240,required=True)
        _sha256(project_sha256,"project_sha256");_sha256(support_sha256,"support_sha256")
        digest=_request_hash(dict(opportunity_id=opportunity_id,expected_revision=expected_revision,project_revision_id=project_revision_id,project_sha256=project_sha256,support_sha256=support_sha256,owner=owner,review=review))
        with self.store._db() as db:
            db.execute("BEGIN IMMEDIATE")
            row=db.execute("SELECT * FROM price_support_reviews WHERE opportunity_id=? AND revision=?",(opportunity_id,expected_revision+1)).fetchone()
            if row:
                if row["request_sha256"]==digest:return dict(duplicate=True,record=self._review_public(db,row))
                raise EnquiryConflict("This review revision has different content. Reload saved support.")
            latest=db.execute("SELECT max(revision) FROM price_support_reviews WHERE opportunity_id=?",(opportunity_id,)).fetchone()[0] or 0
            if latest!=expected_revision:raise EnquiryConflict("Review changed. Reload saved support.")
            project,binding=self._project(db,opportunity_id,project_revision_id);snapshot,support_hash=self._snapshot(db,opportunity_id)
            if project["stale"] or binding!=project_sha256 or support_hash!=support_sha256:
                raise EnquiryConflict("Project or incident snapshot changed. Reload before preparing the review.")
            clean=validate_review(review,project["source_data_kind"]);now=_now()
            clean[HANDOFF_KEY]=project['delivery_handoff']
            cursor=db.execute("""INSERT INTO price_support_reviews(opportunity_id,revision,project_revision_id,project_sha256,support_sha256,
                case_snapshot_json,owner,request_sha256,payload_json,created_at) VALUES(?,?,?,?,?,?,?,?,?,?)""",
                (opportunity_id,latest+1,project_revision_id,project_sha256,support_sha256,json.dumps(snapshot),owner,digest,json.dumps(clean,ensure_ascii=False),now))
            self.opportunities._event(db,opportunity_id,"SUPPORT_REVIEW_REVISION_SAVED",owner,{"review_revision":latest+1,"note":"Internal review and renewal preparation; reported metrics and external decisions remain unverified."},now)
            return dict(duplicate=False,record=self._review_public(db,db.execute("SELECT * FROM price_support_reviews WHERE id=?",(cursor.lastrowid,)).fetchone()))

    def bundle(self,opportunity_id):
        opportunity_id=_positive_int(opportunity_id,"opportunity_id")
        with self.store._db() as db:
            db.execute("BEGIN")
            if not db.execute("SELECT 1 FROM price_opportunities WHERE id=?",(opportunity_id,)).fetchone():raise EnquiryError("opportunity not found")
            project_row=db.execute("""SELECT r.id FROM price_delivery_revisions r JOIN price_delivery_projects p ON p.id=r.project_id
                WHERE p.opportunity_id=? ORDER BY r.revision DESC LIMIT 1""",(opportunity_id,)).fetchone()
            basis=None
            if project_row:
                project,binding=self._project(db,opportunity_id,project_row[0]);basis=dict(project_revision_id=project["id"],project_revision=project["revision"],project_sha256=binding,
                    stale=project["stale"],source_data_kind=project["source_data_kind"],service_kind=project["scope"]["service_kind"],manual_fallback=project["plan"]["release_rollback_plan"],support_plan=project["plan"]["support_plan"],
                    binding_version=2,delivery_handoff=project['delivery_handoff'],technical_hold=project['delivery_handoff']['technical_hold'])
            cases=[self._case_public(db,row) for row in self._case_rows(db,opportunity_id)]
            rank={"CRITICAL":0,"HIGH":1,"NORMAL":2,"CHANGE_REQUEST":3}
            cases.sort(key=lambda row:(row["case"]["state"]=="RESOLUTION_REPORTED",row["case"]["next_action_due_date"],rank[row["case"]["severity"]],row["case_id"]))
            snapshot,support_hash=self._snapshot(db,opportunity_id)
            reviews=db.execute("SELECT * FROM price_support_reviews WHERE opportunity_id=? ORDER BY revision DESC LIMIT 100",(opportunity_id,)).fetchall()
            return dict(basis=basis,cases=cases[:500],case_limit=500,case_count=len(cases),support_sha256=support_hash,latest_review=self._review_public(db,reviews[0]) if reviews else None,
                review_history=[dict(id=row["id"],revision=row["revision"],owner=row["owner"],created_at=row["created_at"]) for row in reviews],
                live_support_enabled=False,coverage_verified=False)

    def case_history(self,case_id):
        case_id=_positive_int(case_id,"case_id")
        with self.store._db() as db:
            db.execute("BEGIN")
            rows=db.execute("SELECT * FROM price_support_revisions WHERE case_id=? ORDER BY revision DESC LIMIT 100",(case_id,)).fetchall()
            if not rows:raise EnquiryError("support case not found")
            return dict(latest=self._case_public(db,rows[0]),history=[self._case_public(db,row) for row in rows])

    def review_revision(self,revision_id):
        revision_id=_positive_int(revision_id,"revision_id")
        with self.store._db() as db:
            db.execute("BEGIN");row=db.execute("SELECT * FROM price_support_reviews WHERE id=?",(revision_id,)).fetchone()
            if not row:raise EnquiryError("support review not found")
            return self._review_public(db,row)
