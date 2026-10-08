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
import json, shutil, datetime
root=Path(r"F:\Documents\Ultron\ULTRON_CURRENT\src")
cfg=root/"config"
stamp=datetime.datetime.utcnow().strftime("%Y%m%dT%H%M%SZ")
backup=root/"backups"/f"life_science_cutover_{stamp}"
backup.mkdir(parents=True, exist_ok=True)
for name in ["active_cash_offers.json","buyer_scout.json","morning_launch_queue.json"]:
    shutil.copy2(cfg/name, backup/name)

offers=json.loads((cfg/"active_cash_offers.json").read_text(encoding="utf-8"))
for o in offers.get("offers",[]):
    o["enabled"]=False
    o["cash_priority"]=0
offers["policy"]="Life-science B2B prospecting is the only automatic money lane. Etsy/digital products, Price Marketing, generic Upwork/gig scouting, and other legacy lanes remain installed but disabled."
life={
 "id":"life_science_b2b_prospecting",
 "label":"Life-Science B2B Prospect Research",
 "enabled":True,
 "cash_priority":150,
 "speed_score":35,
 "typical_price":"$150-$1500+",
 "workflow_pack_id":"active_cash_microservice",
 "cold_start_action":"Find biotech, pharma, CRO, PBM, payer, specialty-pharmacy, GPO, and health-system organizations with current commercial, market-access, pricing, contracting, GTN/rebate, pharmacy/payer strategy, clinical-development, or vendor-research needs. Identify Director/VP/C-suite decision-makers from public professional evidence, build a source-backed prospect dossier, and prepare personalized outreach for human approval."
}
offers["offers"]=[life]+offers.get("offers",[])
(cfg/"active_cash_offers.json").write_text(json.dumps(offers,indent=2),encoding="utf-8")

buyer={
 "version":4,
 "policy":"Public-web life-science B2B prospecting only. No Etsy, Price Marketing, Upwork marketplace scouting, generic gig hunting, or autonomous outreach.",
 "default_query":"biotech, pharmaceutical, CRO, PBM, payer, specialty pharmacy, GPO, health system, or life-science services organizations with current signals of need for market access, pricing/contracting, commercial operations, rebate/chargeback/gross-to-net, pharmacy/payer strategy, clinical development support, vendor evaluation, or B2B research; identify public professional Director, Senior Director, VP, SVP, Head, or C-suite decision-makers and evidence-backed company triggers from recent public sources",
 "default_buyer_types":"biotech companies, pharmaceutical companies, CROs, PBMs, payers, specialty pharmacies, GPOs, health systems, life-science service providers",
 "default_quantity":30,
 "max_quantity":60,
 "allowed_offer_ids":["life_science_b2b_prospecting"],
 "scoring":{"need_evidence":3,"ability_to_pay":2,"public_contact_path":2,"offer_fit":2,"near_term_signal":1,"qualified_min":7,"watchlist_min":5},
 "rules":[
  "Every target must be a life-science, healthcare, pharma, biotech, CRO, payer/PBM, specialty-pharmacy, GPO, health-system, or directly adjacent B2B organization.",
  "Target Director/VP/C-suite or equivalent decision-makers; prioritize Market Access, Pricing/Contracting, Commercial/Market Access Operations, Rebate/Chargeback/GTN, Pharmacy/Payer Strategy, Clinical Development, Business Development, and vendor-management functions.",
  "Use only public professional evidence and public professional contact paths. Never collect private or sensitive personal data.",
  "Require at least one source-backed company trigger or need signal and at least one source supporting the person/title.",
  "Prefer current signals from the last 90 days; older evergreen role/company evidence may support identity but not urgency.",
  "Prepare research dossiers and personalized outreach drafts only; sending remains behind the human approval gate.",
  "Do not scout Etsy, digital-product marketplaces, Price Marketing local-business prospects, Upwork, Fiverr, freelancer marketplaces, or generic job boards.",
  "Do not fabricate budget, authority, email addresses, buyer intent, interviews, replies, contracts, or revenue.",
  "No draft, proposal, quote, invoice, checkout link, verbal interest, or local queue state is revenue."
 ]
}
(cfg/"buyer_scout.json").write_text(json.dumps(buyer,indent=2),encoding="utf-8")

queue={
 "version":3,
 "purpose":"Life-science cutover: legacy marketplace startup opportunities intentionally disabled. New opportunities must come from the life-science Buyer Scout or explicit operator import.",
 "refreshed_at":"2026-10-05",
 "opportunities":[],
 "truth_boundary":"No queued lead, draft, or research result is a contract or revenue.",
 "send_policy":{"life_science_outreach":{"mode":"HUMAN_APPROVAL_REQUIRED","notes":"ULTRON prepares source-backed dossiers and outreach drafts; Riley approves actual sends."}}
}
(cfg/"morning_launch_queue.json").write_text(json.dumps(queue,indent=2),encoding="utf-8")

profile={
 "version":1,
 "mode":"LIFE_SCIENCE_ONLY",
 "target_accounts":["biotech","pharma","CRO","PBM","payer","specialty pharmacy","GPO","health system","life-science services"],
 "priority_functions":["Market Access","Pricing & Contracting","Commercial Operations","Market Access Operations","Rebate/Chargeback/Gross-to-Net","Pharmacy/Payer Strategy","Clinical Development","Business Development","Vendor Management"],
 "priority_seniority":["Director","Senior Director","VP","SVP","Head","C-suite"],
 "deliverables":[
  "30-account/decision-maker prospect list with source URLs",
  "evidence-backed account dossier",
  "role and trigger verification",
  "personalized first-touch email draft",
  "follow-up draft",
  "CSV/Sheet-ready structured output"
 ],
 "exclusions":["Etsy","digital products","Price Marketing local prospecting","Upwork","Fiverr","generic freelance marketplaces"],
 "approval_gate":"Human approval is required before external outreach or commercial commitment."
}
(cfg/"life_science_prospecting.json").write_text(json.dumps(profile,indent=2),encoding="utf-8")
import runpy
runpy.run_path(str(root / 'tools' / 'upgrade_hourly_life_science_v2.py'), run_name='__main__')
print("CUTOVER_OK", backup, "hourly-v2-applied")