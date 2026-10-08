import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

import ULTRON_PRICE_MARKETING_GMAIL_OBSERVER_WINDOWS as worker


class GmailObserverWorkerTests(unittest.TestCase):
    def test_gmail_api_hex_round_trip(self):
        for value in ["1a11cf15af1f8fe2", "abc123", "1234567890"]:
            decimal = worker.api_hex_to_gmail_decimal(value)
            self.assertEqual(worker.gmail_decimal_to_api_hex(decimal), value.lower())

    def test_reply_classifier_is_conservative(self):
        self.assertEqual(worker.classify_reply("No thanks, please remove me."), "decline")
        self.assertEqual(worker.classify_reply("We already have someone for this."), "no_fit")
        self.assertEqual(worker.classify_reply("What does the $49 pack include?"), "question")
        self.assertEqual(worker.classify_reply("Sounds good, let's do it."), "positive")
        self.assertEqual(worker.classify_reply("Thanks for reaching out."), "neutral")

    def test_observe_send_uses_sent_folder_thread_recipient_and_read_only_helpers(self):
        now = datetime.now(timezone.utc)
        job = {
            "payload": {
                "gmail_thread_id": "abc123",
                "recipient": "buyer@example.com",
                "observe_not_before": "2026-10-08T00:00:00+00:00",
            }
        }
        rows = [
            {
                "api_message_id": "msg1",
                "api_thread_id": "abc123",
                "internaldate": now,
                "from": {"pricemarketing727@gmail.com"},
                "to": {"buyer@example.com"},
                "subject": "test",
                "rfc_message_id": "<x@example.com>",
            }
        ]
        with patch.object(worker, "_search_thread", return_value=[b"1"]) as search, \
             patch.object(worker, "_fetch_message", return_value=rows[0]):
            receipt = worker.observe_send(object(), job, "pricemarketing727@gmail.com")
        self.assertTrue(receipt["found"])
        self.assertEqual(receipt["sent_message_id"], "msg1")
        self.assertEqual(receipt["sent_thread_id"], "abc123")
        self.assertEqual(receipt["observation_source"], "gmail_imap_readonly")
        search.assert_called_once_with(unittest.mock.ANY, worker.SENT_FOLDER, "abc123")

    def test_observe_send_ignores_wrong_recipient(self):
        job = {
            "payload": {
                "gmail_thread_id": "abc123",
                "recipient": "buyer@example.com",
                "observe_not_before": "",
            }
        }
        row = {
            "api_message_id": "msg1",
            "api_thread_id": "abc123",
            "internaldate": datetime.now(timezone.utc),
            "from": {"pricemarketing727@gmail.com"},
            "to": {"someoneelse@example.com"},
        }
        with patch.object(worker, "_search_thread", return_value=[b"1"]), \
             patch.object(worker, "_fetch_message", return_value=row):
            self.assertEqual(
                worker.observe_send(object(), job, "pricemarketing727@gmail.com"),
                {"found": False},
            )

    def test_observe_reply_matches_incoming_thread_and_classifies_question(self):
        job = {
            "payload": {
                "sent_thread_id": "abc123",
                "observe_not_before": "",
            }
        }
        row = {
            "api_message_id": "reply1",
            "api_thread_id": "abc123",
            "internaldate": datetime.now(timezone.utc),
            "from": {"buyer@example.com"},
            "to": {"pricemarketing727@gmail.com"},
            "subject": "Re: idea",
            "text": "What exactly is included in the promo pack?",
        }
        with patch.object(worker, "_search_thread", return_value=[b"2"]), \
             patch.object(worker, "_fetch_message", return_value=row):
            receipt = worker.observe_reply(object(), job, "pricemarketing727@gmail.com")
        self.assertTrue(receipt["found"])
        self.assertEqual(receipt["reply_message_id"], "reply1")
        self.assertEqual(receipt["reply_thread_id"], "abc123")
        self.assertEqual(receipt["reply_outcome"], "question")

    def test_observe_not_before_has_small_grace_window(self):
        dt = worker.parse_observe_not_before("2026-10-08T20:00:00+00:00")
        self.assertEqual(dt.isoformat(), "2026-10-08T19:50:00+00:00")

    def test_worker_source_has_no_mail_send_client_or_send_endpoint(self):
        source = (Path(worker.__file__).read_text(encoding="utf-8")).lower()
        self.assertNotIn("import smtplib", source)
        self.assertNotIn(".sendmail(", source)
        self.assertNotIn("/api/outreach-bridge/send-observed", source)
        self.assertIn("readonly=true", source)
        self.assertIn("/api/price-marketing-outcome-observer/lease", source)
        self.assertIn("/api/price-marketing-outcome-observer/complete", source)

    def test_live_launcher_starts_observer_sidecar_hidden(self):
        root = Path(worker.__file__).resolve().parent
        live = (root / "ULTRON_LIVE_WINDOWS.bat").read_text(encoding="utf-8").lower()
        starter = (root / "ULTRON_START_PRICE_MARKETING_GMAIL_OBSERVER_WINDOWS.ps1").read_text(encoding="utf-8").lower()
        self.assertIn("ultron_start_price_marketing_gmail_observer_windows.ps1", live)
        self.assertIn("-windowstyle hidden", live)
        self.assertIn("ultron_price_marketing_gmail_observer_windows.py", starter)
        self.assertIn("get-ciminstance win32_process", starter)
        self.assertIn("pythonw.exe", starter)

    def test_failure_retry_is_bounded_to_three_attempts(self):
        calls = []
        def fake(url, *, method="GET", headers=None, payload=None, timeout=20):
            calls.append((url, payload))
            return {"status": "ok"}

        with patch.object(worker, "request_json", side_effect=fake):
            retried = worker.fail_work(
                "token",
                {"id": 9, "lease_token": "lease", "attempts": 1},
                RuntimeError("temporary"),
            )
        self.assertTrue(retried)
        self.assertEqual(len(calls), 2)
        self.assertTrue(calls[0][0].endswith("/fail"))
        self.assertTrue(calls[1][0].endswith("/retry"))

        calls.clear()
        with patch.object(worker, "request_json", side_effect=fake), \
             patch.object(worker, "log"):
            retried = worker.fail_work(
                "token",
                {"id": 9, "lease_token": "lease", "attempts": 3},
                RuntimeError("persistent"),
            )
        self.assertFalse(retried)
        self.assertEqual(len(calls), 1)
        self.assertTrue(calls[0][0].endswith("/fail"))

    def test_complete_work_only_reports_read_only_observation_receipt(self):
        calls = []
        def fake(url, *, method="GET", headers=None, payload=None, timeout=20):
            calls.append((url, method, payload))
            return {"status": "COMPLETED"}
        job = {"id": 4, "lease_token": "lease"}
        with patch.object(worker, "request_json", side_effect=fake):
            worker.complete_work("token", job, {"found": False})
        self.assertEqual(len(calls), 1)
        self.assertTrue(calls[0][0].endswith("/api/price-marketing-outcome-observer/complete"))
        self.assertEqual(calls[0][2]["confirm"], "RECORD READ ONLY OBSERVATION RECEIPT")
        self.assertEqual(calls[0][2]["receipt"], {"found": False})


if __name__ == "__main__":
    unittest.main()
