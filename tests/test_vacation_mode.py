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
            "workflow_pack": {"pack_id": "active_cash_microservice"},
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
        snap = {"jobs": [{"id":"j1","pack_id":"active_cash_buyer_scout","state":"RUNNING","priority":100}]}
        with patch.object(vacation, "request_json", return_value=snap) as req:
            row = vacation.enqueue_if_idle("token", "active_cash_buyer_scout", vacation.BUYER_PARAMS, 100)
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
                name="VACATION: Life-Science Buyer Scout",
                pack_id="active_cash_buyer_scout",
                params=vacation.BUYER_PARAMS,
                interval_minutes=720,
                max_runs=14,
                priority=100,
            )
        payload = calls[-1][1]["payload"]
        self.assertEqual(payload["overlap_policy"], "SKIP_IF_OPEN")

    def test_vacation_watchdog_prefers_logon_and_wake_recovery(self):
        import inspect
        text = inspect.getsource(vacation.install_watchdog_task)
        self.assertIn("New-ScheduledTaskTrigger -AtLogOn", text)
        self.assertIn("WakeToRun", text)
        self.assertIn("StartWhenAvailable", text)
        self.assertIn("RepetitionInterval (New-TimeSpan -Minutes 5)", text)

    def test_remote_bridge_watchdog_script_is_shipped(self):
        from pathlib import Path
        root = Path(__file__).resolve().parents[1]
        self.assertTrue((root / "ULTRON_REMOTE_BRIDGE_WATCHDOG_WINDOWS.ps1").is_file())

    def test_remote_bridge_helper_fails_closed_off_windows(self):
        with patch.object(vacation.os, "name", "posix"):
            result = vacation.install_remote_bridge_task(vacation.Path("."))
        self.assertFalse(result["installed"])
        self.assertEqual(result["reason"], "not_windows")

    def test_remote_bridge_watchdog_hardens_windows_uptime(self):
        from pathlib import Path
        root = Path(__file__).resolve().parents[1]
        text = (root / "ULTRON_REMOTE_BRIDGE_WATCHDOG_WINDOWS.ps1").read_text(encoding="utf-8")
        self.assertIn("SetThreadExecutionState", text)
        self.assertIn("remote --debug", text)
        self.assertIn("Resolve-NpxPath", text)
        self.assertIn("remote_bridge_state.json", text)
        self.assertIn("New-ScheduledTaskTrigger -AtLogOn", text)
        self.assertIn("no periodic polling task", text)
        self.assertNotIn("New-TimeSpan -Minutes 2", text)
        self.assertNotIn("proactive 15-minute bridge refresh", text)
        self.assertNotIn("Recent-BridgeLogHasFatalSignal", text)
        self.assertIn("No restart needed.", text)
        self.assertIn("attempt -le 20", text)
        self.assertIn("Pruned duplicate no-sleep keepers", text)
        # No forced bridge-process pruning: preserve fullscreen apps and active work.
        # A hidden current-user Startup fallback is allowed only when Task Scheduler registration
        # fails; both routes are logon-only and never create periodic polling/restart churn.
        self.assertIn("Install-StartupFallback", text)
        self.assertIn("ULTRON_Remote_Bridge.vbs", text)
        self.assertIn("current-user Startup folder; no periodic polling task", text)
        self.assertIn("Installed low-overhead Desktop Commander bridge: hidden launch at logon only; no periodic polling task.", text)
        self.assertIn("Resolve-CachedDesktopCommanderEntry", text)
        self.assertIn("Resolve-NodePath", text)
        self.assertIn("direct hidden start through cached CLI", text)
        self.assertIn("remote_bridge_cli_stdout.log", text)
        self.assertIn("remote_bridge_cli_stderr.log", text)
        self.assertIn(".desktop-commander-device", text)

    def test_vacation_watchdog_preserves_live_listener_on_slow_health_probe(self):
        from pathlib import Path
        root = Path(__file__).resolve().parents[1]
        text = (root / "ULTRON_VACATION_MODE_WINDOWS.py").read_text(encoding="utf-8")
        self.assertIn("runtime_listener_alive", text)
        self.assertIn("listener is alive; preserving active agents", text)
        self.assertIn("Runtime listener is absent; restarting ULTRON", text)
        launcher = (root / "launch_local_ollama_farm_windows.ps1").read_text(encoding="utf-8")
        self.assertIn("Preserving active agents; no restart needed.", launcher)
        self.assertIn("ULTRON_FORCE_RESTART", launcher)
        self.assertIn("Preserving that runtime instead of killing active agents.", launcher)

    def test_vacation_requires_live_ollama_8b_web_runtime(self):
        good = {
            "ok": True,
            "mode": "ollama",
            "provider_bridge": "ollama",
            "model": "qwen3:8b",
            "local_web_research": True,
            "live_research": True,
            "automation_max_concurrency": 2,
        }
        with patch.object(vacation, "live_runtime_health", return_value=good):
            self.assertTrue(vacation.live_runtime_ok())

        for key, value in (
            ("mode", "simulation"),
            ("provider_bridge", "simulation"),
            ("model", "qwen3:1.7b"),
            ("local_web_research", False),
            ("live_research", False),
            ("automation_max_concurrency", 1),
        ):
            bad = dict(good)
            bad[key] = value
            with self.subTest(key=key), patch.object(vacation, "live_runtime_health", return_value=bad):
                self.assertFalse(vacation.live_runtime_ok())

    def test_vacation_start_refuses_to_arm_when_research_smoke_fails(self):
        root = vacation.Path(".")
        live = {
            "ok": True,
            "mode": "ollama",
            "provider_bridge": "ollama",
            "model": "qwen3:8b",
            "local_web_research": True,
            "live_research": True,
        }
        with patch.object(vacation, "monetization_mode_active", return_value=False), \
             patch.object(vacation, "read_marker", return_value={}), \
             patch.object(vacation, "start_runtime"), \
             patch.object(vacation, "live_runtime_health", return_value=live), \
             patch.object(vacation, "live_runtime_ok", return_value=True), \
             patch.object(vacation, "public_research_smoke", side_effect=RuntimeError("search blocked")), \
             patch.object(vacation, "pause_prior_vacation_schedules") as pause:
            with self.assertRaisesRegex(RuntimeError, "search blocked"):
                vacation.start(root)
        pause.assert_not_called()

    def test_remote_bridge_watchdog_is_retained_when_vacation_stops(self):
        root = vacation.Path(".")
        with patch.object(vacation, "read_marker", return_value={}), \
             patch.object(vacation, "remove_watchdog_task") as remove_vac, \
             patch.object(vacation, "remove_remote_bridge_task") as remove_bridge:
            vacation.stop(root)
        remove_vac.assert_called_once()
        remove_bridge.assert_not_called()

    def test_vacation_defaults_are_first_cash_bridge_only(self):
        self.assertEqual(vacation.BUYER_PARAMS["quantity"], "8")
        self.assertEqual(vacation.BUYER_PARAMS["auto_prepare_count"], "5")
        self.assertIn("FIRST CASH BRIDGE v", vacation.BUYER_PARAMS["query"])
        self.assertIn("Etsy", vacation.BUYER_PARAMS["query"])
        self.assertIn("Upwork", vacation.BUYER_PARAMS["query"])
        self.assertIn("external submit", vacation.BUYER_PARAMS["query"])
        self.assertIn("human-gated", vacation.BUYER_PARAMS["query"])
        import inspect
        start_source = inspect.getsource(vacation.start)
        self.assertNotIn('"money_opportunity_scout"', start_source)
        self.assertNotIn('"passive_income_factory"', start_source)


if __name__ == "__main__":
    unittest.main()