import unittest
from unittest.mock import patch
from datetime import datetime, timedelta, timezone

import ULTRON_VACATION_MODE_WINDOWS as vacation


class VacationModeTests(unittest.TestCase):
    def base_mission(self):
        return {
            "id": "m1",
            "created_at": datetime.now(timezone.utc).isoformat(),
            "status": "AWAITING_APPROVAL",
            "workflow_pack": {"pack_id": "passive_income_factory"},
            "host_quality": {"decision": "PASS"},
            "delivery_recipe_id": None,
            "external_action_plan": None,
            "external_action_receipts": [],
            "external_action_approval": {},
        }

    def test_local_qa_pass_can_autoapprove(self):
        m = self.base_mission()
        self.assertTrue(vacation.eligible_for_local_autoapprove(m, datetime.now(timezone.utc)-timedelta(minutes=1)))

    def test_external_plan_never_autoapproves(self):
        m = self.base_mission()
        m["external_action_plan"] = {"actions": [{"kind": "publish"}]}
        self.assertFalse(vacation.eligible_for_local_autoapprove(m, datetime.now(timezone.utc)-timedelta(minutes=1)))

    def test_delivery_recipe_never_autoapproves(self):
        m = self.base_mission()
        m["delivery_recipe_id"] = "automation_handoff"
        self.assertFalse(vacation.eligible_for_local_autoapprove(m, datetime.now(timezone.utc)-timedelta(minutes=1)))

    def test_non_allowlisted_pack_never_autoapproves(self):
        m = self.base_mission()
        m["workflow_pack"]["pack_id"] = "price_marketing_prospect"
        self.assertFalse(vacation.eligible_for_local_autoapprove(m, datetime.now(timezone.utc)-timedelta(minutes=1)))

    def test_missing_created_at_never_autoapproves(self):
        m = self.base_mission()
        m.pop("created_at", None)
        self.assertFalse(vacation.eligible_for_local_autoapprove(m, datetime.now(timezone.utc)-timedelta(minutes=1)))

    def test_old_mission_before_vacation_never_autoapproves(self):
        m = self.base_mission()
        m["created_at"] = (datetime.now(timezone.utc)-timedelta(days=2)).isoformat()
        self.assertFalse(vacation.eligible_for_local_autoapprove(m, datetime.now(timezone.utc)-timedelta(hours=1)))

    def test_enqueue_if_idle_reuses_existing_open_job(self):
        snap = {"jobs": [{"id":"j1","pack_id":"passive_income_factory","state":"RUNNING","priority":72}]}
        with patch.object(vacation, "request_json", return_value=snap) as req:
            row = vacation.enqueue_if_idle("token", "passive_income_factory", vacation.PASSIVE_PARAMS, 72)
        self.assertEqual(row["id"], "j1")
        self.assertTrue(row["vacation_reused_existing"])
        self.assertEqual(req.call_count, 1)

    def test_recurring_schedules_default_to_skip_open_work(self):
        calls = []
        def fake_request(path, **kwargs):
            calls.append((path, kwargs))
            return {"id":"s1"}
        with patch.object(vacation, "request_json", side_effect=fake_request):
            vacation.add_schedule(
                "token",
                name="VACATION: Passive",
                pack_id="passive_income_factory",
                params=vacation.PASSIVE_PARAMS,
                interval_minutes=1440,
                max_runs=7,
                priority=72,
            )
        payload = calls[-1][1]["payload"]
        self.assertEqual(payload["overlap_policy"], "SKIP_IF_OPEN")

    def test_remote_bridge_watchdog_script_is_shipped(self):
        from pathlib import Path
        root = Path(__file__).resolve().parents[1]
        self.assertTrue((root / "ULTRON_REMOTE_BRIDGE_WATCHDOG_WINDOWS.ps1").is_file())

    def test_remote_bridge_helper_fails_closed_off_windows(self):
        with patch.object(vacation.os, "name", "posix"):
            result = vacation.install_remote_bridge_task(vacation.Path("."))
        self.assertFalse(result["installed"])
        self.assertEqual(result["reason"], "not_windows")

    def test_vacation_defaults_keep_cash_ahead_of_passive(self):
        self.assertEqual(vacation.BUYER_PARAMS["quantity"], "8")
        self.assertEqual(vacation.BUYER_PARAMS["auto_prepare_count"], "8")
        self.assertIn("Exclude Price Marketing and Etsy", vacation.BUYER_PARAMS["query"])
        self.assertIn("No Etsy", vacation.PASSIVE_PARAMS["distribution_constraints"])


if __name__ == "__main__":
    unittest.main()
