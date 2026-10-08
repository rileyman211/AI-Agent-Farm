# LEGACY STRATEGY REVERSION GUARD
from pathlib import Path as _ULTRON_GUARD_PATH
import json as _ULTRON_GUARD_JSON, os as _ULTRON_GUARD_OS
_ULTRON_GUARD_ROOT = _ULTRON_GUARD_PATH(r"F:\Documents\Ultron\ULTRON_CURRENT\src")
def _ultron_guard_active(path):
    try:
        data = _ULTRON_GUARD_JSON.loads(path.read_text(encoding="utf-8-sig"))
        return bool(data.get("active"))
    except Exception:
        return False
if (
    _ULTRON_GUARD_OS.environ.get("ULTRON_ALLOW_LEGACY_STRATEGY_REVERSION") != "1"
    and (
        _ultron_guard_active(_ULTRON_GUARD_ROOT / "data" / "monetization_mode.json")
        or _ultron_guard_active(_ULTRON_GUARD_ROOT / "data" / "today_cash_sprint.json")
        or (_ULTRON_GUARD_ROOT / "config" / "first_cash_bridge.json").is_file() and "CAPITAL_FLEXIBLE" in _ULTRON_GUARD_JSON.loads((_ULTRON_GUARD_ROOT / "config" / "first_cash_bridge.json").read_text(encoding="utf-8-sig")).get("mode", "")
    )
):
    raise SystemExit(
        "REFUSED: this is a legacy strategy writer and cannot run while Monetization/Today-Cash mode is active. "
        "Set ULTRON_ALLOW_LEGACY_STRATEGY_REVERSION=1 only for an intentional rollback."
    )
# END LEGACY STRATEGY REVERSION GUARD
from pathlib import Path
import json, shutil
from datetime import datetime, timezone

root = Path(r"F:\Documents\Ultron\ULTRON_CURRENT\src")
cfg = root / "config"
stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
backup = root / "backups" / f"direct_employer_yield_{stamp}"
backup.mkdir(parents=True, exist_ok=True)

targets = [
    cfg / "active_cash_offers.json",
    cfg / "buyer_scout.json",
    cfg / "workflow_packs.json",
    cfg / "workflows" / "active_cash_buyer_scout.json",
]
for p in targets:
    if p.is_file():
        shutil.copy2(p, backup / p.name)

def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name("." + path.name + ".tmp")
    text = json.dumps(data, indent=2, ensure_ascii=False) + "\n"
    tmp.write_text(text, encoding="utf-8")
    try:
        tmp.replace(path)
    except PermissionError:
        path.write_text(text, encoding="utf-8")
        try:
            tmp.unlink()
        except Exception:
            pass

# 1) Dedicated Active Cash lane for direct-employer applications.
offers_path = cfg / "active_cash_offers.json"
offers = json.loads(offers_path.read_text(encoding="utf-8-sig"))
offers["version"] = max(int(offers.get("version", 1)), 3)
new_offer = {
    "id": "direct_employer_application",
    "label": "Direct Employer Application",
    "enabled": True,
    "cash_priority": 210,
    "speed_score": 48,
    "typical_price": "employment / contract compensation",
    "workflow_pack_id": "direct_employer_application_pack",
    "cold_start_action": "Run the direct-employer ATS scout, verify a current free application path, and prepare a truthful role-specific application/proof package for human review."
}
existing = {x.get("id"): x for x in offers.get("offers", []) if isinstance(x, dict)}
existing["direct_employer_application"] = {**existing.get("direct_employer_application", {}), **new_offer}
order = ["direct_employer_application", "life_science_b2b_prospecting", "ai_microservice", "white_label_fulfillment"]
rest = [x for x in offers.get("offers", []) if x.get("id") not in order and x.get("id") != "direct_employer_application"]
offers["offers"] = [existing[x] for x in order if x in existing] + rest
write_json(offers_path, offers)

