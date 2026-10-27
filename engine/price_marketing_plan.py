"""Read-only Price Marketing business planning, separate from execution state."""

from __future__ import annotations

import json
import math
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

from engine.price_marketing_execution import load_execution


SOURCES = [
    "config/price_marketing.json",
    "config/price_marketing_entry_ladder.json",
    "config/price_marketing_custom_launch.json",
    "config/price_marketing_cash_acquisition.json",
    "docs/PRICE_MARKETING_CURRENT_MASTER_STANDARD.md",
    "docs/PRICE_MARKETING_ASSET_MASTER_V2026_10_08.md",
    "docs/PRICE_MARKETING_ONLINE_OUTREACH.md",
    "docs/PRICE_MARKETING_BUSINESS_PLAN.md",
]


def _read_config(root: Path, relative: str) -> dict:
    try:
        value = json.loads((root / relative).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError, TypeError):
        return {}
    return value if isinstance(value, dict) else {}


def _text(value: object, fallback: str = "") -> str:
    return value.strip() if isinstance(value, str) and value.strip() else fallback


def _price(value: object) -> int | float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return value if math.isfinite(value) and value >= 0 else None


def _public_url(value: object) -> str:
    try:
        url = urlsplit(_text(value))
        if url.scheme != "https" or not url.hostname or url.username or url.password:
            return ""
        return urlunsplit((url.scheme, url.netloc, url.path, "", ""))
    except ValueError:
        return ""


