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
import json, re

root=Path(r"F:\Documents\Ultron\ULTRON_CURRENT\src")

hourly_query="Hourly life-science prospecting: find new biotech, pharma, CRO/CDMO, PBM/payer, specialty pharmacy, GPO, health-system or life-science-services accounts with public triggers from last 120 days (prioritize 60): FDA/clinical milestone, launch, licensing/partnership, funding/M&A, pricing/reimbursement/market-access change, payer/PBM/formulary/contract activity, commercial expansion, outsourcing/vendor need or relevant leadership change. Open source pages. For each promising account verify one Director/VP/C-suite decision-maker in market access, pricing/contracting, commercial ops, GTN/rebate/chargeback, payer/pharmacy strategy, clinical development, BD or vendor management plus a public professional contact path. Prefer 3-8, max 12. Exclude Etsy, Price Marketing, Upwork/Fiverr/generic job boards. Draft dossiers/outreach only; do not send."

# Buyer-scout policy.
p=root/"config"/"buyer_scout.json"
d=json.loads(p.read_text(encoding="utf-8"))
d["version"]=6
d["default_query"]=hourly_query
d["default_quantity"]=12
rules=[
    x.replace("Prefer current signals from the last 90 days; older evergreen role/company evidence may support identity but not urgency.",
              "Require a concrete company trigger from the last 120 days and prioritize the last 60; older evergreen role/company evidence may support identity but not urgency.")
    for x in d.get("rules",[])
]
extras=[
    "Search-result titles/snippets are discovery hints only; qualify a prospect from opened/fetched source content or another directly inspected public source.",
    "Research in two phases: first verify the company trigger, then verify one relevant decision-maker role and a legitimate public professional contact path.",
    "Quality beats quota: an hourly run should usually return 3-8 strong accounts and must never invent or pad to reach the maximum of 12.",
    "Treat one organization as one prospect record; repeated articles or alternate public contact paths for the same organization should update evidence rather than create duplicate prospects."
]
d["rules"]=[]
for rule in rules + extras:
    if rule not in d["rules"]:
        d["rules"].append(rule)
p.write_text(json.dumps(d,indent=2),encoding="utf-8")

# Workflow instructions.
p=root/"config"/"workflows"/"active_cash_buyer_scout.json"
wf=json.loads(p.read_text(encoding="utf-8"))
discover=next(x for x in wf["stages"] if x["id"]=="discover")
discover["instructions"]=(
"Follow config/buyer_scout.json and mission parameters exactly. This is B2B life-science prospecting, NOT freelance/job-board hunting. "
"Use a TWO-PHASE research process. PHASE A — COMPANY TRIGGER: search varied public company/industry sources including official company "
"press/investor pages, SEC/FDA/ClinicalTrials.gov when relevant, BioSpace, PR Newswire, Business Wire, trade publications, conference/company "
"announcements, and credible clinical/commercial news. Open/fetch underlying source pages; a search title/snippet alone is never sufficient evidence. "
"Require a concrete trigger from the last 120 days and prioritize the last 60: approval/clinical milestone, launch, licensing/partnership, funding/M&A, "
"market-access/reimbursement/pricing change, payer/PBM/specialty-pharmacy contract/formulary activity, commercial expansion, vendor/outsourcing need, "
"or relevant leadership change. PHASE B — DECISION MAKER: for each promising account perform targeted public research to identify one relevant "
"Director/Sr Director/VP/SVP/Head/C-suite person and verify the current role using a company leadership page, conference bio, professional profile, "
"or similarly credible public professional source. Capture only a legitimate public professional contact path; never infer private email. Prefer 3-8 "
"strong accounts and never pad the list; maximum is the mission quantity. Exclude Etsy, Price Marketing local-business targets, Upwork, Fiverr, "
"freelance marketplaces, and generic job-board leads. You MUST write intelligence/buyer_discovery.json with top-level {\"candidates\":[]}. Every "
"candidate must include buyer_name, buyer_type, offer_id=\"life_science_b2b_prospecting\", public_need_statement, need_evidence[], sources[], "
"public_contact{channel,reference,url}, proposed_deliverable, why_now, expected_value, price_range, component_scores, risks[], "
"decision_maker{name,title,role_source_url}, trigger_date when known, and trigger_summary. If none qualify, still write candidates=[] plus search_summary "
"listing exact searches, source URLs opened successfully, source failures, and why no account crossed the evidence threshold."
)
qualify=next(x for x in wf["stages"] if x["id"]=="qualify")
qualify["instructions"]=(
"Read intelligence/buyer_discovery.json and config/buyer_scout.json. Score every discovered candidate exactly using the configured caps: "
"need_evidence 0-3, ability_to_pay 0-2, public_contact_path 0-2, offer_fit 0-2, near_term_signal 0-1. Strong recent company triggers may support "
"need/near-term scores but must not be described as confirmed buying intent unless a source explicitly says so. Match only offer_id "
"life_science_b2b_prospecting. Prefer decision-makers in Market Access, Pricing & Contracting, Commercial/Market Access Operations, "
"Rebate/Chargeback/GTN, Pharmacy/Payer Strategy, Clinical Development, Business Development, Procurement/Vendor Management, or equivalent functions. "
"You MUST write plans/buyer_qualification.json with top-level {\"qualified\":[],\"watchlist\":[],\"skips\":[]}. Preserve all source URLs, "
"decision-maker evidence, score arithmetic, proposed deliverable, price range, expected value, risks, and the distinction between observed trigger and "
"inferred service fit. Do not award need_evidence or near_term_signal from a search-result title alone. Treat fetched/directly inspected trigger content "
"as stronger evidence. Do not create multiple prospects for the same organization just because multiple articles or contacts exist."
)
verify=next(x for x in wf["stages"] if x["id"]=="verify")
verify["instructions"]=(
"Read plans/buyer_qualification.json. For every preliminary Qualified candidate, independently try to disprove the prospect. Re-check organization "
"identity, decision-maker title/current role, trigger recency, source quality, whether the trigger supports the stated need, whether the public "
"professional contact path exists, whether the proposed deliverable fits life_science_b2b_prospecting, and whether any claim is speculation. Use fresh "
"public sources where possible. Do not require an explicit freelance/job listing; cold B2B prospecting may qualify from a strong documented business "
"trigger plus role/contact evidence, but label inferred service fit honestly. Re-open or independently corroborate the strongest trigger where practical. "
"If role evidence is stale, ambiguous, or only inferred from an article mention, downgrade rather than loop. You MUST write "
"intelligence/buyer_verification.json with top-level {\"verifications\":[]}. Each verification must include buyer_name, checks_attempted[], sources[], "
"role_verification, trigger_verification, contact_verification, confidence, final_verdict, and downgrade_reason when applicable."
)
p.write_text(json.dumps(wf,indent=2),encoding="utf-8")

