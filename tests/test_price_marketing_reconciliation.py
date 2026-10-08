import json
import tempfile
import unittest
from pathlib import Path

from engine.direct_sales import DirectSaleIntakeRouter
from engine.outreach_bridge import OutreachConnectorBridge
from engine.price_marketing_reconciliation import (
    PriceMarketingReconciliation,
    PriceMarketingReconciliationError,
)


class FakeActiveCash:
    def get(self, opportunity_id):
        return {
            "id": opportunity_id,
            "name": "Example Buyer",
            "offer_id": "same_day_promo_pack_49",
            "offer_label": "Same-Day Promo Pack",
            "channel": "email",
            "contact_reference": "buyer@example.com",
        }


class FakeCashCloser:
    def __init__(self):
        self.status = "READY_FOR_REVIEW"
        self.sent = []
        self.replies = []

    def get(self, case_id):
        return {
            "id": case_id,
            "opportunity_id": 11,
            "status": self.status,
            "subject": "Quick idea",
            "body": "Prepared outreach body.",
            "sent_reference": "",
        }

    def report_sent(self, data):
        self.sent.append(dict(data))
        self.status = "SEND_REPORTED"
        return {"status": "SEND_REPORTED"}

    def report_reply(self, data):
        self.replies.append(dict(data))
        return {"status": "REPLY_REPORTED"}


class FakeAutomation:
    def __init__(self):
        self.jobs = []

    def enqueue(self, pack_id, params, inputs, priority=50, idempotency_key=None):
        row = {
            "id": f"job-{len(self.jobs)+1}",
            "pack_id": pack_id,
            "params": params,
            "priority": priority,
            "idempotency_key": idempotency_key,
        }
        self.jobs.append(row)
        return row


class FakeStore:
    def __init__(self):
        self.events = []

    def event(self, kind, message, **kwargs):
        self.events.append((kind, message))


