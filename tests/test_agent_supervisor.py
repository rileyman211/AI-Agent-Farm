import json
import tempfile
import threading
import unittest
from pathlib import Path

from engine.agent_supervisor import AgentSupervisor
from engine.permissions import CapabilityRegistry


class FakeStore:
    def __init__(self, missions=None):
        self.lock = threading.RLock()
        self.state = {"missions": list(missions or [])}
        self.events = []

    def event(self, *args, **kwargs):
        self.events.append((args, kwargs))


class FakeAutomation:
    def __init__(self, jobs, transient_retries=1, schedules=None):
        self.jobs = list(jobs)
        self.transient_retries = transient_retries
        self.enqueued = []
        self.schedules = [dict(x) for x in (schedules or [])]
        self.schedule_changes = []

    def snapshot(self, job_limit=250):
        counts = {}
        for row in self.jobs[:job_limit]:
            counts[row["state"]] = counts.get(row["state"], 0) + 1
        return {
            "jobs": list(self.jobs)[:job_limit],
            "schedules": [dict(x) for x in self.schedules],
            "transient_retries": self.transient_retries,
            "counts": counts,
        }

    def enqueue(self, pack_id, params, inputs, *, priority=50, idempotency_key=None):
        row = {
            "id": f"recovery-{len(self.enqueued)+1}",
            "pack_id": pack_id,
            "params_json": params,
            "inputs_json": inputs,
            "priority": priority,
            "state": "QUEUED",
            "mission_id": "",
            "error": "",
            "failure_kind": "",
            "retry_count": 0,
            "idempotency_key": idempotency_key,
        }
        self.enqueued.append(row)
        self.jobs.insert(0, row)
        return row

    def set_schedule_enabled(self, schedule_id, enabled):
        for row in self.schedules:
            if str(row.get("id")) == str(schedule_id):
                row["enabled"] = bool(enabled)
                self.schedule_changes.append((str(schedule_id), bool(enabled)))
                return dict(row)
        raise KeyError(schedule_id)


