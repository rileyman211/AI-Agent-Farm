"""Price Marketing verified-scout -> A/B/C request -> local preview + Gmail review queue.

Fail-closed. No live website visits, no Google/Gmail actions, no external sends.
A new Strong Lead yields a source-backed A/B/C BUILD REQUEST, not a fake PDF.
A completed Forge-produced spec + an actual licensed local photo unlocks the
existing deterministic PDF builder and a human-only message draft.

SCOUT:
    python tools/price_asset_handoff.py stage --shortlist <path> --crm-db <path> --out <dir>
PRODUCTION:
    python tools/price_asset_handoff.py build --request <request.json> \
      --spec <authored-spec.json> --photo <licensed-photo.jpg> --out <dir>
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from engine.scouting import ProspectFinderPolicy
BLOCKED_CRM = {"CONTACTED", "INTERESTED", "FOLLOW_UP", "CLIENT", "NOT_A_FIT"}
ACCEPTED_SECOND_PASS = {"strong lead", "strong_lead", "qualified", "keep", "pass", "confirmed"}
EMAIL_PATTERN = re.compile(r"^[^@\s<>]+@[^@\s<>]+\.[^@\s<>]+$")


def _read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def _save_json(path: Path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    temp.replace(path)


def _clean(value):
    return " ".join(str(value or "").split())


def _http_source(url: str) -> bool:
    u = urlparse(str(url or ""))
    return u.scheme in {"http", "https"} and bool(u.netloc) and not u.username


def _crm_exclusions(db_path: Path):
    if not db_path.exists():
        raise FileNotFoundError(f"CRM missing; cannot safely dedupe: {db_path}")
    con = sqlite3.connect(str(db_path))
    con.row_factory = sqlite3.Row
    try:
        columns = {x[1] for x in con.execute("PRAGMA table_info(prospects)").fetchall()}
        if not {"business_name", "city", "crm_stage", "scout_fingerprint"}.issubset(columns):
            raise ValueError("CRM lacks required dedupe columns")
        result = {}
        for row in con.execute("SELECT business_name, city, scout_fingerprint, crm_stage FROM prospects"):
            d = dict(row)
            finger = _clean(d.get("scout_fingerprint")).lower()
            if finger:
                result["fp:" + finger] = _clean(d.get("crm_stage")).upper()
            result["name:" + _clean(d.get("business_name")).lower() + "|" +
                   _clean(d.get("city")).lower()] = _clean(d.get("crm_stage")).upper()
        return result
    finally:
        con.close()


def stage_shortlist(shortlist: Path, crm_db: Path, output: Path, limit: int = 8, *, allowed_fingerprints=None):
    if limit < 0 or limit > 20:
        raise ValueError("limit must be 0..20")
    allowed = None if allowed_fingerprints is None else {str(x).strip() for x in allowed_fingerprints if str(x).strip()}
    finder = ProspectFinderPolicy(ROOT / "config" / "prospect_finder.json")
    validated = finder.validate_shortlist(_read_json(shortlist))
    if limit == 0:
        summary={"status":"PAUSED_BY_CONVERSION_BACKLOG",
                 "source_file":str(shortlist),"strong_leads":len(validated["strong_leads"]),
                 "staged":[],"skipped":[],"no_email_sent":True}
        _save_json(output/"handoff_status.json",summary)
        return summary
    crm = _crm_exclusions(crm_db)
    staged, skipped = [], []
    for p in validated["strong_leads"]:
        name = _clean(p["business_name"])
        pid = _clean(p["fingerprint"])
        verdict = _clean((p.get("second_pass") or {}).get("final_verdict")).lower().replace("_", " ")
        email = _clean((p.get("contact_information") or {}).get("email")).lower()
        email_url = _clean((p.get("contact_information") or {}).get("email_source_url"))
        sources = sorted({str(x.get("url")) for x in p.get("sources", []) if
                          isinstance(x, dict) and _http_source(str(x.get("url") or ""))})
        crm_stage = crm.get("fp:" + pid.lower(), "")
        if not crm_stage:
            crm_stage = crm.get("name:" + name.lower() + "|" +
                                _clean(p.get("city") or p.get("route_group")).lower(), "")
        reasons = []
        if allowed is not None and pid not in allowed:
            reasons.append("not selected by current outcome-informed batch plan")
        if crm_stage in BLOCKED_CRM:
            reasons.append("already contacted/client/declined CRM stage")
        if verdict not in ACCEPTED_SECOND_PASS:
            reasons.append("second pass did not explicitly approve a strong lead")
        if not sources:
            reasons.append("no verifiable public research URL")
        if not p.get("verified_marketing_gaps") or not p.get("best_first_project"):
            reasons.append("verified gap or first project missing")
        if reasons:
            skipped.append({"prospect_id":pid,"business_name":name,"reasons":reasons})
            continue
        public_email_verified = bool(EMAIL_PATTERN.fullmatch(email) and email_url in sources)
        request = {
            "version":1, "prospect_id":pid,
            "business_name":name, "location":p["location"], "city":_clean(p.get("city")),
            "category":_clean(p.get("category")), "business_status":_clean(p.get("status")),
            "verified_strengths":p.get("verified_strengths",[]),
            "verified_marketing_gaps":p.get("verified_marketing_gaps",[]),
            "first_project":_clean(p["best_first_project"]),
            "conversion_segment":_clean(p.get("conversion_segment")),
            "conversion_offer_id":_clean(p.get("conversion_offer_id")),
            "conversion_fit_evidence":_clean(p.get("conversion_fit_evidence")),
            "conversion_learning_status":_clean(p.get("conversion_learning_status")),
            "second_pass":p.get("second_pass"),
            "research_sources":sources,
            "public_contact":{
                "email":email if public_email_verified else "",
                "source_url":email_url if public_email_verified else "",
                "status":"RESEARCH_SOURCED_EMAIL_RECHECK_REQUIRED" if public_email_verified else "NEEDS_VERIFIED_PUBLIC_EMAIL"
            },
            "build_status":"NEEDS_SOURCE_BACKED_FORGE_SPEC_AND_LICENSED_PHOTO",
            "email_status":"HOLD_NO_ASSETS_NO_APPROVAL",
            "required_spec_keys":["business","photo","asset_a","asset_b","asset_c","evidence"],
            "master":"docs/PRICE_MARKETING_ASSET_MASTER_V2026_10_08.md",
        }
        path=output/"requests"/(pid+".json")
        if path.exists():
            old=_read_json(path)
            if old.get("build_status") not in ("NEEDS_SOURCE_BACKED_FORGE_SPEC_AND_LICENSED_PHOTO", None):
                skipped.append({"prospect_id":pid,"business_name":name,"reasons":["existing request may be in progress"]})
                continue
        _save_json(path,request)
        staged.append({"prospect_id":pid, "business_name":name,
                       "request_file":str(path), "email_verified":public_email_verified})
        if len(staged)>=limit:
            break
    summary={"status":("PAUSED_BY_CONVERSION_BACKLOG" if limit == 0 else "STAGED_REQUESTS_ONLY_NOT_EMAIL_READY"),
             "source_file":str(shortlist),"strong_leads":len(validated["strong_leads"]),
             "staged":staged,"skipped":skipped,"no_email_sent":True}
    _save_json(output/"handoff_status.json",summary)
    return summary


def _verify_spec(request, spec):
    if request.get("build_status") != "NEEDS_SOURCE_BACKED_FORGE_SPEC_AND_LICENSED_PHOTO":
        raise ValueError("Request not in prepared-for-Forge state")
    if request.get("prospect_id") != spec.get("prospect_id"):
        raise ValueError("Prospect identity mismatch")
    business=spec.get("business") or {}
    if _clean(business.get("name")).casefold()!=_clean(request.get("business_name")).casefold():
        raise ValueError("Business name mismatch")
    evidence=spec.get("evidence")
    if not isinstance(evidence,list) or not evidence:
        raise ValueError("Spec missing source-backed evidence")
    if not all(isinstance(s,str) and s.strip() for s in evidence):
        raise ValueError("Evidence entries must be non-empty strings")
    if not request.get("verified_marketing_gaps"):
        raise ValueError("Prospect has no researched sellable gap")
    if not (spec.get("photo") or {}).get("source_url"):
        raise ValueError("Photo provenance missing")


def build_request(request_path: Path, spec_file: Path, photo: Path, out: Path, *,
                  policy_path: Path | None = None):
    from tools.price_asset_factory import build
    request=_read_json(request_path)
    spec=_read_json(spec_file)
    _verify_spec(request,spec)
    # No user claims that the business approved the creative.
    files=build(spec_file,photo,out)
    report=_read_json(out/"qa_report.json")
    if report.get("status")!="MECHANICAL_RENDER_PASS_VISUAL_AND_OWNER_APPROVAL_REQUIRED":
        raise ValueError("PDF builder did not emit required review status")
    policy=_read_json(policy_path or ROOT/"config"/"price_marketing_online_outreach.json")
    website=str(policy.get("sender",{}).get("website") or "").strip()
    phone=str(policy.get("sender",{}).get("phone") or "").strip()
    if not _http_source(website) or not phone:
        raise ValueError("Current sender configuration incomplete")
    pc=request["public_contact"]
    to=pc["email"] if pc.get("status")=="RESEARCH_SOURCED_EMAIL_RECHECK_REQUIRED" else ""
    source=pc.get("source_url") if to else ""
    if to and not (_http_source(source) and source in request.get("research_sources",[])):
        raise ValueError("Public email provenance no longer matches research sources")
    subject=str(request["business_name"])
    body=(f"Hey, this is Riley with Price Marketing. I put together two quick concepts for "
          f"{request['business_name']} — one growth idea and one customer-facing design. "
          "Wanted to send them over and see what you thought.\n\n"
          "If you like the direction, I can go over it with you and show you what "
          f"I'd actually change or build.\n\n{website}\n\nRiley\n{phone}")
    if len(body.split())>135:
        raise ValueError("Draft exceeds 135 words")
    body_digest=hashlib.sha256((to+"\n"+subject+"\n"+body).encode("utf-8")).hexdigest()
    # Even with public email, no "ready to SEND": unapproved real business content,
    # mailing-address/compliance state, and exact-draft owner approval remain open.
    status=("DRAFT_REVIEW_ONLY_NO_SEND" if to else "HOLD_MISSING_PUBLIC_CONTACT")
    draft={
       "prospect_id":request["prospect_id"],"business_name":request["business_name"],
       "to":to,"source_url":source,"subject":subject,"body":body,
       "request_sha256":body_digest,
       "attachment_paths":[str(files["A"]),str(files["B"])],
       "asset_a_path":str(files["A"]), "asset_b_path":str(files["B"]),
       "asset_c_internal_path":str(files["C"]),
       "follow_up_number":0, "delivery_status":status,
       "gmail_draft_id":None,"external_send_approved":False,
       "visual_owner_approved":False,
       "notes":"Not yet a Gmail draft. Research sources are agent-reported, not independently fetched. Requires image/source/fact visual inspection, "
               "business concept review, correct cold-email postal-address compliance, "
               "and approval of the exact Gmail draft before any send.",
    }
    _save_json(out/"gmail_draft_review_queue.json",{"prospects":[draft]})
    result={"status":status,"prospect_id":request["prospect_id"],
            "pdfs":{k:str(v) for k,v in files.items()},
            "review_queue":str(out/"gmail_draft_review_queue.json"),
            "internal_c_excluded":True,"no_email_sent":True}
    _save_json(out/"handoff_build_status.json",result)
    return result



def run_ready_batch(requests_dir: Path, specs_dir: Path, output_dir: Path, limit: int = 8):
    """Process source-backed authored specs when they appear. Never sends Gmail."""
    if limit < 1 or limit > 20:
        raise ValueError("limit must be 1..20")
    results, holds = [], []
    files=sorted(requests_dir.glob("*.json")) if requests_dir.is_dir() else []
    for request_path in files:
        pid=request_path.stem
        spec_path=specs_dir/(pid+".json")
        if not spec_path.is_file():
            holds.append({"prospect_id":pid,"reason":"NEEDS_FORGE_AUTHORED_SOURCE_BACKED_SPEC"})
            continue
        try:
            spec=_read_json(spec_path)
            photo=Path(str((spec.get("photo") or {}).get("file_path") or ""))
            if not photo.is_absolute() or not photo.is_file():
                holds.append({"prospect_id":pid,"reason":"NEEDS_EXISTING_LICENSED_LOCAL_PHOTO"})
                continue
            folder=output_dir/pid
            if (folder/"handoff_build_status.json").exists():
                prev=_read_json(folder/"handoff_build_status.json")
                if prev.get("status") in ("DRAFT_REVIEW_ONLY_NO_SEND","HOLD_MISSING_PUBLIC_CONTACT"):
                    holds.append({"prospect_id":pid,"reason":"EXISTING_REVIEW_PACKET_NO_DUPLICATE"})
                    continue
            result=build_request(request_path,spec_path,photo,folder)
            results.append(result)
        except Exception as exc:
            holds.append({"prospect_id":pid,"reason":"QA_BLOCKED: "+str(exc)[:200]})
        if len(results)>=limit:
            break
    all_review=[]
    # Existing idempotent packets must remain visible after a subsequent hourly run;
    # do not erase yesterday's review batch merely because no new specs arrived.
    for request_path in files:
        existing = output_dir/request_path.stem/"gmail_draft_review_queue.json"
        if not existing.is_file():
            continue
        try:
            rows=_read_json(existing).get("prospects",[])
            if isinstance(rows,list):
                all_review.extend(x for x in rows if isinstance(x,dict))
        except (OSError, ValueError, TypeError):
            holds.append({"prospect_id":request_path.stem,
                          "reason":"EXISTING_REVIEW_QUEUE_UNREADABLE"})
    summary={"status":"INTERNAL_REVIEW_ONLY_NO_SEND","requests_seen":len(files),
             "built":len(results),"review_packets":len(all_review),
             "results":results,"held":holds,"no_email_sent":True}
    _save_json(output_dir/"batch_status.json",summary)
    # Never equate JSON review rows with actual Gmail draft creation or user approval.
    _save_json(output_dir/"online_outreach_review_queue.json",{"prospects":all_review,
               "status":"LOCAL_JSON_REVIEW_QUEUE_NOT_GMAIL_DRAFTS",
               "no_external_actions":True})
    return summary

def main():
    parser=argparse.ArgumentParser()
    subs=parser.add_subparsers(dest="action",required=True)
    a=subs.add_parser("stage")
    a.add_argument("--shortlist",type=Path,required=True)
    a.add_argument("--crm-db",type=Path,required=True)
    a.add_argument("--out",type=Path,required=True)
    a.add_argument("--limit",type=int,default=8)
    b=subs.add_parser("build")
    b.add_argument("--request",type=Path,required=True)
    b.add_argument("--spec",type=Path,required=True)
    b.add_argument("--photo",type=Path,required=True)
    b.add_argument("--out",type=Path,required=True)
    q=subs.add_parser("run-ready")
    q.add_argument("--requests-dir",type=Path,required=True)
    q.add_argument("--specs-dir",type=Path,required=True)
    q.add_argument("--out",type=Path,required=True)
    q.add_argument("--limit",type=int,default=8)
    args=parser.parse_args()
    try:
        if args.action=="stage":
            result=stage_shortlist(args.shortlist,args.crm_db,args.out,args.limit)
        elif args.action=="build":
            result=build_request(args.request,args.spec,args.photo,args.out)
        else:
            result=run_ready_batch(args.requests_dir,args.specs_dir,args.out,args.limit)
        print(json.dumps(result,indent=2))
    except Exception as exc:
        print(json.dumps({"ok":False,"error":str(exc),"no_email_sent":True}))
        raise SystemExit(2)

if __name__=="__main__":
    main()
