from __future__ import annotations

import re
from typing import Any, Dict


URL_RE = re.compile(r"https?://[^\s)\]}>]+", re.I)
NICHE_HEADING_RE = re.compile(r"(?im)^#{2,4}\s*(?:niche|candidate)\s*\d+\b")
CHECKED_RE = re.compile(r"(?i)\bchecked\b[^\n]{0,40}\b20\d{2}[-/]\d{1,2}[-/]\d{1,2}\b")
PERCENT_RE = re.compile(r"\b\d+(?:\.\d+)?\s*%")
FAKE_RESULT_RE = re.compile(
    r"(?i)(xyz company|increased?\b[^\n]{0,60}\b\d+(?:\.\d+)?\s*%|"
    r"improv(?:e|ed|ement)\b[^\n]{0,60}\b\d+(?:\.\d+)?\s*%|"
    r"save(?:d|s)?\b[^\n]{0,60}\b\d+(?:\.\d+)?\s*%|"
    r"revenue\b[^\n]{0,60}\b\d+(?:\.\d+)?\s*%)"
)
READY_CLAIM_RE = re.compile(
    r"(?i)(instant download via stripe|stripe[- ]integrated landing page|"
    r"stripe is (?:configured|ready|connected)|zoom (?:link|call scheduling)|"
    r"tested purchase[- ]to[- ]delivery|live checkout is ready)"
)
CUSTOM_SERVICE_RE = re.compile(r"(?i)(consulting call|consultation|done[- ]for[- ]you service|custom service)")
PLANNED_STRIPE_RE = re.compile(r"(?is)(stripe)[\s\S]{0,180}(after approval|planned|not configured|operator verification|human approval)")


def _read(workspace, mission_id: str, rel: str) -> str:
    try:
        return workspace.read_text(mission_id, "watchdog", rel, limit=50000)
    except Exception:
        return ""


def _result(stage_id: str, reasons: list[str]) -> Dict[str, Any]:
    if reasons:
        return {
            "decision": "REVISE",
            "reasons": reasons[:12],
            "instructions": "Fix only the current passive-factory phase: " + "; ".join(reasons[:8]),
            "checks": [{"name": f"passive_{stage_id}", "ok": False}],
            "hard_failures": [f"passive_{stage_id}_host_policy"],
            "phase_host_gate": True,
        }
    return {
        "decision": "PASS",
        "reasons": [f"Host phase policy passed for {stage_id}."],
        "instructions": "",
        "checks": [{"name": f"passive_{stage_id}", "ok": True}],
        "hard_failures": [],
        "phase_host_gate": True,
    }


def evaluate_passive_phase(workspace, mission_id: str, stage_id: str) -> Dict[str, Any] | None:
    """Deterministic host QA for passive factory pre-production gates.

    These checks intentionally judge only artifacts that should exist *at the current
    phase*. They prevent semantic QA from requiring future production artifacts and
    catch common fabricated/readiness claims before the workflow can advance.
    """

    if stage_id == "research_qa":
        rel = "intelligence/passive_niche_research.md"
        text = _read(workspace, mission_id, rel)
        reasons: list[str] = []
        if not text.strip():
            reasons.append(f"Missing readable {rel}.")
            return _result(stage_id, reasons)

        urls = sorted(set(URL_RE.findall(text)))
        niche_headings = NICHE_HEADING_RE.findall(text)
        checked_dates = CHECKED_RE.findall(text)

        if len(urls) < 4:
            reasons.append("Research must include at least 4 direct opened source URLs in the research file.")
        if len(niche_headings) < 4:
            reasons.append("Research must compare at least 4 explicitly labeled niche/candidate sections.")
        if len(checked_dates) < 4:
            reasons.append("Each compared niche needs a checked date in YYYY-MM-DD form.")
        if not re.search(r"(?im)^#{2,4}\s*chosen niche\b|\bchosen niche\s*:", text):
            reasons.append("Research must explicitly identify one CHOSEN NICHE after the comparison.")
        if READY_CLAIM_RE.search(text):
            reasons.append("Research contains provider/readiness claims that belong to later approved execution, not evidence research.")
        if FAKE_RESULT_RE.search(text):
            reasons.append("Research contains an outcome/case-study style quantified claim that is not safe to treat as verified.")
        # Percentages are allowed only when the same line carries the direct source URL.
        for line in text.splitlines():
            if PERCENT_RE.search(line) and not URL_RE.search(line):
                reasons.append("Any quantified percentage claim in research must carry its direct source URL on the same line.")
                break
        return _result(stage_id, reasons)

    if stage_id == "scope_qa":
        research = _read(workspace, mission_id, "intelligence/passive_niche_research.md")
        strategy = _read(workspace, mission_id, "plans/passive_catalog_strategy.md")
        reasons = []
        if not research.strip():
            reasons.append("Missing verified niche research file.")
        if not strategy.strip():
            reasons.append("Missing readable plans/passive_catalog_strategy.md.")
            return _result(stage_id, reasons)

        lower = strategy.lower()
        required_markers = {
            "primary buyer": "Strategy must state one specific PRIMARY BUYER.",
            "product 1": "Strategy must define PRODUCT 1.",
            "product 2": "Strategy must define PRODUCT 2.",
            "lead magnet": "Strategy must define a LEAD MAGNET.",
            "bundle": "Strategy must define a BUNDLE.",
            "evidence": "Strategy must separate EVIDENCE from assumptions.",
            "assumption": "Strategy must explicitly label ASSUMPTIONS/UNKNOWN items.",
            "$0": "Strategy must include a $0-upfront first-sale path.",
        }
        for marker, message in required_markers.items():
            if marker not in lower:
                reasons.append(message)

        if PERCENT_RE.search(strategy):
            reasons.append("Strategy must not carry forward percentage/outcome claims; cite the research instead.")
        if FAKE_RESULT_RE.search(strategy):
            reasons.append("Strategy contains a fake/unsupported outcome or case-study claim.")
        if READY_CLAIM_RE.search(strategy):
            reasons.append("Strategy claims Stripe/fulfillment readiness instead of describing a planned post-approval route.")
        if "stripe" in lower and not PLANNED_STRIPE_RE.search(strategy):
            reasons.append("Stripe may appear only as a planned owned-checkout route after explicit approval/operator verification.")
        if CUSTOM_SERVICE_RE.search(strategy):
            reasons.append("Product ladder is too custom-service-heavy; keep both products reusable/digital.")
        if "same buyer" not in lower and "same primary buyer" not in lower:
            reasons.append("Strategy must explicitly state that Product 1, Product 2, lead magnet, and bundle serve the same primary buyer.")
        return _result(stage_id, reasons)

    return None