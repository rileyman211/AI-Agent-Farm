"""Canary evidence isolation with real SQLite stores; no workers execute."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from engine.agent_supervisor import AgentSupervisor
from engine.packs import WorkflowPackRegistry
from engine.queueing import AutomationQueue
from engine.state import StateStore


class CanaryLaunchCrash(BaseException):
    pass


class CanaryEvidenceTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="ultron-canary-evidence-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.source = self.root / "runtime.py"
        self.source.write_text("# fixture source version A\n", encoding="utf-8")
        config = self.root / "config"
        config.mkdir()
        self.packs_path = config / "packs.json"
        self.packs_path.write_text(json.dumps({"packs": [{
            "id": "fixture_lane", "enabled": True, "workflow_id": "never_executed",
            "parameters": [{"name": "case"}],
        }]}), encoding="utf-8")
        self.reconstruct()
        self.schedule = self.queue.add_schedule(
            "Canary evidence fixture", "fixture_lane", {"case": "scheduled"}, interval_minutes=60,
        )
        with self.queue._connect() as connection:
            connection.execute(
                "UPDATE schedules SET next_run_at='2000-01-01T00:00:00+00:00' WHERE id=?",
                (self.schedule["id"],),
            )
        self.other_history = self.fail("beta")
        self.supervisor.reconcile()
        self.history = [self.fail("alpha"), self.fail("alpha")]
        self.supervisor.reconcile()
        self.signature = self.quarantine()["failure_signature"]

    def reconstruct(self):
        self.store = StateStore(self.root / "data/state.json", lambda: {
            "missions": [], "events": [], "metrics": {}, "event_seq": 0,
        })
        self.queue = AutomationQueue(
            self.root / "data/automation.sqlite3", WorkflowPackRegistry(self.packs_path), object(), self.store,
        )
        self.addCleanup(self.queue.stop)
        self.supervisor = AgentSupervisor(self.root / "data/supervisor.sqlite3", self.queue, self.store)

    def fail(self, label):
        job = self.queue.enqueue("fixture_lane", {"case": label})
        with self.queue._connect() as connection:
            connection.execute(
                "UPDATE jobs SET state='FAILED',error=? WHERE id=?",
                (f"NameError: {label} is not defined", job["id"]),
            )
        return job["id"]

    def quarantine(self):
        return next(row for row in self.supervisor.snapshot()["quarantines"]
                    if row["failure_signature"] == getattr(self, "signature", row["failure_signature"]))

    def canaries(self):
        return [row for row in self.queue.snapshot()["jobs"]
                if str(row.get("idempotency_key") or "").startswith("agent-supervisor:")]

    def repair_and_launch(self, version="B"):
        self.source.write_text(f"# fixture source version {version}\n", encoding="utf-8")
        self.reconstruct()
        self.supervisor.reconcile()
        row = self.quarantine()
        self.assertEqual(row["state"], "CANARY_RUNNING")
        return row["canary_job_id"]

    def set_complete(self, job_id):
        with self.queue._connect() as connection:
            connection.execute("UPDATE jobs SET state='COMPLETE',error='' WHERE id=?", (job_id,))

    def reconcile_without_transient_release(self):
        release = self.queue.release_schedule_hold

        def release_then_fire(*args, **kwargs):
            result = release(*args, **kwargs)
            # A due scheduler fire in the release window must remain fenced.
            self.queue._fire_due_schedules()
            return result

        with patch.object(self.queue, "release_schedule_hold", side_effect=release_then_fire) as calls:
            self.supervisor.reconcile()
        self.assertFalse(any(call.args and call.args[0] == self.signature for call in calls.call_args_list))
        self.assertFalse(self.queue.get_schedule(self.schedule["id"])["enabled"])
        self.assertIn(
            {"pack_id": "fixture_lane", "hold_id": self.signature}, self.queue.snapshot()["schedule_holds"],
        )
        self.assertEqual([row for row in self.queue.snapshot()["jobs"] if row.get("schedule_id")], [])

    def assert_requires_new_repair(self, attempted_fingerprint):
        row = self.quarantine()
        self.assertEqual(row["state"], "ACTIVE")
        self.assertEqual(row["code_fingerprint"], attempted_fingerprint)
        count = len(self.canaries())
        self.supervisor.reconcile()
        self.reconstruct()
        self.supervisor.reconcile()
        self.assertEqual(self.quarantine()["state"], "ACTIVE")
        self.assertEqual(len(self.canaries()), count)

    def test_new_same_signature_failure_during_running_canary_remains_unresolved_after_restart(self):
        canary = self.repair_and_launch()
        attempted = self.quarantine()["code_fingerprint"]
        new_failure = self.fail("alpha")
        self.reconcile_without_transient_release()
        self.reconstruct()
        self.set_complete(canary)
        self.reconcile_without_transient_release()
        self.assert_requires_new_repair(attempted)
        self.assertEqual(self.quarantine()["failure_count"], 3)
        self.assertNotEqual(self.quarantine()["resolved_failure_count"], 3)
        self.assertNotIn(new_failure, self.history)
        later = self.repair_and_launch("C")
        self.assertNotEqual(later, canary)
        self.set_complete(later)
        self.supervisor.reconcile()
        self.assertEqual(self.quarantine()["state"], "RESOLVED")
        self.assertTrue(self.queue.get_schedule(self.schedule["id"])["enabled"])

    def test_new_failure_first_seen_in_same_cycle_as_canary_completion_cannot_be_absorbed(self):
        canary = self.repair_and_launch()
        attempted = self.quarantine()["code_fingerprint"]
        self.fail("alpha")
        self.set_complete(canary)
        self.reconcile_without_transient_release()
        self.assert_requires_new_repair(attempted)

    def test_reobserving_unchanged_history_after_restart_allows_normal_canary_pass(self):
        canary = self.repair_and_launch()
        self.supervisor.reconcile()
        self.reconstruct()
        self.supervisor.reconcile()
        self.set_complete(canary)
        self.supervisor.reconcile()
        self.assertEqual(self.quarantine()["state"], "RESOLVED")
        self.assertEqual(self.quarantine()["resolved_failure_count"], 2)
        self.assertTrue(self.queue.get_schedule(self.schedule["id"])["enabled"])
        self.assertEqual(self.queue.snapshot()["schedule_holds"], [])
        self.assertEqual(len(self.canaries()), 1)

    def test_equal_failure_count_cannot_hide_a_new_distinct_job(self):
        canary = self.repair_and_launch()
        attempted = self.quarantine()["code_fingerprint"]
        # Reclassify one prior failure away while a distinct alpha failure arrives.
        # A count-only baseline remains two and would incorrectly certify success.
        with self.queue._connect() as connection:
            connection.execute(
                "UPDATE jobs SET error='NameError: beta is not defined' WHERE id=?", (self.history[0],),
            )
        self.fail("alpha")
        self.set_complete(canary)
        self.reconcile_without_transient_release()
        self.assert_requires_new_repair(attempted)
        self.assertEqual(self.quarantine()["failure_count"], 2)

    def test_running_invalidation_is_sticky_if_new_job_later_changes_signature(self):
        canary = self.repair_and_launch()
        attempted = self.quarantine()["code_fingerprint"]
        newer = self.fail("alpha")
        self.reconcile_without_transient_release()
        with self.queue._connect() as connection:
            connection.execute("UPDATE jobs SET error='NameError: beta is not defined' WHERE id=?", (newer,))
        self.set_complete(canary)
        self.reconcile_without_transient_release()
        self.assert_requires_new_repair(attempted)

    def test_existing_observation_reclassified_into_signature_is_new_canary_evidence(self):
        # This observation has an older rowid than the canary baseline watermark.
        old_other = self.other_history
        canary = self.repair_and_launch()
        attempted = self.quarantine()["code_fingerprint"]
        with self.queue._connect() as connection:
            connection.execute("UPDATE jobs SET error='NameError: alpha is not defined' WHERE id=?", (old_other,))
        self.set_complete(canary)
        self.reconcile_without_transient_release()
        self.assert_requires_new_repair(attempted)

    def test_legacy_running_canary_without_baseline_cannot_release_schedules(self):
        canary = self.repair_and_launch()
        attempted = self.quarantine()["code_fingerprint"]
        with self.supervisor._connect() as connection:
            connection.execute("ALTER TABLE quarantines DROP COLUMN canary_baseline_json")
        self.set_complete(canary)
        self.reconstruct()
        self.reconcile_without_transient_release()
        self.assert_requires_new_repair(attempted)

    def test_invalid_running_canary_baseline_cannot_release_schedules(self):
        canary = self.repair_and_launch()
        attempted = self.quarantine()["code_fingerprint"]
        with self.supervisor._connect() as connection:
            connection.execute(
                "UPDATE quarantines SET canary_baseline_json=? WHERE failure_signature=?",
                ('{"fingerprint": "other-version", "job_ids": []}', self.signature),
            )
        self.set_complete(canary)
        self.reconcile_without_transient_release()
        self.assert_requires_new_repair(attempted)

    def test_terminal_invalid_baseline_can_recover_only_after_a_new_loaded_repair(self):
        canary = self.repair_and_launch()
        attempted = self.quarantine()["code_fingerprint"]
        with self.supervisor._connect() as connection:
            connection.execute(
                "UPDATE quarantines SET canary_baseline_json='malformed fixture JSON' WHERE failure_signature=?",
                (self.signature,),
            )
        self.set_complete(canary)
        self.reconcile_without_transient_release()
        self.assert_requires_new_repair(attempted)
        replacement = self.repair_and_launch("C")
        self.assertNotEqual(replacement, canary)
        self.set_complete(replacement)
        self.supervisor.reconcile()
        self.assertEqual(self.quarantine()["state"], "RESOLVED")
        self.assertTrue(self.queue.get_schedule(self.schedule["id"])["enabled"])

    def test_new_repair_waits_for_open_canary_with_malformed_baseline_then_launches_once(self):
        old_canary = self.repair_and_launch()
        old_fingerprint = self.quarantine()["code_fingerprint"]
        with self.supervisor._connect() as connection:
            connection.execute(
                "UPDATE quarantines SET canary_baseline_json='malformed fixture JSON' WHERE failure_signature=?",
                (self.signature,),
            )
        self.source.write_text("# fixture source version C\n", encoding="utf-8")
        self.reconstruct()
        self.reconcile_without_transient_release()
        self.assertEqual(len(self.canaries()), 1)
        self.assertEqual(self.quarantine()["canary_job_id"], old_canary)
        self.assertEqual(self.quarantine()["code_fingerprint"], old_fingerprint)
        self.set_complete(old_canary)
        self.reconcile_without_transient_release()
        current = self.quarantine()
        self.assertEqual(current["state"], "CANARY_RUNNING")
        self.assertEqual(current["code_fingerprint"], self.supervisor._loaded_source_fingerprint)
        self.assertNotEqual(current["canary_job_id"], old_canary)
        self.assertEqual(len(self.canaries()), 2)
        self.supervisor.reconcile()
        self.assertEqual(len(self.canaries()), 2)
        self.set_complete(current["canary_job_id"])
        self.supervisor.reconcile()
        self.assertEqual(self.quarantine()["state"], "RESOLVED")
        self.assertTrue(self.queue.get_schedule(self.schedule["id"])["enabled"])

    def interrupted_launch(self):
        self.source.write_text("# fixture source version B\n", encoding="utf-8")
        self.reconstruct()
        enqueue = self.queue.enqueue

        def commit_then_stop(*args, **kwargs):
            enqueue(*args, **kwargs)
            raise CanaryLaunchCrash("fixture process stopped after queue commit before supervisor launch state")

        with patch.object(self.queue, "enqueue", side_effect=commit_then_stop):
            with self.assertRaises(CanaryLaunchCrash):
                self.supervisor.reconcile()
        self.assertEqual(len(self.canaries()), 1)
        return self.canaries()[0]["id"]

    def test_enqueue_commit_crash_preserves_original_baseline_when_new_failure_arrives(self):
        canary = self.interrupted_launch()
        attempted = self.supervisor._loaded_source_fingerprint
        self.fail("alpha")
        self.set_complete(canary)
        self.reconstruct()
        self.reconcile_without_transient_release()
        self.assert_requires_new_repair(attempted)
        self.assertEqual(len(self.canaries()), 1)

    def test_enqueue_commit_crash_replays_same_canary_when_history_is_unchanged(self):
        canary = self.interrupted_launch()
        self.reconstruct()
        self.supervisor.reconcile()
        self.assertEqual(len(self.canaries()), 1)
        self.assertEqual(self.quarantine()["canary_job_id"], canary)
        self.set_complete(canary)
        self.supervisor.reconcile()
        self.assertEqual(self.quarantine()["state"], "RESOLVED")
        self.assertTrue(self.queue.get_schedule(self.schedule["id"])["enabled"])

    def test_new_loaded_version_adopts_committed_pending_canary_before_dispatching_another(self):
        previous = self.interrupted_launch()
        previous_fingerprint = self.supervisor._loaded_source_fingerprint
        self.source.write_text("# fixture source version C\n", encoding="utf-8")
        self.reconstruct()
        self.supervisor.reconcile()
        self.assertEqual(len(self.canaries()), 1)
        self.assertEqual(self.quarantine()["canary_job_id"], previous)
        self.assertEqual(self.quarantine()["code_fingerprint"], previous_fingerprint)
        self.assertFalse(self.queue.get_schedule(self.schedule["id"])["enabled"])
        self.set_complete(previous)
        self.supervisor.reconcile()
        current = self.quarantine()
        self.assertEqual(current["state"], "CANARY_RUNNING")
        self.assertEqual(len(self.canaries()), 2)
        self.assertNotEqual(current["canary_job_id"], previous)
        self.assertEqual(current["code_fingerprint"], self.supervisor._loaded_source_fingerprint)
        self.assertFalse(self.queue.get_schedule(self.schedule["id"])["enabled"])
        self.set_complete(current["canary_job_id"])
        self.supervisor.reconcile()
        self.assertEqual(self.quarantine()["state"], "RESOLVED")

    def test_completed_canary_aged_out_of_snapshot_is_loaded_from_durable_queue(self):
        canary = self.repair_and_launch()
        self.set_complete(canary)
        snapshot = self.queue.snapshot

        def bounded_snapshot(*args, **kwargs):
            result = snapshot(*args, **kwargs)
            result["jobs"] = [row for row in result["jobs"] if row["id"] != canary]
            return result

        with patch.object(self.queue, "snapshot", side_effect=bounded_snapshot):
            self.supervisor.reconcile()
        self.assertEqual(self.quarantine()["state"], "RESOLVED")
        self.assertTrue(self.queue.get_schedule(self.schedule["id"])["enabled"])

    def test_new_different_signature_retains_its_shared_hold_when_original_canary_passes(self):
        canary = self.repair_and_launch()
        self.fail("beta")
        self.set_complete(canary)
        self.supervisor.reconcile()
        self.assertEqual(self.quarantine()["state"], "RESOLVED")
        active = self.supervisor.snapshot()["active_quarantines"]
        self.assertEqual(len(active), 1)
        self.assertNotEqual(active[0]["failure_signature"], self.signature)
        self.assertFalse(self.queue.get_schedule(self.schedule["id"])["enabled"])
        self.queue._fire_due_schedules()
        self.assertEqual([row for row in self.queue.snapshot()["jobs"] if row.get("schedule_id")], [])
        holds = self.queue.snapshot()["schedule_holds"]
        self.assertEqual(holds, [{"pack_id": "fixture_lane", "hold_id": active[0]["failure_signature"]}])


if __name__ == "__main__":
    unittest.main()
