"""Local SQLite acceptance tests. All enquiry data is fictional; no provider calls."""
import json
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from engine.price_marketing_enquiries import EnquiryConflict, EnquiryError, EnquiryStore


ROOT = Path(__file__).resolve().parents[1]


def sample(**updates):
    event = {
        "source": "synthetic_form", "event_id": "fixture-1",
        "business_name": "Example Catering (fictional)", "contact_name": "Alex Demo",
        "email": "alex@example.com", "message": "Please organize our catering enquiries.",
        "contact_permission": True, "sensitive_data": False, "data_kind": "SYNTHETIC",
    }
    event.update(updates)
    return event


class EnquiryWorkflowTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="price enquiry test ")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.path = self.root / "intake.sqlite3"
        self.store = EnquiryStore(self.path)

    def test_intake_survives_restart_and_replay_creates_no_work_or_audit_event(self):
        original = self.store.ingest(sample())
        restarted = EnquiryStore(self.path)
        replay = restarted.ingest(sample(), owner="Different owner must not replace the original")
        self.assertFalse(original["duplicate"])
        self.assertTrue(replay["duplicate"])
        self.assertEqual(replay["record"], original["record"])
        self.assertEqual(len(restarted.queue()), 1)
        self.assertEqual([e["event"] for e in restarted.history(original["record"]["id"])], ["INTAKE_RECORDED"])
        self.assertEqual(replay["record"]["enquiry"]["data_kind"], "SYNTHETIC")
        self.assertEqual(replay["record"]["model_status"], "NOT_RUN")
        self.assertFalse(replay["record"]["can_send"])

    def test_changed_event_payload_conflicts_without_overwriting_original(self):
        original = self.store.ingest(sample())["record"]
        with self.assertRaises(EnquiryConflict):
            self.store.ingest(sample(contact_permission=False))
        self.assertEqual(self.store.get(original["id"]), original)
        self.assertEqual(len(self.store.history(original["id"])), 1)

    def test_source_scopes_idempotency_and_new_enquiries_from_same_contact_stay_distinct(self):
        one = self.store.ingest(sample())["record"]["id"]
        two = self.store.ingest(sample(source="synthetic_inbox"))["record"]["id"]
        three = self.store.ingest(sample(event_id="fixture-2"))["record"]["id"]
        self.assertEqual(len({one, two, three}), 3)
        self.assertEqual(len(self.store.queue()), 3)

    def test_concurrent_delivery_across_store_instances_creates_one_record(self):
        stores = [EnquiryStore(self.path) for _ in range(6)]
        with ThreadPoolExecutor(max_workers=6) as pool:
            results = list(pool.map(lambda store: store.ingest(sample()), stores))
        self.assertEqual(sum(not r["duplicate"] for r in results), 1)
        self.assertEqual(len({r["record"]["id"] for r in results}), 1)
        self.assertEqual(len(self.store.history(results[0]["record"]["id"])), 1)

    def test_audit_failure_rolls_back_intake_instead_of_leaving_partial_work(self):
        with patch.object(self.store, "_event", side_effect=RuntimeError("simulated local write interruption")):
            with self.assertRaises(RuntimeError):
                self.store.ingest(sample())
        restarted = EnquiryStore(self.path)
        self.assertEqual(restarted.queue(), [])
        created = restarted.ingest(sample())
        self.assertFalse(created["duplicate"])
        self.assertEqual(len(restarted.history(created["record"]["id"])), 1)

    def test_missing_details_and_bad_email_are_persisted_for_human_resolution(self):
        record = self.store.ingest(sample(business_name="", email="not-an-email", message=""))["record"]
        self.assertEqual(record["status"], "AWAITING_REVIEW")
        self.assertEqual(record["route"], "MISSING_INFORMATION")
        self.assertEqual(set(record["review_issues"]), {"missing_business_name", "missing_message", "invalid_email"})
        self.assertFalse(record["can_send"])

    def test_permission_and_sensitive_flags_hold_review_without_approving_outbound(self):
        for event_id, changes, route in (
            ("no-permission", {"contact_permission": False}, "CONTACT_PERMISSION_REQUIRED"),
            ("sensitive", {"sensitive_data": True}, "SENSITIVE_DATA_REVIEW"),
        ):
            with self.subTest(event_id=event_id):
                record = self.store.ingest(sample(event_id=event_id, **changes))["record"]
                self.assertEqual(record["route"], route)
                reviewed = self.store.review(record["id"], expected_version=1,
                    disposition="READY_FOR_DISCOVERY", owner="Riley", note="Human discovery only; no message authorized.")
                self.assertFalse(reviewed["can_send"])
                self.assertEqual(reviewed["model_status"], "NOT_RUN")

    def test_malformed_payloads_do_not_enter_queue(self):
        bad = [None, [], sample(contact_permission="false"), sample(sensitive_data=0),
               sample(source="has spaces"), sample(event_id=""), sample(message="x" * 10001),
               sample(contact_name="terminal\x1bcontrol"), sample(data_kind="LIVE_VERIFIED"),
               sample(payment_received=True), sample(email=None)]
        for payload in bad:
            with self.subTest(payload_type=type(payload).__name__):
                with self.assertRaises(EnquiryError):
                    self.store.ingest(payload)
        self.assertEqual(self.store.queue(), [])

    def test_review_survives_restart_and_stale_decision_cannot_replace_it(self):
        record = self.store.ingest(sample())["record"]
        reviewed = self.store.review(record["id"], expected_version=1, disposition="NEEDS_INFORMATION",
            owner="Riley", note="Ask about the existing enquiry source during discovery.")
        restarted = EnquiryStore(self.path)
        self.assertEqual(restarted.get(record["id"]), reviewed)
        with self.assertRaises(EnquiryConflict):
            restarted.review(record["id"], expected_version=1, disposition="CLOSED", owner="Another reviewer", note="Stale tab")
        self.assertEqual(restarted.get(record["id"])["status"], "NEEDS_INFORMATION")
        self.assertEqual([e["event"] for e in restarted.history(record["id"])], ["INTAKE_RECORDED", "REVIEW_RECORDED"])
        self.assertEqual(restarted.history(record["id"])[-1]["detail"]["note"], reviewed["review_note"])

    def test_failed_review_audit_leaves_original_status_and_version(self):
        record = self.store.ingest(sample())["record"]
        with patch.object(self.store, "_event", side_effect=RuntimeError("simulated review write interruption")):
            with self.assertRaises(RuntimeError):
                self.store.review(record["id"], expected_version=1, disposition="CLOSED", owner="Riley", note="Test closure")
        self.assertEqual(EnquiryStore(self.path).get(record["id"]), record)

    def test_closed_items_remain_auditable_and_can_be_reopened_explicitly(self):
        record = self.store.ingest(sample())["record"]
        closed = self.store.review(record["id"], expected_version=1, disposition="CLOSED", owner="Riley", note="Not a fit")
        self.assertEqual(self.store.queue(), [])
        self.assertEqual(self.store.queue(include_closed=True), [closed])
        reopened = self.store.review(record["id"], expected_version=2, disposition="AWAITING_REVIEW", owner="Riley", note="New information to review")
        self.assertEqual(self.store.queue(), [reopened])

    def test_invalid_review_requests_do_not_change_the_record(self):
        record = self.store.ingest(sample())["record"]
        for changes in ({"expected_version": True}, {"disposition": "PAID"}, {"owner": ""}, {"note": ""}):
            values = dict(expected_version=1, disposition="CLOSED", owner="Riley", note="Test")
            values.update(changes)
            with self.subTest(changes=changes):
                with self.assertRaises(EnquiryError):
                    self.store.review(record["id"], **values)
        self.assertEqual(self.store.get(record["id"]), record)

    def test_cli_connects_intake_replay_queue_and_review_across_process_restarts(self):
        source = self.root / "synthetic input.json"
        source.write_text(json.dumps(sample()), encoding="utf-8")

        def run(*args):
            result = subprocess.run([sys.executable, str(ROOT / "tools/price_marketing_enquiries.py"),
                "--db", str(self.path), *args], capture_output=True, text=True, timeout=10, cwd=self.root)
            self.assertEqual(result.returncode, 0, result.stderr)
            return json.loads(result.stdout)

        intake = run("ingest", "--input", str(source))
        self.assertTrue(run("ingest", "--input", str(source))["duplicate"])
        self.assertEqual(len(run("queue")["records"]), 1)
        reviewed = run("review", str(intake["record"]["id"]), "--version", "1",
            "--disposition", "READY_FOR_DISCOVERY", "--owner", "Riley", "--note", "Synthetic CLI acceptance only")
        shown = run("show", str(intake["record"]["id"]))
        self.assertEqual(shown["record"], reviewed["record"])
        self.assertEqual(shown["record"]["version"], 2)
        self.assertEqual(len(shown["history"]), 2)
        self.assertFalse(shown["record"]["can_send"])


if __name__ == "__main__":
    unittest.main()
