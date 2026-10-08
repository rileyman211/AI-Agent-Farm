import tempfile
import unittest
from pathlib import Path

from engine.outreach_bridge import OutreachConnectorBridge, OutreachBridgeError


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
        self.subject = "Quick idea"
        self.body = "Prepared outreach body."
        self.status = "READY_FOR_REVIEW"
        self.sent = []
        self.replies = []

    def get(self, case_id):
        return {
            "id": case_id,
            "opportunity_id": 11,
            "status": self.status,
            "subject": self.subject,
            "body": self.body,
            "sent_reference": "",
        }

    def report_sent(self, data):
        self.sent.append(dict(data))
        self.status = "SEND_REPORTED"
        return {"status": "SEND_REPORTED"}

    def report_reply(self, data):
        self.replies.append(dict(data))
        return {"status": "REPLY_REPORTED"}


class ExactDraftApprovalGateTests(unittest.TestCase):
    def make(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        closer = FakeCashCloser()
        bridge = OutreachConnectorBridge(
            Path(td.name) / "outreach.sqlite3",
            FakeActiveCash(),
            closer,
        )
        handoff = bridge.prepare({"case_id": 1})
        handoff = bridge.record_draft_created({
            "id": handoff["id"],
            "draft_id": "draft-1",
            "message_id": "msg-1",
            "thread_id": "thread-1",
            "account_reference": "pricemarketing727@gmail.com",
            "confirm": "RECORD GMAIL DRAFT CREATED",
        })
        return bridge, closer, handoff

    def test_draft_is_not_send_approved_by_default(self):
        bridge, _, handoff = self.make()
        self.assertEqual(handoff["status"], "GMAIL_DRAFT_CREATED")
        self.assertFalse(handoff["send_approval"]["valid_for_current_draft"])
        self.assertIsNone(handoff["gmail_send_tool_request"])
        self.assertEqual(bridge.snapshot()["summary"]["approved_to_send"], 0)

    def test_send_observation_is_rejected_without_exact_approval(self):
        bridge, closer, handoff = self.make()
        with self.assertRaises(OutreachBridgeError):
            bridge.record_send_observed({
                "id": handoff["id"],
                "sent_message_id": "sent-1",
                "sent_thread_id": "thread-1",
                "confirm": "RECORD GMAIL SEND OBSERVED",
            })
        self.assertEqual(closer.sent, [])

    def test_wrong_hash_or_draft_cannot_be_approved(self):
        bridge, _, handoff = self.make()
        with self.assertRaises(OutreachBridgeError):
            bridge.approve_send({
                "id": handoff["id"],
                "request_sha256": "bad-hash",
                "gmail_draft_id": "draft-1",
                "confirm": "APPROVE EXACT GMAIL DRAFT SEND",
            })
        with self.assertRaises(OutreachBridgeError):
            bridge.approve_send({
                "id": handoff["id"],
                "request_sha256": handoff["request_sha256"],
                "gmail_draft_id": "other-draft",
                "confirm": "APPROVE EXACT GMAIL DRAFT SEND",
            })

    def test_exact_approval_exposes_send_request_and_allows_observed_send(self):
        bridge, closer, handoff = self.make()
        approved = bridge.approve_send({
            "id": handoff["id"],
            "request_sha256": handoff["request_sha256"],
            "gmail_draft_id": handoff["gmail_draft_id"],
            "operator_note": "Riley explicitly approved this exact cold email draft.",
            "confirm": "APPROVE EXACT GMAIL DRAFT SEND",
        })
        self.assertTrue(approved["send_approval"]["valid_for_current_draft"])
        self.assertEqual(approved["gmail_send_tool_request"]["draft_id"], "draft-1")
        sent = bridge.record_send_observed({
            "id": handoff["id"],
            "sent_message_id": "sent-1",
            "sent_thread_id": "thread-1",
            "followup_hours": 72,
            "confirm": "RECORD GMAIL SEND OBSERVED",
        })
        self.assertEqual(sent["status"], "SEND_OBSERVED")
        self.assertTrue(sent["sent_observed_at"])
        self.assertEqual(len(closer.sent), 1)

    def test_snapshot_tracks_offer_level_conversion_counts(self):
        bridge, _, handoff = self.make()
        snap = bridge.snapshot()
        self.assertEqual(len(snap["by_offer"]), 1)
        bucket = snap["by_offer"][0]
        self.assertEqual(bucket["offer_id"], "same_day_promo_pack_49")
        self.assertEqual(bucket["drafts"], 1)
        self.assertEqual(bucket["approved"], 0)
        self.assertEqual(bucket["sent"], 0)
        self.assertEqual(bucket["replied"], 0)

        bridge.approve_send({
            "id": handoff["id"],
            "request_sha256": handoff["request_sha256"],
            "gmail_draft_id": handoff["gmail_draft_id"],
            "confirm": "APPROVE EXACT GMAIL DRAFT SEND",
        })
        snap = bridge.snapshot()
        self.assertEqual(snap["by_offer"][0]["approved"], 1)

    def test_revoke_blocks_send_again(self):
        bridge, closer, handoff = self.make()
        bridge.approve_send({
            "id": handoff["id"],
            "request_sha256": handoff["request_sha256"],
            "gmail_draft_id": handoff["gmail_draft_id"],
            "confirm": "APPROVE EXACT GMAIL DRAFT SEND",
        })
        revoked = bridge.revoke_send_approval({
            "id": handoff["id"],
            "confirm": "REVOKE GMAIL DRAFT SEND APPROVAL",
        })
        self.assertFalse(revoked["send_approval"]["valid_for_current_draft"])
        self.assertIsNone(revoked["gmail_send_tool_request"])
        with self.assertRaises(OutreachBridgeError):
            bridge.record_send_observed({
                "id": handoff["id"],
                "sent_message_id": "sent-2",
                "sent_thread_id": "thread-1",
                "confirm": "RECORD GMAIL SEND OBSERVED",
            })
        self.assertEqual(closer.sent, [])


if __name__ == "__main__":
    unittest.main()
