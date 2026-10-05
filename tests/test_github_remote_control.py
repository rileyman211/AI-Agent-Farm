import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import ULTRON_GITHUB_REMOTE_CONTROL_WINDOWS as remote


class GitHubRemoteControlTests(unittest.TestCase):
    def test_allowlisted_status_command(self):
        cid, action, prompt = remote.normalized_command({
            "command_id": "abc123",
            "action": "status",
        })
        self.assertEqual(cid, "abc123")
        self.assertEqual(action, "status")
        self.assertEqual(prompt, "")

    def test_commander_requires_bounded_prompt(self):
        with self.assertRaises(ValueError):
            remote.normalized_command({"command_id":"x","action":"commander","prompt":""})
        cid, action, prompt = remote.normalized_command({
            "command_id":"x2",
            "action":"commander",
            "prompt":"focus on current life-science B2B research buyers",
        })
        self.assertEqual(action, "commander")
        self.assertIn("life-science", prompt)

    def test_arbitrary_shell_action_is_rejected(self):
        with self.assertRaises(ValueError):
            remote.normalized_command({
                "command_id":"bad",
                "action":"powershell Remove-Item C:\\* -Recurse",
            })

    def test_duplicate_command_is_idempotent(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            state = root / "state.json"
            with patch.object(remote, "STATE_PATH", state), \
                 patch.object(remote, "LOG_PATH", root / "log.txt"), \
                 patch.object(remote, "fetch_command", return_value={
                     "command_id":"same",
                     "action":"status",
                 }), \
                 patch.object(remote, "execute", return_value=(0, "{}")) as execute:
                remote.write_state({"last_completed_command_id":"same"})
                self.assertEqual(remote.run_once(), 0)
                execute.assert_not_called()

    def test_installer_uses_logon_five_minute_and_wake(self):
        root = Path(__file__).resolve().parents[1]
        text = (root / "ULTRON_GITHUB_REMOTE_CONTROL_INSTALL_WINDOWS.ps1").read_text(encoding="utf-8")
        self.assertIn("New-ScheduledTaskTrigger -AtLogOn", text)
        self.assertIn("RepetitionInterval (New-TimeSpan -Minutes 5)", text)
        self.assertIn("WakeToRun", text)
        self.assertIn("StartWhenAvailable", text)


if __name__ == "__main__":
    unittest.main()
