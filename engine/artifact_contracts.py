"""Host-owned stage artifact contracts and cheap pre-WATCHDOG validation.

These contracts are phase-scoped; they never demand final output files in an
earlier research or strategy QA stage. Model assertions are not proof of writes.
"""
from __future__ import annotations

import json
from pathlib import PurePosixPath

from .service_offer_qa_preflight import inspect_service_offer

# Each entry is (producer stage, canonical workspace path).
# Keep this map aligned with the shipped workflow descriptions and quality.py.
FINAL = {
    "active_cash_buyer_scout": [
        ("discover", "intelligence/buyer_discovery.json"),
        ("qualify", "plans/buyer_qualification.json"),
        ("verify", "intelligence/buyer_verification.json"),
        ("shortlist", "output/buyer_shortlist.json"),
    ],
    "price_marketing_scout": [
        ("discover", "intelligence/candidate_research.json"),
        ("screen", "plans/prospect_screening.json"),
        ("second_pass", "intelligence/second_pass.json"),
        ("shortlist", "output/prospect_shortlist.json"),
    ],
    "content_affiliate_pilot": [
        ("research", "intelligence/content_sources.md"),
        ("strategy", "plans/content_brief.md"),
        *[("drafts", f"output/{name}.md") for name in (
            "guide", "social_post_1", "social_post_2",
            "tracking_plan", "publishing_checklist",
        )],
    ],
    "passive_income_factory": [
        ("research", "intelligence/passive_niche_research.md"),
        ("strategy", "plans/passive_catalog_strategy.md"),
        *[("production", f"output/{name}.md") for name in (
            "product_1", "product_1_quick_start", "product_1_sales_page",
            "product_2", "product_2_quick_start", "product_2_sales_page",
            "lead_magnet", "content_cluster", "fulfillment_plan", "storefront_bundle",
        )],
    ],
    "active_cash_service": [
        ("research", "intelligence/buyer_research.md"),
        ("strategy", "plans/offer.md"),
        *[("production", f"output/{name}.md") for name in (
            "proof_sample", "outreach_draft", "fulfillment_checklist",
            "delivery_manifest",
        )],
    ],
    "etsy_demand_monitor": [
        ("research", "intelligence/etsy_demand_research.md"),
        ("rank", "plans/etsy_demand_strategy.md"),
        ("rank", "plans/etsy_demand_rankings.json"),
        ("build", "output/etsy_demand_rankings.json"),
    ],
    "service_demand_monitor": [
        ("research", "intelligence/service_demand_research.md"),
        ("rank", "plans/service_demand_strategy.md"),
        ("rank", "plans/service_demand_rankings.json"),
        ("build", "output/service_demand_rankings.json"),
    ],
    "fiverr_profile_quick_services": [
        ("build", "output/first_fiverr_gig.md"),
        ("build", "output/first_etsy_listing.md"),
    ],
    "money_opportunity_scout": [
        ("production", "output/opportunity_rankings.md"),
        ("production", "output/tonight_plan.md"),
    ],
    "direct_employer_application": [
        ("verify_role", "intelligence/role_evidence.json"),
        ("fit_plan", "plans/application_fit.md"),
        ("fit_plan", "plans/human_inputs.json"),
        *[("build", f"output/{name}.md") for name in (
            "application_brief", "resume_tailoring", "cover_letter_draft",
            "proof_project", "application_checklist",
        )],
    ],
    "service_offer_factory": [
        ("route", "plans/service_offer_plan.md"),
    ],
}

# Only structural key checks. Truth, quality and provenance remain WATCHDOG/host QA.
KEYS = {
    "intelligence/buyer_discovery.json": ("candidates", "search_summary"),
    "plans/buyer_qualification.json": ("qualified", "watchlist", "skips"),
    "intelligence/buyer_verification.json": ("verifications",),
    "output/buyer_shortlist.json": ("qualified", "watchlist", "skips"),
    "output/prospect_shortlist.json": ("strong_leads", "possibilities", "skips"),
}


def _safe_path(path):
    if not isinstance(path, str) or not path or len(path) > 240:
        return False
    p = PurePosixPath(path)
    return (str(p) == path and not p.is_absolute()
            and not any(part in (".", "..") for part in p.parts)
            and all(ord(c) >= 32 and c not in '\\:<>\"|?*' for c in path)
            and p.parts[0] in ("intelligence", "plans", "output", "qa"))


