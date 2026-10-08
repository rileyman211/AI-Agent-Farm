import tempfile
import threading
import unittest
from pathlib import Path

from engine.agent_supervisor import AgentSupervisor


class FakeStore:
    def __init__(self, missions=None):
        self.lock = threading.RLock()
        self.state = {"missions": list(missions or [])}
        self.events = []

    def event(self, *args, **kwargs):
        self.events.append((args, kwargs))


class FakeAutomation:
    def __init__(self, jobs, transient_retries=1):
        self.jobs = list(jobs)
        self.transient_retries = transient_retries
        self.enqueued = []

    def snapshot(self, job_limit=250):
        return {
            "jobs": list(self.jobs)[:job_limit],
            "transient_retries": self.transient_retries,
            "counts": {},
        }

    def enqueue(self, pack_id, params, inputs, *, priority=50, idempotency_key=None):
        row = {
            "id": f"recovery-{len(self.enqueued)+1}",
            "pack_id": pack_id,
            "params_json": params,
            "inputs_json": inputs,
            "priority": priority,
            "state": "QUEUED",
            "idempotency_key": idempotency_key,
        }
        self.enqueued.append(row)
        return row


class AgentSupervisorTests(unittest.TestCase):
    def failed_job(self, *, error, failure_kind, retry_count=1, pack_id="active_cash_buyer_scout"):
        return {
            "id": "job-1",
            "pack_id": pack_id,
            "state": "FAILED",
            "mission_id": "mission-1",
            "error": error,
            "failure_kind": failure_kind,
            "retry_count": retry_count,
            "priority": 90,
            "params_json": '{"query":"life science"}',
            "inputs_json": "[]",
        }

    def mission(self, error):
        return {
            "id": "mission-1",
            "status": "FAILED",
            "error": error,
            "steps": [
                {"stage_id": "discover", "agent_id": "oracle", "status": "COMPLETE", "revision": 0}
            ],
        }

    def test_retry_exhausted_transient_gets_one_second_chance(self):
        error = "[WinError 10054] connection forcibly closed by remote host"
        job = self.failed_job(error=error, failure_kind="PROVIDER_CONNECTIVITY", retry_count=1)
        automation = FakeAutomation([job], transient_retries=1)
        store = FakeStore([self.mission(error)])
        with tempfile.TemporaryDirectory() as td:
            supervisor = AgentSupervisor(Path(td) / "supervisor.sqlite3", automation, store)
            result = supervisor.reconcile()
            self.assertEqual(len(result["recoveries"]), 1)
            self.assertEqual(len(automation.enqueued), 1)
            self.assertEqual(automation.enqueued[0]["pack_id"], "active_cash_buyer_scout")
            self.assertTrue(automation.enqueued[0]["idempotency_key"].startswith("agent-supervisor:job-1:"))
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
            row = next(x for x in snap["recent_failures"] if x["job_id"] == "job-1")
            self.assertEqual(row["failure_kind"], "QA_CHURN")
            self.assertEqual(row["disposition"], "ENGINEERING")

    def test_equivalent_complete_job_suppresses_second_chance(self):
        error = "ollama unavailable at http://127.0.0.1"
        failed = self.failed_job(error=error, failure_kind="PROVIDER_CONNECTIVITY", retry_count=1)
        complete = dict(failed)
        complete.update({"id": "job-2", "state": "COMPLETE", "error": "", "mission_id": "mission-2"})
        automation = FakeAutomation([failed, complete], transient_retries=1)
        store = FakeStore([self.mission(error)])
        with tempfile.TemporaryDirectory() as td:
            supervisor = AgentSupervisor(Path(td) / "supervisor.sqlite3", automation, store)
            supervisor.reconcile()
            self.assertEqual(automation.enqueued, [])
            snap = supervisor.snapshot()
            self.assertTrue(any(x["action"] == "SUPPRESSED_EQUIVALENT" for x in snap["recoveries"]))

    def test_repeated_engineering_signature_is_advisory_quarantine(self):
        jobs = []
        missions = []
        for n in (1, 2):
            jobs.append({
                **self.failed_job(error="QA revision limit exceeded", failure_kind="OTHER", retry_count=0),
                "id": f"job-{n}",
                "mission_id": f"mission-{n}",
            })
            missions.append({
                **self.mission("QA revision limit exceeded"),
                "id": f"mission-{n}",
            })
        automation = FakeAutomation(jobs, transient_retries=1)
        store = FakeStore(missions)
        with tempfile.TemporaryDirectory() as td:
            supervisor = AgentSupervisor(Path(td) / "supervisor.sqlite3", automation, store)
            supervisor.reconcile()
            snap = supervisor.snapshot()
            # v1 advisory quarantine and v2 schedule quarantine both retain the
            # repeated signature; v2 only activates a quarantine when an actual
            # managed schedule can be paused.
            repeated = snap["repeated_failure_signatures"]
            self.assertEqual(len(repeated), 1)
            self.assertEqual(repeated[0]["failure_kind"], "QA_CHURN")
            self.assertEqual(repeated[0]["failures"], 2)


if __name__ == "__main__":
    unittest.main()
