from __future__ import annotations

import json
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
PLANNED_STRIPE_RE = re.compile(
    r"(?is)(?:"
    r"stripe[\s\S]{0,180}(?:after approval|planned|not configured|operator verification|human approval)"
    r"|(?:after approval|planned|not configured|operator verification|human approval)[\s\S]{0,180}stripe"
    r")"
)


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


def _json_objects_from_payload(payload: Dict[str, Any]) -> list[Dict[str, Any]]:
    rows: list[Dict[str, Any]] = [payload]
    strings = []
    for key in ("summary", "instructions"):
        if isinstance(payload.get(key), str):
            strings.append(payload[key])
    writes = payload.get("writes")
    if isinstance(writes, list):
        for item in writes:
            if isinstance(item, dict) and isinstance(item.get("content"), str):
                strings.append(item["content"])
    for text in strings:
        candidate = str(text or "").strip()
        if not candidate.startswith("{"):
            continue
        try:
            obj = json.loads(candidate)
        except Exception:
            continue
        if isinstance(obj, dict):
            rows.append(obj)
    return rows


def passive_research_source_candidates(payload: Dict[str, Any], host_results: list[Dict[str, Any]]) -> list[Dict[str, str]]:
    """Return unique observed candidate URLs without inventing source facts."""
    out: list[Dict[str, str]] = []
    seen: set[str] = set()

    def add(url: str, query: str = "", title: str = "", buyer: str = ""):
        url = str(url or "").strip()
        if not url.startswith(("http://", "https://")) or url in seen:
            return
        seen.add(url)
        out.append({
            "url": url,
            "query": str(query or "")[:500],
            "title": str(title or "")[:300],
            "buyer": str(buyer or "")[:200],
        })

    chosen = ""
    for obj in _json_objects_from_payload(payload):
        chosen = chosen or str(obj.get("chosen_niche") or obj.get("primary_buyer") or "")
        for key in ("discovery", "leads", "candidates", "opportunities"):
            vals = obj.get(key)
            if not isinstance(vals, list):
                continue
            for item in vals:
                if not isinstance(item, dict):
                    continue
                add(
                    item.get("source") or item.get("url") or item.get("source_url"),
                    item.get("trigger") or item.get("query") or item.get("problem") or "",
                    item.get("title") or "",
                    item.get("decision_maker") or item.get("buyer") or chosen,
                )

    # One observed result per distinct search query is a conservative fallback.
    # Prefer result titles/URLs that look commercially relevant instead of blindly
    # choosing the first generic dictionary/Wikipedia result.
    used_queries: set[str] = set()
    positive = ("template", "pricing", "price", "scorecard", "worksheet", "toolkit", "download", "marketplace", "product", "software", "vendor", "procurement")
    negative = ("wikipedia.org", "merriam-webster", "dictionary.", "definitions.net", "vocabulary.com")
    for receipt in host_results or []:
        if not isinstance(receipt, dict) or receipt.get("tool") != "web.search" or not receipt.get("ok"):
            continue
        query = str(receipt.get("query") or "")
        if query in used_queries:
            continue
        used_queries.add(query)
        ranked = []
        for idx, result in enumerate(receipt.get("results") or []):
            if not isinstance(result, dict):
                continue
            title = str(result.get("title") or "").lower()
            url = str(result.get("url") or "").lower()
            score = sum(3 for marker in positive if marker in title or marker in url)
            score -= sum(5 for marker in negative if marker in url)
            ranked.append((score, -idx, result))
        for _, _, result in sorted(ranked, reverse=True):
            before = len(out)
            add(result.get("url"), query, result.get("title"), chosen)
            if len(out) > before:
                break
    return out[:12]


