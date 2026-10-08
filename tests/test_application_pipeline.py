import json
import sqlite3
import tempfile
import unittest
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


if __name__=="__main__":
    unittest.main()