# 2) Buyer Scout imports direct ATS roles into the dedicated application lane.
scout_path = cfg / "buyer_scout.json"
scout = json.loads(scout_path.read_text(encoding="utf-8-sig"))
scout["version"] = int(scout.get("version", 8)) + 1
scout["allowed_offer_ids"] = ["direct_employer_application"]
scout["policy"] = (
    "FIRST-CASH DIRECT-EMPLOYER MODE. Prioritize current free-to-apply direct employer/ATS roles, "
    "especially life-science/healthcare and adjacent AI, automation, research/data, operations, QA/documentation roles. "
    "Every Qualified role must be opened from an employer-controlled ATS/career source and route to "
    "offer_id=direct_employer_application. Upwork/Connects, Fiverr, Etsy, paid marketplaces, pay-to-apply, "
    "deposits, subscriptions, paid training/software, and speculative company-need research remain blocked."
)
write_json(scout_path, scout)

# 3) Exact host-import schema for the scout workflow.
scout_wf_path = cfg / "workflows" / "active_cash_buyer_scout.json"
scout_wf = {
  "id": "active_cash_buyer_scout",
  "name": "First-Cash Direct Employer Scout",
  "description": "Direct ATS discovery -> physical role-page evidence -> qualification -> adversarial verification -> host-compatible application shortlist.",
  "max_revisions": 2,
  "require_approval": False,
  "stages": [
    {
      "id": "discover",
      "agent_id": "oracle",
      "label": "DIRECT EMPLOYER ROLE DISCOVERY",
      "instructions": (
        "Follow config/buyer_scout.json and mission params exactly. Prefer host-provided ats.search results, then opened/fetched employer ATS pages. "
        "Find SPECIFIC CURRENT JOB/CONTRACT/INTERNSHIP ROLE PAGES only. Do not use generic company articles, generic careers homepages, "
        "speculative B2B demand, Upwork/Fiverr/Etsy, or pay-to-apply routes. You MUST write intelligence/buyer_discovery.json with "
        "top-level {\"candidates\":[],\"search_summary\":{}}. EACH candidate must already use the host import schema: "
        "buyer_name=employer; buyer_type=\"direct_employer_role\"; offer_id=\"direct_employer_application\"; "
        "public_need_statement=exact role title plus current-opening statement; need_evidence=[source-backed current/open facts]; "
        "sources=[{url,label}]; public_contact={channel:\"ats\",reference:\"direct application\",url:direct_application_url}; "
        "proposed_deliverable=\"Role-specific application and proof package\"; why_now=current/open evidence; "
        "role_title; role_url; application_url; location; employment_type; source_opened=true. Honest zero-candidate scans are valid."
      )
    },
    {
      "id": "qualify",
      "agent_id": "vector",
      "label": "DIRECT ROLE FIT QUALIFICATION",
      "instructions": (
        "Read intelligence/buyer_discovery.json and config/buyer_scout.json. Score only specific current roles with source_opened=true and a direct free ATS application URL. "
        "Preserve every host-import field. Add component_scores using the configured caps: need_evidence 0-3, ability_to_pay 0-2, "
        "public_contact_path 0-2, offer_fit 0-2, near_term_signal 0-1. Qualified requires >=7 and a plausible application/proof-package fit "
        "without inventing Riley's credentials. Add fit_notes[] and human_only_fields[] for facts only Riley can supply. "
        "You MUST write plans/buyer_qualification.json with {\"qualified\":[],\"watchlist\":[],\"skips\":[]}."
      )
    },
    {
      "id": "verify",
      "agent_id": "oracle",
      "label": "OPEN ROLE ADVERSARIAL VERIFICATION",
      "instructions": (
        "Read plans/buyer_qualification.json and independently re-check every preliminary Qualified/Watchlist role against opened physical/web evidence. "
        "Verify exact employer, role title, current/open status, direct free application URL, location/employment type when stated, and role-page lineage. "
        "Reject stale/closed roles, generic company pages, aggregator-only links, paid routes, or anything requiring invented credentials. "
        "You MUST write intelligence/buyer_verification.json with {\"verifications\":[]}. Each verification must identify buyer_name/role_title, "
        "final_verdict, checks_attempted[], sources[], application_url, and downgrade_reason when applicable."
      )
    },
    {
      "id": "shortlist",
      "agent_id": "forge",
      "label": "APPLICATION-READY HOST HANDOFF",
      "instructions": (
        "Compile output/buyer_shortlist.json from the physical discovery, qualification and verification files only. Exact top-level "
        "{\"qualified\":[],\"watchlist\":[],\"skips\":[]}. Every non-skip row MUST use the host import schema from discovery, preserve "
        "component_scores, role_title, role_url, application_url, fit_notes, human_only_fields, and include verification={final_verdict:\"verified\","
        "checks_attempted:[...],sources:[...]}. Never invent credentials, eligibility, salary, work authorization, degree, experience, or submission. "
        "Empty verified input is valid."
      )
    },
    {
      "id": "qa",
      "agent_id": "watchdog",
      "label": "DIRECT ROLE FILE / EVIDENCE QA",
      "instructions": (
        "Inspect and explicitly name intelligence/buyer_discovery.json, plans/buyer_qualification.json, intelligence/buyer_verification.json, "
        "and output/buyer_shortlist.json. PASS only if every Qualified item is a specific current role, uses offer_id=direct_employer_application, "
        "has opened employer-controlled ATS evidence, a free direct application URL, exact source lineage, valid score arithmetic, and no invented applicant facts. "
        "PASS an honest empty scan. You MUST write qa/buyer_scout_report.md."
      ),
      "on_revise": "verify",
      "on_pass": "approval"
    },
    {"id": "ship", "agent_id": "shipper", "label": "COMMANDER-APPROVED SCOUT PACKAGE"}
  ]
}
write_json(scout_wf_path, scout_wf)

