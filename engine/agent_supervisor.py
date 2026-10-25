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

from engine.agent_yield import summarize_yield
from engine.source_identity import source_fingerprint
from engine.provider_context import is_context_admission_failure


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

QUARANTINE_DISPOSITIONS = {"ENGINEERING", "REVIEW", "TUNE_BUDGET"}
QUARANTINE_STATES = {"ACTIVE", "CANARY_RUNNING"}
CONTEXT_GATE_INSTRUCTION = (
    "Required model/context eligibility is blocked. Verify the complete request and exact selected model, "
    "then decompose context or review calibrated capacity before an explicit retest. "
    "No automatic retry/canary, context increase, model download or schedule release is authorized by a source change."
)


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
    """Host-owned reliability + self-healing layer above the durable queue.

    V1:
    - observes queue/mission health;
    - groups normalized failure signatures;
    - provides one bounded second-chance retry for approved transient local work.

    V2:
    - quarantines repeated engineering/review failures;
    - pauses only matching enabled schedules;
    - records a host-owned remediation packet;
    - detects source/config changes with a deterministic code fingerprint;
    - launches one canary after a change;
    - reopens paused schedules only after that canary completes.

    External sends, application submissions, approvals, payments, legal attestations,
    publishing, and spending are never performed by this supervisor.
    """

    def __init__(
        self,
        db_path: Path,
        automation,
        store,
        *,
        tick_seconds: float = 20.0,
        job_limit: int = 250,
        quarantine_threshold: int = 2,
        permissions=None,
        loaded_source_fingerprint: str | None = None,
    ):
        self.path = Path(db_path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.root = self.path.parent.parent
        self.automation = automation
        self.store = store
        self.permissions = permissions
        self._loaded_source_fingerprint = (
            str(loaded_source_fingerprint)
            if loaded_source_fingerprint is not None
            else self._code_fingerprint()
        )
        self._deferred_source_fingerprints: set[str] = set()
        self.tick_seconds = max(5.0, float(tick_seconds))
        self.job_limit = max(50, min(1000, int(job_limit)))
        self.quarantine_threshold = max(2, min(10, int(quarantine_threshold)))
        self.lock = threading.RLock()
        self.stop_event = threading.Event()
        self.thread: threading.Thread | None = None
        self.remediation_dir = self.path.parent / "agent_remediation"
        self.remediation_dir.mkdir(parents=True, exist_ok=True)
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

                CREATE TABLE IF NOT EXISTS context_resolutions(
                  proof_sha256 TEXT PRIMARY KEY,
                  pack_id TEXT NOT NULL,
                  reason TEXT NOT NULL,
                  code_fingerprint TEXT NOT NULL,
                  canary_baseline_json TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS recoveries(
                  source_job_id TEXT PRIMARY KEY,
                  recovery_job_id TEXT,
                  action TEXT NOT NULL,
                  reason TEXT,
                  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );

                CREATE TABLE IF NOT EXISTS quarantines(
                  failure_signature TEXT PRIMARY KEY,
                  pack_id TEXT NOT NULL,
                  failure_kind TEXT,
                  disposition TEXT,
                  agent_id TEXT,
                  stage_id TEXT,
                  state TEXT NOT NULL,
                  source_job_id TEXT,
                  source_mission_id TEXT,
                  code_fingerprint TEXT NOT NULL,
                  canary_job_id TEXT,
                  canary_baseline_json TEXT NOT NULL DEFAULT '',
                  source_params_json TEXT,
                  source_inputs_json TEXT,
                  source_priority INTEGER NOT NULL DEFAULT 50,
                  failure_count INTEGER NOT NULL DEFAULT 0,
                  resolved_failure_count INTEGER NOT NULL DEFAULT 0,
                  reason TEXT,
                  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                  updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                  resolved_at TEXT
                );

                CREATE TABLE IF NOT EXISTS quarantine_schedules(
                  failure_signature TEXT NOT NULL,
                  schedule_id TEXT NOT NULL,
                  pack_id TEXT NOT NULL,
                  was_enabled INTEGER NOT NULL DEFAULT 1,
                  PRIMARY KEY(failure_signature,schedule_id)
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
            quarantine_columns = {
                str(row["name"])
                for row in con.execute("PRAGMA table_info(quarantines)").fetchall()
            }
            for name, ddl in (
                ("source_params_json", "TEXT"),
                ("source_inputs_json", "TEXT"),
                ("source_priority", "INTEGER NOT NULL DEFAULT 50"),
                ("resolved_failure_count", "INTEGER NOT NULL DEFAULT 0"),
                ("canary_baseline_json", "TEXT NOT NULL DEFAULT ''"),
            ):
                if name not in quarantine_columns:
                    con.execute(f"ALTER TABLE quarantines ADD COLUMN {name} {ddl}")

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

    def _code_fingerprint(self) -> str:
        """Fingerprint workflow-affecting code/config, excluding mutable runtime data."""
        try:
            return source_fingerprint(self.root)
        except (OSError, ValueError):
            # Never certify a partial/unreadable source tree as a loaded repair.
            return ""

    def _runtime_source_is_current(self, current_fingerprint: str) -> bool:
        return bool(
            self._loaded_source_fingerprint
            and current_fingerprint == self._loaded_source_fingerprint
            and (self.permissions is None or self.permissions.source_is_current())
        )

    def _defer_source_recovery(self, current_fingerprint: str) -> None:
        if current_fingerprint not in self._deferred_source_fingerprints:
            self._record_event(
                "CANARY_RESTART_REQUIRED",
                "",
                "source/config on disk differs from the loaded runtime; wait for active work to finish, "
                "then safely restart the process before canary recovery",
            )
            self._deferred_source_fingerprints.add(current_fingerprint)

    @staticmethod
    def _classify(job: Dict[str, Any], mission: Dict[str, Any] | None, normal_retry_limit: int) -> Dict[str, Any]:
        error = _compact_error((mission or {}).get("error") or job.get("error"))
        low = error.lower()
        failure_kind = str(job.get("failure_kind") or "").strip().upper()
        if is_context_admission_failure(error):
            failure_kind = "CONTEXT"
        elif "qa revision limit exceeded" in low or "revision limit exceeded" in low:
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
        if failure_kind == "CONTEXT":
            disposition = "CONTEXT_GATE"
        elif failure_kind in TRANSIENT_FAILURE_KINDS:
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

    def _write_remediation_packet(self, row: Dict[str, Any]):
        signature = str(row.get("failure_signature") or "")
        if not signature:
            return
        packet = {
            "version": 2,
            "failure_signature": signature,
            "pack_id": row.get("pack_id"),
            "failure_kind": row.get("failure_kind"),
            "disposition": row.get("disposition"),
            "agent_id": row.get("agent_id"),
            "stage_id": row.get("stage_id"),
            "state": row.get("state"),
            "source_job_id": row.get("source_job_id"),
            "source_mission_id": row.get("source_mission_id"),
            "failure_count": row.get("failure_count"),
            "code_fingerprint": row.get("code_fingerprint"),
            "canary_job_id": row.get("canary_job_id"),
            "canary_baseline": _json(row.get("canary_baseline_json"), None),
            "reason": row.get("reason"),
            "updated_at": row.get("updated_at"),
            "truth_boundary": (
                "Local engineering remediation only. Do not bypass approvals, submit applications, "
                "send outreach, make payments, publish externally, or certify applicant/legal facts."
            ),
        }
        if row.get("state") == "CONTEXT_BLOCKED":
            packet["automatic_canary_eligible"] = False
            packet["instruction"] = CONTEXT_GATE_INSTRUCTION
        target = self.remediation_dir / f"{signature}.json"
        tmp = target.with_name(f".{target.name}.tmp")
        try:
            tmp.write_text(json.dumps(packet, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            tmp.replace(target)
        except Exception:
            try:
                target.write_text(json.dumps(packet, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            except Exception:
                pass
            try:
                if tmp.exists():
                    tmp.unlink()
            except Exception:
                pass

    def _pause_matching_schedules(self, signature: str, pack_id: str, schedules: list[Dict[str, Any]], *, context_gate=False) -> bool:
        try:
            result = self.automation.hold_schedules(pack_id, signature)
            if result.get("created"):
                kind = "CONTEXT_HOLD" if context_gate else "SCHEDULE_QUARANTINE"
                reason = "context eligibility refusal" if context_gate else "engineering failure"
                self._record_event(kind, "", f"held schedules for {pack_id} after repeated {reason} {signature}")
            return True
        except Exception as exc:
            self._record_event("SCHEDULE_QUARANTINE_ERROR", "", f"could not hold schedules for {pack_id}: {exc}")
            return False

    def _restore_quarantined_schedules(self, signature: str) -> bool:
        try:
            result = self.automation.release_schedule_hold(signature)
            for schedule_id in result.get("reopened_schedule_ids", []):
                self._record_event("SCHEDULE_REOPEN", "", f"re-enabled schedule {schedule_id} after all recovery holds cleared")
            return True
        except Exception as exc:
            # Keep the completed canary pending until its hold release succeeds.
            # Reconciliation after a restart retries this idempotent queue action.
            self._record_event("SCHEDULE_REOPEN_ERROR", "", f"could not release hold {signature}: {exc}")
            return False

    @staticmethod
    def _failure_job_ids(con, signature: str) -> set[str]:
        return {
            str(row[0]) for row in con.execute(
                """SELECT job_id FROM observations WHERE failure_signature=?
                   AND job_state='FAILED'
                   AND disposition IN ('ENGINEERING','REVIEW','TUNE_BUDGET')""",
                (signature,),
            )
        }

    @staticmethod
    def _valid_canary_baseline(value, fingerprint: str):
        baseline = _json(value, None)
        if not isinstance(baseline, dict) or baseline.get("fingerprint") != fingerprint:
            return None
        for key in ("job_ids", "invalidated_by_job_ids"):
            ids = baseline.get(key)
            if not isinstance(ids, list) or any(not isinstance(x, str) or not x for x in ids):
                return None
            if len(ids) != len(set(ids)):
                return None
        return baseline if baseline["job_ids"] else None

    def _resolved_context_jobs(self, con):
        """Resolution covers exact persisted identities, never cross-kind counts."""
        resolved = set()
        for row in con.execute("""SELECT pack_id,reason,code_fingerprint,canary_baseline_json
                               FROM quarantines WHERE state='RESOLVED'
                               UNION ALL SELECT pack_id,reason,code_fingerprint,canary_baseline_json
                               FROM context_resolutions"""):
            if not is_context_admission_failure(row['reason']):
                continue
            baseline = self._valid_canary_baseline(row['canary_baseline_json'], row['code_fingerprint'])
            if baseline is None or baseline['invalidated_by_job_ids']:
                continue
            signature = self._failure_signature(row['pack_id'], 'CONTEXT', row['reason'])
            resolved.update((job_id, signature) for job_id in baseline['job_ids'])
        return resolved

    def _canary_baseline(self, signature: str, fingerprint: str, *, prepare=False):
        """Freeze evidence before dispatch; later new job identities invalidate it durably."""
        with closing(self._connect()) as con, con:
            con.execute("BEGIN IMMEDIATE")
            row = con.execute(
                "SELECT canary_baseline_json FROM quarantines WHERE failure_signature=?", (signature,),
            ).fetchone()
            stored = row[0] if row else ""
            raw = _json(stored, None)
            baseline = self._valid_canary_baseline(raw, fingerprint)
            prior_fingerprint = str(raw.get("fingerprint") or "") if isinstance(raw, dict) else ""
            prior = self._valid_canary_baseline(raw, prior_fingerprint) if prior_fingerprint else None
            if prepare and (not stored or prior is not None and prior_fingerprint != fingerprint):
                baseline = {"fingerprint": fingerprint,
                            "job_ids": sorted(self._failure_job_ids(con, signature)),
                            "invalidated_by_job_ids": []}
                baseline = self._valid_canary_baseline(baseline, fingerprint)
            if baseline is None:
                return None
            new_ids = self._failure_job_ids(con, signature) - set(baseline["job_ids"])
            baseline["invalidated_by_job_ids"] = sorted(set(baseline["invalidated_by_job_ids"]) | new_ids)
            encoded = json.dumps(baseline, sort_keys=True)
            if not row or row[0] != encoded:
                con.execute("UPDATE quarantines SET canary_baseline_json=? WHERE failure_signature=?",
                            (encoded, signature))
            return baseline

    def _reject_canary_evidence(self, signature: str, fingerprint: str, job_id: str, baseline):
        reason = ("new distinct failure observations arrived after canary evidence was frozen"
                  if baseline and baseline["invalidated_by_job_ids"]
                  else "canary has no valid persisted failure baseline")
        with closing(self._connect()) as con, con:
            con.execute("""UPDATE quarantines SET state='ACTIVE',canary_job_id=NULL,
                        code_fingerprint=?,reason=?,
                        canary_baseline_json=CASE WHEN ? THEN '' ELSE canary_baseline_json END,
                        updated_at=CURRENT_TIMESTAMP WHERE failure_signature=?""",
                        (fingerprint, reason, baseline is None, signature))
        self._record_event("CANARY_EVIDENCE_REJECTED", job_id,
                           f"{reason}; quarantine {signature} requires another loaded repair")

    def _create_or_update_quarantines(
        self,
        *,
        jobs: list[Dict[str, Any]],
        schedules: list[Dict[str, Any]],
        current_fingerprint: str,
    ):
        # Legacy versions classified context refusals as ordinary engineering
        # failures. Preserve their hold IDs and any in-flight canary identity,
        # but never interpret a later source fingerprint as model eligibility.
        with closing(self._connect()) as con, con:
            # Preserve a valid historical resolution before a later recurrence
            # updates that quarantine row's current state/fingerprint. Only its
            # exact old job IDs remain resolved; new identities never inherit it.
            for row in con.execute("""SELECT pack_id,reason,code_fingerprint,canary_baseline_json
                                   FROM quarantines WHERE state='RESOLVED'""").fetchall():
                if not is_context_admission_failure(row['reason']):
                    continue
                baseline = self._valid_canary_baseline(row['canary_baseline_json'], row['code_fingerprint'])
                if baseline is None or baseline['invalidated_by_job_ids']:
                    continue
                proof = dict(row)
                digest = hashlib.sha256(json.dumps(proof, sort_keys=True).encode()).hexdigest()
                con.execute('INSERT OR IGNORE INTO context_resolutions VALUES(?,?,?,?,?)',
                            (digest, proof['pack_id'], proof['reason'], proof['code_fingerprint'], proof['canary_baseline_json']))
            # Upgrade durable history, including jobs outside the display window,
            # before comparing a current context signature with legacy evidence.
            for row in con.execute("""SELECT job_id,pack_id,error FROM observations
                                   WHERE instr(lower(error),'context_admission_blocked:')>0
                                   AND (COALESCE(failure_kind,'')<>'CONTEXT'
                                   OR COALESCE(disposition,'')<>'CONTEXT_GATE')""").fetchall():
                con.execute("""UPDATE observations SET failure_kind='CONTEXT',disposition='CONTEXT_GATE',
                            failure_signature=? WHERE job_id=?""",
                            (self._failure_signature(row['pack_id'], 'CONTEXT', row['error']), row['job_id']))
            for row in con.execute("SELECT failure_signature,reason FROM quarantines WHERE state IN ('ACTIVE','CANARY_RUNNING')").fetchall():
                if is_context_admission_failure(row['reason']):
                    con.execute("""UPDATE quarantines SET state='CONTEXT_BLOCKED',
                                failure_kind='CONTEXT',disposition='CONTEXT_GATE',
                                updated_at=CURRENT_TIMESTAMP WHERE failure_signature=?""",
                                (row['failure_signature'],))
        with closing(self._connect()) as con:
            resolved_context_jobs = self._resolved_context_jobs(con)
            repeated = con.execute(
                """
                SELECT failure_signature,pack_id,failure_kind,disposition,
                       COUNT(*) AS failures,MAX(last_seen) AS last_seen
                FROM observations
                WHERE failure_signature<>'' AND disposition IN ('ENGINEERING','REVIEW','TUNE_BUDGET','CONTEXT_GATE')
                GROUP BY failure_signature,pack_id,failure_kind,disposition
                HAVING COUNT(*)>=?
                """,
                (self.quarantine_threshold,),
            ).fetchall()

        by_id = {str(x.get("id") or ""): x for x in jobs}
        for group in repeated:
            observed_signature = str(group["failure_signature"])
            signature = observed_signature
            pack_id = str(group["pack_id"])
            context_gate = group["disposition"] == "CONTEXT_GATE"
            with closing(self._connect()) as con:
                if context_gate:
                    ids = {str(row[0]) for row in con.execute(
                        "SELECT job_id FROM observations WHERE failure_signature=? AND job_state='FAILED'",
                        (observed_signature,))}
                    if not ids or all((job_id, observed_signature) in resolved_context_jobs for job_id in ids):
                        continue
                existing = con.execute(
                    "SELECT * FROM quarantines WHERE failure_signature=?",
                    (signature,),
                ).fetchone()
                if not existing and context_gate:
                    # Reuse a migrated legacy hold rather than creating a
                    # second owner for the same normalized context refusal.
                    for row in con.execute("SELECT * FROM quarantines WHERE pack_id=? AND state IN ('CONTEXT_BLOCKED','RESOLVED')", (pack_id,)).fetchall():
                        if self._failure_signature(pack_id, 'CONTEXT', row['reason']) == observed_signature:
                            existing = row
                            signature = str(row['failure_signature'])
                            break
                latest = con.execute(
                    """
                    SELECT * FROM observations
                    WHERE failure_signature=?
                    ORDER BY last_seen DESC LIMIT 1
                    """,
                    (observed_signature,),
                ).fetchone()
            if not latest:
                continue

            source_job = by_id.get(str(latest["job_id"] or "")) or {}
            source_params_json = source_job.get("params_json")
            if isinstance(source_params_json, dict):
                source_params_json = json.dumps(source_params_json)
            source_inputs_json = source_job.get("inputs_json")
            if isinstance(source_inputs_json, list):
                source_inputs_json = json.dumps(source_inputs_json)
            source_priority = int(source_job.get("priority") or 50)

            if not existing:
                with closing(self._connect()) as con, con:
                    con.execute(
                        """
                        INSERT INTO quarantines(
                          failure_signature,pack_id,failure_kind,disposition,agent_id,stage_id,
                          state,source_job_id,source_mission_id,code_fingerprint,
                          source_params_json,source_inputs_json,source_priority,failure_count,reason
                        ) VALUES(?,?,?,?,?,?, ?,?,?,?,?,?,?,?,?)
                        """,
                        (
                            signature,
                            pack_id,
                            str(group["failure_kind"] or ""),
                            str(group["disposition"] or ""),
                            str(latest["agent_id"] or ""),
                            str(latest["stage_id"] or ""),
                            "CONTEXT_BLOCKED" if context_gate else "ACTIVE",
                            str(latest["job_id"] or ""),
                            str(latest["mission_id"] or ""),
                            self._loaded_source_fingerprint,
                            str(source_params_json or "{}"),
                            str(source_inputs_json or "[]"),
                            source_priority,
                            int(group["failures"] or 0),
                            str(latest["error"] or "")[:1200],
                        ),
                    )
                self._record_event(
                    "CONTEXT_BLOCKED" if context_gate else "QUARANTINE",
                    str(latest["job_id"] or ""),
                    f"held {pack_id} signature {signature} after {group['failures']} repeated "
                    + ("context refusals" if context_gate else "engineering failures"),
                )
            else:
                reactivate = bool(
                    str(existing["state"] or "") == "RESOLVED"
                    and (context_gate or int(group["failures"] or 0) > int(existing["resolved_failure_count"] or 0))
                )
                with closing(self._connect()) as con, con:
                    con.execute(
                        """
                        UPDATE quarantines SET
                          failure_count=?,source_job_id=?,source_mission_id=?,
                          agent_id=?,stage_id=?,reason=?,
                          source_params_json=CASE WHEN ?<>'' THEN ? ELSE source_params_json END,
                          source_inputs_json=CASE WHEN ?<>'' THEN ? ELSE source_inputs_json END,
                          source_priority=?,
                          state=CASE WHEN ? THEN 'CONTEXT_BLOCKED' WHEN ? THEN 'ACTIVE' ELSE state END,
                          failure_kind=CASE WHEN ? THEN 'CONTEXT' ELSE failure_kind END,
                          disposition=CASE WHEN ? THEN 'CONTEXT_GATE' ELSE disposition END,
                          resolved_at=CASE WHEN ? THEN NULL ELSE resolved_at END,
                          canary_job_id=CASE WHEN ? THEN NULL ELSE canary_job_id END,
                          code_fingerprint=CASE WHEN ? THEN ? ELSE code_fingerprint END,
                          updated_at=CURRENT_TIMESTAMP
                        WHERE failure_signature=?
                        """,
                        (
                            int(group["failures"] or 0),
                            str(latest["job_id"] or ""),
                            str(latest["mission_id"] or ""),
                            str(latest["agent_id"] or ""),
                            str(latest["stage_id"] or ""),
                            str(latest["error"] or "")[:1200],
                            str(source_params_json or ""), str(source_params_json or ""),
                            str(source_inputs_json or ""), str(source_inputs_json or ""),
                            source_priority,
                            int(context_gate),
                            1 if reactivate else 0,
                            int(context_gate), int(context_gate),
                            1 if reactivate else 0,
                            1 if reactivate else 0,
                            1 if reactivate else 0,
                            self._loaded_source_fingerprint,
                            signature,
                        ),
                    )
                if reactivate:
                    self._record_event(
                        "QUARANTINE_REOPEN",
                        str(latest["job_id"] or ""),
                        f"failure signature {signature} recurred after prior canary success; quarantine reactivated",
                    )

        # Canary lifecycle.
        # Catch a legacy context signature reactivated by old observations in
        # this same cycle before considering any recovery or schedule release.
        with closing(self._connect()) as con, con:
            con.execute("""UPDATE quarantines SET state='CONTEXT_BLOCKED',
                        failure_kind='CONTEXT',disposition='CONTEXT_GATE',updated_at=CURRENT_TIMESTAMP
                        WHERE state IN ('ACTIVE','CANARY_RUNNING')
                        AND instr(lower(reason),'context_admission_blocked:')>0""")
        with closing(self._connect()) as con:
            rows = [dict(x) for x in con.execute(
                "SELECT * FROM quarantines WHERE state IN ('ACTIVE','CANARY_RUNNING','CONTEXT_BLOCKED') ORDER BY updated_at ASC"
            ).fetchall()]

        # Install every active owner before releasing any successful canary.
        # The queue owns both holds and schedule state in one durable transaction.
        blocked_packs = set()
        for quarantine in rows:
            if not self._pause_matching_schedules(str(quarantine["failure_signature"]), str(quarantine["pack_id"]), schedules,
                                                  context_gate=quarantine['state'] == 'CONTEXT_BLOCKED'):
                blocked_packs.add(str(quarantine["pack_id"]))

        for quarantine in rows:
            signature = str(quarantine["failure_signature"])
            if str(quarantine["pack_id"]) in blocked_packs:
                continue
            state = str(quarantine["state"])
            if state == "CONTEXT_BLOCKED":
                continue
            canary_job_id = str(quarantine.get("canary_job_id") or "")
            saved = _json(quarantine.get("canary_baseline_json"), {})
            saved_fingerprint = str(saved.get("fingerprint") or "") if isinstance(saved, dict) else ""
            if saved_fingerprint:
                # Observe invalidation even while disk edits defer recovery or the
                # canary is absent from the bounded queue snapshot.
                self._canary_baseline(signature, saved_fingerprint)
            current_fingerprint = self._code_fingerprint()
            if not self._runtime_source_is_current(current_fingerprint):
                # Do not consume a repair or accept an old canary's outcome while
                # this process still runs cached Python/registry definitions.
                self._defer_source_recovery(current_fingerprint)
                continue
            if state == "ACTIVE":
                # A queue commit can precede the supervisor's CANARY_RUNNING write.
                # Adopt that exact job before considering a newer source version.
                finder = getattr(self.automation, "find_job_by_idempotency_key", None)
                pending = None
                pending_fingerprint = ""
                for candidate in dict.fromkeys((saved_fingerprint, current_fingerprint)):
                    if not candidate or candidate == quarantine["code_fingerprint"]:
                        continue
                    key = f"agent-supervisor:{signature}:canary:{candidate}"
                    pending = finder(key) if finder else next((j for j in jobs if j.get("idempotency_key") == key), None)
                    if pending:
                        pending_fingerprint = candidate
                        break
                if pending:
                    canary_job_id = str(pending["id"])
                    by_id[canary_job_id] = pending
                    with closing(self._connect()) as con, con:
                        con.execute("""UPDATE quarantines SET state='CANARY_RUNNING',
                                    code_fingerprint=?,canary_job_id=?,updated_at=CURRENT_TIMESTAMP
                                    WHERE failure_signature=?""", (pending_fingerprint, canary_job_id, signature))
                    quarantine["code_fingerprint"] = pending_fingerprint
                    state = "CANARY_RUNNING"
                    self._record_event("CANARY_ADOPTED", canary_job_id,
                                       f"adopted persisted queue attempt for quarantine {signature}")
            if state == "CANARY_RUNNING":
                baseline = self._canary_baseline(signature, str(quarantine["code_fingerprint"]))
                canary = by_id.get(canary_job_id)
                if not canary and hasattr(self.automation, "get_job"):
                    try:
                        canary = self.automation.get_job(canary_job_id)
                    except (KeyError, ValueError):
                        pass
                if not canary:
                    continue
                cstate = str(canary.get("state") or "")
                if str(quarantine.get("code_fingerprint") or "") != self._loaded_source_fingerprint:
                    if cstate not in TERMINAL_STATES:
                        continue
                    # A restart adopted newer code/config than this canary
                    # attempted. Its terminal outcome cannot validate that repair.
                    with closing(self._connect()) as con, con:
                        con.execute(
                            """
                            UPDATE quarantines SET state='ACTIVE',canary_job_id=NULL,
                              canary_baseline_json=CASE WHEN ? THEN '' ELSE canary_baseline_json END,
                              updated_at=CURRENT_TIMESTAMP WHERE failure_signature=?
                            """,
                            (baseline is None, signature),
                        )
                    self._record_event(
                        "CANARY_SUPERSEDED",
                        canary_job_id,
                        f"old canary cannot validate the loaded repair for quarantine {signature}",
                    )
                    state = "ACTIVE"
                elif cstate == "COMPLETE":
                    if baseline is None or baseline["invalidated_by_job_ids"]:
                        self._reject_canary_evidence(signature, str(quarantine["code_fingerprint"]), canary_job_id, baseline)
                        continue
                    if not self._restore_quarantined_schedules(signature):
                        continue
                    with closing(self._connect()) as con, con:
                        con.execute(
                            """
                            UPDATE quarantines SET state='RESOLVED',resolved_at=CURRENT_TIMESTAMP,
                              resolved_failure_count=failure_count,updated_at=CURRENT_TIMESTAMP
                            WHERE failure_signature=?
                            """,
                            (signature,),
                        )
                    self._record_event(
                        "CANARY_PASS",
                        canary_job_id,
                        f"canary passed; resolved quarantine {signature}; remaining holds and operator pauses remain authoritative",
                    )
                    continue
                elif cstate in {"FAILED", "CANCELLED", "SKIPPED"}:
                    with closing(self._connect()) as con, con:
                        con.execute(
                            """
                            UPDATE quarantines SET state='ACTIVE',canary_job_id=NULL,
                              updated_at=CURRENT_TIMESTAMP
                            WHERE failure_signature=?
                            """,
                            (signature,),
                        )
                    self._record_event(
                        "CANARY_FAIL",
                        canary_job_id,
                        f"canary did not complete; quarantine {signature} remains active until another code/config change",
                    )
                    continue
                else:
                    continue

            if str(quarantine.get("code_fingerprint") or "") == current_fingerprint:
                continue

            source_job_id = str(quarantine.get("source_job_id") or "")
            source = by_id.get(source_job_id) or {}
            # Do not canary human/external gates. Only quarantines created from local
            # engineering/review dispositions reach this branch.
            try:
                params = _json(source.get("params_json") or quarantine.get("source_params_json"), {})
                inputs = _json(source.get("inputs_json") or quarantine.get("source_inputs_json"), [])
                priority = min(100, int(source.get("priority") or quarantine.get("source_priority") or 50) + 7)
                baseline = self._canary_baseline(signature, current_fingerprint, prepare=True)
                if baseline is None or baseline["invalidated_by_job_ids"]:
                    self._reject_canary_evidence(signature, current_fingerprint, "", baseline)
                    continue
                canary = self.automation.enqueue(
                    str(source.get("pack_id") or quarantine.get("pack_id") or ""),
                    params,
                    inputs,
                    priority=priority,
                    idempotency_key=f"agent-supervisor:{signature}:canary:{current_fingerprint}",
                )
                canary_id = str(canary.get("id") or "")
                with closing(self._connect()) as con, con:
                    con.execute(
                        """
                        UPDATE quarantines SET state='CANARY_RUNNING',
                          code_fingerprint=?,canary_job_id=?,updated_at=CURRENT_TIMESTAMP
                        WHERE failure_signature=?
                        """,
                        (current_fingerprint, canary_id, signature),
                    )
                self._record_event(
                    "CANARY_START",
                    canary_id,
                    f"code/config changed; launched one canary for quarantined {source.get('pack_id') or quarantine.get('pack_id')} signature {signature}",
                )
            except Exception as exc:
                self._record_event(
                    "CANARY_ERROR",
                    source_job_id,
                    f"could not launch canary for quarantine {signature}: {exc}",
                )

        with closing(self._connect()) as con:
            packets = [dict(x) for x in con.execute(
                "SELECT * FROM quarantines ORDER BY updated_at DESC LIMIT 80"
            ).fetchall()]
        for row in packets:
            self._write_remediation_packet(row)

    def reconcile(self) -> Dict[str, Any]:
        with self.lock:
            return self._reconcile()

    def _reconcile(self) -> Dict[str, Any]:
        snap = self.automation.snapshot(job_limit=self.job_limit)
        jobs = list(snap.get("jobs") or [])
        schedules = list(snap.get("schedules") or [])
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

        current_fingerprint = self._code_fingerprint()
        self._create_or_update_quarantines(
            jobs=jobs,
            schedules=schedules,
            current_fingerprint=current_fingerprint,
        )
        return {
            "observed_jobs": len(jobs),
            "recoveries": recoveries,
            "code_fingerprint": current_fingerprint,
        }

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
                row = stats.setdefault(
                    agent,
                    {"steps": 0, "completed_steps": 0, "failed_missions": 0, "revision_steps": 0},
                )
                row["steps"] += 1
                if str(step.get("status") or "").upper() == "COMPLETE":
                    row["completed_steps"] += 1
                if int(step.get("revision") or 0) > 0:
                    row["revision_steps"] += 1
            if str(mission.get("status") or "").upper() == "FAILED" and steps:
                agent = str(steps[-1].get("agent_id") or steps[-1].get("agent") or "").lower()
                if agent:
                    stats.setdefault(
                        agent,
                        {"steps": 0, "completed_steps": 0, "failed_missions": 0, "revision_steps": 0},
                    )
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
            con.execute('BEGIN')
            resolved_context_jobs = self._resolved_context_jobs(con)
            con.create_function('context_job_resolved', 2,
                                lambda job_id, signature: int((job_id, signature) in resolved_context_jobs))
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
            quarantines = [
                dict(x)
                for x in con.execute(
                    "SELECT * FROM quarantines ORDER BY updated_at DESC LIMIT 50"
                ).fetchall()
            ]
            context_where = """job_state='FAILED' AND disposition='CONTEXT_GATE'
                            AND context_job_resolved(job_id,failure_signature)=0"""
            context_block_count = int(con.execute('SELECT COUNT(*) FROM observations WHERE ' + context_where).fetchone()[0])
            context_blocks = [dict(row) for row in con.execute(
                'SELECT * FROM observations WHERE ' + context_where + ' ORDER BY last_seen DESC LIMIT 80')]
            context_hold_count = int(con.execute("SELECT COUNT(*) FROM quarantines WHERE state='CONTEXT_BLOCKED'").fetchone()[0])
            context_holds = [dict(row) for row in con.execute(
                "SELECT * FROM quarantines WHERE state='CONTEXT_BLOCKED' ORDER BY updated_at DESC LIMIT 50")]

        engineering = [
            x for x in observations
            if x.get("job_state") == "FAILED"
            and x.get("disposition") in {"ENGINEERING", "REVIEW", "TUNE_BUDGET"}
        ]
        human = [
            x for x in observations
            if x.get("job_state") == "FAILED" and x.get("disposition") == "HUMAN_GATE"
        ]
        open_jobs = [x for x in jobs if str(x.get("state") or "") in OPEN_STATES]
        active_quarantines = [x for x in quarantines if x.get("state") in QUARANTINE_STATES]

        if active_quarantines:
            q = active_quarantines[0]
            next_action = {
                "class": "QUARANTINE",
                "failure_signature": q.get("failure_signature"),
                "pack_id": q.get("pack_id"),
                "state": q.get("state"),
                "failure_kind": q.get("failure_kind"),
                "instruction": (
                    "Affected scheduled lane is paused. Repair code/config; Supervisor will launch one canary "
                    "after the fingerprint changes and reopen the lane only if the canary completes."
                ),
            }
        elif context_block_count or context_hold_count:
            blocked = (context_blocks or context_holds)[0]
            next_action = {
                "class": "CONTEXT_GATE", "job_id": blocked.get('job_id') or blocked.get('source_job_id'),
                "pack_id": blocked.get('pack_id'), "failure_kind": "CONTEXT",
                "instruction": CONTEXT_GATE_INSTRUCTION,
            }
        elif engineering:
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

        current_fingerprint = self._code_fingerprint()
        runtime_source_current = self._runtime_source_is_current(current_fingerprint)
        agent_policy_current = self.permissions.source_is_current() if self.permissions is not None else None
        if not runtime_source_current and active_quarantines:
            next_action = {
                "class": "RUNTIME_RELOAD",
                "instruction": (
                    "Source/config on disk differs from the loaded runtime. Wait for active work to finish, "
                    "then safely restart the process before canary recovery."
                ),
            }

        return {
            "version": 2,
            "active": bool(self.thread and self.thread.is_alive()),
            "tick_seconds": self.tick_seconds,
            "quarantine_threshold": self.quarantine_threshold,
            "code_fingerprint": current_fingerprint,
            "loaded_source_fingerprint": self._loaded_source_fingerprint,
            "runtime_source_current": runtime_source_current,
            "agent_policy_current": agent_policy_current,
            "queue_counts": snap.get("counts") or {},
            "agent_health": self._agent_health(missions),
            "pack_health": self._pack_health(jobs),
            "yield": summarize_yield(jobs, missions),
            "recent_failures": observations,
            "repeated_failure_signatures": repeated,
            "quarantines": quarantines,
            "active_quarantines": active_quarantines,
            "context_blocks": context_blocks,
            "context_holds": context_holds,
            "context_block_count": context_block_count,
            "context_hold_count": context_hold_count,
            "context_counts_scope": "all_durable_rows",
            "advisory_quarantine": active_quarantines,
            "recoveries": recovery_rows,
            "events": events,
            "next_action": next_action,
            "truth_boundary": (
                "Supervisor may observe local jobs, classify failures, pause/reopen matching local schedules, "
                "and queue bounded local recovery/canary work. It never sends outreach, submits applications, "
                "approves external actions, certifies legal statements, spends money, publishes externally, "
                "or records payment."
            ),
        }