# Workflow pack defaults + prompt.
p=root/"config"/"workflow_packs.json"
packs=json.loads(p.read_text(encoding="utf-8"))
packs["version"]=29
pack=next(x for x in packs["packs"] if x["id"]=="active_cash_buyer_scout")
pack["brief_template"]=(
"LIFE-SCIENCE B2B PROSPECT SCOUT — HOURLY QUALITY MODE.\nSEARCH MISSION: {query}\nTARGET ORGANIZATION TYPES: {buyer_types}\n"
"MAX PROSPECTS THIS RUN: {quantity}\nAUTO-PREPARE TOP VERIFIED PROSPECTS: {auto_prepare_count}\n\n"
"Research in two phases: (1) opened/source-backed company trigger, then (2) relevant Director/VP/C-suite role + public professional contact path. "
"Search-result titles alone are not evidence. Prioritize triggers from the last 60 days; allow up to 120 days when still commercially relevant. "
"Prefer 3-8 strong NEW accounts and never pad to quota. Cold B2B prospects do not need a freelance/job post, but inferred service fit must be labeled honestly. "
"Exclude Etsy, Price Marketing local prospecting, Upwork, Fiverr, freelance marketplaces, and generic job-board hunting. No external outreach, spending, "
"account changes, invoicing, charging, or commercial commitments without human approval."
)
for param in pack.get("parameters",[]):
    if param.get("name")=="query": param["default"]=hourly_query
    elif param.get("name")=="quantity": param["default"]="12"
    elif param.get("name")=="auto_prepare_count": param["default"]="6"
p.write_text(json.dumps(packs,indent=2),encoding="utf-8")

# Vacation hourly params.
p=root/"ULTRON_VACATION_MODE_WINDOWS.py"
s=p.read_text(encoding="utf-8")
start=s.index("BUYER_PARAMS = {")
end=s.index("\nMONEY_PARAMS = {", start)
replacement="BUYER_PARAMS = "+repr({
    "query":hourly_query,
    "buyer_types":"biotech, pharma, CROs, CDMOs, PBMs, payers, specialty pharmacies, GPOs, health systems, life-science service providers",
    "quantity":"12",
    "auto_prepare_count":"6",
})+"\n"
s=s[:start]+replacement+s[end+1:]
s=s.replace("up to 30 found + 15 prepared","up to 12 found + 6 prepared")
p.write_text(s,encoding="utf-8")

# Keep the one-shot cutover helper aligned if reused.
p=root/"tools"/"life_science_runtime_cutover.py"
if p.exists():
    s=p.read_text(encoding="utf-8")
    s=s.replace('"quantity": "30"','"quantity": "12"').replace('"auto_prepare_count": "15"','"auto_prepare_count": "6"')
    s=s.replace("the last 90 days","the last 120 days, prioritizing the last 60")
    s=s.replace("up to 30 found + 15 prepared","up to 12 found + 6 prepared")
    p.write_text(s,encoding="utf-8")

print("HOURLY_PROMPT_UPGRADE_OK",packs["version"],d["version"])