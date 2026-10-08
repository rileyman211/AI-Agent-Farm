import unittest
from unittest.mock import patch

import ULTRON_CHAT_CONTROL_WINDOWS as control


class ChatControlTests(unittest.TestCase):
    def test_status_alias(self):
        self.assertEqual(control.parse_command("check ultron")["action"], "status")

    def test_buyer_scout_alias(self):
        self.assertEqual(control.parse_command("buyer scout")["action"], "buyer_scout")

    def test_applications_alias(self):
        self.assertEqual(control.parse_command("application queue")["action"], "applications")

    def test_approvals_alias(self):
        self.assertEqual(control.parse_command("what needs me")["action"], "approvals")

    def test_vacation_commands(self):
        self.assertEqual(control.parse_command("vacation on")["action"], "vacation_start")
        self.assertEqual(control.parse_command("vacation off")["action"], "vacation_stop")
        self.assertEqual(control.parse_command("vacation status")["action"], "vacation_status")
        self.assertEqual(control.parse_command("overnight")["action"], "vacation_start")
        self.assertEqual(control.parse_command("overnight off")["action"], "vacation_stop")
        self.assertEqual(control.parse_command("overnight status")["action"], "vacation_status")

    def test_commander_prompt_preserved(self):
        parsed = control.parse_command("commander Focus on fast-turn research buyers")
        self.assertEqual(parsed["action"], "commander")
        self.assertEqual(parsed["prompt"], "Focus on fast-turn research buyers")

    def test_status_surfaces_passive_and_vacation_state(self):
        def fake_request(path, **kwargs):
            if path == "/api/bootstrap":
                return {"token":"t"}
            if path == "/api/state":
                return {"missions":[]}
            if path == "/api/automation":
                return {"counts":{"RUNNING":1},"jobs":[]}
            if path == "/api/active-cash":
                return {"summary":{}}
            if path == "/api/application-conversion":
                return {"summary":{"discovered_roles":1,"operator_reported_submitted":0},"review_queue":[]}
            if path == "/api/application-followthrough":
                return {"summary":{"follow_ups_due":1},"next_action":{"action":"REVIEW_FOLLOW_UP_DRAFT"},"tasks":[]}
            if path == "/api/passive-launch":
                return {"state":"BUILDING","next_action":"LET_FARM_WORK","operator_required":False,"packages_ready":False,"progress":{"current_stage_id":"production"}}
            if path == "/api/operator-queue":
                return {"tasks":[],"next_operator_action":None}
            if path == "/api/agent-supervisor":
                return {"ok": True, "status": "HEALTHY", "repairs": 0}
            if path == "/api/health":
                return {"ok":True}
            raise AssertionError(path)
        with patch.object(control, "start_runtime"), patch.object(control, "token", return_value="t"), patch.object(control, "request_json", side_effect=fake_request), patch.object(control, "health_ok", return_value=True):
            result = control.execute({"action":"status"})
        self.assertEqual(result["passive"]["state"], "BUILDING")
        self.assertEqual(result["passive"]["progress"]["current_stage_id"], "production")
        self.assertIn("vacation", result)
        self.assertEqual(result["application_conversion"]["summary"]["discovered_roles"], 1)
        self.assertEqual(result["application_followthrough"]["summary"]["follow_ups_due"], 1)
        self.assertEqual(control.parse_command("followthrough")["action"], "application_followthrough")

    def test_arbitrary_shell_is_rejected(self):
        with self.assertRaises(ValueError):
            control.parse_command("powershell Remove-Item C:\\* -Recurse")

    def test_help_documents_safety(self):
        result = control.execute({"action": "help"})
        self.assertTrue(result["ok"])
        self.assertIn("No arbitrary shell execution", result["safety"])
        self.assertIn("External sends", result["safety"])


if __name__ == "__main__":
    unittest.main()
