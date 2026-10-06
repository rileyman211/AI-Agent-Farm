import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class VacationFinalizeLauncherTests(unittest.TestCase):
    def test_one_click_finalize_runs_update_then_vacation_then_status(self):
        text = (ROOT / "ULTRON_VACATION_FINALIZE_WINDOWS.bat").read_text(encoding="utf-8")
        update = text.index("ULTRON_GET_LATEST_WINDOWS.bat")
        vacation = text.index("ULTRON_VACATION_MODE_WINDOWS.bat")
        status = text.index("ULTRON_PROJECT_STATUS_WINDOWS.bat")
        self.assertLess(update, vacation)
        self.assertLess(vacation, status)
        self.assertIn("Vacation Mode was NOT armed", text)

    def test_remote_bridge_watchdog_is_logon_only_and_non_churning(self):
        text = (ROOT / "ULTRON_REMOTE_BRIDGE_WATCHDOG_WINDOWS.ps1").read_text(encoding="utf-8")
        self.assertIn("New-ScheduledTaskTrigger -AtLogOn", text)
        self.assertIn("-StartWhenAvailable", text)
        self.assertIn("no periodic polling task", text)
        self.assertIn("No restart needed.", text)
        self.assertNotIn("-RepetitionInterval (New-TimeSpan -Minutes 2)", text)
        self.assertNotIn("proactive 15-minute bridge refresh", text)
        self.assertIn("SetThreadExecutionState", text)

    def test_offline_hotfix_contains_current_vacation_recovery_stack(self):
        text = (ROOT / ".github" / "workflows" / "offline_hotfix.yml").read_text(encoding="utf-8")
        required = [
            "engine/state.py",
            "engine/hosttools.py",
            "ULTRON_VACATION_FINALIZE_WINDOWS.bat",
            "ULTRON_REMOTE_BRIDGE_WATCHDOG_WINDOWS.ps1",
            "ULTRON_LIVE_WINDOWS.bat",
            "launch_local_ollama_farm_windows.ps1",
            "config/live_distribution.json",
        ]
        for rel in required:
            with self.subTest(rel=rel):
                self.assertIn(rel, text)


if __name__ == "__main__":
    unittest.main()