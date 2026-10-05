import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import ULTRON_PROJECT_STATUS_WINDOWS as status


class ProjectStatusTests(unittest.TestCase):
    def test_summary_projects_passive_and_queue_state(self):
        snap = {
            "health": {"ok": True, "data": {"ok": True}},
            "automation": {"ok": True, "data": {"jobs": [
                {"id":"p1","pack_id":"passive_income_factory","mission_id":"m1","state":"FAILED","error":"web research failed","failure_kind":"WEB_RESEARCH","recovery_state":"RETRY_ELIGIBLE","retry_count":1},
                {"state": "RUNNING"}, {"state": "RUNNING"}, {"id":"h1","pack_id":"x","state":"WAITING_HUMAN"}
            ]}},
            "passive_launch": {"ok": True, "data": {
                "state": "FAILED",
                "next_action": "REVIEW_FAILURE",
                "operator_required": True,
                "packages_ready": False,
                "external_publication_verified": False,
                "mission":{"id":"m1","status":"FAILED","error":"web research failed","host_qa":"FAIL","revision_count":2,"max_revisions":2},
            }},
            "operator_queue": {"ok": True, "data": {
                "tasks": [{"id": "x"}],
                "next_operator_action": "review package",
            }},
            "farm_control": {"ok": True, "data": {"next_operator_action": "review package"}},
        }
        s = status.summarize(snap)
        self.assertEqual(s["passive_state"], "FAILED")
        self.assertEqual(s["automation_job_counts_recent_window"], {"FAILED": 1, "RUNNING": 2, "WAITING_HUMAN": 1})
        self.assertFalse(s["passive_packages_ready"])
        self.assertFalse(s["passive_publication_verified"])
        self.assertEqual(s["passive_failure"]["mission_error"], "web research failed")
        self.assertEqual(s["passive_failure"]["latest_job"]["failure_kind"], "WEB_RESEARCH")
        self.assertEqual(s["passive_failure"]["latest_job"]["recovery_state"], "RETRY_ELIGIBLE")
        self.assertEqual(len(s["waiting_human_jobs"]), 1)

    def test_safe_does_not_fabricate_failed_endpoint_data(self):
        with patch.object(status, "get_json", side_effect=RuntimeError("offline")):
            row = status.safe("/api/passive-launch", "token")
        self.assertFalse(row["ok"])
        self.assertIn("offline", row["error"])


if __name__ == "__main__":
    unittest.main()
