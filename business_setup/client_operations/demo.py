"""One-shot, offline synthetic enquiry processing. No provider/runtime imports."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path


DATASET = "SYNTHETIC_DEMO_ONLY"
FIELDS = {
    "intake_id", "business_name", "contact_name", "email", "problem",
    "requested_service", "source", "contact_permission", "sensitive_data",
}
REQUIRED_TEXT = ("intake_id", "business_name", "contact_name", "email", "problem", "source")


def _normalized(value: str) -> str:
    return " ".join(value.split()).casefold()


def _validate(raw: object) -> tuple[dict, list[str]]:
    if not isinstance(raw, dict):
        return {}, ["Each enquiry must be an object."]
    errors = []
    lead = {}
    if set(raw) - FIELDS:
        errors.append("Unsupported fields are not accepted in this synthetic demo.")
    for field in REQUIRED_TEXT:
        value = raw.get(field)
        if not isinstance(value, str) or not value.strip():
            errors.append(field + " is required and must be a nonempty string.")
            continue
        if len(value) > (1000 if field == "problem" else 240):
            errors.append(field + " exceeds the demo length limit.")
            continue
        if field != "problem" and ("\n" in value or "\r" in value):
            errors.append(field + " must be a single line.")
            continue
        lead[field] = " ".join(value.split())
    for field in ("contact_permission", "sensitive_data"):
        if not isinstance(raw.get(field), bool):
            errors.append(field + " must be explicitly true or false.")
        else:
            lead[field] = raw[field]
    service = raw.get("requested_service", "Workflow review")
    if not isinstance(service, str) or not service.strip() or len(service) > 240:
        errors.append("requested_service must be a nonempty string of at most 240 characters.")
    else:
        lead["requested_service"] = " ".join(service.split())
    email = lead.get("email", "")
    if email:
        domain = email.rsplit("@", 1)[-1].casefold()
        if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email):
            errors.append("email must have a valid demonstration address shape.")
        elif not (domain.endswith(".example") or domain in {"example.com", "example.net", "example.org"}):
            errors.append("Only reserved example email domains are accepted; do not use real customer data.")
        lead["email"] = email.casefold()
    if lead.get("source") and lead["source"] != "synthetic_demo":
        errors.append("source must be synthetic_demo.")
    return lead, errors


def process_batch(payload: object) -> dict:
    """Return deterministic review/draft artifacts without mutating the input."""
    if not isinstance(payload, dict) or payload.get("dataset") != DATASET:
        raise ValueError("Input must be labeled SYNTHETIC_DEMO_ONLY; use no real client data.")
    raw_leads = payload.get("leads")
    if not isinstance(raw_leads, list) or len(raw_leads) > 100:
        raise ValueError("leads must be a list of no more than 100 synthetic enquiries.")
    output = {
        "mode": "one_shot", "dataset": DATASET, "execution_status": "COMPLETE",
        "summary": {}, "leads": [], "duplicates": [], "rejected": [],
        "human_review_queue": [], "followup_drafts": [],
        "boundaries": [
            "Synthetic offline demonstration only; no live CRM or client system is connected.",
            "All accepted enquiries require human fit/scope review; no lead is automatically approved.",
            "Prepared text is a local draft, not a send or an approved message.",
            "No payment, agreement, paid fulfillment or client acceptance state is changed.",
            "This invocation runs once and exits; no scheduler, background process or hourly job is created.",
        ],
    }
    seen_ids = {}
    seen_contacts = {}
    for index, raw in enumerate(raw_leads):
        lead, errors = _validate(raw)
        intake_id = lead.get("intake_id", "invalid-record-" + str(index + 1))
        if errors:
            output["rejected"].append({"intake_id": intake_id, "errors": errors})
            continue
        key = _normalized(lead["business_name"]) + "|" + _normalized(lead["email"])
        duplicate_of = seen_ids.get(lead["intake_id"]) or seen_contacts.get(key)
        if duplicate_of:
            seen_ids[lead["intake_id"]] = duplicate_of
            # A duplicate can withdraw permission or flag risk. Do not let
            # deduplication silently retain an earlier, less restrictive draft.
            if not lead["contact_permission"] or lead["sensitive_data"]:
                existing = next(item for item in output["leads"] if item["lead_id"] == duplicate_of)
                existing["contact_permission"] = existing["contact_permission"] and lead["contact_permission"]
                existing["sensitive_data"] = existing["sensitive_data"] or lead["sensitive_data"]
                review = next(item for item in output["human_review_queue"] if item["lead_id"] == duplicate_of)
                review["route"] = "SENSITIVE_DATA_REVIEW" if existing["sensitive_data"] else "CONTACT_PERMISSION_REQUIRED"
                review["reasons"].append("A duplicate supplied a restrictive permission/data flag; any earlier draft was withheld.")
                review["next_action"] = "Resolve the conflicting permission/data information with a human before preparing customer-facing text."
                output["followup_drafts"] = [item for item in output["followup_drafts"] if item["lead_id"] != duplicate_of]
            output["duplicates"].append({
                "intake_id": intake_id, "duplicate_of": duplicate_of,
                "reason": "Repeated intake ID or matching normalized business and contact email.",
            })
            continue
        lead_id = "demo-lead-" + hashlib.sha256(key.encode("utf-8")).hexdigest()[:12]
        seen_ids[lead["intake_id"]] = lead_id
        seen_contacts[key] = lead_id
        lead = dict(lead, lead_id=lead_id, status="AWAITING_HUMAN_REVIEW")
        output["leads"].append(lead)
        reasons = ["Confirm the real problem, fit, decision maker, scope and next action."]
        route = "STANDARD_FIT_REVIEW"
        next_action = "Review the enquiry and local follow-up draft before any external action."
        if not lead["contact_permission"]:
            route = "CONTACT_PERMISSION_REQUIRED"
            reasons.append("Contact permission is not recorded; no outreach draft is prepared.")
            next_action = "Resolve contact permission through the appropriate human process; do not send."
        if lead["sensitive_data"]:
            route = "SENSITIVE_DATA_REVIEW"
            reasons.append("Sensitive information may be involved; review data scope and access with a human first.")
            next_action = "Review the proposed data scope and manual fallback before preparing customer-facing text."
        output["human_review_queue"].append({
            "lead_id": lead_id, "intake_id": intake_id, "owner": "Price Marketing operator",
            "route": route, "reasons": reasons, "next_action": next_action,
            "auto_approved": False,
        })
        if lead["contact_permission"] and not lead["sensitive_data"]:
            output["followup_drafts"].append({
                "lead_id": lead_id, "to": lead["email"],
                "subject": "Your workflow enquiry for " + lead["business_name"],
                "body": (
                    "Hi " + lead["contact_name"] + ",\n\n"
                    "Thanks for the enquiry about " + lead["requested_service"] + ". "
                    "You described this problem: " + lead["problem"] + "\n\n"
                    "What happens in your current process, and who would review a small pilot? "
                    "We can use that to decide whether a clearly scoped project makes sense. "
                    "Scope, timing and any fees would be agreed before work begins.\n\n"
                    "Price Marketing Co.\n\n[SYNTHETIC DEMO DRAFT — HUMAN REVIEW REQUIRED]"
                ),
                "status": "DRAFT_ONLY_REVIEW_REQUIRED", "requires_human_approval": True,
                "can_send": False,
            })
    output["summary"] = {
        "received": len(raw_leads), "accepted": len(output["leads"]),
        "duplicates": len(output["duplicates"]), "rejected": len(output["rejected"]),
        "review_items": len(output["human_review_queue"]),
        "drafts_prepared": len(output["followup_drafts"]),
        "messages_sent": 0, "payments_recorded": 0,
    }
    return output


def main(argv: list[str] | None = None) -> int:
    here = Path(__file__).resolve().parent
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["one_shot"])
    parser.add_argument("--input", type=Path, default=here / "sample-input.json")
    parser.add_argument("--output", type=Path, default=here / "demo-output.json")
    args = parser.parse_args(argv)
    try:
        payload = json.loads(args.input.read_text(encoding="utf-8-sig"))
        result = process_batch(payload)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    except (OSError, ValueError, TypeError):
        print("Demo failed: input must be readable, valid synthetic JSON and output must be writable.", file=sys.stderr)
        return 2
    print(json.dumps({"mode": "one_shot", "dataset": DATASET, "summary": result["summary"]}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
