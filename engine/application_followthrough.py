"""Read-only, deterministic next-action planner for direct-employer applications.

Never sends, submits, schedules a third-party action, or fabricates outcomes.
All prompts are advisory outputs for the human operator to review.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

CLOSED_STATES = {"REJECTED_REPORTED", "WITHDRAWN_REPORTED"}
FOLLOW_UP_STATES = {"SUBMITTED_REPORTED", "INTERVIEW_REPORTED", "OFFER_REPORTED"}
MAX_QUEUE = 50


def _when(value: Any) -> datetime | None:
    try:
        dt = datetime.fromisoformat(str(value or "").replace("Z", "+00:00"))
        if dt.tzinfo is None:
            return None
        return dt.astimezone(timezone.utc)
    except (ValueError, TypeError, OverflowError):
        return None


def _clean(value: Any, limit: int = 180) -> str:
    return " ".join(str(value or "").split())[:limit]


def _follow_up_draft(row: dict) -> dict:
    employer = _clean(row.get("employer"), 120) or "Hiring Team"
    title = _clean(row.get("role_title"), 150) or "the position"
    return {
        "subject": f"Follow-up on {title} application",
        "message": (
            f"Hello {employer} hiring team,\n\n"
            f"I'm following up on my application for {title}. "
            "I remain interested in the opportunity and would appreciate "
            "any update on the timeline or next steps.\n\n"
            "Thank you for your consideration.\n\n"
            "[HUMAN INPUT REQUIRED: real applicant name and contact details]"
        ),
        "delivery": "DRAFT_ONLY_HUMAN_APPROVAL_REQUIRED",
        "note": (
            "Use only if an actual submission has been operator-confirmed. "
            "Review and personalize before deciding whether to send. "
            "ULTRON does not send this message."
        ),
    }


def plan_followthrough(snapshot: dict, *, now: datetime | None = None, limit: int = MAX_QUEUE) -> dict:
    """Prioritize the operator's next local actions from an existing v4 ledger.

    This does not imply that an application was submitted, even when an agent
    successfully completed a pack. Submitted/interviewed/offer states reflect
    explicit *operator-reported* events only.
    """
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    now = now.astimezone(timezone.utc)
    limit = max(1, min(MAX_QUEUE, int(limit)))
    raw_rows = list(snapshot.get("review_queue") or []) + list(snapshot.get("history") or [])
    seen: set[str] = set()
    tasks: list[dict] = []
    counts = {
        "follow_ups_due": 0,
        "reviews_needed": 0,
        "reviewed_awaiting_submission": 0,
        "roles_to_reverify": 0,
        "packs_to_finish": 0,
        "submitted_awaiting_reply": 0,
        "outcomes_recorded": 0,
    }

    for row in raw_rows:
        if not isinstance(row, dict):
            continue
        key = _clean(row.get("role_key"), 1600)
        if not key or key in seen:
            continue
        seen.add(key)
        operator_state = _clean(row.get("operator_state"), 70).upper()
        evidence = _clean(row.get("evidence_status"), 70).upper()
        pack = _clean(row.get("pack_state"), 70).upper()
        due = _when(row.get("follow_up_due_at"))
        submitted_at = _when(row.get("submission_confirmed_at"))
        last_followed = _when(row.get("last_follow_up_at"))

        if operator_state in CLOSED_STATES:
            counts["outcomes_recorded"] += 1
            continue

        base_score = max(0, min(100, float(row.get("qualification_score") or 0)))
        task: dict = {
            "role_key": key,
            "employer": _clean(row.get("employer"), 120),
            "role_title": _clean(row.get("role_title"), 180),
            "application_url": _clean(row.get("application_url"), 1600),
            "operator_state": operator_state,
            "evidence_status": evidence,
            "pack_state": pack,
            "priority_score": base_score,
        }
        if operator_state in FOLLOW_UP_STATES:
            # Never invent a submission timestamp. Only operator-confirmed
            # submission history unlocks follow-up planning.
            if not submitted_at:
                task["action"] = "VERIFY_SUBMISSION_RECORD"
                task["reason"] = "Operator-reported submitted state lacks a confirmation timestamp"
                task["tier"] = 4
            elif due and due <= now and (not last_followed or last_followed < due):
                task["action"] = "REVIEW_FOLLOW_UP_DRAFT"
                task["tier"] = 0
                task["due_at"] = due.isoformat()
                task["draft"] = _follow_up_draft(row)
                counts["follow_ups_due"] += 1
            else:
                task["action"] = "WAIT_FOR_REPLY_OR_FOLLOW_UP_DATE"
                task["tier"] = 7
                if due:
                    task["due_at"] = due.isoformat()
                elif submitted_at and now - submitted_at >= timedelta(days=7):
                    task["suggestion"] = "Consider scheduling a follow-up after reviewing the employer's stated timeline"
                counts["submitted_awaiting_reply"] += 1
        elif evidence != "RECENTLY_VERIFIED":
            task["action"] = "REVERIFY_CURRENT_ATS_ROLE"
            task["tier"] = 2
            counts["roles_to_reverify"] += 1
        elif pack != "COMPLETE":
            task["action"] = "REPAIR_OR_COMPLETE_LOCAL_APPLICATION_PACK"
            task["tier"] = 5
            counts["packs_to_finish"] += 1
        elif operator_state == "REVIEWED":
            task["action"] = "HUMAN_DECIDES_AND_SUBMITS"
            task["tier"] = 1
            counts["reviewed_awaiting_submission"] += 1
        else:
            task["action"] = "HUMAN_REVIEWS_TRUTHFUL_PACK"
            task["tier"] = 3
            counts["reviews_needed"] += 1

        tasks.append(task)

    tasks.sort(key=lambda x: (int(x["tier"]), -float(x["priority_score"]), str(x["employer"]).lower(), str(x["role_key"])))
    for task in tasks:
        task.pop("tier", None)
    next_action = tasks[0] if tasks else {
        "action": "NO_ACTIONABLE_APPLICATIONS",
        "reason": "No verified pending applications or recorded follow-ups in the local ledger.",
    }
    return {
        "version": 5,
        "generated_at": now.isoformat(),
        "summary": counts,
        "next_action": next_action,
        "tasks": tasks[:limit],
        "observed_roles": len(seen),
        "task_limit": limit,
        "truth_boundary": (
            "Everything here is a local draft, operator reminder or status. "
            "Never interpret an agent-generated package as a submitted application, "
            "an operator-reported interview as independently verified, or any state as payment. "
            "No emails, DMs, applications, attestations or payments are sent."
        ),
    }
