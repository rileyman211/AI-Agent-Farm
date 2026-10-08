from __future__ import annotations

import json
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
        for row in handoffs:
            email = _email(row.get("recipient"))
            if email and email not in by_recipient:
                # outreach_bridge snapshots are newest-first; preserve the latest row per recipient.
                by_recipient[email] = row

        verified_sales = direct_sales.get("sales") or []
        sales_by_email: dict[str, list[dict]] = {}
        for sale in verified_sales:
            email = _email(sale.get("customer_email"))
            if email:
                sales_by_email.setdefault(email, []).append(sale)

        rows = []
        by_offer: dict[str, dict] = {}
        by_segment: dict[str, dict] = {}
        unapproved = 0

        for raw in queue.get("prospects") or []:
            p = dict(raw)
            recipient = _email(p.get("recipient"))
            handoff = by_recipient.get(recipient) or {}
            status = str(handoff.get("status") or p.get("status") or "DRAFT_READY")
            approval = bool((handoff.get("send_approval") or {}).get("valid_for_current_draft"))
            sent = status in {"SEND_OBSERVED", "REPLY_OBSERVED"} or bool(p.get("sent_observed"))
            replied = status == "REPLY_OBSERVED"
            reply_outcome = _text(handoff.get("reply_outcome"), 40).lower()
            positive_reply = reply_outcome in {"positive", "question"}
            negative_reply = reply_outcome in {"decline", "no_fit"}

            attributed_sales = []
            for sale in sales_by_email.get(recipient, []):
                if str(sale.get("offer_id") or "") == str(p.get("selected_offer") or ""):
                    attributed_sales.append(sale)

            if not approval and not sent:
                unapproved += 1

            segment = _text(p.get("segment") or "unknown", 120)
            offer_id = _text(p.get("selected_offer") or "unknown", 120)
            baseline = self._baseline_score(p, cfg)

            item = {
                **p,
                "baseline_priority_score": baseline,
                "approval_valid": approval,
                "send_observed": sent,
                "reply_observed": replied,
                "reply_outcome": reply_outcome,
                "positive_reply": positive_reply,
                "negative_reply": negative_reply,
                "attributed_verified_sales": len(attributed_sales),
                "learning_truth": "OUTCOMES_OBSERVED" if sent else "NO_SEND_OUTCOME_YET",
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
        suppress_below = float(cfg.get("suppression_reply_rate_below") or 0.05)
        min_pos = int(cfg.get("minimum_positive_replies_for_priority_boost") or 2)
        min_sales = int(cfg.get("minimum_attributed_paid_sales_for_priority_boost") or 1)

        suppressed_segments = []
        priority_segments = []

        def finalize(bucket: dict):
            sent = int(bucket.get("sent") or 0)
            replies = int(bucket.get("replies") or 0)
            rate = (replies / sent) if sent else None
            bucket["reply_rate"] = rate
            if sent < min_rate:
                bucket["learning_state"] = "INSUFFICIENT_OUTCOME_DATA"
            else:
                bucket["learning_state"] = "OBSERVED_RATE_AVAILABLE"
            return bucket

        offer_stats = [finalize(x) for x in by_offer.values()]
        segment_stats = [finalize(x) for x in by_segment.values()]

        for b in segment_stats:
            sent = int(b.get("sent") or 0)
            rate = b.get("reply_rate")
            if sent >= min_suppress and rate is not None and rate < suppress_below and not b.get("attributed_verified_sales"):
                suppressed_segments.append(b["key"])
            if (
                int(b.get("positive_replies") or 0) >= min_pos
                or int(b.get("attributed_verified_sales") or 0) >= min_sales
            ):
                priority_segments.append(b["key"])

        cap = int(cfg.get("max_unapproved_review_backlog") or 7)
        room = max(0, cap - unapproved)
        new_cap = min(room, int(cfg.get("max_new_drafts_when_below_cap") or 3))
        batch_status = "PAUSED_REVIEW_BACKLOG" if unapproved >= cap else "ROOM_FOR_BOUNDED_TOP_UP"

        ranked = sorted(
            rows,
            key=lambda x: (
                -int(x.get("baseline_priority_score") or 0),
                x.get("business") or "",
            ),
        )

        unattributed_sales = 0
        attributed_refs = {
            str(s.get("payment_reference") or "")
            for r in rows
            for s in sales_by_email.get(_email(r.get("recipient")), [])
            if str(s.get("offer_id") or "") == str(r.get("selected_offer") or "")
        }
        for sale in verified_sales:
            ref = str(sale.get("payment_reference") or "")
            if ref and ref not in attributed_refs:
                unattributed_sales += 1

        return {
            "version": 1,
            "mode": cfg.get("mode") or "OBSERVED_OUTCOME_LEARNING_ONLY",
            "review_queue": ranked,
            "offer_stats": sorted(offer_stats, key=lambda x: x["key"]),
            "segment_stats": sorted(segment_stats, key=lambda x: x["key"]),
            "priority_segments": sorted(set(priority_segments)),
            "suppressed_segments": sorted(set(suppressed_segments)),
            "next_batch": {
                "status": batch_status,
                "unapproved_review_backlog": unapproved,
                "backlog_cap": cap,
                "max_new_drafts": new_cap,
                "reason": (
                    "Review existing unapproved drafts before generating more."
                    if batch_status == "PAUSED_REVIEW_BACKLOG"
                    else "A bounded top-up may be prepared, but sending still requires exact-draft approval."
                ),
            },
            "sales_attribution": {
                "verified_sales_observed": len(verified_sales),
                "unattributed_verified_sales": unattributed_sales,
                "rule": "Only exact supported attribution may train outreach conversion.",
            },
            "truth_boundary": (
                "Conversion learning uses observed sends/replies and exact-attributed verified payments only. "
                "No-send drafts do not create conversion evidence, and insufficient samples cannot suppress a segment."
            ),
        }
