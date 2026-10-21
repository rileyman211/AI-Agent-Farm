"""Real SQLite queue/supervisor integration; no workers or external actions run."""
import ast
from concurrent.futures import ThreadPoolExecutor
import json
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from engine.agent_supervisor import AgentSupervisor
from engine.packs import WorkflowPackRegistry
from engine.queueing import AutomationQueue, QueueError
from engine.state import StateStore

ROOT = Path(__file__).resolve().parents[1]


class ScheduleQuarantineHoldTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="ultron-holds-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        config = self.root / "config"
        config.mkdir()
        self.source = self.root / "runtime.py"
        self.source.write_text("# loaded version A\n")
        path = config / "workflow_packs.json"
        path.write_text(json.dumps({"packs": [
            {"id": name, "workflow_id": "fixture", "enabled": True}
            for name in ("lane", "other", "etsy_demand_monitor", "service_demand_monitor")
        ]}))
        self.packs = WorkflowPackRegistry(path)
        self.store = StateStore(self.root / "data/state.json", lambda: {
            "missions": [], "events": [], "metrics": {}, "event_seq": 0,
        })
        self.engine = SimpleNamespace()
        self.queue = self.make_queue()
        self.lane = self.queue.add_schedule("Affected", "lane", interval_minutes=60)
        self.other = self.queue.add_schedule("Unrelated", "other", interval_minutes=60)
        self.supervisor = self.make_supervisor()

    def make_queue(self):
        return AutomationQueue(self.root / "data/automation.sqlite3", self.packs, self.engine, self.store)

    def make_supervisor(self):
        return AgentSupervisor(self.root / "data/supervisor.sqlite3", self.queue, self.store)

    def failures(self, label):
        for _ in range(2):
            job = self.queue.enqueue("lane")
            with self.queue._connect() as con:
                con.execute("UPDATE jobs SET state='FAILED',error=? WHERE id=?",
                            (f"NameError: {label} is not defined", job["id"]))

    def repair_and_restart(self):
        self.source.write_text("# repaired version B\n")
        self.queue = self.make_queue()
        self.supervisor = self.make_supervisor()
        self.supervisor.reconcile()

    def canaries(self):
        return [q["canary_job_id"] for q in self.supervisor.snapshot()["active_quarantines"]]

    def complete(self, job_id):
        with self.queue._connect() as con:
            con.execute("UPDATE jobs SET state='COMPLETE' WHERE id=?", (job_id,))
        self.supervisor.reconcile()

    def enabled(self, schedule=None):
        return self.queue.get_schedule((schedule or self.lane)["id"])["enabled"]

    def test_two_signatures_require_both_canaries_before_reopening(self):
        self.failures("alpha")
        self.failures("beta")
        self.supervisor.reconcile()
        self.assertEqual(len(self.queue.snapshot()["schedule_holds"]), 2)
        self.repair_and_restart()
        first, second = self.canaries()
        self.complete(first)
        self.assertFalse(self.enabled())
        self.assertTrue(self.enabled(self.other))
        self.assertEqual(len(self.queue.snapshot()["schedule_holds"]), 1)
        self.complete(second)
        self.assertTrue(self.enabled())
        self.assertEqual(self.queue.snapshot()["schedule_holds"], [])

    def test_signature_discovered_after_host_pause_also_holds_lane(self):
        self.failures("alpha")
        self.supervisor.reconcile()
        self.failures("beta")
        self.supervisor.reconcile()
        self.repair_and_restart()
        first, second = self.canaries()
        self.complete(first)
        self.assertFalse(self.enabled())
        self.complete(second)
        self.assertTrue(self.enabled())

    def test_explicit_pause_while_disabled_survives_restart_and_recovery(self):
        self.failures("alpha")
        self.supervisor.reconcile()
        self.assertFalse(self.enabled())
        self.queue.set_schedule_enabled(self.lane["id"], False)
        self.repair_and_restart()
        self.complete(self.canaries()[0])
        self.assertFalse(self.enabled())
        self.assertEqual(self.queue.snapshot()["schedule_holds"], [])
        self.queue.set_schedule_enabled(self.lane["id"], True)
        self.assertTrue(self.enabled())

    def test_preexisting_operator_pause_is_not_owned_by_supervisor(self):
        self.queue.set_schedule_enabled(self.lane["id"], False)
        self.failures("alpha")
        self.supervisor.reconcile()
        self.repair_and_restart()
        self.complete(self.canaries()[0])
        self.assertFalse(self.enabled())
        self.assertTrue(self.enabled(self.other))

    def test_new_schedule_in_held_pack_starts_paused_and_cannot_be_enabled(self):
        self.queue.hold_schedules("lane", "alpha")
        added = self.queue.add_schedule("Added while held", "lane", interval_minutes=60)
        self.assertFalse(self.enabled(added))
        with self.assertRaisesRegex(QueueError, "quarantined"):
            self.queue.set_schedule_enabled(added["id"], True)
        self.queue.release_schedule_hold("alpha")
        self.assertTrue(self.enabled(added))

    def test_release_error_rolls_back_and_completed_canary_retries(self):
        self.failures("alpha")
        self.supervisor.reconcile()
        self.repair_and_restart()
        canary = self.canaries()[0]
        original = self.queue._sched_event

        def failed_event(kind, *args, **kwargs):
            if kind == "QUARANTINE_RELEASE":
                raise OSError("injected release persistence failure")
            return original(kind, *args, **kwargs)

        with patch.object(self.queue, "_sched_event", side_effect=failed_event):
            self.complete(canary)
        self.assertFalse(self.enabled())
        self.assertEqual(len(self.queue.snapshot()["schedule_holds"]), 1)
        self.assertEqual(self.supervisor.snapshot()["active_quarantines"][0]["state"], "CANARY_RUNNING")
        self.queue = self.make_queue()
        self.supervisor = self.make_supervisor()
        self.supervisor.reconcile()
        self.assertTrue(self.enabled())
        self.assertEqual(self.supervisor.snapshot()["active_quarantines"], [])

    def test_a_failed_hold_blocks_other_canary_release_for_the_same_pack(self):
        self.failures("alpha")
        self.supervisor.reconcile()
        self.repair_and_restart()
        canary = self.canaries()[0]
        self.failures("beta")
        original = self.queue.hold_schedules
        existing = self.queue.snapshot()["schedule_holds"][0]["hold_id"]

        def failed_hold(pack_id, hold_id):
            if hold_id != existing:
                raise OSError("injected hold failure")
            return original(pack_id, hold_id)

        with patch.object(self.queue, "hold_schedules", side_effect=failed_hold):
            self.complete(canary)
        self.assertFalse(self.enabled())
        self.assertTrue(any(q["canary_job_id"] == canary for q in self.supervisor.snapshot()["active_quarantines"]))

    def test_legacy_disabled_schedule_migration_does_not_guess_pause_ownership(self):
        self.queue.set_schedule_enabled(self.lane["id"], False)
        with self.queue._connect() as con:
            con.execute("ALTER TABLE schedules DROP COLUMN quarantine_restore_enabled")
            con.execute("DROP TABLE schedule_quarantine_holds")
        self.queue = self.make_queue()
        self.queue.hold_schedules("lane", "new-owner")
        self.queue.release_schedule_hold("new-owner")
        self.assertFalse(self.enabled())

    def test_scheduler_cannot_fire_held_lane_but_resumes_after_final_release(self):
        with self.queue._connect() as con:
            con.execute("UPDATE schedules SET next_run_at='2000-01-01T00:00:00+00:00' WHERE id=?", (self.lane["id"],))
        self.queue.hold_schedules("lane", "alpha")
        self.queue.hold_schedules("lane", "beta")
        self.queue.release_schedule_hold("alpha")
        self.queue._fire_due_schedules()
        self.assertEqual(self.queue.snapshot()["jobs"], [])
        self.queue.release_schedule_hold("beta")
        self.queue._fire_due_schedules()
        jobs = self.queue.snapshot()["jobs"]
        self.assertEqual(len(jobs), 1)
        self.assertEqual(jobs[0]["schedule_id"], self.lane["id"])

    def test_concurrent_operator_pause_and_host_hold_preserve_operator_intent(self):
        barrier = threading.Barrier(2)

        def hold():
            barrier.wait(timeout=5)
            self.queue.hold_schedules("lane", "alpha")

        def pause():
            barrier.wait(timeout=5)
            self.queue.set_schedule_enabled(self.lane["id"], False)

        with ThreadPoolExecutor(max_workers=2) as executor:
            futures = [executor.submit(hold), executor.submit(pause)]
            for future in futures:
                future.result(timeout=10)
        self.queue.release_schedule_hold("alpha")
        self.assertFalse(self.enabled())

    def test_final_release_does_not_revive_an_exhausted_schedule(self):
        schedule = self.queue.add_schedule("Bounded", "lane", interval_minutes=60, max_runs=1)
        self.queue.hold_schedules("lane", "alpha")
        with self.queue._connect() as con:
            con.execute("UPDATE schedules SET runs_count=1 WHERE id=?", (schedule["id"],))
        self.queue.release_schedule_hold("alpha")
        self.assertFalse(self.enabled(schedule))

    def test_startup_respects_existing_paused_demand_lanes_without_bootstrap(self):
        source = ast.parse((ROOT / "runtime.py").read_text())
        for pack_id, function_name in (("etsy_demand_monitor", "_ensure_etsy_demand_lane"), ("service_demand_monitor", "_ensure_service_demand_lane")):
            with self.subTest(pack=pack_id):
                schedule = self.queue.add_schedule("Paused demand", pack_id, interval_minutes=60, enabled=False)
                (self.root / "config" / f"{pack_id}.json").write_text(json.dumps({"monitor": {"enabled": True, "bootstrap_immediately": True}}))
                function = next(node for node in source.body if isinstance(node, ast.FunctionDef) and node.name == function_name)
                namespace = {"CONFIG": self.root / "config", "json": json, "automation": self.queue, "store": self.store}
                exec(compile(ast.Module(body=[function], type_ignores=[]), "runtime-startup-fixture", "exec"), namespace)
                result = namespace[function_name]()
                self.assertFalse(result["enabled"])
                self.assertFalse(self.enabled(schedule))
                self.assertEqual(self.queue.snapshot()["jobs"], [])


if __name__ == "__main__":
    unittest.main()
