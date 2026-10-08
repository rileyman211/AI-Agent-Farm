from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import threading
import time
from contextlib import closing
from pathlib import Path
from typing import Any, Dict, Iterable


OPEN_STATES = {"QUEUED", "STARTING", "RUNNING", "WAITING_HUMAN", "PAUSED"}
TERMINAL_STATES = {"COMPLETE", "FAILED", "CANCELLED", "SKIPPED"}

SECOND_CHANCE_PACKS = {
    "active_cash_buyer_scout",
    "direct_employer_application_pack",
    "active_cash_microservice",
    "active_cash_white_label",
}

TRANSIENT_FAILURE_KINDS = {
    "JSON_OUTPUT",
    "ROLE_SCOPE",
    "PROVIDER_INTERRUPTED",
    "PROVIDER_CONNECTIVITY",
    "WEB_RESEARCH",
}


def _json(value: Any, default):
    if isinstance(value, (dict, list)):
        return value
    try:
        return json.loads(str(value or ""))
    except Exception:
        return default


def _compact_error(value: Any, limit: int = 1200) -> str:
    return " ".join(str(value or "").split())[:limit]


class AgentSupervisor:
    """Host-owned reliability supervisor above the durable automation queue.

    The queue remains responsible for normal transient retries. This supervisor:
    - summarizes pack/agent health from observed queue + mission state;
    - groups repeated failures by normalized signature;
    - grants one extra local second-chance retry only after normal queue retries are exhausted;
    - never approves, submits, publishes, pays, sends, or certifies anything externally.
    """

    def __init__(
        self,
        db_path: Path,
        automation,
        store,
        *,
        tick_seconds: float = 20.0,
        job_limit: int = 250,
    ):
        self.path = Path(db_path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.automation = automation
        self.store = store
        self.tick_seconds = max(5.0, float(tick_seconds))
        self.job_limit = max(50, min(1000, int(job_limit)))
        self.lock = threading.RLock()
        self.stop_event = threading.Event()
        self.thread: threading.Thread | None = None
        self._init_db()

    def _connect(self):
        con = sqlite3.connect(self.path, timeout=10)
        con.row_factory = sqlite3.Row
        con.execute("PRAGMA journal_mode=WAL")
        con.execute("PRAGMA synchronous=FULL")
        return con

    def _init_db(self):
        with closing(self._connect()) as con, con:
            con.executescript(
                """
                CREATE TABLE IF NOT EXISTS observations(
                  job_id TEXT PRIMARY KEY,
                  pack_id TEXT NOT NULL,
                  job_state TEXT NOT NULL,
                  mission_id TEXT,
                  agent_id TEXT,
                  stage_id TEXT,
                  failure_kind TEXT,
                  disposition TEXT,
                  failure_signature TEXT,
                  error TEXT,
                  first_seen TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                  last_seen TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                  recovery_job_id TEXT
                );
                CREATE INDEX IF NOT EXISTS observations_signature
                  ON observations(failure_signature, last_seen DESC);

                CREATE TABLE IF NOT EXISTS recoveries(
                  source_job_id TEXT PRIMARY KEY,
                  recovery_job_id TEXT,
                  action TEXT NOT NULL,
                  reason TEXT,
                  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );

                CREATE TABLE IF NOT EXISTS supervisor_events(
                  id INTEGER PRIMARY KEY AUTOINCREMENT,
                  ts TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                  kind TEXT NOT NULL,
                  job_id TEXT,
                  message TEXT NOT NULL
                );
                """
            )

    @staticmethod
    def _failure_signature(pack_id: str, failure_kind: str, error: str) -> str:
        normalized = str(error or "").lower()
        normalized = re.sub(r"https?://\S+", "<url>", normalized)
        normalized = re.sub(
            r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b",
            "<uuid>",
            normalized,
            flags=re.I,
        )
        normalized = re.sub(r"\bpid\s*\d+\b", "pid <n>", normalized)
        normalized = re.sub(r"\b\d{4,}\b", "<n>", normalized)
        normalized = re.sub(r"\s+", " ", normalized).strip()[:1200]
        raw = f"{pack_id}|{failure_kind}|{normalized}".encode("utf-8")
        return hashlib.sha256(raw).hexdigest()[:20]

    @staticmethod
    def _classify(job: Dict[str, Any], mission: Dict[str, Any] | None, normal_retry_limit: int) -> Dict[str, Any]:
        error = _compact_error((mission or {}).get("error") or job.get("error"))
        low = error.lower()
        failure_kind = str(job.get("failure_kind") or "").strip().upper()
        if "qa revision limit exceeded" in low or "revision limit exceeded" in low:
            failure_kind = "QA_CHURN"
        elif any(
            marker in low
            for marker in (
                "syntaxerror",
                "modulenotfounderror",
                "importerror",
                "unboundlocalerror",
                "attributeerror",
                " is not defined",
                "cannot import name",
                "has no attribute",
            )
        ):
            failure_kind = "HOST_CODE"
        elif not failure_kind and error:
            failure_kind = "OTHER"

        steps = list((mission or {}).get("steps") or [])
        last = steps[-1] if steps else {}
        agent_id = str(last.get("agent_id") or last.get("agent") or "").lower()
        stage_id = str(last.get("stage_id") or "")

        retry_count = int(job.get("retry_count") or 0)
        pack_id = str(job.get("pack_id") or "")
        if failure_kind in TRANSIENT_FAILURE_KINDS:
            if retry_count >= max(0, int(normal_retry_limit)):
                disposition = "SECOND_CHANCE" if pack_id in SECOND_CHANCE_PACKS else "REVIEW"
            else:
                disposition = "QUEUE_RETRY"
        elif failure_kind in {"AUTH", "EXTERNAL_GATE"}:
            disposition = "HUMAN_GATE"
        elif failure_kind == "BUDGET":
            disposition = "TUNE_BUDGET"
        elif failure_kind in {"QA_CHURN", "HOST_CODE"}:
            disposition = "ENGINEERING"
        elif error:
            disposition = "REVIEW"
        else:
            disposition = ""

        return {
            "agent_id": agent_id,
            "stage_id": stage_id,
            "failure_kind": failure_kind,
            "disposition": disposition,
            "error": error,
        }

    def _missions(self) -> list[Dict[str, Any]]:
        lock = getattr(self.store, "lock", None)
        if lock is None:
            state = getattr(self.store, "state", {}) or {}
            return [dict(x) for x in (state.get("missions") or [])]
        with lock:
            state = getattr(self.store, "state", {}) or {}
            return [dict(x) for x in (state.get("missions") or [])]

    @staticmethod
    def _same_job_payload(a: Dict[str, Any], b: Dict[str, Any]) -> bool:
        return (
            str(a.get("pack_id") or "") == str(b.get("pack_id") or "")
            and _json(a.get("params_json"), {}) == _json(b.get("params_json"), {})
            and _json(a.get("inputs_json"), []) == _json(b.get("inputs_json"), [])
        )

    def _equivalent_success_or_open(self, source: Dict[str, Any], jobs: Iterable[Dict[str, Any]]) -> bool:
        source_id = str(source.get("id") or "")
        for job in jobs:
            if str(job.get("id") or "") == source_id:
                continue
            if str(job.get("state") or "") not in OPEN_STATES | {"COMPLETE"}:
                continue
            if self._same_job_payload(source, job):
                return True
        return False

    def _recovery_exists(self, source_job_id: str) -> bool:
        with closing(self._connect()) as con:
            row = con.execute(
                "SELECT source_job_id FROM recoveries WHERE source_job_id=?",
                (source_job_id,),
            ).fetchone()
        return bool(row)

    def _record_event(self, kind: str, job_id: str, message: str):
        with closing(self._connect()) as con, con:
            con.execute(
                "INSERT INTO supervisor_events(kind,job_id,message) VALUES(?,?,?)",
                (kind[:80], job_id or None, _compact_error(message, 2000)),
            )
        try:
            self.store.event(
                "AGENT_SUPERVISOR",
                _compact_error(message, 1200),
                job_id=job_id or None,
                supervisor_kind=kind,
            )
        except Exception:
            pass

    def _record_observation(
        self,
        job: Dict[str, Any],
        classified: Dict[str, Any],
        recovery_job_id: str = "",
    ):
        signature = ""
        if classified["error"]:
            signature = self._failure_signature(
                str(job.get("pack_id") or ""),
                classified["failure_kind"],
                classified["error"],
            )
        with closing(self._connect()) as con, con:
            con.execute(
                """
                INSERT INTO observations(
                  job_id,pack_id,job_state,mission_id,agent_id,stage_id,
                  failure_kind,disposition,failure_signature,error,recovery_job_id
                ) VALUES(?,?,?,?,?,?,?,?,?,?,?)
                ON CONFLICT(job_id) DO UPDATE SET
                  pack_id=excluded.pack_id,
                  job_state=excluded.job_state,
                  mission_id=excluded.mission_id,
                  agent_id=excluded.agent_id,
                  stage_id=excluded.stage_id,
                  failure_kind=excluded.failure_kind,
                  disposition=excluded.disposition,
                  failure_signature=excluded.failure_signature,
                  error=excluded.error,
                  last_seen=CURRENT_TIMESTAMP,
                  recovery_job_id=CASE
                    WHEN excluded.recovery_job_id<>'' THEN excluded.recovery_job_id
                    ELSE observations.recovery_job_id
                  END
                """,
                (
                    str(job.get("id") or ""),
                    str(job.get("pack_id") or ""),
                    str(job.get("state") or ""),
                    str(job.get("mission_id") or ""),
                    classified["agent_id"],
                    classified["stage_id"],
                    classified["failure_kind"],
                    classified["disposition"],
                    signature,
                    classified["error"],
                    recovery_job_id,
                ),
            )

    def _queue_second_chance(self, job: Dict[str, Any], classified: Dict[str, Any], jobs: list[Dict[str, Any]]) -> str:
        source_job_id = str(job.get("id") or "")
        if not source_job_id or self._recovery_exists(source_job_id):
            return ""
        if self._equivalent_success_or_open(job, jobs):
            with closing(self._connect()) as con, con:
                con.execute(
                    "INSERT OR IGNORE INTO recoveries(source_job_id,recovery_job_id,action,reason) VALUES(?,?,?,?)",
                    (
                        source_job_id,
                        "",
                        "SUPPRESSED_EQUIVALENT",
                        "equivalent open/complete job already exists",
                    ),
                )
            return ""

        params = _json(job.get("params_json"), {})
        inputs = _json(job.get("inputs_json"), [])
        priority = min(100, int(job.get("priority") or 50) + 5)
        recovery = self.automation.enqueue(
            str(job.get("pack_id") or ""),
            params,
            inputs,
            priority=priority,
            idempotency_key=f"agent-supervisor:{source_job_id}:second-chance",
        )
        recovery_id = str(recovery.get("id") or "")
        with closing(self._connect()) as con, con:
            con.execute(
                "INSERT OR IGNORE INTO recoveries(source_job_id,recovery_job_id,action,reason) VALUES(?,?,?,?)",
                (
                    source_job_id,
                    recovery_id,
                    "SECOND_CHANCE_QUEUED",
                    classified["error"][:1000],
                ),
            )
        self._record_event(
            "SECOND_CHANCE",
            source_job_id,
            f"queued bounded second-chance recovery {recovery_id} for {job.get('pack_id')} after normal transient retries were exhausted",
        )
        return recovery_id

    def reconcile(self) -> Dict[str, Any]:
        snap = self.automation.snapshot(job_limit=self.job_limit)
        jobs = list(snap.get("jobs") or [])
        normal_retry_limit = int(snap.get("transient_retries") or 0)
        missions = {str(x.get("id") or ""): x for x in self._missions() if x.get("id")}

        recoveries = []
        for job in jobs:
            if str(job.get("state") or "") != "FAILED":
                continue
            mission = missions.get(str(job.get("mission_id") or ""))
            classified = self._classify(job, mission, normal_retry_limit)
            recovery_job_id = ""
            if classified["disposition"] == "SECOND_CHANCE":
                try:
                    recovery_job_id = self._queue_second_chance(job, classified, jobs)
                except Exception as exc:
                    self._record_event(
                        "RECOVERY_ERROR",
                        str(job.get("id") or ""),
                        f"second-chance recovery deferred: {exc}",
                    )
            self._record_observation(job, classified, recovery_job_id)
            if recovery_job_id:
                recoveries.append(
                    {
                        "source_job_id": job.get("id"),
                        "recovery_job_id": recovery_job_id,
                        "pack_id": job.get("pack_id"),
                    }
                )
        return {"observed_jobs": len(jobs), "recoveries": recoveries}

    def start(self):
        if self.thread and self.thread.is_alive():
            return
        self.stop_event.clear()
        self.thread = threading.Thread(
            target=self._loop,
            name="ultron-agent-supervisor",
            daemon=True,
        )
        self.thread.start()

    def stop(self):
        self.stop_event.set()
        if self.thread and self.thread.is_alive():
            self.thread.join(timeout=3)

    def _loop(self):
        while not self.stop_event.is_set():
            try:
                self.reconcile()
            except Exception as exc:
                self._record_event("LOOP_ERROR", "", f"supervisor reconcile failed: {exc}")
            self.stop_event.wait(self.tick_seconds)

    def _agent_health(self, missions: list[Dict[str, Any]]) -> list[Dict[str, Any]]:
        stats: Dict[str, Dict[str, int]] = {}
        for mission in missions[-120:]:
            steps = list(mission.get("steps") or [])
            for step in steps:
                agent = str(step.get("agent_id") or step.get("agent") or "").lower()
                if not agent:
                    continue
                row = stats.setdefault(agent, {"steps": 0, "completed_steps": 0, "failed_missions": 0, "revision_steps": 0})
                row["steps"] += 1
                if str(step.get("status") or "").upper() == "COMPLETE":
                    row["completed_steps"] += 1
                if int(step.get("revision") or 0) > 0:
                    row["revision_steps"] += 1
            if str(mission.get("status") or "").upper() == "FAILED" and steps:
                agent = str(steps[-1].get("agent_id") or steps[-1].get("agent") or "").lower()
                if agent:
                    stats.setdefault(agent, {"steps": 0, "completed_steps": 0, "failed_missions": 0, "revision_steps": 0})
                    stats[agent]["failed_missions"] += 1

        out = []
        for agent, row in sorted(stats.items()):
            score = max(
                0,
                100
                - 18 * int(row["failed_missions"])
                - 4 * min(10, int(row["revision_steps"])),
            )
            state = "GREEN" if score >= 80 else ("AMBER" if score >= 55 else "RED")
            out.append({"agent_id": agent, "health": state, "score": score, **row})
        return out

    @staticmethod
    def _pack_health(jobs: list[Dict[str, Any]]) -> list[Dict[str, Any]]:
        groups: Dict[str, list[Dict[str, Any]]] = {}
        for job in jobs[:120]:
            groups.setdefault(str(job.get("pack_id") or "unknown"), []).append(job)
        out = []
        for pack_id, rows in sorted(groups.items()):
            terminal = [x for x in rows[:20] if str(x.get("state") or "") in TERMINAL_STATES]
            completed = sum(str(x.get("state") or "") == "COMPLETE" for x in terminal)
            failed = sum(str(x.get("state") or "") == "FAILED" for x in terminal)
            denom = completed + failed
            success_rate = round(completed / denom, 3) if denom else None
            if denom < 3:
                health = "LEARNING"
            elif success_rate is not None and success_rate >= 0.75:
                health = "GREEN"
            elif success_rate is not None and success_rate >= 0.4:
                health = "AMBER"
            else:
                health = "RED"
            out.append(
                {
                    "pack_id": pack_id,
                    "health": health,
                    "recent_completed": completed,
                    "recent_failed": failed,
                    "success_rate": success_rate,
                    "open_jobs": sum(str(x.get("state") or "") in OPEN_STATES for x in rows),
                }
            )
        return out

    def snapshot(self) -> Dict[str, Any]:
        snap = self.automation.snapshot(job_limit=self.job_limit)
        jobs = list(snap.get("jobs") or [])
        missions = self._missions()
        with closing(self._connect()) as con:
            observations = [
                dict(x)
                for x in con.execute(
                    "SELECT * FROM observations ORDER BY last_seen DESC LIMIT 80"
                ).fetchall()
            ]
            repeated = [
                dict(x)
                for x in con.execute(
                    """
                    SELECT failure_signature,pack_id,failure_kind,disposition,
                           COUNT(*) AS failures,MAX(last_seen) AS last_seen
                    FROM observations
                    WHERE failure_signature<>''
                    GROUP BY failure_signature,pack_id,failure_kind,disposition
                    HAVING COUNT(*)>=2
                    ORDER BY failures DESC,last_seen DESC
                    LIMIT 30
                    """
                ).fetchall()
            ]
            recovery_rows = [
                dict(x)
                for x in con.execute(
                    "SELECT * FROM recoveries ORDER BY created_at DESC LIMIT 30"
                ).fetchall()
            ]
            events = [
                dict(x)
                for x in con.execute(
                    "SELECT * FROM supervisor_events ORDER BY id DESC LIMIT 40"
                ).fetchall()
            ]

        engineering = [
            x for x in observations
            if x.get("job_state") == "FAILED" and x.get("disposition") in {"ENGINEERING", "REVIEW", "TUNE_BUDGET"}
        ]
        human = [
            x for x in observations
            if x.get("job_state") == "FAILED" and x.get("disposition") == "HUMAN_GATE"
        ]
        open_jobs = [x for x in jobs if str(x.get("state") or "") in OPEN_STATES]
        quarantined = [
            {**x, "advisory_quarantine": True}
            for x in repeated
            if x.get("disposition") in {"ENGINEERING", "REVIEW"} and int(x.get("failures") or 0) >= 2
        ]

        if engineering:
            next_action = {
                "class": "ENGINEERING",
                "job_id": engineering[0].get("job_id"),
                "pack_id": engineering[0].get("pack_id"),
                "failure_kind": engineering[0].get("failure_kind"),
                "instruction": "Repair the highest-priority repeatable agent/host failure before adding more workload.",
            }
        elif human:
            next_action = {
                "class": "HUMAN_GATE",
                "job_id": human[0].get("job_id"),
                "pack_id": human[0].get("pack_id"),
                "instruction": "A real external/auth/approval gate requires operator action; do not auto-bypass it.",
            }
        elif open_jobs:
            next_action = {
                "class": "MONITOR",
                "job_id": open_jobs[0].get("id"),
                "pack_id": open_jobs[0].get("pack_id"),
                "instruction": "Agents are active; monitor stage progress and only intervene on a classified failure.",
            }
        else:
            next_action = {
                "class": "READY",
                "instruction": "No active engineering blocker is observed; queue the next revenue-focused mission.",
            }

        return {
            "version": 1,
            "active": bool(self.thread and self.thread.is_alive()),
            "tick_seconds": self.tick_seconds,
            "queue_counts": snap.get("counts") or {},
            "agent_health": self._agent_health(missions),
            "pack_health": self._pack_health(jobs),
            "recent_failures": observations,
            "repeated_failure_signatures": repeated,
            "advisory_quarantine": quarantined,
            "recoveries": recovery_rows,
            "events": events,
            "next_action": next_action,
            "truth_boundary": (
                "Supervisor may observe local jobs, classify failures, and queue one bounded local second-chance retry "
                "for approved transient workflow packs. It never sends outreach, submits applications, approves "
                "external actions, certifies legal statements, spends money, or records payment."
            ),
        }