# 4) Dedicated application-production workflow.
app_wf = {
  "id": "direct_employer_application",
  "name": "Direct Employer Application Pack",
  "description": "Verify one current direct-employer role and build a truthful local application/proof package without submission.",
  "max_revisions": 2,
  "require_approval": False,
  "stages": [
    {
      "id": "verify_role",
      "agent_id": "oracle",
      "label": "ROLE PAGE VERIFICATION",
      "instructions": (
        "Use the supplied employer, role title, source URL, application URL and evidence. If host web evidence is present, treat it as primary current evidence. "
        "Do not invent requirements or applicant facts. You MUST write intelligence/role_evidence.json with employer, role_title, source_url, application_url, "
        "current_status, location, employment_type, responsibilities[], requirements[], preferred_qualifications[], evidence[], unknowns[], checked_at."
      )
    },
    {
      "id": "fit_plan",
      "agent_id": "vector",
      "label": "TRUTHFUL FIT + INPUT PLAN",
      "instructions": (
        "Read intelligence/role_evidence.json. Build a requirement-by-requirement fit plan that separates VERIFIED PROJECT EVIDENCE, USER FACT REQUIRED, UNKNOWN, "
        "and NOT CLAIMABLE. Never infer degrees, employment history, work authorization, years of experience, certifications, compensation expectations, or location. "
        "You MUST write plans/application_fit.md and plans/human_inputs.json. human_inputs.json must list only the missing user-supplied facts needed before a real application."
      )
    },
    {
      "id": "build",
      "agent_id": "forge",
      "label": "APPLICATION + PROOF PACKAGE BUILD",
      "instructions": (
        "Read intelligence/role_evidence.json, plans/application_fit.md and plans/human_inputs.json. Produce truthful drafts only. "
        "Use the supplied ULTRON project proof context only when relevant, and describe it as a local/GitHub software project without invented users, revenue, production scale, or business outcomes. "
        "You MUST write all five files: output/application_brief.md, output/resume_tailoring.md, output/cover_letter_draft.md, output/proof_project.md, "
        "output/application_checklist.md. The cover letter must clearly mark any applicant-specific fact still requiring human input instead of inventing it."
      )
    },
    {
      "id": "qa",
      "agent_id": "watchdog",
      "label": "APPLICATION TRUTH / COMPLETENESS QA",
      "instructions": (
        "Inspect intelligence/role_evidence.json, plans/application_fit.md, plans/human_inputs.json, output/application_brief.md, output/resume_tailoring.md, "
        "output/cover_letter_draft.md, output/proof_project.md and output/application_checklist.md. PASS only if the role/application URL is source-backed, "
        "all five output files physically exist, claims are traceable to role evidence or supplied project context, and applicant-only facts are clearly marked as human input. "
        "Reject invented credentials, fake outcomes, fake employment history, fake eligibility, or any claim that an application was submitted. "
        "You MUST write qa/application_report.md."
      ),
      "on_revise": "build",
      "on_pass": "approval"
    },
    {"id": "ship", "agent_id": "shipper", "label": "COMMANDER-APPROVED APPLICATION PACKAGE"}
  ]
}
write_json(cfg / "workflows" / "direct_employer_application.json", app_wf)

