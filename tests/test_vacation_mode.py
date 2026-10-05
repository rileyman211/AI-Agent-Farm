import unittest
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

    def test_vacation_defaults_keep_cash_ahead_of_passive(self):
        self.assertEqual(vacation.BUYER_PARAMS["quantity"], "8")
        self.assertEqual(vacation.BUYER_PARAMS["auto_prepare_count"], "8")
        self.assertIn("Exclude Price Marketing and Etsy", vacation.BUYER_PARAMS["query"])
        self.assertIn("No Etsy", vacation.PASSIVE_PARAMS["distribution_constraints"])


if __name__ == "__main__":
    unittest.main()
