import tempfile
import unittest
from pathlib import Path

from engine.price_marketing_outcome_observer import (
    OutcomeObserverError,
    PriceMarketingOutcomeObserver,
)


class FakeReconciliation:
    def __init__(self):
        self.checks = [{
            "kind": "SEND_CHECK",
            "handoff_id": 7,
            "recipient": "buyer@example.com",
            "gmail_draft_id": "draft-7",
            "gmail_message_id": "draft-msg-7",
            "gmail_thread_id": "thread-7",
            "request_sha256": "sha-current",
            "approval_valid": False,
            "reason": "Observe provider state only; this check does not authorize sending.",
        }]
        self.send_calls = []
        self.reply_calls = []

    def snapshot(self):
        return {"gmail_checks": list(self.checks)}

    def record_gmail_send(self, data):
        self.send_calls.append(dict(data))
        self.checks = [{
            "kind": "REPLY_CHECK",
            "handoff_id": 7,
            "recipient": "buyer@example.com",
            "sent_message_id": data["sent_message_id"],
            "sent_thread_id": data["sent_thread_id"],
            "authorization_status": "NO_RECORDED_APPROVAL_AT_OBSERVATION",
            "reason": "Look for a real reply in the exact observed Gmail thread.",
        }]
        return {"status": "APPLIED_UNAUTHORIZED_SEND"}

    def record_gmail_reply(self, data):
        self.reply_calls.append(dict(data))
        self.checks = []
        return {"status": "APPLIED_REPLY"}


