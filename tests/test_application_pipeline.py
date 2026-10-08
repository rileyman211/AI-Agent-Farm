import json
import sqlite3
import tempfile
import unittest
import os
from unittest.mock import patch
from pathlib import Path
from tools.application_pipeline import merge_prepared_packets, sync


class ApplicationPipelineTests(unittest.TestCase):
    def test_submitted_is_not_downgraded_or_resubmitted(self):
        ledger={"applications":[{"id":"receipt","url":"https://jobs.lever.co/example/a","status":"submitted_receipt"}]}
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(merge_prepared_packets(ledger, Path(d)/"absent.sqlite3")["applications"], ledger["applications"])

    def test_local_job_packet_never_becomes_submitted(self):
        with tempfile.TemporaryDirectory() as d:
            db=Path(d)/"buyer_scout.sqlite3"
            con=sqlite3.connect(db)
            con.execute("CREATE TABLE buyer_scout_candidates (buyer_name TEXT,public_contact_json TEXT,pack_job_id TEXT,updated_at TEXT,buyer_type TEXT,classification TEXT)")
            con.execute("INSERT INTO buyer_scout_candidates VALUES (?,?,?,?,?,?)",("Example",json.dumps({"url":"https://job-boards.greenhouse.io/example/jobs/9"}),"j99","2026-10-08","direct_employer_role","Qualified"))
            con.commit();con.close()
            result=merge_prepared_packets({"applications":[]},db)
            self.assertEqual(result["applications"][0]["status"],"prepared_needs_reverification")

    def test_runtime_refresh_does_not_change_canonical_source(self):
        with tempfile.TemporaryDirectory() as d:
            src=Path(d)/"config.json";dst=Path(d)/"view.json"
            src.write_text(json.dumps({"applications":[{"id":"x","status":"submitted_user_reported"}]}))
            res=sync(src,dst,Path(d)/"absent.sqlite3")
            self.assertEqual(res["counts"],{"submitted_user_reported":1})
            self.assertEqual(json.loads(src.read_text())["applications"][0]["status"],"submitted_user_reported")


    def test_corrupt_scout_db_keeps_confirmed_application_history(self):
        with tempfile.TemporaryDirectory() as d:
            corrupt = Path(d) / "buyer_scout.sqlite3"
            corrupt.write_bytes(b"not a SQLite database")
            base = {"applications": [{"id": "sleeper", "status": "submitted_receipt"}]}
            result = merge_prepared_packets(base, corrupt)
            self.assertEqual(result["applications"], base["applications"])
            self.assertIn("buyer_scout_unavailable:DatabaseError", result["sync_warnings"])

    def test_malformed_candidate_contact_does_not_abort_refresh(self):
        with tempfile.TemporaryDirectory() as d:
            db = Path(d) / "buyer_scout.sqlite3"
            con = sqlite3.connect(db)
            con.execute("CREATE TABLE buyer_scout_candidates (buyer_name TEXT,public_contact_json TEXT,pack_job_id TEXT,updated_at TEXT,buyer_type TEXT,classification TEXT)")
            con.execute("INSERT INTO buyer_scout_candidates VALUES (?,?,?,?,?,?)",
                        ("Example", json.dumps(["not", "an", "object"]), "j2", "2026-10-08", "direct_employer_role", "Qualified"))
            con.commit()
            con.close()
            result = merge_prepared_packets({"applications": []}, db)
            self.assertEqual(result["applications"], [])

    def test_locked_snapshot_writer_retries_a_bounded_number_of_times(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            src = root / "canonical.json"
            dest = root / "runtime.json"
            src.write_text(json.dumps({"applications": [{"id": "azul", "status": "submitted_user_reported"}]}))
            actual_replace = os.replace
            attempts = []
            def flaky_replace(start, target):
                attempts.append(str(start))
                if len(attempts) < 3:
                    raise PermissionError("Windows brief file lock")
                return actual_replace(start, target)
            with patch("tools.application_pipeline.os.replace", side_effect=flaky_replace), \
                 patch("tools.application_pipeline.time.sleep") as sleep:
                result = sync(src, dest, root / "missing.sqlite3")
            self.assertEqual(len(attempts), 3)
            self.assertEqual(sleep.call_count, 2)
            self.assertEqual(result["counts"], {"submitted_user_reported": 1})
            self.assertEqual(json.loads(dest.read_text())["applications"][0]["status"], "submitted_user_reported")
            self.assertEqual(list(root.glob("*.tmp")), [])

    def test_permanent_snapshot_lock_preserves_previous_snapshot(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            src = root / "canonical.json"
            dest = root / "runtime.json"
            src.write_text(json.dumps({"applications": []}))
            dest.write_text("previous snapshot")
            with patch("tools.application_pipeline.os.replace", side_effect=PermissionError("locked")), \
                 patch("tools.application_pipeline.time.sleep") as sleep:
                with self.assertRaises(PermissionError):
                    sync(src, dest, root / "missing.sqlite3")
            self.assertEqual(sleep.call_count, 3)
            self.assertEqual(dest.read_text(), "previous snapshot")
            self.assertEqual(list(root.glob("*.tmp")), [])



if __name__=="__main__":
    unittest.main()