# 5) Workflow pack entry.
packs_path = cfg / "workflow_packs.json"
packs = json.loads(packs_path.read_text(encoding="utf-8-sig"))
packs["version"] = int(packs.get("version", 39)) + 1
entry = {
  "id": "direct_employer_application_pack",
  "label": "Direct Employer Application Pack",
  "description": "Build a truthful role-specific application, resume-tailoring, cover-letter and ULTRON proof-project package for one verified free direct-employer opening.",
  "enabled": True,
  "workflow_id": "direct_employer_application",
  "run_mode": "auto",
  "delivery_recipe_id": None,
  "token_budget": 110000,
  "stage_token_limit": 30000,
  "title_template": "Application Pack — {employer} — {role_title}",
  "brief_template": (
      "DIRECT EMPLOYER APPLICATION PREP.\nEMPLOYER: {employer}\nROLE: {role_title}\nSOURCE URL: {source_url}\n"
      "DIRECT APPLICATION URL: {application_url}\nVERIFIED SCOUT EVIDENCE:\n{evidence}\n\nPORTFOLIO / PROOF CONTEXT:\n{proof_context}\n\n"
      "Build local application drafts only. Never submit, log in, accept terms, answer legal/eligibility questions, or invent applicant facts. "
      "Treat legal name, email/phone, location, work authorization, education, employment history, years of experience, certifications, availability and compensation expectations as human-only unless explicitly supplied."
  ),
  "parameters": [
      {"name":"employer","required":True,"max_length":240},
      {"name":"role_title","required":True,"max_length":300},
      {"name":"source_url","required":True,"max_length":1000},
      {"name":"application_url","required":True,"max_length":1000},
      {"name":"evidence","required":False,"default":"Verified by Buyer Scout; see supplied source URL and application URL.","max_length":6000},
      {"name":"proof_context","required":False,"default":"ULTRON / AI Agent Farm: a local Python multi-agent orchestration project using Ollama, durable automation queues, host-owned QA gates, failure recovery, direct public research tools, and GitHub-backed source control. Use only features supported by the project; do not claim external users, revenue, scale, or production outcomes.","max_length":3000}
  ]
}
rows = [x for x in packs.get("packs", []) if isinstance(x, dict) and x.get("id") != entry["id"]]
insert_at = next((i+1 for i,x in enumerate(rows) if x.get("id") == "active_cash_buyer_scout"), len(rows))
rows.insert(insert_at, entry)
packs["packs"] = rows
write_json(packs_path, packs)

print(json.dumps({
    "ok": True,
    "backup": str(backup),
    "workflow_pack_version": packs["version"],
    "buyer_scout_version": scout["version"],
    "offer_ids": [x.get("id") for x in offers["offers"] if x.get("enabled", True)][:8],
}, indent=2))