class OutcomeObserverTests(unittest.TestCase):
    def make(self, recheck_seconds=60):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        reconciliation = FakeReconciliation()
        observer = PriceMarketingOutcomeObserver(
            Path(td.name) / "observer.sqlite3",
            reconciliation,
            recheck_seconds=recheck_seconds,
        )
        return observer, reconciliation

    def test_sync_creates_read_only_send_observation_job(self):
        observer, _ = self.make()
        snap = observer.snapshot()
        self.assertEqual(snap["summary"]["pending_checks"], 1)
        self.assertEqual(len(snap["queued"]), 1)
        job = snap["queued"][0]
        self.assertTrue(job["read_only"])
        self.assertEqual(job["payload"]["operation"], "observe_send")
        self.assertFalse(job["payload"]["approval_valid"])
        self.assertIn("send_draft", job["forbidden_actions"])
        self.assertNotIn("body", job["payload"])
        self.assertNotIn("subject", job["payload"])

    def test_no_change_receipt_waits_for_recheck_and_proves_nothing(self):
        observer, reconciliation = self.make()
        leased = observer.lease({"worker": "gmail-reader"})["work"]
        out = observer.complete({
            "id": leased["id"],
            "lease_token": leased["lease_token"],
            "receipt": {"found": False},
            "confirm": "RECORD READ ONLY OBSERVATION RECEIPT",
        })
        self.assertEqual(out["status"], "WAITING_RECHECK")
        self.assertEqual(reconciliation.send_calls, [])
        self.assertEqual(reconciliation.reply_calls, [])
        self.assertTrue(out["next_check_at"])

    def test_found_send_routes_exact_observation_to_reconciliation(self):
        observer, reconciliation = self.make()
        leased = observer.lease({"worker": "gmail-reader"})["work"]
        out = observer.complete({
            "id": leased["id"],
            "lease_token": leased["lease_token"],
            "receipt": {
                "found": True,
                "sent_message_id": "sent-7",
                "sent_thread_id": "thread-7",
                "observation_source": "gmail_connector",
                "provider_receipt_id": "gmail-observation:sent-7",
            },
            "confirm": "RECORD READ ONLY OBSERVATION RECEIPT",
        })
        self.assertEqual(out["status"], "COMPLETED")
        self.assertEqual(len(reconciliation.send_calls), 1)
        call = reconciliation.send_calls[0]
        self.assertEqual(call["request_sha256"], "sha-current")
        self.assertEqual(call["gmail_draft_id"], "draft-7")
        self.assertEqual(call["gmail_message_id"], "draft-msg-7")
        self.assertEqual(call["gmail_thread_id"], "thread-7")
        self.assertEqual(call["sent_message_id"], "sent-7")
        self.assertEqual(call["confirm"], "RECONCILE GMAIL SEND OBSERVED")

    def test_send_completion_advances_to_read_only_reply_check(self):
        observer, _ = self.make()
        leased = observer.lease({"worker": "gmail-reader"})["work"]
        observer.complete({
            "id": leased["id"],
            "lease_token": leased["lease_token"],
            "receipt": {
                "found": True,
                "sent_message_id": "sent-7",
                "sent_thread_id": "thread-7",
                "observation_source": "gmail_connector",
                "provider_receipt_id": "gmail-observation:sent-7",
            },
            "confirm": "RECORD READ ONLY OBSERVATION RECEIPT",
        })
        snap = observer.snapshot()
        reply_jobs = [x for x in snap["queued"] if x["kind"] == "REPLY_CHECK"]
        self.assertEqual(len(reply_jobs), 1)
        self.assertEqual(reply_jobs[0]["payload"]["operation"], "observe_reply")
        self.assertEqual(reply_jobs[0]["payload"]["sent_thread_id"], "thread-7")
        self.assertIn("send", reply_jobs[0]["forbidden_actions"])

    def test_found_reply_routes_observed_thread_and_outcome(self):
        observer, reconciliation = self.make()
        first = observer.lease({"worker": "gmail-reader"})["work"]
        observer.complete({
            "id": first["id"],
            "lease_token": first["lease_token"],
            "receipt": {
                "found": True,
                "sent_message_id": "sent-7",
                "sent_thread_id": "thread-7",
                "observation_source": "gmail_connector",
                "provider_receipt_id": "gmail-observation:sent-7",
            },
            "confirm": "RECORD READ ONLY OBSERVATION RECEIPT",
        })
        second = observer.lease({"worker": "gmail-reader"})["work"]
        out = observer.complete({
            "id": second["id"],
            "lease_token": second["lease_token"],
            "receipt": {
                "found": True,
                "reply_message_id": "reply-7",
                "reply_thread_id": "thread-7",
                "reply_summary": "Asked whether the promo pack includes a revision.",
                "reply_outcome": "question",
                "observation_source": "gmail_connector",
                "provider_receipt_id": "gmail-observation:reply-7",
            },
            "confirm": "RECORD READ ONLY OBSERVATION RECEIPT",
        })
        self.assertEqual(out["status"], "COMPLETED")
        self.assertEqual(len(reconciliation.reply_calls), 1)
        call = reconciliation.reply_calls[0]
        self.assertEqual(call["reply_thread_id"], "thread-7")
        self.assertEqual(call["reply_outcome"], "question")
        self.assertEqual(call["confirm"], "RECONCILE GMAIL REPLY OBSERVED")

    def test_bad_confirmation_cannot_complete_observer_job(self):
        observer, _ = self.make()
        leased = observer.lease({"worker": "gmail-reader"})["work"]
        with self.assertRaises(OutcomeObserverError):
            observer.complete({
                "id": leased["id"],
                "lease_token": leased["lease_token"],
                "receipt": {"found": False},
                "confirm": "SEND IT",
            })

    def test_failed_observation_can_be_requeued_without_external_claim(self):
        observer, reconciliation = self.make()
        leased = observer.lease({"worker": "gmail-reader"})["work"]
        failed = observer.fail({
            "id": leased["id"],
            "lease_token": leased["lease_token"],
            "error": "temporary Gmail read failure",
            "confirm": "RECORD OBSERVER FAILURE",
        })
        self.assertEqual(failed["status"], "FAILED")
        retried = observer.retry({
            "id": failed["id"],
            "confirm": "REQUEUE OBSERVER JOB",
        })
        self.assertEqual(retried["status"], "QUEUED")
        self.assertEqual(reconciliation.send_calls, [])


if __name__ == "__main__":
    unittest.main()