class AgentSupervisorTests(unittest.TestCase):
    def failed_job(
        self,
        *,
        error,
        failure_kind,
        retry_count=1,
        pack_id="active_cash_buyer_scout",
        job_id="job-1",
        mission_id="mission-1",
    ):
        return {
            "id": job_id,
            "pack_id": pack_id,
            "state": "FAILED",
            "mission_id": mission_id,
            "error": error,
            "failure_kind": failure_kind,
            "retry_count": retry_count,
            "priority": 90,
            "params_json": '{"query":"life science"}',
            "inputs_json": "[]",
        }

    def mission(self, error, *, mission_id="mission-1"):
        return {
            "id": mission_id,
            "status": "FAILED",
            "error": error,
            "steps": [
                {
                    "stage_id": "discover",
                    "agent_id": "oracle",
                    "status": "COMPLETE",
                    "revision": 0,
                }
            ],
        }

    def repeated_qa_fixture(self):
        jobs = []
        missions = []
        for n in (1, 2):
            jobs.append(
                self.failed_job(
                    error="QA revision limit exceeded",
                    failure_kind="OTHER",
                    retry_count=0,
                    job_id=f"job-{n}",
                    mission_id=f"mission-{n}",
                )
            )
            missions.append(
                self.mission(
                    "QA revision limit exceeded",
                    mission_id=f"mission-{n}",
                )
            )
        schedules = [
            {
                "id": "sched-life",
                "pack_id": "active_cash_buyer_scout",
                "enabled": True,
            },
            {
                "id": "sched-other",
                "pack_id": "content_affiliate_pilot",
                "enabled": True,
            },
        ]
        return jobs, missions, schedules

    def test_retry_exhausted_transient_gets_one_second_chance(self):
        error = "[WinError 10054] connection forcibly closed by remote host"
        job = self.failed_job(
            error=error,
            failure_kind="PROVIDER_CONNECTIVITY",
            retry_count=1,
        )
        automation = FakeAutomation([job], transient_retries=1)
        store = FakeStore([self.mission(error)])
        with tempfile.TemporaryDirectory() as td:
            supervisor = AgentSupervisor(Path(td) / "supervisor.sqlite3", automation, store)
            result = supervisor.reconcile()
            self.assertEqual(len(result["recoveries"]), 1)
            self.assertEqual(len(automation.enqueued), 1)
            self.assertEqual(automation.enqueued[0]["pack_id"], "active_cash_buyer_scout")
            self.assertTrue(
                automation.enqueued[0]["idempotency_key"].startswith(
                    "agent-supervisor:job-1:"
                )
            )
            supervisor.reconcile()
            self.assertEqual(len(automation.enqueued), 1)

    def test_qa_churn_is_engineering_not_auto_retry(self):
        error = "QA revision limit exceeded"
        job = self.failed_job(error=error, failure_kind="OTHER", retry_count=0)
        automation = FakeAutomation([job], transient_retries=1)
        store = FakeStore([self.mission(error)])
        with tempfile.TemporaryDirectory() as td:
            supervisor = AgentSupervisor(Path(td) / "supervisor.sqlite3", automation, store)
            supervisor.reconcile()
            self.assertEqual(automation.enqueued, [])
            snap = supervisor.snapshot()
            row = next(
                x for x in snap["recent_failures"] if x["job_id"] == "job-1"
            )
            self.assertEqual(row["failure_kind"], "QA_CHURN")
            self.assertEqual(row["disposition"], "ENGINEERING")

    def test_equivalent_complete_job_suppresses_second_chance(self):
        error = "ollama unavailable at http://127.0.0.1"
        failed = self.failed_job(
            error=error,
            failure_kind="PROVIDER_CONNECTIVITY",
            retry_count=1,
        )
        complete = dict(failed)
        complete.update(
            {
                "id": "job-2",
                "state": "COMPLETE",
                "error": "",
                "mission_id": "mission-2",
            }
        )
        automation = FakeAutomation([failed, complete], transient_retries=1)
        store = FakeStore([self.mission(error)])
        with tempfile.TemporaryDirectory() as td:
            supervisor = AgentSupervisor(Path(td) / "supervisor.sqlite3", automation, store)
            supervisor.reconcile()
            self.assertEqual(automation.enqueued, [])
            snap = supervisor.snapshot()
            self.assertTrue(
                any(
                    x["action"] == "SUPPRESSED_EQUIVALENT"
                    for x in snap["recoveries"]
                )
            )

    def test_repeated_engineering_failure_quarantines_and_pauses_only_matching_schedule(self):
        jobs, missions, schedules = self.repeated_qa_fixture()
        automation = FakeAutomation(jobs, transient_retries=1, schedules=schedules)
        store = FakeStore(missions)
        with tempfile.TemporaryDirectory() as td:
            supervisor = AgentSupervisor(Path(td) / "supervisor.sqlite3", automation, store)
            supervisor._code_fingerprint = lambda: "fingerprint-a"
            supervisor.reconcile()
            snap = supervisor.snapshot()

            self.assertEqual(snap["version"], 2)
            self.assertEqual(len(snap["active_quarantines"]), 1)
            q = snap["active_quarantines"][0]
            self.assertEqual(q["failure_kind"], "QA_CHURN")
            self.assertEqual(q["state"], "ACTIVE")
            self.assertEqual(q["failure_count"], 2)
            self.assertIn(("sched-life", False), automation.schedule_changes)
            self.assertNotIn(("sched-other", False), automation.schedule_changes)
            self.assertTrue(
                (Path(td) / "agent_remediation" / f"{q['failure_signature']}.json").is_file()
            )

    def test_code_change_launches_one_canary_and_success_reopens_schedule(self):
        jobs, missions, schedules = self.repeated_qa_fixture()
        automation = FakeAutomation(jobs, transient_retries=1, schedules=schedules)
        store = FakeStore(missions)
        fingerprint = ["fingerprint-a"]

        with tempfile.TemporaryDirectory() as td:
            supervisor = AgentSupervisor(Path(td) / "supervisor.sqlite3", automation, store)
            supervisor._code_fingerprint = lambda: fingerprint[0]

            supervisor.reconcile()
            self.assertEqual(len(automation.enqueued), 0)
            self.assertIn(("sched-life", False), automation.schedule_changes)

            fingerprint[0] = "fingerprint-b"
            supervisor.reconcile()
            self.assertEqual(len(automation.enqueued), 1)
            canary = automation.enqueued[0]
            self.assertIn(":canary:fingerprint-b", canary["idempotency_key"])

            supervisor.reconcile()
            self.assertEqual(len(automation.enqueued), 1)

            canary["state"] = "COMPLETE"
            supervisor.reconcile()
            snap = supervisor.snapshot()
            self.assertEqual(len(snap["active_quarantines"]), 0)
            self.assertEqual(snap["quarantines"][0]["state"], "RESOLVED")
            self.assertIn(("sched-life", True), automation.schedule_changes)

            # Re-scanning the same two historical failures must not reopen the lane.
            supervisor.reconcile()
            snap = supervisor.snapshot()
            self.assertEqual(snap["quarantines"][0]["state"], "RESOLVED")

    def test_canary_uses_persisted_payload_when_source_job_ages_out(self):
        jobs, missions, schedules = self.repeated_qa_fixture()
        automation = FakeAutomation(jobs, transient_retries=1, schedules=schedules)
        store = FakeStore(missions)
        fingerprint = ["fingerprint-a"]

        with tempfile.TemporaryDirectory() as td:
            supervisor = AgentSupervisor(Path(td) / "supervisor.sqlite3", automation, store)
            supervisor._code_fingerprint = lambda: fingerprint[0]
            supervisor.reconcile()

            # Simulate the failed source jobs falling out of the queue snapshot.
            automation.jobs = []
            fingerprint[0] = "fingerprint-b"
            supervisor.reconcile()

            self.assertEqual(len(automation.enqueued), 1)
            canary = automation.enqueued[0]
            self.assertEqual(canary["pack_id"], "active_cash_buyer_scout")
            self.assertEqual(canary["params_json"], {"query": "life science"})
            self.assertEqual(canary["inputs_json"], [])

    def test_agent_definition_repair_launches_one_canary_before_reopening(self):
        jobs, missions, schedules = self.repeated_qa_fixture()
        automation = FakeAutomation(jobs, transient_retries=1, schedules=schedules)
        store = FakeStore(missions)

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            agents = root / "config" / "agents.json"
            agents.parent.mkdir()
            agents.write_text(json.dumps({"agents": [{"id": "oracle", "read_paths": []}]}))
            db = root / "data" / "supervisor.sqlite3"
            permissions = CapabilityRegistry(agents)
            supervisor = AgentSupervisor(db, automation, store, permissions=permissions)

            supervisor.reconcile()
            self.assertEqual(len(automation.enqueued), 0)
            self.assertEqual(supervisor.snapshot()["active_quarantines"][0]["state"], "ACTIVE")

            # A role-policy repair must be observed just like a Python/workflow repair.
            agents.write_text(json.dumps({"agents": [{"id": "oracle", "read_paths": ["input"]}]}))
            supervisor.reconcile()
            supervisor.reconcile()
            self.assertFalse(permissions.source_is_current())
            self.assertEqual(automation.enqueued, [])
            deferred = supervisor.snapshot()
            self.assertEqual(deferred["active_quarantines"][0]["state"], "ACTIVE")
            self.assertFalse(deferred["agent_policy_current"])
            self.assertEqual(deferred["next_action"]["class"], "RUNTIME_RELOAD")
            self.assertEqual(sum(e["kind"] == "CANARY_RESTART_REQUIRED" for e in deferred["events"]), 1)

            # Reconstruct the runtime's registry before consuming the repair fingerprint.
            permissions = CapabilityRegistry(agents)
            self.assertTrue(permissions.source_is_current())
            self.assertTrue(permissions.path_allowed("oracle", "input/evidence.md", "read"))
            supervisor = AgentSupervisor(db, automation, store, permissions=permissions)
            supervisor.reconcile()
            supervisor.reconcile()
            self.assertEqual(len(automation.enqueued), 1)
            self.assertEqual(supervisor.snapshot()["active_quarantines"][0]["state"], "CANARY_RUNNING")
            self.assertNotIn(("sched-life", True), automation.schedule_changes)
            self.assertNotIn(("sched-other", False), automation.schedule_changes)

            automation.enqueued[0]["state"] = "COMPLETE"
            supervisor.reconcile()
            self.assertEqual(supervisor.snapshot()["quarantines"][0]["state"], "RESOLVED")
            self.assertIn(("sched-life", True), automation.schedule_changes)

    def test_engineering_checkpoint_change_does_not_launch_canary(self):
        jobs, missions, schedules = self.repeated_qa_fixture()
        automation = FakeAutomation(jobs, transient_retries=1, schedules=schedules)

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            config = root / "config"
            config.mkdir()
            (config / "agents.json").write_text('{"agents": []}')
            supervisor = AgentSupervisor(root / "data" / "supervisor.sqlite3", automation, FakeStore(missions))
            supervisor.reconcile()

            (config / "ultron_engineering_state.json").write_text('{"last_run": "new"}')
            supervisor.reconcile()
            self.assertEqual(automation.enqueued, [])
            self.assertEqual(supervisor.snapshot()["active_quarantines"][0]["state"], "ACTIVE")

    def test_new_distinct_failure_reopens_resolved_quarantine(self):
        jobs, missions, schedules = self.repeated_qa_fixture()
        automation = FakeAutomation(jobs, transient_retries=1, schedules=schedules)
        store = FakeStore(missions)
        fingerprint = ["fingerprint-a"]

        with tempfile.TemporaryDirectory() as td:
            supervisor = AgentSupervisor(Path(td) / "supervisor.sqlite3", automation, store)
            supervisor._code_fingerprint = lambda: fingerprint[0]
            supervisor.reconcile()

            fingerprint[0] = "fingerprint-b"
            supervisor.reconcile()
            canary = automation.enqueued[0]
            canary["state"] = "COMPLETE"
            supervisor.reconcile()
            self.assertEqual(supervisor.snapshot()["quarantines"][0]["state"], "RESOLVED")

            third = self.failed_job(
                error="QA revision limit exceeded",
                failure_kind="OTHER",
                retry_count=0,
                job_id="job-3",
                mission_id="mission-3",
            )
            automation.jobs.insert(0, third)
            store.state["missions"].append(
                self.mission("QA revision limit exceeded", mission_id="mission-3")
            )
            supervisor.reconcile()
            snap = supervisor.snapshot()
            self.assertEqual(snap["quarantines"][0]["state"], "ACTIVE")
            self.assertEqual(snap["quarantines"][0]["failure_count"], 3)

    def test_human_gate_is_never_quarantined_or_canaried(self):
        error = "approval required before external action"
        jobs = [
            self.failed_job(
                error=error,
                failure_kind="EXTERNAL_GATE",
                retry_count=0,
                job_id=f"job-{n}",
                mission_id=f"mission-{n}",
            )
            for n in (1, 2)
        ]
        missions = [
            self.mission(error, mission_id=f"mission-{n}") for n in (1, 2)
        ]
        automation = FakeAutomation(jobs, transient_retries=1)
        store = FakeStore(missions)
        with tempfile.TemporaryDirectory() as td:
            supervisor = AgentSupervisor(Path(td) / "supervisor.sqlite3", automation, store)
            supervisor.reconcile()
            snap = supervisor.snapshot()
            self.assertEqual(snap["quarantines"], [])
            self.assertEqual(automation.enqueued, [])


if __name__ == "__main__":
    unittest.main()
