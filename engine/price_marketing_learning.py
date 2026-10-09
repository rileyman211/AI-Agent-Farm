from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict


def _load_json(path: Path, default: Any) -> Any:
    try:
        return json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except Exception:
        return default


def _email(value: Any) -> str:
    return str(value or "").strip().lower()


def _text(value: Any, limit: int = 500) -> str:
    return str(value or "").strip()[:limit]


def _ts(value: Any):
    raw = str(value or "").strip()
    if not raw:
        return None
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except Exception:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


class PriceMarketingConversionLearning:
    """Truth-bounded conversion learner for Price Marketing cold-outreach review queues."""

    def __init__(self, queue_path: Path, config_path: Path):
        self.queue_path = Path(queue_path)
        self.config_path = Path(config_path)

    def _config(self) -> dict:
        return _load_json(self.config_path, {})

    def _queue(self) -> dict:
        return _load_json(self.queue_path, {"prospects": [], "metrics": {}})

    def _baseline_score(self, prospect: dict, cfg: dict) -> int:
        weights = cfg.get("evidence_weights") or {}
        score = 0
        source_type = _text(prospect.get("evidence_source_type"), 80)
        if source_type:
            score += int(weights.get(source_type, 0) or 0)
        if _email(prospect.get("recipient")):
            score += int(weights.get("public_business_email", 0) or 0)
        if prospect.get("exact_offer_fit") is True:
            score += int(weights.get("exact_offer_fit", 0) or 0)
        if _text(prospect.get("verified_observation")):
            score += int(weights.get("specific_observation", 0) or 0)
        return score

    def snapshot(self, outreach: Dict[str, Any] | None = None, direct_sales: Dict[str, Any] | None = None) -> dict:
        cfg = self._config()
        queue = self._queue()
        outreach = outreach or {}
        direct_sales = direct_sales or {}

        handoffs = outreach.get("handoffs") or []
        by_recipient: dict[str, dict] = {}
        by_exact_draft: dict[tuple[str, str], dict] = {}
        for row in handoffs:
            email = _email(row.get("recipient"))
            draft_id = _text(row.get("gmail_draft_id"), 300)
            if email and email not in by_recipient:
                # outreach_bridge snapshots are newest-first; preserve the latest row per recipient.
                by_recipient[email] = row
            if email and draft_id and (email, draft_id) not in by_exact_draft:
                by_exact_draft[(email, draft_id)] = row

        raw_sales = direct_sales.get("sales") or []
        verified_sales = [
            sale
            for sale in raw_sales
            if _text(sale.get("cash_truth"), 80) == "SUCCESSFUL_LIVE_PAYMENT_OBSERVED"
            and _text(sale.get("payment_reference"), 1000)
        ]
        ignored_unverified_sales = len(raw_sales) - len(verified_sales)

        prospects = list(queue.get("prospects") or [])
        attribution_window_days = max(1, int(cfg.get("outreach_sale_attribution_window_days") or 14))

        def resolve_handoff(prospect: dict):
            recipient = _email(prospect.get("recipient"))
            tracked_draft_id = _text(prospect.get("gmail_draft_id"), 300)
            if tracked_draft_id:
                handoff = by_exact_draft.get((recipient, tracked_draft_id)) or {}
                match = "EXACT_DRAFT" if handoff else "NO_EXACT_DRAFT_MATCH"
            else:
                handoff = by_recipient.get(recipient) or {}
                match = "RECIPIENT_FALLBACK" if handoff else "NO_HANDOFF_MATCH"
            tracked_message_id = _text(prospect.get("gmail_message_id"), 300)
            if handoff and tracked_message_id and _text(handoff.get("gmail_message_id"), 300) and _text(handoff.get("gmail_message_id"), 300) != tracked_message_id:
                return {}, "MESSAGE_ID_MISMATCH"
            selected_offer = _text(prospect.get("selected_offer"), 120)
            handoff_offer = _text(handoff.get("offer_id"), 120)
            if handoff and selected_offer and handoff_offer and selected_offer != handoff_offer:
                return {}, "OFFER_ID_MISMATCH"
            return handoff, match

        identity_candidates: dict[str, list[int]] = {}
        for index, prospect in enumerate(prospects):
            recipient = _email(prospect.get("recipient"))
            offer_id = _text(prospect.get("selected_offer"), 120)
            if not recipient or not offer_id:
                continue
            for sale in verified_sales:
                if (
                    _email(sale.get("customer_email")) == recipient
                    and _text(sale.get("offer_id"), 120) == offer_id
                ):
                    ref = _text(sale.get("payment_reference"), 1000)
                    identity_candidates.setdefault(ref, []).append(index)

        causal_rejections = {
            "NO_SEND_TIMESTAMP": 0,
            "NO_PROVIDER_TIMESTAMP": 0,
            "UNSUPPORTED_PROVIDER_EVENT": 0,
            "PRE_SEND": 0,
            "OUTSIDE_WINDOW": 0,
            "NO_CAUSAL_CANDIDATE": 0,
        }
        attributed_sales_by_index: dict[int, list[dict]] = {}
        ambiguous_sale_refs: set[str] = set()
        identity_matched_refs: set[str] = set()

        for sale in verified_sales:
            ref = _text(sale.get("payment_reference"), 1000)
            candidates = identity_candidates.get(ref) or []
            if not candidates:
                continue
            identity_matched_refs.add(ref)

            provider_at = _ts(sale.get("provider_event_at"))
            provider_kind = _text(sale.get("provider_event_kind"), 80)
            if not provider_at:
                causal_rejections["NO_PROVIDER_TIMESTAMP"] += 1
                continue
            if provider_kind != "stripe_checkout_session_created":
                causal_rejections["UNSUPPORTED_PROVIDER_EVENT"] += 1
                continue

            causal_candidates = []
            failure_reasons = set()
            for index in candidates:
                handoff, _ = resolve_handoff(prospects[index])
                sent_at = _ts(handoff.get("sent_observed_at"))
                sent = str(handoff.get("status") or "") in {"SEND_OBSERVED", "REPLY_OBSERVED"}
                if not sent or not sent_at:
                    failure_reasons.add("NO_SEND_TIMESTAMP")
                    continue
                delta = provider_at - sent_at
                if delta.total_seconds() < 0:
                    failure_reasons.add("PRE_SEND")
                    continue
                if delta.total_seconds() > attribution_window_days * 86400:
                    failure_reasons.add("OUTSIDE_WINDOW")
                    continue
                causal_candidates.append(index)

            if len(causal_candidates) == 1:
                attributed_sales_by_index.setdefault(causal_candidates[0], []).append(sale)
            elif len(causal_candidates) > 1:
                ambiguous_sale_refs.add(ref)
            elif len(failure_reasons) == 1:
                causal_rejections[next(iter(failure_reasons))] += 1
            elif failure_reasons:
                causal_rejections["NO_CAUSAL_CANDIDATE"] += 1

        rows = []
        by_offer: dict[str, dict] = {}
        by_segment: dict[str, dict] = {}
        unapproved = 0

        for index, raw in enumerate(prospects):
            p = dict(raw)
            recipient = _email(p.get("recipient"))
            handoff, handoff_match = resolve_handoff(p)
            selected_offer = _text(p.get("selected_offer"), 120)

            status = str(handoff.get("status") or p.get("status") or "DRAFT_READY")
            approval = bool((handoff.get("send_approval") or {}).get("valid_for_current_draft"))
            sent = status in {"SEND_OBSERVED", "REPLY_OBSERVED"} or bool(p.get("sent_observed"))
            replied = status == "REPLY_OBSERVED"
            reply_outcome = _text(handoff.get("reply_outcome"), 40).lower()
            positive_reply = reply_outcome in {"positive", "question"}
            negative_reply = reply_outcome in {"decline", "no_fit"}

            attributed_sales = attributed_sales_by_index.get(index, [])

            if not approval and not sent:
                unapproved += 1

            segment = _text(p.get("segment") or "unknown", 120)
            offer_id = _text(p.get("selected_offer") or "unknown", 120)
            baseline = self._baseline_score(p, cfg)

            item = {
                **p,
                "baseline_priority_score": baseline,
                "handoff_id": int(handoff.get("id") or 0) if handoff else 0,
                "current_request_sha256": _text(handoff.get("request_sha256"), 128),
                "current_gmail_draft_id": _text(handoff.get("gmail_draft_id"), 300),
                "current_handoff_status": _text(handoff.get("status"), 80),
                "approval_valid": approval,
                "send_observed": sent,
                "reply_observed": replied,
                "reply_outcome": reply_outcome,
                "positive_reply": positive_reply,
                "negative_reply": negative_reply,
                "attributed_verified_sales": len(attributed_sales),
                "learning_truth": "OUTCOMES_OBSERVED" if sent else "NO_SEND_OUTCOME_YET",
                "handoff_match": handoff_match,
            }
            rows.append(item)

            for bucket_map, key in ((by_offer, offer_id), (by_segment, segment)):
                b = bucket_map.setdefault(
                    key,
                    {
                        "key": key,
                        "prospects": 0,
                        "approved": 0,
                        "sent": 0,
                        "replies": 0,
                        "positive_replies": 0,
                        "negative_replies": 0,
                        "attributed_verified_sales": 0,
                    },
                )
                b["prospects"] += 1
                b["approved"] += int(approval)
                b["sent"] += int(sent)
                b["replies"] += int(replied)
                b["positive_replies"] += int(positive_reply)
                b["negative_replies"] += int(negative_reply)
                b["attributed_verified_sales"] += len(attributed_sales)

        min_rate = int(cfg.get("minimum_observed_sends_for_reply_rate") or 5)
        min_suppress = int(cfg.get("minimum_observed_sends_for_segment_suppression") or 10)
        suppress_below = float(
            cfg.get("suppression_positive_reply_rate_below")
            or cfg.get("suppression_reply_rate_below")
            or 0.05
        )
        min_pos = int(cfg.get("minimum_positive_replies_for_priority_boost") or 2)
        min_sales = int(cfg.get("minimum_attributed_paid_sales_for_priority_boost") or 2)
        min_priority_sends = int(cfg.get("minimum_observed_sends_for_priority_boost") or min_rate)
        exploration_share = min(0.5, max(0.0, float(cfg.get("exploration_share") or 0.25)))
        outcome_weights = cfg.get("outcome_ranking_weights") or {}
        qualified_segment_bonus = int(outcome_weights.get("qualified_segment") or 4)
        qualified_offer_bonus = int(outcome_weights.get("qualified_offer") or 2)
        suppressed_segment_penalty = abs(int(outcome_weights.get("suppressed_segment") or -4))

        suppressed_segments = []
        priority_segments = []
        priority_offers = []

        def finalize(bucket: dict):
            sent = int(bucket.get("sent") or 0)
            replies = int(bucket.get("replies") or 0)
            positive = int(bucket.get("positive_replies") or 0)
            negative = int(bucket.get("negative_replies") or 0)
            bucket["reply_rate"] = (replies / sent) if sent else None
            bucket["positive_reply_rate"] = (positive / sent) if sent else None
            bucket["negative_reply_rate"] = (negative / sent) if sent else None
            if sent < min_rate:
                bucket["learning_state"] = "INSUFFICIENT_OUTCOME_DATA"
            else:
                bucket["learning_state"] = "OBSERVED_RATE_AVAILABLE"
            return bucket

        offer_stats = [finalize(x) for x in by_offer.values()]
        segment_stats = [finalize(x) for x in by_segment.values()]

        def qualify_priority(bucket: dict):
            sent = int(bucket.get("sent") or 0)
            has_signal = (
                int(bucket.get("positive_replies") or 0) >= min_pos
                or int(bucket.get("attributed_verified_sales") or 0) >= min_sales
            )
            bucket["priority_eligible"] = sent >= min_priority_sends and has_signal
            bucket["priority_signal_state"] = (
                "QUALIFIED_SIGNAL" if bucket["priority_eligible"]
                else ("LOW_SAMPLE_SIGNAL" if has_signal else "NO_PRIORITY_SIGNAL")
            )
            return bucket

        offer_stats = [qualify_priority(x) for x in offer_stats]
        segment_stats = [qualify_priority(x) for x in segment_stats]

        for b in segment_stats:
            sent = int(b.get("sent") or 0)
            rate = b.get("positive_reply_rate")
            if sent >= min_suppress and rate is not None and rate < suppress_below and not b.get("attributed_verified_sales"):
                suppressed_segments.append(b["key"])
            if b["priority_eligible"]:
                priority_segments.append(b["key"])

        for b in offer_stats:
            if b["priority_eligible"]:
                priority_offers.append(b["key"])

        priority_segment_set = set(priority_segments)
        priority_offer_set = set(priority_offers)
        suppressed_segment_set = set(suppressed_segments)
        for item in rows:
            segment = _text(item.get("segment") or "unknown", 120)
            offer_id = _text(item.get("selected_offer") or "unknown", 120)
            adjustment = 0
            reasons = []
            if segment in priority_segment_set:
                adjustment += qualified_segment_bonus
                reasons.append("QUALIFIED_SEGMENT")
            if offer_id in priority_offer_set:
                adjustment += qualified_offer_bonus
                reasons.append("QUALIFIED_OFFER")
            if segment in suppressed_segment_set:
                adjustment -= suppressed_segment_penalty
                reasons.append("SUPPRESSED_SEGMENT")
            item["outcome_priority_adjustment"] = adjustment
            item["adaptive_priority_score"] = int(item.get("baseline_priority_score") or 0) + adjustment
            item["ranking_lane"] = (
                "SUPPRESSED"
                if segment in suppressed_segment_set
                else ("EXPLOIT" if segment in priority_segment_set or offer_id in priority_offer_set else "EXPLORE")
            )
            item["ranking_reason"] = "+".join(reasons) if reasons else "BASELINE_EXPLORATION"

        cap = int(cfg.get("max_unapproved_review_backlog") or 7)
        room = max(0, cap - unapproved)
        new_cap = min(room, int(cfg.get("max_new_drafts_when_below_cap") or 3))
        batch_status = "PAUSED_REVIEW_BACKLOG" if unapproved >= cap else "ROOM_FOR_BOUNDED_TOP_UP"

        has_qualified_exploitation = bool(priority_segment_set or priority_offer_set)
        if new_cap <= 0:
            exploit_slots = 0
            exploration_slots = 0
        elif not has_qualified_exploitation:
            exploit_slots = 0
            exploration_slots = new_cap
        else:
            exploration_slots = max(1, int(round(new_cap * exploration_share))) if exploration_share > 0 else 0
            exploration_slots = min(new_cap, exploration_slots)
            exploit_slots = new_cap - exploration_slots

        ranked = sorted(
            rows,
            key=lambda x: (
                1 if x.get("ranking_lane") == "SUPPRESSED" else 0,
                -int(x.get("adaptive_priority_score") or 0),
                -int(x.get("baseline_priority_score") or 0),
                x.get("business") or "",
            ),
        )

        review_cfg = cfg.get("review_compression") or {}
        active_review_limit = max(1, min(7, int(review_cfg.get("active_review_limit") or 3)))
        active_review = []
        deferred_review = []
        hold_verify = []
        for item in ranked:
            if item.get("send_observed") or item.get("approval_valid"):
                item["review_lane"] = "ALREADY_ACTIONED"
                continue
            exact_ready = (
                item.get("handoff_match") == "EXACT_DRAFT"
                and item.get("current_handoff_status") == "GMAIL_DRAFT_CREATED"
                and bool(item.get("handoff_id"))
                and bool(item.get("current_request_sha256"))
                and bool(item.get("current_gmail_draft_id"))
            )
            if not exact_ready:
                item["review_lane"] = "HOLD_VERIFY"
                item["review_reason"] = "Exact current Gmail draft/handoff proof is incomplete."
                hold_verify.append(item)
                continue
            if len(active_review) < active_review_limit:
                item["review_lane"] = "ACTIVE_REVIEW"
                item["review_reason"] = "Highest current evidence/outcome-informed priority among exact unapproved drafts."
                active_review.append(item)
            else:
                item["review_lane"] = "DEFERRED_REVIEW"
                item["review_reason"] = "Overflow deferred to keep the human review set bounded; not resolved or rejected."
                deferred_review.append(item)

        exact_batch_items = [
            {
                "id": int(item.get("handoff_id") or 0),
                "gmail_draft_id": _text(item.get("current_gmail_draft_id"), 300),
                "request_sha256": _text(item.get("current_request_sha256"), 128),
                "business": _text(item.get("business"), 240),
                "recipient": _email(item.get("recipient")),
            }
            for item in active_review
        ]
        batch_request = (
            {
                "confirm": "APPROVE EXACT GMAIL DRAFT BATCH",
                "operator_note": "Explicit approval from bounded Price Marketing review packet",
                "items": exact_batch_items,
            }
            if exact_batch_items
            else None
        )

        attributed_refs = {
            _text(sale.get("payment_reference"), 1000)
            for sales in attributed_sales_by_index.values()
            for sale in sales
        }
        unattributed_sales = sum(
            1
            for sale in verified_sales
            if _text(sale.get("payment_reference"), 1000) not in attributed_refs
        )

        return {
            "version": 3,
            "mode": cfg.get("mode") or "OBSERVED_OUTCOME_LEARNING_ONLY",
            "review_queue": ranked,
            "offer_stats": sorted(offer_stats, key=lambda x: x["key"]),
            "segment_stats": sorted(segment_stats, key=lambda x: x["key"]),
            "priority_segments": sorted(priority_segment_set),
            "priority_offers": sorted(priority_offer_set),
            "suppressed_segments": sorted(suppressed_segment_set),
            "review_compression": {
                "mode": "BOUNDED_EXACT_DRAFT_REVIEW",
                "active_review_limit": active_review_limit,
                "total_unapproved": unapproved,
                "active_review_count": len(active_review),
                "deferred_review_count": len(deferred_review),
                "hold_verify_count": len(hold_verify),
                "active_review": active_review,
                "deferred_review": deferred_review,
                "hold_verify": hold_verify,
                "exact_batch_approval_request": batch_request,
                "rule": (
                    "Compression changes review order only. Deferred/hold drafts remain unapproved and "
                    "continue to count toward the true review backlog until explicitly resolved."
                ),
            },
            "adaptive_ranking": {
                "mode": "OUTCOME_INFORMED_WITH_EXPLORATION",
                "exploration_share": exploration_share,
                "qualified_segment_bonus": qualified_segment_bonus,
                "qualified_offer_bonus": qualified_offer_bonus,
                "suppressed_segment_penalty": suppressed_segment_penalty,
                "exploit_slots": exploit_slots,
                "exploration_slots": exploration_slots,
                "exploit_segments": sorted(priority_segment_set),
                "exploit_offers": sorted(priority_offer_set),
                "rule": (
                    "Only minimum-sample qualified outcome signals can boost ranking. "
                    "A fixed exploration share is reserved whenever qualified exploitation exists; "
                    "low-sample signals never receive an outcome boost."
                ),
            },
            "next_batch": {
                "status": batch_status,
                "unapproved_review_backlog": unapproved,
                "backlog_cap": cap,
                "max_new_drafts": new_cap,
                "exploit_slots": exploit_slots,
                "exploration_slots": exploration_slots,
                "reason": (
                    "Review existing unapproved drafts before generating more."
                    if batch_status == "PAUSED_REVIEW_BACKLOG"
                    else "A bounded top-up may be prepared, but sending still requires exact-draft approval."
                ),
            },
            "sales_attribution": {
                "verified_sales_observed": len(verified_sales),
                "ignored_unverified_sales": ignored_unverified_sales,
                "identity_matched_verified_sales": len(identity_matched_refs),
                "ambiguous_verified_sales": len(ambiguous_sale_refs),
                "unattributed_verified_sales": unattributed_sales,
                "causal_rejections": causal_rejections,
                "attribution_window_days": attribution_window_days,
                "rule": (
                    "Only verified live sales with exactly one supported tracked recipient + offer match, "
                    "an observed send timestamp, and a provider timestamp after that send inside the attribution window may train outreach conversion."
                ),
            },
            "truth_boundary": (
                "Conversion learning uses observed sends/replies and exact-attributed verified payments only. "
                "No-send drafts do not create conversion evidence, insufficient samples cannot suppress a segment, "
                "and low-sample signals cannot alter outcome-informed ranking."
            ),
        }