class PriceMarketingReconciliationTests(unittest.TestCase):
    def make(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        root = Path(td.name)
        closer = FakeCashCloser()
        bridge = OutreachConnectorBridge(root / "outreach.sqlite3", FakeActiveCash(), closer)
        handoff = bridge.prepare({"case_id": 1})
        handoff = bridge.record_draft_created({
            "id": handoff["id"],
            "draft_id": "draft-1",
            "message_id": "draft-msg-1",
            "thread_id": "thread-1",
            "account_reference": "pricemarketing727@gmail.com",
            "confirm": "RECORD GMAIL DRAFT CREATED",
        })
        cfg = {
            "currency": "USD",
            "offers": [{
                "offer_id": "same_day_promo_pack_49",
                "label": "Same-Day Promo Pack",
                "stripe_payment_link_id": "plink_49",
                "expected_amount_cents": 4900,
                "fulfillment_pack_id": "",
                "required_intake_keys": [],
                "external_delivery_configured": True,
                "scope": "Promo pack.",
            }],
            "truth_boundary": "test",
        }
        cfg_path = root / "direct_sales.json"
        cfg_path.write_text(json.dumps(cfg), encoding="utf-8")
        direct = DirectSaleIntakeRouter(
            root / "direct_sales.sqlite3", cfg_path, FakeAutomation(), FakeStore()
        )
        reconcile = PriceMarketingReconciliation(
            root / "reconciliation.sqlite3", bridge, direct
        )
        return bridge, closer, handoff, direct, reconcile

    def send_payload(self, handoff):
        return {
            "confirm": "RECONCILE GMAIL SEND OBSERVED",
            "handoff_id": handoff["id"],
            "request_sha256": handoff["request_sha256"],
            "gmail_draft_id": handoff["gmail_draft_id"],
            "gmail_message_id": handoff["gmail_message_id"],
            "gmail_thread_id": handoff["gmail_thread_id"],
            "sent_message_id": "sent-1",
            "sent_thread_id": handoff["gmail_thread_id"],
            "observation_source": "gmail_connector",
            "provider_receipt_id": "gmail-observation:sent-1",
        }

    def test_unapproved_provider_send_is_recorded_as_truth_but_flagged_unauthorized(self):
        bridge, closer, handoff, _, reconcile = self.make()
        event = reconcile.record_gmail_send(self.send_payload(handoff))
        current = bridge.get(handoff["id"])
        self.assertEqual(event["status"], "APPLIED_UNAUTHORIZED_SEND")
        self.assertEqual(current["status"], "SEND_OBSERVED")
        self.assertTrue(current["sent_observed_at"])
        self.assertEqual(
            current["send_authorization_status"],
            "NO_RECORDED_APPROVAL_AT_OBSERVATION",
        )
        self.assertEqual(len(closer.sent), 1)

    def test_exact_approval_is_preserved_when_provider_send_is_reconciled(self):
        bridge, _, handoff, _, reconcile = self.make()
        bridge.approve_send({
            "id": handoff["id"],
            "request_sha256": handoff["request_sha256"],
            "gmail_draft_id": handoff["gmail_draft_id"],
            "confirm": "APPROVE EXACT GMAIL DRAFT SEND",
        })
        event = reconcile.record_gmail_send(self.send_payload(handoff))
        self.assertEqual(event["status"], "APPLIED_AUTHORIZED_SEND")
        self.assertEqual(
            bridge.get(handoff["id"])["send_authorization_status"],
            "APPROVED_EXACT_DRAFT",
        )

    def test_stale_draft_or_hash_cannot_be_reconciled(self):
        bridge, closer, handoff, _, reconcile = self.make()
        for patch in [
            {"gmail_draft_id": "stale-draft"},
            {"request_sha256": "stale-hash"},
            {"gmail_message_id": "stale-message"},
            {"gmail_thread_id": "stale-thread", "sent_thread_id": "stale-thread"},
        ]:
            payload = self.send_payload(handoff)
            payload.update(patch)
            with self.assertRaises(Exception):
                reconcile.record_gmail_send(payload)
        self.assertEqual(bridge.get(handoff["id"])["status"], "GMAIL_DRAFT_CREATED")
        self.assertEqual(closer.sent, [])

    def test_send_reconciliation_is_idempotent(self):
        _, closer, handoff, _, reconcile = self.make()
        first = reconcile.record_gmail_send(self.send_payload(handoff))
        second = reconcile.record_gmail_send(self.send_payload(handoff))
        self.assertEqual(first["id"], second["id"])
        self.assertEqual(len(closer.sent), 1)

    def test_conflicting_provider_event_replay_is_rejected(self):
        _, _, handoff, _, reconcile = self.make()
        payload = self.send_payload(handoff)
        reconcile.record_gmail_send(payload)
        conflict = dict(payload)
        conflict["provider_receipt_id"] = "different-receipt"
        with self.assertRaises(PriceMarketingReconciliationError):
            reconcile.record_gmail_send(conflict)

    def test_reply_must_match_observed_sent_thread(self):
        bridge, closer, handoff, _, reconcile = self.make()
        reconcile.record_gmail_send(self.send_payload(handoff))
        base = {
            "confirm": "RECONCILE GMAIL REPLY OBSERVED",
            "handoff_id": handoff["id"],
            "reply_message_id": "reply-1",
            "reply_thread_id": "wrong-thread",
            "reply_summary": "Interested; asked what is included.",
            "reply_outcome": "question",
        }
        with self.assertRaises(PriceMarketingReconciliationError):
            reconcile.record_gmail_reply(base)
        base["reply_thread_id"] = "thread-1"
        event = reconcile.record_gmail_reply(base)
        self.assertEqual(event["status"], "APPLIED_REPLY")
        replied = bridge.get(handoff["id"])
        self.assertEqual(replied["status"], "REPLY_OBSERVED")
        self.assertTrue(replied["sent_observed_at"])
        self.assertTrue(replied["reply_observed_at"])
        self.assertEqual(len(closer.replies), 1)

    def test_verified_stripe_sale_routes_through_existing_truth_gate(self):
        _, _, _, direct, reconcile = self.make()
        payload = {
            "confirm": "RECONCILE VERIFIED LIVE STRIPE SALE",
            "livemode": True,
            "payment_status": "paid",
            "payment_link_id": "plink_49",
            "payment_reference": "pi_49",
            "checkout_session_id": "cs_49",
            "amount_cents": 4900,
            "currency": "USD",
            "buyer": "Buyer",
            "customer_email": "buyer@example.com",
            "provider_event_at": "2026-10-08T16:00:00+00:00",
            "provider_event_kind": "stripe_checkout_session_created",
            "intake": {},
        }
        first = reconcile.record_stripe_sale(payload)
        second = reconcile.record_stripe_sale(payload)
        self.assertEqual(first["id"], second["id"])
        self.assertEqual(first["status"], "APPLIED_VERIFIED_SALE")
        self.assertEqual(first["detail"]["provider_event_at"], "2026-10-08T16:00:00+00:00")
        self.assertEqual(first["detail"]["provider_event_kind"], "stripe_checkout_session_created")
        self.assertEqual(direct.snapshot()["summary"]["payments_observed"], 1)

        conflict = dict(payload)
        conflict["amount_cents"] = 3500
        with self.assertRaises(PriceMarketingReconciliationError):
            reconcile.record_stripe_sale(conflict)

    def test_snapshot_exposes_checks_without_authorizing_send(self):
        bridge, _, handoff, _, reconcile = self.make()
        snap = reconcile.snapshot()
        self.assertEqual(snap["summary"]["pending_send_checks"], 1)
        self.assertEqual(snap["gmail_checks"][0]["kind"], "SEND_CHECK")
        self.assertFalse(snap["gmail_checks"][0]["approval_valid"])

        reconcile.record_gmail_send(self.send_payload(handoff))
        snap = reconcile.snapshot()
        self.assertEqual(snap["summary"]["pending_send_checks"], 0)
        self.assertEqual(snap["summary"]["pending_reply_checks"], 1)
        self.assertEqual(snap["gmail_checks"][0]["kind"], "REPLY_CHECK")
        self.assertEqual(
            bridge.get(handoff["id"])["send_authorization_status"],
            "NO_RECORDED_APPROVAL_AT_OBSERVATION",
        )


if __name__ == "__main__":
    unittest.main()