def stage_files(workflow, stage):
    """Return only this review stage's expected physical files."""
    if stage.get("agent_id") != "watchdog":
        return []
    workflow_id = str(workflow.get("id") or "")
    stage_id = str(stage.get("id") or "")
    rows = list(FINAL.get(workflow_id, ()))
    if workflow_id == "passive_income_factory":
        if stage_id == "research_qa":
            rows = rows[:1]
        elif stage_id == "scope_qa":
            rows = rows[:2]
        elif stage_id != "qa":
            rows = []
    elif workflow_id == "active_cash_service":
        if stage_id == "research_qa":
            rows = rows[:1]
        elif stage_id == "scope_qa":
            rows = rows[:2]
        elif stage_id != "qa":
            rows = []
    elif stage_id != "qa":
        rows = []
    declared = stage.get("required_text_outputs") or []
    fallback_owner = stage.get("on_revise") or ""
    for path in declared:
        if _safe_path(path) and path not in {p for _, p in rows}:
            rows.append((fallback_owner, path))
    return rows


def stage_hint(workflow, stage):
    """Minimal prompt hint, derived from the same paths as preflight."""
    stage_id = str(stage.get("id") or "")
    if stage.get("agent_id") == "watchdog":
        paths = [path for _, path in stage_files(workflow, stage)]
        if paths:
            return "HOST REVIEW FILES: " + ", ".join(paths) + (
                ". Inspect these exact physical paths; do not claim to have "
                "inspected files that are absent or unreadable."
            )
    elif stage.get("agent_id") in ("oracle", "vector", "forge"):
        paths = [path for owner, path in FINAL.get(workflow.get("id"), ()) if owner == stage_id]
        if paths:
            return "HOST STAGE FILE CONTRACT: Write physical files using writes[{path,content}]: " + ", ".join(paths)
    return ""


def inspect(workspace, mission_id, workflow, stage):
    """Validate inexpensive physical requirements before model-powered review.

    Returns a non-mutating diagnostic. Never fabricates inspection coverage or
    replaces WATCHDOG semantic review. A missing/invalid earlier file is routed
    to its responsible producer, not necessarily the stage's default on_revise.
    """
    required = stage_files(workflow, stage)
    if not required:
        return {"applicable": False, "ok": True, "issues": [], "repair_stage": None}
    workflow_id = str(workflow.get('id') or '')
    inventory = {row["path"]: row for row in workspace.list_files(mission_id, include_preview=False)}
    stage_ids = [row["id"] for row in workflow["stages"]]
    issues = []
    producers = []
    for owner, path in required:
        if not _safe_path(path):
            issues.append({"path": str(path)[:240], "problem": "unsafe_contract_path"})
            continue
        row = inventory.get(path)
        if row is None:
            issues.append({"path": path, "problem": "missing"})
        elif int(row.get("size", 0) or 0) <= 0:
            issues.append({"path": path, "problem": "empty"})
        elif path.endswith(".json"):
            try:
                if int(row["size"]) > 2_000_000:
                    raise ValueError("oversized")
                data = json.loads((workspace.root(mission_id) / path).read_text(encoding="utf-8"))
                if not isinstance(data, dict) or any(key not in data for key in KEYS.get(path, ())):
                    raise ValueError("wrong_schema")
            except (OSError, UnicodeError, ValueError, TypeError):
                issues.append({"path": path, "problem": "invalid_json_or_schema"})
        if issues and issues[-1]["path"] == path and owner in stage_ids:
            producers.append(owner)
    # A present file can still be unusable as source evidence. Service-offer
    # status/provenance checks must run before WATCHDOG inference, with the same
    # producer routing as missing files. Avoid duplicate diagnostics when the
    # structural inventory already found a missing or empty contract file.
    unowned_issue = False
    if (not issues and workflow_id == 'service_offer_factory'
            and stage.get('id') == 'qa'):
        owners = {path: owner for owner, path in required}
        for detail in inspect_service_offer(workspace, mission_id, stage)['issues']:
            path, separator, problem = detail.partition(': ')
            owner = owners.get(path) if separator else None
            if owner not in stage_ids:
                unowned_issue = True
                path, problem = 'service_offer_factory/qa', detail
            else:
                producers.append(owner)
            issues.append({'path': path, 'problem': problem})
    fallback = stage.get("on_revise")
    repair_stage = (None if unowned_issue else
                    min(producers, key=stage_ids.index) if producers else fallback)
    if repair_stage not in stage_ids or (repair_stage and stage_ids.index(repair_stage) >= stage_ids.index(stage["id"])):
        repair_stage = None
    return {
        "applicable": True, "ok": not issues, "issues": issues[:24],
        "repair_stage": repair_stage,
        "required_count": len(required),
    }
