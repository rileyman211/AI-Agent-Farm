import unittest

import ULTRON_CHAT_CONTROL_WINDOWS as control


class ChatControlTests(unittest.TestCase):
    def test_status_alias(self):
        self.assertEqual(control.parse_command("check ultron")["action"], "status")

    def test_buyer_scout_alias(self):
        self.assertEqual(control.parse_command("buyer scout")["action"], "buyer_scout")

    def test_vacation_commands(self):
        self.assertEqual(control.parse_command("vacation on")["action"], "vacation_start")
        self.assertEqual(control.parse_command("vacation off")["action"], "vacation_stop")
        self.assertEqual(control.parse_command("vacation status")["action"], "vacation_status")

    def test_commander_prompt_preserved(self):
        parsed = control.parse_command("commander Focus on fast-turn research buyers")
        self.assertEqual(parsed["action"], "commander")
        self.assertEqual(parsed["prompt"], "Focus on fast-turn research buyers")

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