def _offers(config: dict, ladder: dict, custom: dict, acquisition: dict) -> list[dict]:
    offers = []
    gate = ladder.get("readiness_gate")
    gate = gate if isinstance(gate, dict) else {}
    tiers = ladder.get("tiers")
    for tier in tiers if isinstance(tiers, list) else []:
        if not isinstance(tier, dict):
            continue
        offer_id = _text(tier.get("id"))
        if not offer_id:
            continue
        status = _text(tier.get("status"), "UNVERIFIED")
        can_promote = (
            offer_id == "restaurant_starter_29"
            and status == "LIVE_AUTODELIVERY"
            and _price(tier.get("price_usd")) == 29
            and tier.get("fulfillment_verified") is True
            and gate.get("starter_29_advertising_enabled") is True
            and gate.get("checkout_29_verified") is True
            and gate.get("starter_fulfillment_verified") is True
        )
        issue = _text(tier.get("readiness_issue"))
        if offer_id == "price_marketing_custom_149":
            issue = _text(custom.get("readiness_issue"), issue)
            custom_status = _text(custom.get("status"))
            if custom_status.startswith("DISABLED") or custom_status == "RETIRED":
                status = custom_status
                can_promote = False
        if not can_promote and not issue:
            issue = "Promotion is not enabled by the current canonical Starter readiness gates."
        offers.append({
            "id": offer_id,
            "name": _text(tier.get("name"), offer_id),
            "price_usd": _price(tier.get("price_usd")),
            "status": status,
            "can_promote": can_promote,
            "description": _text(tier.get("type"), "Configured entry product"),
            "readiness_issue": issue,
        })
    # Explicit disablement takes precedence over any stale live-offer listing.
    disabled_rows = acquisition.get("disabled_offers")
    disabled = {
        _text(row.get("offer_id")): _text(row.get("status"), "DISABLED")
        for row in (disabled_rows if isinstance(disabled_rows, list) else [])
        if isinstance(row, dict) and _text(row.get("offer_id"))
    }
    custom_status = _text(custom.get("status"))
    if custom_status.startswith("DISABLED") or custom_status == "RETIRED":
        disabled["price_marketing_custom_149"] = custom_status
    by_id = {offer["id"]: offer for offer in offers}
    live_rows = acquisition.get("live_offers")
    for live in live_rows if isinstance(live_rows, list) else []:
        if not isinstance(live, dict) or not _text(live.get("offer_id")):
            continue
        offer_id = _text(live.get("offer_id"))
        existing = by_id.get(offer_id)
        if existing:
            # Ladder readiness is stronger than a live-list entry. A price
            # conflict also holds promotion until the configs agree.
            can_promote = existing["can_promote"] and _price(live.get("price_usd")) == existing["price_usd"]
            existing["can_promote"] = can_promote
            if can_promote:
                existing["status"] = "CONFIGURED_LIVE_NOT_RECHECKED"
            elif not existing["readiness_issue"]:
                existing["readiness_issue"] = "Live-offer and ladder readiness/price must agree before promotion."
            continue
        can_promote = (
            _price(live.get("price_usd")) is not None
            and offer_id != "restaurant_starter_29"
        )
        offer = {
            "id": offer_id,
            "name": _text(live.get("label"), offer_id),
            "price_usd": _price(live.get("price_usd")),
            "status": "CONFIGURED_LIVE_NOT_RECHECKED",
            "can_promote": can_promote,
            "description": _text(live.get("match_when"), "Configured fixed-scope acquisition offer"),
            "readiness_issue": ("Starter ladder readiness is missing; hold promotion for review."
                                if offer_id == "restaurant_starter_29" else
                                "Configured as live; this plan has not rechecked checkout, intake or fulfillment today."),
        }
        if offer_id == "price_marketing_custom_149":
            custom_status = _text(custom.get("status"))
            if custom_status.startswith("DISABLED") or custom_status == "RETIRED":
                offer["status"] = custom_status
                offer["can_promote"] = False
                offer["readiness_issue"] = _text(custom.get("readiness_issue"), "Custom service intake and fulfillment require revalidation.")
        offers.append(offer)
        by_id[offer_id] = offer
    for offer_id, status in disabled.items():
        if offer_id not in by_id:
            offer = {
                "id": offer_id, "name": "Retired entry offer" if "legacy" in offer_id else offer_id,
                "price_usd": None, "status": status, "can_promote": False,
                "description": "Explicitly disabled in the canonical acquisition policy.",
                "readiness_issue": "Do not promote or use historical buying links.",
            }
            offers.append(offer)
            by_id[offer_id] = offer
        by_id[offer_id]["status"] = status
        by_id[offer_id]["can_promote"] = False
        by_id[offer_id]["readiness_issue"] = by_id[offer_id]["readiness_issue"] or "Explicitly disabled; revalidation and a canonical policy change are required."
    packages = config.get("packages")
    for package in packages if isinstance(packages, list) else []:
        if not isinstance(package, dict) or not _text(package.get("id")):
            continue
        offers.append({
            "id": _text(package.get("id")),
            "name": _text(package.get("name"), "Scoped marketing service"),
            "price_usd": _price(package.get("price")),
            "status": "CONFIGURED_SCOPE_REQUIRED",
            "can_promote": False,
            "description": _text(package.get("best_for")),
            "readiness_issue": "Recommend after a verified larger need; agree the deliverables, price and capacity before quoting.",
        })
    offers.append({
        "id": "ai_business_solution_pilot",
        "name": "AI Business Solution Pilot",
        "price_usd": None,
        "status": "PROPOSED_PILOT",
        "can_promote": False,
        "description": "Proposed expansion: improve one lead-intake, follow-up or appointment workflow with a human fallback.",
        "readiness_issue": "Validate demand, scope, data access, delivery cost, testing and support before offering a paid pilot. No AI service is asserted live.",
    })
    return offers


def _stage(stage_id: str, title: str, phase: str, owner: str, goal: str,
           inputs: list[str], tasks: list[str], outputs: list[str], gate: str,
           if_blocked: str, view: str) -> dict:
    return {
        "id": stage_id, "title": title, "phase": phase, "owner": owner,
        "goal": goal, "inputs": inputs, "tasks": tasks, "outputs": outputs,
        "gate": gate, "if_blocked": if_blocked,
        "links": [{"label": "Open " + view.title(), "view": view}],
        "status": "PLANNED",
    }


