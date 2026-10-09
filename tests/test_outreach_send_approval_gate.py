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

    def import_existing(self, bridge, *, draft_id='draft-existing', body='Observed provider body.'):
        return bridge.import_verified_existing_draft({
            'recipient': 'existing@example.com',
            'subject': 'Observed existing draft',
            'body': body,
            'gmail_draft_id': draft_id,
            'gmail_message_id': 'msg-existing',
            'gmail_thread_id': 'thread-existing',
            'account_reference': 'pricemarketing727@gmail.com',
            'business': 'Existing Review Business',
            'offer_id': 'same_day_promo_pack_49',
            'provider_observed_at': '2026-10-08T19:15:00-04:00',
            'confirm': 'IMPORT VERIFIED EXISTING GMAIL DRAFT FOR REVIEW',
        })

    def test_verified_existing_draft_import_needs_no_fake_closer_case(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        closer = FakeCashCloser()
        bridge = OutreachConnectorBridge(
            Path(td.name) / 'outreach.sqlite3',
            FakeActiveCash(),
            closer,
        )
        imported = self.import_existing(bridge)
        self.assertEqual(imported['origin'], 'verified_existing_gmail_draft')
        self.assertLess(imported['case_id'], 0)
        self.assertEqual(imported['opportunity_id'], 0)
        self.assertEqual(imported['status'], 'GMAIL_DRAFT_CREATED')
        self.assertEqual(imported['gmail_draft_id'], 'draft-existing')
        self.assertEqual(imported['opportunity_name'], 'Existing Review Business')
        self.assertEqual(imported['offer_id'], 'same_day_promo_pack_49')
        self.assertFalse(imported['send_approval']['valid_for_current_draft'])
        self.assertIsNone(imported['gmail_send_tool_request'])
        self.assertEqual(closer.sent, [])
        self.assertEqual(closer.replies, [])

    def test_existing_draft_import_is_idempotent_and_change_invalidates_approval(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        closer = FakeCashCloser()
        bridge = OutreachConnectorBridge(
            Path(td.name) / 'outreach.sqlite3',
            FakeActiveCash(),
            closer,
        )
        first = self.import_existing(bridge)
        approved = bridge.approve_send({
            'id': first['id'],
            'request_sha256': first['request_sha256'],
            'gmail_draft_id': first['gmail_draft_id'],
            'confirm': 'APPROVE EXACT GMAIL DRAFT SEND',
        })
        self.assertTrue(approved['send_approval']['valid_for_current_draft'])
        same = self.import_existing(bridge)
        self.assertEqual(same['id'], first['id'])
        self.assertTrue(same['send_approval']['valid_for_current_draft'])
        changed = self.import_existing(bridge, body='Provider body changed after approval.')
        self.assertEqual(changed['id'], first['id'])
        self.assertFalse(changed['send_approval']['valid_for_current_draft'])
        self.assertNotEqual(changed['request_sha256'], first['request_sha256'])

    def test_imported_draft_send_and_reply_observation_do_not_fake_closer_history(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        closer = FakeCashCloser()
        bridge = OutreachConnectorBridge(
            Path(td.name) / 'outreach.sqlite3',
            FakeActiveCash(),
            closer,
        )
        imported = self.import_existing(bridge)
        approved = bridge.approve_send({
            'id': imported['id'],
            'request_sha256': imported['request_sha256'],
            'gmail_draft_id': imported['gmail_draft_id'],
            'confirm': 'APPROVE EXACT GMAIL DRAFT SEND',
        })
        sent = bridge.record_send_observed({
            'id': approved['id'],
            'sent_message_id': 'sent-existing',
            'sent_thread_id': 'thread-existing',
            'confirm': 'RECORD GMAIL SEND OBSERVED',
        })
        self.assertEqual(sent['status'], 'SEND_OBSERVED')
        self.assertEqual(closer.sent, [])
        replied = bridge.record_reply_observed({
            'id': sent['id'],
            'reply_message_id': 'reply-existing',
            'reply_outcome': 'question',
            'reply_summary': 'Observed buyer question.',
            'confirm': 'RECORD GMAIL REPLY OBSERVED',
        })
        self.assertEqual(replied['status'], 'REPLY_OBSERVED')
        self.assertEqual(closer.replies, [])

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

    def test_exact_batch_approval_validates_all_items_before_writing_any(self):
        bridge, _, first = self.make()
        second = bridge.prepare({"case_id": 2})
        second = bridge.record_draft_created({
            "id": second["id"],
            "draft_id": "draft-2",
            "message_id": "msg-2",
            "thread_id": "thread-2",
            "account_reference": "pricemarketing727@gmail.com",
            "confirm": "RECORD GMAIL DRAFT CREATED",
        })
        with self.assertRaises(OutreachBridgeError):
            bridge.approve_send_batch({
                "confirm": "APPROVE EXACT GMAIL DRAFT BATCH",
                "items": [
                    {
                        "id": first["id"],
                        "request_sha256": first["request_sha256"],
                        "gmail_draft_id": first["gmail_draft_id"],
                    },
                    {
                        "id": second["id"],
                        "request_sha256": "wrong-sha",
                        "gmail_draft_id": second["gmail_draft_id"],
                    },
                ],
            })
        self.assertEqual(bridge.snapshot()["summary"]["approved_to_send"], 0)

    def test_exact_batch_approval_approves_only_enumerated_exact_drafts(self):
        bridge, _, first = self.make()
        second = bridge.prepare({"case_id": 2})
        second = bridge.record_draft_created({
            "id": second["id"],
            "draft_id": "draft-2",
            "message_id": "msg-2",
            "thread_id": "thread-2",
            "account_reference": "pricemarketing727@gmail.com",
            "confirm": "RECORD GMAIL DRAFT CREATED",
        })
        result = bridge.approve_send_batch({
            "confirm": "APPROVE EXACT GMAIL DRAFT BATCH",
            "operator_note": "Explicit bounded review packet approval",
            "items": [
                {
                    "id": first["id"],
                    "request_sha256": first["request_sha256"],
                    "gmail_draft_id": first["gmail_draft_id"],
                },
                {
                    "id": second["id"],
                    "request_sha256": second["request_sha256"],
                    "gmail_draft_id": second["gmail_draft_id"],
                },
            ],
        })
        self.assertEqual(result["approved_count"], 2)
        snap = bridge.snapshot()
        self.assertEqual(snap["summary"]["approved_to_send"], 2)
        self.assertTrue(all(x["send_approval"]["valid_for_current_draft"] for x in result["approved"]))
        self.assertTrue(all(x["gmail_send_tool_request"] for x in result["approved"]))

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