def materialize_passive_research(payload: Dict[str, Any], host_results: list[Dict[str, Any]], checked_date: str) -> str | None:
    """Build a truth-labeled research file from successfully host-fetched sources only."""
    fetched = []
    seen = set()
    for row in host_results or []:
        if not isinstance(row, dict) or row.get("tool") != "web.fetch" or not row.get("ok"):
            continue
        url = str(row.get("url") or "").strip()
        if not url or url in seen:
            continue
        seen.add(url)
        fetched.append(row)
    if len(fetched) < 4:
        return None

    # Decorated fetch receipts carry the search/candidate context that selected the URL.
    sections = [
        "# Passive Niche Research",
        "",
        "HOST-NORMALIZED RESEARCH INDEX: Built only from public URLs successfully fetched by ULTRON in this mission.",
        "The host confirms page availability/content retrieval, not buyer intent, budget, conversion, or outcome claims.",
        "",
    ]
    buyers = []
    for idx, row in enumerate(fetched[:4], start=1):
        query = str(row.get("_passive_query") or "current B2B problem research").strip()
        title = str(row.get("_passive_title") or "").strip()
        buyer = str(row.get("_passive_buyer") or "").strip() or "UNKNOWN / requires semantic validation"
        buyers.append(buyer)
        excerpt = " ".join(str(row.get("content") or "").split())[:900]
        sections.extend([
            f"## Niche {idx}",
            f"Buyer/problem: {buyer} — research query: {query}",
            f"Direct source URL: {row.get('url')}",
            f"Checked: {checked_date}",
            "Source status: HOST-FETCHED public text in this mission.",
            f"Observed page title/search label: {title or 'UNKNOWN'}",
            f"Observed source excerpt: {excerpt or 'NO READABLE EXCERPT'}",
            "Commercial/buyer signal: UNKNOWN — page availability alone does not prove buying intent.",
            "Paid alternative or budget evidence: UNKNOWN.",
            "Recurring pain: UNKNOWN pending semantic review of the fetched source.",
            "Distribution access: UNKNOWN.",
            "Maintenance burden: UNKNOWN.",
            "Provisional: true.",
            "",
        ])

    chosen = ""
    for obj in _json_objects_from_payload(payload):
        chosen = chosen or str(obj.get("chosen_niche") or obj.get("primary_buyer") or "").strip()
    chosen = chosen or next((x for x in buyers if x and not x.startswith("UNKNOWN")), "UNKNOWN")
    sections.extend([
        "## Chosen Niche",
        f"Chosen niche: {chosen}",
        "Selection status: PROVISIONAL. WATCHDOG must validate evidence quality before strategy may rely on it.",
        "Unsupported quantitative outcomes, testimonials, savings, and provider-readiness claims are intentionally omitted.",
        "",
    ])
    return "\n".join(sections)


def sanitize_passive_strategy_text(text: str) -> str:
    """Remove unsupported percentage evidence while preserving clearly labeled pricing/discount assumptions."""
    out = []
    for line in str(text or '').splitlines():
        if not PERCENT_RE.search(line):
            out.append(line)
            continue
        lower = line.lower()
        if any(marker in lower for marker in ('pricing', 'price', 'discount', 'assumed', 'assumption')):
            out.append(line)
            continue
        prefix = '- ' if line.lstrip().startswith('-') else ''
        out.append(prefix + 'Quantified adoption/outcome claim omitted pending direct source verification.')
    return '\n'.join(out).strip() + ('\n' if str(text or '').endswith('\n') else '')


def _strategy_has_unsupported_percentage(text: str) -> bool:
    """Reject outcome-style percentages while allowing clearly labeled pricing assumptions/discounts."""
    lower = str(text or '').lower()
    for match in PERCENT_RE.finditer(lower):
        start = max(0, match.start() - 140)
        end = min(len(lower), match.end() + 140)
        context = lower[start:end]
        if any(marker in context for marker in ('pricing', 'price', 'discount', 'assumed', 'assumption')):
            continue
        return True
    return False


def semantic_revise_is_wrong_phase(stage_id: str, semantic: Dict[str, Any]) -> bool:
    if str(semantic.get("decision") or "").upper() != "REVISE":
        return False

    common = (
        "output/", "functional excel", "excel file", "landing page implementation",
        "stripe implementation", "stripe-integrated", "tested purchase", "fulfillment test",
        "memory_candidates", "build the product", "product files",
    )
    current_phase_markers = (
        "source", "evidence", "buyer signal", "commercial", "chosen niche",
        "recurring pain", "assumption", "unknown", "same buyer", "product 1",
        "product 2", "lead magnet", "bundle",
    )

    def wrong_only(item: str) -> bool:
        text = str(item or "").lower()
        if not text.strip():
            return True
        has_wrong = any(marker in text for marker in common)
        has_current = any(marker in text for marker in current_phase_markers)
        if has_wrong and not has_current:
            return True
        if stage_id == "scope_qa":
            if (
                "source-derived metrics" in text
                or ("quantif" in text and "metric" in text)
                or ("quantif" in text and "value proposition" in text)
            ):
                return True
            if "pricing assumption" in text and ("source-backed" in text or "justification" in text):
                return True
            if "stripe" in text and ("before approval" in text or "after approval" in text):
                return True
            if "assumption" in text and ("remain unvalidated" in text or "must be validated" in text):
                return True
        return False

    reasons = [str(x) for x in (semantic.get("reasons") or []) if str(x).strip()]
    if reasons:
        return all(wrong_only(reason) for reason in reasons)
    return wrong_only(str(semantic.get("instructions") or ""))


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

        if _strategy_has_unsupported_percentage(strategy):
            reasons.append("Strategy must not carry forward unsupported percentage/outcome claims; cite the research instead.")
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