def build_price_marketing_plan(root: Path) -> dict:
    """Build a deterministic plan from allowlisted config; never operate the farm.

    Config statuses describe offers, not completed work. This function does not
    inspect sales/runtime state, write files, start jobs, schedule or use network.
    """
    root = Path(root)
    config = _read_config(root, SOURCES[0])
    ladder = _read_config(root, SOURCES[1])
    custom = _read_config(root, SOURCES[2])
    acquisition = _read_config(root, SOURCES[3])
    raw_brand = config.get("brand")
    raw_brand = raw_brand if isinstance(raw_brand, dict) else {}
    brand = {key: _text(raw_brand.get(key)) for key in ("name", "email", "phone", "market", "positioning")}
    brand["name"] = brand["name"] or "Price Marketing Co."
    offers = _offers(config, ladder, custom, acquisition)
    stages = [
        _stage("positioning", "Choose the customer and outcome", "Foundation", "Riley + planning assistant",
               "Keep the existing local-marketing business clear while defining a small AI expansion.",
               ["Configured brand, local market and offers", "Available delivery hours and budget"],
               ["Choose one initial customer segment: independent restaurants/caterers or another evidenced local niche.",
                "State the customer problem: direct orders, enquiry conversion, visibility or repeat business.",
                "Separate current marketing products from the proposed AI workflow pilot."],
               ["One customer profile", "One measurable problem", "Weekly time and spending limit"],
               "Riley can name the buyer, problem, current workaround and first deliverable.",
               "Narrow to one customer type and one recurring problem.", "map"),
        _stage("validation", "Validate demand before expanding", "Foundation", "Riley; AI organizes evidence",
               "Learn what customers will pay to improve before building a new service.",
               ["Customer profile", "Five to ten discovery conversations or documented customer requests"],
               ["Ask how enquiries, orders and follow-ups work today and record the actual bottleneck.",
                "Preserve existing strengths; unknown facts are not marketing gaps.",
                "For AI, seek a buyer willing to discuss one paid, measurable pilot."],
               ["Evidence-backed problem notes", "Baseline and demand hypothesis"],
               "Repeated customer evidence supports a specific problem and at least one suitable pilot conversation.",
               "Return to positioning; do not invent demand or build a broad AI package.", "conversion"),
        _stage("offer_scope", "Set the offer, economics and boundaries", "Foundation", "Riley approves; AI drafts",
               "Match current configured prices to a deliverable that can be fulfilled profitably.",
               ["Canonical offer catalog", "Validated problem", "Delivery cost and capacity"],
               ["Lead restaurant entry-kit promotion with the enabled $29 Starter; acquisition policy separately lists the $35 Quick Marketing Audit and $49 Same-Day Promo Pack.",
                "Keep $49 Growth and $149 Custom disabled until rebuilt/revalidated and canonical policy changes.",
                "The $49 Same-Day Promo Pack differs from the disabled $49 Growth kit; check each offer's intake and delivery before use.",
                "Use configured $450/$950/$1,650/$2,800 services only for an evidenced larger need and agreed scope.",
                "Define revisions, exclusions, acceptance, support, cancellation and payment terms; cost an AI pilot separately."],
               ["Scoped offer sheet", "Capacity and margin estimate", "Agreement draft"],
               "The exact offer is enabled where required, deliverable, priced and bounded; AI remains a proposal until validated.",
               "Reduce scope or rebuild the disabled product; never substitute an old checkout.", "revenue"),
        _stage("website", "Plan the website and test the journey", "Before first sale", "Riley approves; content assistant drafts",
               "Give each visitor a clear route to the approved product or a scoped marketing conversation.",
               ["Offer sheet", "Current website reference", "Authorized proof and business details"],
               ["Use the website outline below with one primary CTA and a separate service-enquiry path.",
                "Show only approved offers; label concept samples and omit invented testimonials/results.",
                "Test mobile reading, forms, notifications, checkout handoff and buyer delivery before publication.",
                "Describe AI solutions as a proposed pilot or discovery enquiry until ready."],
               ["Website copy and page outline", "Recorded end-to-end test checklist"],
               "A real test enquiry reaches the owner and each displayed buying path has current verified fulfillment.",
               "Fix the broken step and keep the affected CTA unpublished.", "launch"),
        _stage("marketing", "Build proof and a focused marketing plan", "Before first sale", "Riley; AI prepares drafts",
               "Make the offer understandable through credible examples and useful local content.",
               ["Verified problem", "Current asset standard", "Image permissions"],
               ["Prepare an authentic demo, a practical customer tip and a clear explanation of the Starter.",
                "Create separate A/B/C PDFs for approved prospects; A has exactly three evidence-backed moves and C stays internal.",
                "Follow the four-week plan; review every external message or publication through existing approval controls."],
               ["Proofed example", "Weekly content drafts", "Prospect-specific A/B/C set when appropriate"],
               "Claims, prices, image rights and CTA are verified; the example physically exists before mentioning it.",
               "Revise the unsupported claim or asset and publish only after its review passes.", "workspace"),
        _stage("lead_generation", "Find and research suitable prospects", "Before first sale", "Research assistant; Riley reviews",
               "Build a small evidence-backed pipeline rather than a padded contact list.",
               ["Target segment and local area", "CRM exclusions", "Current public business sources"],
               ["Verify exact business identity and one meaningful gap; second-pass strong leads.",
                "Use public professional contact paths and deduplicate against clients, declines, bounces and do-not-contact records.",
                "Prepare a manageable review batch; quality and delivery capacity determine volume.",
                "Queue day-3/day-7 follow-ups only after an observed send and suppress replies/declines as appropriate."],
               ["Sourced qualified lead list", "Draft outreach with next action and owner"],
               "Each candidate has a verified need, identity, usable contact path and no suppression conflict.",
               "Hold unknowns for research or mark unsuitable; never guess contact information.", "conversion"),
        _stage("qualification", "Qualify and run discovery", "Sale", "Riley leads; AI summarizes",
               "Choose the right offer using the buyer's process, priority and ability to implement.",
               ["Interested prospect", "Research and strengths", "Discovery questions"],
               ["Confirm decision maker, bottleneck, baseline, budget, timeline and available materials.",
                "For AI, identify systems, data access, permitted actions and where a person must take over.",
                "Choose Starter, a scoped configured service, a validated pilot or no fit."],
               ["Discovery notes", "Fit decision", "Agreed next action"],
               "The buyer confirms the problem and a feasible first project with a measurable outcome.",
               "Clarify the unknown or close as not a fit; nurture only where appropriate.", "conversion"),
        _stage("proposal_payment", "Agree scope and verify payment", "Sale", "Riley / Commander",
               "Verify a direct product order or turn a suitable opportunity into a scoped paid engagement.",
               ["Discovery notes", "Exact current price", "Agreement and payment terms"],
               ["DIY buyers may go directly from the website to accepted product terms and verified payment without a consultative proposal.",
                "Prepare a specific proposal for scoped service work; a generated scope summary is not a legal service agreement.",
                "Use the canonical approved buying path; never expose disabled or legacy checkout links.",
                "For services, record agreement and payment through the existing Commander evidence/attestation flow.",
                "Record actual received amounts separately from quote values, available balance and bank settlement."],
               ["Accepted scope/terms", "Verified payment record", "Customer next step"],
               "DIY orders require accepted product terms and verified payment; configured low-ticket services also require their intake. Consultative service fulfillment requires agreement_signed, payment_received and onboarding_complete. A form/email is not payment.",
               "Keep the opportunity pending; resolve scope, signature or payment without declaring a sale.", "commander"),
        _stage("onboarding", "Collect inputs and set expectations", "Delivery", "Riley + client; AI checks completeness",
               "Start delivery with the correct materials, access and shared definition of done.",
               ["Accepted scope", "Verified payment", "Client owner"],
               ["Collect logo, approved photos, exact offers/prices, business details and verified CTA/QR destination.",
                "For systems work, confirm client-owned accounts, minimum access and a human fallback.",
                "Agree review dates, revision allowance, response times and final acceptance; confirm all required inputs."],
               ["Complete intake", "Materials/access inventory", "Delivery schedule and baseline"],
               "Required materials and access work; responsibilities and acceptance are agreed and onboarding is recorded.",
               "Ask for the specific missing input and pause the affected delivery timeline.", "conversion"),
        _stage("build", "Produce the agreed work", "Delivery", "Delivery assistant; Riley accountable",
               "Deliver the signed scope with editable sources and a reliable handoff.",
               ["Completed onboarding", "Approved scope and source materials"],
               ["Build only the selected marketing deliverables; keep internal pitch research out of customer files.",
                "Use editable layouts, typeset text and authorized imagery; prepare separate final PDFs where required.",
                "For a validated AI pilot, build one workflow with bounded actions, logs, exception routing and rollback.",
                "Agree any scope change before extra work."],
               ["Working draft or pilot", "Editable sources", "Usage and handoff documentation"],
               "Every scoped deliverable exists and is ready for independent acceptance checks.",
               "Resolve the missing dependency or agree a scoped change; do not silently widen the project.", "workspace"),
        _stage("qa_launch", "Test, approve and deliver", "Delivery", "Riley + client acceptance",
               "Release work only when factual, visual and functional checks pass.",
               ["Finished draft/pilot", "Acceptance checklist", "Publication permissions"],
               ["For the Starter direct-purchase branch, verify actual payment and buyer-delivery access; no custom project build or consultative onboarding is required.",
                "Verify names, services, prices, sources, phone, CTA and actual QR destination.",
                "Render and inspect PDFs for legibility, clipping and image accuracy; A/B/C remain separate and C internal.",
                "Test forms, downloads and mobile flow; for AI test duplicates, invalid input, outages and human escalation.",
                "Obtain the required exact outbound approval, client acceptance, training and rollback readiness."],
               ["QA evidence", "Accepted delivery", "Handoff and support start date"],
               "Required checks actually pass; a DIY delivery event is recorded separately from a buyer download or acceptance, while scoped work needs agreed acceptance.",
               "Return failed items to build; pause the affected automation and use the human fallback.", "launch"),
        _stage("measure", "Review the first real outcomes", "Client care", "Riley; reporting assistant prepares",
               "Show what changed using observed results and a comparable baseline.",
               ["Accepted delivery", "Baseline", "Agreed observation period"],
               ["Review enquiry, direct-order, booking or workflow measures appropriate to this project.",
                "Report costs and sample size; separate observed results from estimates and attribution assumptions.",
                "Confirm the client can use the work and choose one bounded improvement."],
               ["First value review", "Client feedback", "Prioritized improvement"],
               "The client understands actual outcomes, limits, costs and the next decision.",
               "Investigate data gaps or low adoption; agree a bounded correction instead of inventing ROI.", "revenue"),
        _stage("maintain_renew", "Maintain the service and decide renewal", "Client care", "Riley; AI flags issues",
               "Keep ongoing work useful, supported and profitable without assuming recurring revenue.",
               ["Support agreement if purchased", "Outcome review", "Open issues and usage costs"],
               ["Check live forms/CTAs, client details, permissions and any integrations on the agreed schedule.",
                "Track incidents, support hours, change requests and direct costs against the contracted allowance.",
                "Hold a monthly value review for ongoing clients and agree renewal before the current term ends.",
                "Offer additional work only when a real need and delivery capacity support it."],
               ["Support log", "Monthly client update", "Explicit renewal or end decision"],
               "The next term, scope, support allowance and payment are explicit; no retainer is inferred from a one-time purchase.",
               "Escalate failures, renegotiate scope or arrange an orderly end if value/capacity is insufficient.", "automation"),
        _stage("referral_offboarding", "Earn referrals or close cleanly", "Client care", "Riley; AI drafts the handoff",
               "Turn accepted work into permission-based proof and leave client ownership clear.",
               ["Client feedback", "Verified results", "Renewal/end decision"],
               ["Ask satisfied clients for a referral or approved case study; verify every result and permission.",
                "Feed objections and delivery lessons back into the offer and marketing plan.",
                "On exit, transfer agreed files/access, export records, revoke agency access and close billing/support terms."],
               ["Approved proof or referral", "Offer improvement notes", "Offboarding receipt when applicable"],
               "Publication permission is recorded, or the client receives a complete exit handoff with ownership and billing settled.",
               "Resolve outstanding access, rights or delivery questions; keep unapproved proof private.", "workspace"),
    ]
    edges = [{"from": stages[i]["id"], "to": stages[i + 1]["id"], "label": "Gate passed", "kind": "main"}
             for i in range(len(stages) - 1)]
    edges.extend([
        {"from": "website", "to": "proposal_payment", "label": "Direct low-ticket order: skip consultative discovery", "kind": "branch"},
        {"from": "proposal_payment", "to": "qa_launch", "label": "Verified Starter purchase: automatic buyer delivery, no custom intake/build", "kind": "branch"},
        {"from": "validation", "to": "positioning", "label": "Demand unclear: narrow the problem", "kind": "loop"},
        {"from": "qualification", "to": "lead_generation", "label": "Not a fit: close or seek a better prospect", "kind": "branch"},
        {"from": "qa_launch", "to": "build", "label": "QA failed: revise and retest", "kind": "loop"},
        {"from": "measure", "to": "build", "label": "Agreed correction within scope", "kind": "branch"},
        {"from": "maintain_renew", "to": "proposal_payment", "label": "Renewal or additional agreed work", "kind": "loop"},
        {"from": "referral_offboarding", "to": "marketing", "label": "Approved proof and lessons", "kind": "loop"},
    ])
    return {
        "version": 1,
        "title": "Price Marketing business flow",
        "description": "A connected operating map from the offer and first customer through delivery, ongoing care and referrals, with verified setup files and separate gates for live customer work.",
        "business": brand,
        "assumptions": [
            "The canonical configs define the brand and offer facts; this plan does not freshly verify the public site or payment provider.",
            "The restaurant kit ladder enables only the $29 Starter when readiness gates pass. Acquisition policy also lists the $35 Quick Marketing Audit and $49 Same-Day Promo Pack; the different $49 Growth kit and $149 Custom remain disabled.",
            "Offer can_promote means configured eligibility, not fresh checkout verification, send approval or activation of a paused acquisition lane.",
            "Configured local-marketing services need a verified customer need and agreed scope; the AI Business Solution Pilot is a proposed expansion, not a live service.",
            "AI workflow examples and the four-week schedule are planning choices to validate with Riley and actual customers.",
            "All lifecycle stages are PLANNED; no sale, send, payment, delivery, deployment or renewal is inferred from this document.",
            "This view does not start agents, send messages, post content, change prices, enable offers or schedule jobs.",
        ],
        "sources": list(SOURCES),
        "offers": offers,
        "stages": stages,
        "execution": load_execution(root, [stage["id"] for stage in stages]),
        "edges": edges,
        "website": {
            "status": "PLANNED",
            "current_url": _public_url(ladder.get("website")),
            "headline": "A better website. A clearer way to work.",
            "subheadline": "Business websites and AI workflow pilots with clear enquiry capture, human review and an agreed handoff. Scope and price after review.",
            "primary_cta": "Discuss your website or AI workflow",
            "sections": [
                {"title": "Business websites", "copy": "Agree the pages, approved content, enquiry destination, acceptance, ownership and handover. The current local service pages and capture route are implemented; public release remains separate."},
                {"title": "AI workflow pilots", "copy": "Scope one useful workflow with human review, bounded data/actions, failure handling and real-model/client acceptance. No final AI price or permanent industry niche is approved."},
                {"title": "What needs attention?", "copy": "Show how a verified website, branding, local visibility or conversion gap becomes a focused project."},
                {"title": "See the work", "copy": "Use real authorized examples or clearly labeled concepts with no fabricated client results."},
                {"title": "How a project works", "copy": "Discovery, agreed scope, verified payment, complete intake, production, review and accepted delivery."},
                {"title": "Existing marketing products", "copy": "Keep configured marketing products secondary and separate from website/AI service enquiries. Recheck each product's actual checkout/intake/fulfillment before promotion; disabled products remain unavailable."},
                {"title": "Questions and contact", "copy": "Explain ownership, revisions, support, timelines, data handling and the route to request a scoped project."},
            ],
            "launch_checks": [
                "Verify the current canonical site, contact details and displayed prices before editing or publishing.",
                "Remove legacy $19 language and the disabled $49 Growth/$149 Custom buying links; distinguish the configured $49 Same-Day Promo Pack.",
                "Test enquiry submission, owner notification, accessible mobile layout and the promised next step.",
                "Test the enabled checkout-to-delivery journey; configuration alone does not prove a payment or buyer download.",
                "Confirm permissions for imagery/examples and label proposed AI work clearly.",
                "Use source tracking and a relevant privacy explanation; record actual publication/testing evidence.",
            ],
        },
        "marketing": {
            "cadence": [
                "Each workday: review incoming enquiries, client issues, suppressions and the next due action before adding new prospects.",
                "Prepare one manageable researched batch and review any outbound drafts through the existing approval flow.",
                "Each week: prepare one practical tip, one authentic example and one offer explanation; publish only after required review.",
                "Each week: review replies, fit, proposals, observed cash and delivery capacity; change one bottleneck at a time.",
                "For ongoing clients: run the agreed support checks and a monthly value review.",
            ],
            "weeks": [
                {"label": "Week 1", "goal": "Choose the first customer problem and verify the offer", "actions": ["Review canonical offer readiness and available delivery time.", "Hold 5–10 customer/problem conversations where feasible; record evidence and objections.", "Select the first marketing project and a separate AI pilot hypothesis."], "content": ["Draft a plain-language offer explanation", "List the customer's actual questions"], "gate": "One clear problem, buyer and feasible first deliverable; no unsupported AI-service promise."},
                {"label": "Week 2", "goal": "Make the website and proof ready to review", "actions": ["Prepare one authorized demo or labeled concept.", "Draft the website sections and test the enquiry path.", "Prepare a discovery script, scope template and agreement/payment checklist."], "content": ["A practical local-marketing tip", "A labeled concept walkthrough"], "gate": "Proof exists and website/contact/offer checks pass before publication."},
                {"label": "Week 3", "goal": "Build a focused, sourced pipeline", "actions": ["Research 20–30 relevant candidates across the week; retain only genuine fits.", "Create a small proofed A/B/C batch and natural, specific outreach drafts.", "Review contact identity, suppression and exact outbound content before any approved send."], "content": ["A common customer conversion mistake", "What the enabled Starter includes"], "gate": "Each lead has evidence and a next action; quality takes precedence over activity targets."},
                {"label": "Week 4", "goal": "Run discovery and start the right paid project", "actions": ["Qualify replies and send scoped proposals through the approved workflow.", "Verify actual payment and required service agreement before recording conversion.", "Complete onboarding, begin delivery when gates pass and log objections to improve the offer."], "content": ["Answers to real discovery questions", "An approved result only if evidence and permission exist"], "gate": "Start paid service work only after agreement, payment and complete onboarding; no first-sale date is guaranteed."},
            ],
            "channels": [
                "Current website: clear approved entry offer and a separate scoped-service enquiry.",
                "Personalized local outreach: verified professional contact paths, proofed assets and operator-reviewed drafts.",
                "Existing contacts and satisfied customers: permission-based introductions and referrals.",
                "Organic business content: useful tips, authorized work samples and accurate offer explanations.",
                "Paid acquisition is a later decision after conversion, fulfillment and unit economics are understood; no paid spend is scheduled here.",
            ],
        },
        "operations": {
            "checklists": [
                {"title": "Before promoting or selling", "items": ["Verify current offer enablement, price, intake and actual delivery materials.", "Keep the disabled $49 Growth, $149 Custom and retired $19 paths out of promotion; the $49 Same-Day Promo Pack has a different ID and scope.", "Confirm rights, factual claims, working CTA and capacity.", "Confirm the applicable acquisition lane and exact external action are authorized; this plan does not activate paused lanes.", "Set a next action, owner and due date for each active opportunity."]},
                {"title": "Before service fulfillment", "items": ["Record the applicable product terms or scoped agreement and actual payment via existing truth gates.", "Complete the offer-specific intake/onboarding, source permissions and minimum-access/privacy checks.", "Agree deliverables, revisions, timing, acceptance, response/support windows and cancellation terms.", "Keep quote value, cash received and bank settlement separate."]},
                {"title": "Monthly care and renewal", "items": ["Check the contracted live journeys and review incidents.", "Report observed results against the agreed baseline.", "Review support hours, tool costs and capacity.", "Agree the next term explicitly; avoid assuming a one-time purchase is recurring revenue."]},
                {"title": "Failure or exit", "items": ["Pause a failing automated action and route work to a human.", "Record the issue, owner, customer impact and correction.", "Transfer agreed files/records and client-owned access on exit.", "Revoke agency access and confirm billing/support closure."]},
            ],
            "metrics": [
                {"name": "Qualified enquiry rate", "formula": "Qualified enquiries / total enquiries in the same period; report sample size", "cadence": "Weekly"},
                {"name": "Proposal conversion", "formula": "Verified paid wins / proposals in a defined cohort; pending outcomes remain pending", "cadence": "Weekly / monthly"},
                {"name": "Observed cash", "formula": "Sum verified actual payments less recorded refunds; quotes and bank availability are separate", "cadence": "Weekly"},
                {"name": "Delivery gross margin", "formula": "(Service revenue - direct delivery labor - direct tools/contractors) / service revenue; overhead and tax separate", "cadence": "Per project / monthly"},
                {"name": "Accepted delivery on time", "formula": "Accepted deliverables completed by agreed due date / deliverables due; document approved pauses", "cadence": "Weekly"},
                {"name": "Client outcome", "formula": "Observed project metric against its comparable baseline, with period, cost and attribution limits stated", "cadence": "First review / monthly"},
                {"name": "Renewal rate", "formula": "Renewed ongoing agreements / ongoing agreements eligible for renewal; exclude one-time DIY sales", "cadence": "Monthly"},
                {"name": "Capacity", "formula": "Committed delivery and support hours / available delivery hours after a contingency reserve", "cadence": "Weekly"},
            ],
            "risks": [
                "Older Wix and outreach documents contain stale offer links or sender URLs; canonical configuration wins and this plan emits no checkout URLs. Same-price offers are identified by ID, not amount.",
                "Enabled fulfillment configuration is not evidence of a sale, customer download, acceptance or bank settlement.",
                "The AI expansion needs demand validation, bounded data access, human escalation, testing and support economics.",
                "Unverified facts or image rights block external claims; Asset C is internal only.",
                "Unbounded revisions, tool usage or support can erase margin; agree allowances and changes in advance.",
                "A roadmap does not itself create working forms, publish a website, connect agents or execute marketing.",
            ],
        },
        "next_actions": [
            {"title": "Confirm the first customer and problem", "why": "Choose the focus for the first sale and keep the AI expansion specific.", "stage_id": "positioning"},
            {"title": "Check the canonical Starter and service scope", "why": "Promote only the enabled entry offer; the disabled tiers need separate rebuild/revalidation.", "stage_id": "offer_scope"},
            {"title": "Review the website journey", "why": "The current URL is a configuration reference; test the actual enquiry and approved buying paths.", "stage_id": "website"},
            {"title": "Validate one AI pilot with customers", "why": "Agree a real problem and cost model before advertising a new AI service.", "stage_id": "validation"},
            {"title": "Prepare the first small prospect/proof batch", "why": "Use sourced needs, authorized work and reviewed drafts to open suitable conversations.", "stage_id": "lead_generation"},
        ],
    }
