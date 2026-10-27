"""Exercise the actual offline one-shot intake workflow with synthetic data."""

import copy
import csv
import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
PACK = ROOT / "business_setup" / "client_operations"
spec = importlib.util.spec_from_file_location("price_marketing_offline_demo", PACK / "demo.py")
demo = importlib.util.module_from_spec(spec)
spec.loader.exec_module(demo)


def sample():
    return json.loads((PACK / "sample-input.json").read_text(encoding="utf-8"))


class PriceMarketingDemoTests(unittest.TestCase):
    def test_sample_runs_full_validation_dedup_review_and_draft_flow(self):
        result = demo.process_batch(sample())
        self.assertEqual(result["summary"], {
            "received": 5, "accepted": 3, "duplicates": 1, "rejected": 1,
            "review_items": 3, "drafts_prepared": 1, "messages_sent": 0, "payments_recorded": 0,
        })
        self.assertEqual(result, json.loads((PACK / "expected-output.json").read_text(encoding="utf-8")))
        self.assertEqual({lead["status"] for lead in result["leads"]}, {"AWAITING_HUMAN_REVIEW"})
        self.assertTrue(all(item["auto_approved"] is False for item in result["human_review_queue"]))
        self.assertEqual(result["duplicates"][0]["duplicate_of"], result["leads"][0]["lead_id"])
        draft = result["followup_drafts"][0]
        self.assertEqual(draft["status"], "DRAFT_ONLY_REVIEW_REQUIRED")
        self.assertTrue(draft["requires_human_approval"])
        self.assertFalse(draft["can_send"])

    def test_sensitive_data_and_missing_permission_reach_human_without_a_draft(self):
        payload = sample()
        payload["leads"] = payload["leads"][3:]
        result = demo.process_batch(payload)
        self.assertEqual(result["summary"]["accepted"], 2)
        self.assertEqual(result["followup_drafts"], [])
        self.assertEqual({item["route"] for item in result["human_review_queue"]}, {
            "SENSITIVE_DATA_REVIEW", "CONTACT_PERMISSION_REQUIRED",
        })

    def test_invalid_fields_types_and_real_contact_addresses_are_rejected(self):
        first = sample()["leads"][0]
        bad_boolean = dict(first, contact_permission="true")
        real_domain = dict(first, intake_id="bad-real-domain", email="owner@actual-business.invalid")
        unexpected_secret = dict(first, intake_id="bad-extra-field", password="SYNTHETIC_DO_NOT_ECHO")
        result = demo.process_batch({"dataset": demo.DATASET, "leads": [bad_boolean, real_domain, unexpected_secret, None]})
        self.assertEqual(result["summary"]["rejected"], 4)
        self.assertEqual(result["leads"], [])
        self.assertEqual(result["human_review_queue"], [])
        self.assertEqual(result["followup_drafts"], [])
        self.assertNotIn("SYNTHETIC_DO_NOT_ECHO", json.dumps(result))

    def test_repeated_intake_id_and_duplicate_alias_cannot_create_extra_leads(self):
        first = sample()["leads"][0]
        same_contact = dict(first, intake_id="another-intake")
        changed_details = dict(first, intake_id="another-intake", business_name="Example Different Business",
                               email="different@other.example")
        result = demo.process_batch({"dataset": demo.DATASET, "leads": [first, same_contact, changed_details]})
        self.assertEqual(result["summary"]["accepted"], 1)
        self.assertEqual(result["summary"]["duplicates"], 2)
        self.assertEqual(result["summary"]["drafts_prepared"], 1)

    def test_duplicate_with_more_restrictive_flags_withholds_the_earlier_draft(self):
        first = sample()["leads"][0]
        for field, value, route in (
            ("contact_permission", False, "CONTACT_PERMISSION_REQUIRED"),
            ("sensitive_data", True, "SENSITIVE_DATA_REVIEW"),
        ):
            with self.subTest(field=field):
                duplicate = dict(first, intake_id="restriction-update", **{field: value})
                result = demo.process_batch({"dataset": demo.DATASET, "leads": [first, duplicate]})
                self.assertEqual(result["summary"]["accepted"], 1)
                self.assertEqual(result["followup_drafts"], [])
                self.assertEqual(result["human_review_queue"][0]["route"], route)

    def test_pure_processing_is_deterministic_and_preserves_input(self):
        payload = sample()
        before = copy.deepcopy(payload)
        self.assertEqual(demo.process_batch(payload), demo.process_batch(payload))
        self.assertEqual(payload, before)
        for invalid in ({}, {"dataset": "REAL_CLIENTS", "leads": []},
                        {"dataset": demo.DATASET, "leads": "wrong type"}):
            with self.subTest(payload=invalid), self.assertRaises(ValueError):
                demo.process_batch(invalid)

    def test_cli_executes_once_and_writes_only_the_explicit_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            output = directory / "result.json"
            run = subprocess.run(
                [sys.executable, str(PACK / "demo.py"), "one_shot", "--input", str(PACK / "sample-input.json"),
                 "--output", str(output)], cwd=directory, capture_output=True, text=True, timeout=5,
            )
            self.assertEqual(run.returncode, 0, run.stderr)
            self.assertEqual(json.loads(output.read_text(encoding="utf-8")), demo.process_batch(sample()))
            self.assertEqual(json.loads(run.stdout)["mode"], "one_shot")
            self.assertEqual([path.name for path in directory.iterdir()], ["result.json"])
            hourly = subprocess.run(
                [sys.executable, str(PACK / "demo.py"), "hourly", "--output", str(directory / "hourly.json")],
                cwd=directory, capture_output=True, text=True, timeout=5,
            )
            self.assertEqual(hourly.returncode, 2)
            self.assertFalse((directory / "hourly.json").exists())

    def test_crm_is_empty_and_intake_template_records_no_agreement_or_payment(self):
        with (PACK / "crm-template.csv").open(newline="", encoding="utf-8") as handle:
            rows = list(csv.reader(handle))
        self.assertEqual(len(rows), 1)
        self.assertIn("payment_verified_utc", rows[0])
        intake = json.loads((PACK / "client-intake.json").read_text(encoding="utf-8"))
        self.assertEqual(intake["template"]["commercial"]["payment_status"], "NOT_CONFIRMED")
        self.assertEqual(intake["template"]["support"]["status"], "PROPOSED_NOT_AGREED")
        self.assertEqual(intake["template"]["access_requests"], [])


if __name__ == "__main__":
    unittest.main()
