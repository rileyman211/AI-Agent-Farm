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
                {"state": "RUNNING"}, {"state": "RUNNING"}, {"state": "WAITING_HUMAN"}
            ]}},
            "passive_launch": {"ok": True, "data": {
                "state": "READY_FOR_REVIEW",
                "next_action": "REVIEW_AND_APPROVE_PACKAGE",
                "operator_required": True,
                "packages_ready": True,
                "external_publication_verified": False,
            }},
            "operator_queue": {"ok": True, "data": {
                "tasks": [{"id": "x"}],
                "next_operator_action": "review package",
            }},
            "farm_control": {"ok": True, "data": {"next_operator_action": "review package"}},
        }
        s = status.summarize(snap)
        self.assertEqual(s["passive_state"], "READY_FOR_REVIEW")
        self.assertEqual(s["automation_job_counts"], {"RUNNING": 2, "WAITING_HUMAN": 1})
        self.assertTrue(s["passive_packages_ready"])
        self.assertFalse(s["passive_publication_verified"])

    def test_safe_does_not_fabricate_failed_endpoint_data(self):
        with patch.object(status, "get_json", side_effect=RuntimeError("offline")):
            row = status.safe("/api/passive-launch", "token")
        self.assertFalse(row["ok"])
        self.assertIn("offline", row["error"])


if __name__ == "__main__":
    unittest.main()
