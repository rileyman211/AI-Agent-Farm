from __future__ import annotations

from .provider_lifecycle import pending_provider_runs
from .provider_context import is_context_admission_failure

import json
import math
import os
import re
import sqlite3
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from .packs import WorkflowPackRegistry
from .passive_publish import PassivePublishPacketBuilder
from .short_video_review import ShortVideoReviewBuilder
from .state import utcnow

OPEN_JOB_STATES = {'QUEUED', 'STARTING', 'RUNNING', 'WAITING_HUMAN', 'PAUSED'}
TERMINAL_JOB_STATES = {'COMPLETE', 'FAILED', 'CANCELLED', 'SKIPPED'}
ACTIVE_JOB_STATES = {'STARTING', 'RUNNING'}
HUMAN_MISSION_STATES = {'AWAITING_APPROVAL', 'AWAITING_ACTION_APPROVAL', 'ACTION_REVIEW'}


def _dt(value: str | None) -> Optional[datetime]:
    if not value:
        return None
    try:
        d = datetime.fromisoformat(value.replace('Z', '+00:00'))
        return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
    except Exception:
        return None


def _iso(d: datetime) -> str:
    return d.astimezone(timezone.utc).isoformat()


class QueueError(ValueError):
    pass


class ClosingConnection(sqlite3.Connection):
    def __exit__(self, exc_type, exc, tb):
        try:
            return super().__exit__(exc_type, exc, tb)
        finally:
            self.close()


class AutomationQueue:
    """Durable queue + conservative scheduler.

    Scheduled fires are idempotent on (schedule_id, scheduled_for). Scheduled missions may run
    unattended until a human gate, but the queue never calls approve()/approve_external_actions().
    """

    def __init__(self, path: Path, packs: WorkflowPackRegistry, engine, store, *, max_concurrency: int = 1, tick_seconds: float = 1.0):
        self.path = path
        self.packs = packs
        self.engine = engine
        self.store = store
        self.max_concurrency = max(1, min(8, int(max_concurrency or 1)))
        self.tick_seconds = max(0.2, float(tick_seconds))
        self.transient_retries = max(0, min(3, int(os.environ.get('ULTRON_TRANSIENT_JOB_RETRIES', '1') or 1)))
        self.passive_publish = PassivePublishPacketBuilder()
        self.short_video_review = ShortVideoReviewBuilder(self.path.parent.parent)
        self._short_video_review_failures: set[str] = set()
        self._short_video_review_inflight: set[str] = set()
        self._short_video_review_lock = threading.RLock()
        self.lock = threading.RLock()
        self.stop_event = threading.Event()
        self.thread: threading.Thread | None = None
        self._init_db()
        self._recover()
        # Register this in-process controller for atomic proposal admission.
        if hasattr(engine, '_automation_queues'):
            engine._automation_queues.append(self)

    def _connect(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        con = sqlite3.connect(self.path, timeout=10, factory=ClosingConnection)
        con.row_factory = sqlite3.Row
        con.execute('PRAGMA journal_mode=WAL')
        con.execute('PRAGMA synchronous=FULL')
        return con


    def _live_distribution_context(self) -> Dict[str, Any]:
        """Read the host-owned live distribution route, if one is configured."""
        path = self.path.parent.parent / 'config' / 'live_distribution.json'
        if not path.is_file():
            return {}
        try:
            raw = json.loads(path.read_text(encoding='utf-8'))
        except Exception:
            return {}
        if not isinstance(raw, dict) or not raw.get('enabled'):
            return {}
        # A published checkout is NOT a verified delivery route. Never give
        # distribution agents a buyer CTA for an unverified post-payment file.
        fulfillment = raw.get('fulfillment') or {}
        if fulfillment.get('mode') == 'post_payment_redirect':
            target = str(fulfillment.get('url') or '').lower()
            if (not fulfillment.get('verified_public_download')
                    or not target.startswith('https://')
                    or 'github.com/rileyman211/ai-agent-farm/' in target):
                return {}
        return raw

    def _init_db(self):
        with self._connect() as con:
            con.executescript('''
            CREATE TABLE IF NOT EXISTS jobs (
              id TEXT PRIMARY KEY, pack_id TEXT NOT NULL, params_json TEXT NOT NULL, inputs_json TEXT NOT NULL,
              priority INTEGER NOT NULL DEFAULT 50, state TEXT NOT NULL, created_at TEXT NOT NULL,
              updated_at TEXT NOT NULL, started_at TEXT, finished_at TEXT, mission_id TEXT,
              error TEXT, schedule_id TEXT, scheduled_for TEXT, idempotency_key TEXT UNIQUE, compiled_json TEXT,
              retry_count INTEGER NOT NULL DEFAULT 0
            );
            CREATE INDEX IF NOT EXISTS jobs_state_priority ON jobs(state, priority DESC, created_at ASC);
            CREATE TABLE IF NOT EXISTS schedules (
              id TEXT PRIMARY KEY, name TEXT NOT NULL, pack_id TEXT NOT NULL, params_json TEXT NOT NULL,
              enabled INTEGER NOT NULL, kind TEXT NOT NULL, interval_minutes INTEGER, run_at TEXT,
              next_run_at TEXT, last_run_at TEXT, last_job_id TEXT, runs_count INTEGER NOT NULL DEFAULT 0,
              max_runs INTEGER, priority INTEGER NOT NULL DEFAULT 50, overlap_policy TEXT NOT NULL DEFAULT 'SKIP_IF_OPEN', created_at TEXT NOT NULL, updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS schedule_quarantine_holds (
              pack_id TEXT NOT NULL, hold_id TEXT NOT NULL,
              PRIMARY KEY(pack_id, hold_id)
            );
            CREATE TABLE IF NOT EXISTS scheduler_events (
              id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT NOT NULL, kind TEXT NOT NULL, schedule_id TEXT, job_id TEXT, message TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS etsy_demand_history (
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              mission_id TEXT NOT NULL,
              checked_at TEXT NOT NULL,
              candidate_id TEXT NOT NULL,
              product_name TEXT NOT NULL DEFAULT '',
              niche TEXT NOT NULL DEFAULT '',
              score REAL NOT NULL DEFAULT 0,
              decision TEXT NOT NULL DEFAULT '',
              evidence_json TEXT NOT NULL DEFAULT '[]',
              visible_competition TEXT NOT NULL DEFAULT '',
              visible_price_band TEXT NOT NULL DEFAULT '',
              recorded_at TEXT NOT NULL,
              UNIQUE(mission_id,candidate_id)
            );
            CREATE INDEX IF NOT EXISTS etsy_demand_candidate_time
              ON etsy_demand_history(candidate_id, recorded_at DESC);
            CREATE TABLE IF NOT EXISTS service_demand_history (
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              mission_id TEXT NOT NULL,
              checked_at TEXT NOT NULL,
              service_id TEXT NOT NULL,
              service_name TEXT NOT NULL DEFAULT '',
              score REAL NOT NULL DEFAULT 0,
              decision TEXT NOT NULL DEFAULT '',
              evidence_json TEXT NOT NULL DEFAULT '[]',
              visible_competition TEXT NOT NULL DEFAULT '',
              visible_price_band TEXT NOT NULL DEFAULT '',
              current_price TEXT NOT NULL DEFAULT '',
              premium_price TEXT NOT NULL DEFAULT '',
              recorded_at TEXT NOT NULL,
              UNIQUE(mission_id,service_id)
            );
            CREATE INDEX IF NOT EXISTS service_demand_service_time
              ON service_demand_history(service_id, recorded_at DESC);
            ''')
            columns = {str(row['name']) for row in con.execute('PRAGMA table_info(jobs)').fetchall()}
            if 'retry_count' not in columns:
                con.execute('ALTER TABLE jobs ADD COLUMN retry_count INTEGER NOT NULL DEFAULT 0')
            schedule_columns = {str(row['name']) for row in con.execute('PRAGMA table_info(schedules)').fetchall()}
            if 'priority' not in schedule_columns:
                con.execute('ALTER TABLE schedules ADD COLUMN priority INTEGER NOT NULL DEFAULT 50')
            if 'quarantine_restore_enabled' not in schedule_columns:
                con.execute('ALTER TABLE schedules ADD COLUMN quarantine_restore_enabled INTEGER')

    @staticmethod
    def _retryable_transient_error(error: str | None) -> bool:
        msg = str(error or '').lower()
        if not msg or is_context_admission_failure(error):
            return False
        hard_blocks = (
            'cancelled', 'canceled', 'unauthorized', 'http 401', 'http 403',
            'token budget', 'token limit', 'approval', 'payment', 'payout',
            'external action', 'action_review', 'policy', 'permission',
            'requires reconciliation',
        )
        if any(x in msg for x in hard_blocks):
            return False
        transient = (
            'invalid action json',
            'starnet run ended interrupted',
            'starnet async run completed without output',
            'ollama response was empty',
            'starnet unavailable at',
            'ollama unavailable at',
            'may not write workspace path',
            'out-of-scope workspace path',
            'connection reset',
            'connection refused',
            'forcibly closed by the remote host',
            'winerror 10054',
            'connection aborted',
            'timed out',
            'host tool round limit exceeded',
            'did not produce any successful host-observed web research evidence',
            'winerror 5',
            'winerror 32',
            'being used by another process',
            'access is denied',
        )
        return any(x in msg for x in transient)

    @staticmethod
    def _host_code_failure_signature(error: str | None) -> str:
        msg = str(error or '').strip()
        low = msg.lower()
        if not msg:
            return ''
        host_code_markers = (
            " is not defined",
            "syntaxerror",
            "importerror",
            "modulenotfounderror",
            "unboundlocalerror",
            "attributeerror",
            "cannot import name",
            "has no attribute",
        )
        if not any(marker in low for marker in host_code_markers):
            return ''
        normalized = re.sub(r"\b0x[0-9a-f]+\b", "<addr>", low)
        normalized = re.sub(r"\s+", " ", normalized).strip()
        return normalized[:1000]

    def _maybe_trip_schedule_host_code_circuit(self, con, row, error: str | None) -> bool:
        schedule_id = str(row['schedule_id'] or '') if 'schedule_id' in row.keys() else ''
        signature = self._host_code_failure_signature(error)
        if not schedule_id or not signature:
            return False
        previous = con.execute(
            "SELECT error FROM jobs WHERE schedule_id=? AND id<>? AND state='FAILED' AND error IS NOT NULL ORDER BY updated_at DESC LIMIT 1",
            (schedule_id, row['id']),
        ).fetchone()
        if not previous:
            return False
        previous_signature = self._host_code_failure_signature(previous['error'])
        if not previous_signature or previous_signature != signature:
            return False
        con.execute(
            "UPDATE schedules SET enabled=0, updated_at=? WHERE id=? AND enabled=1",
            (utcnow(), schedule_id),
        )
        self._sched_event(
            'CIRCUIT_BREAKER',
            schedule_id,
            row['id'],
            'schedule auto-disabled after two consecutive identical host-code failures; repair code before re-enabling',
            con=con,
        )
        with self.store.lock:
            metrics = self.store.state.setdefault('metrics', {})
            metrics['automation_host_code_circuit_breakers'] = int(
                metrics.get('automation_host_code_circuit_breakers', 0)
            ) + 1
            self.store.save()
        return True

    @staticmethod
    def _mission_safe_for_transient_retry(mission: Dict[str, Any] | None) -> bool:
        if not mission:
            return False
        if mission.get('cancel_requested'):
            return False
        if mission.get('provider_recovery_review_required'):
            return False
        if pending_provider_runs(mission):
            return False
        if mission.get('external_action_plan') or mission.get('external_action_receipts'):
            return False
        steps = mission.get('steps') or []
        # Do not automatically replay a SHIPPING-stage failure. By this point artifacts may
        # already have been packaged and an operator should review rather than risk ambiguity.
        if steps and str(steps[-1].get('agent_id') or '').lower() == 'shipper':
            return False
        return True

    def _queue_transient_retry(self, con, row, mission, *, startup=False) -> bool:
        retries = int(row['retry_count'] or 0) if 'retry_count' in row.keys() else 0
        error = str((mission or {}).get('error') or row['error'] or '')
        if self.transient_retries <= 0 or retries >= self.transient_retries:
            return False
        if not self._retryable_transient_error(error) or not self._mission_safe_for_transient_retry(mission):
            return False
        next_retry = retries + 1
        con.execute(
            """UPDATE jobs
               SET state='QUEUED', mission_id=NULL, retry_count=?, finished_at=NULL,
                   error=?, updated_at=?
               WHERE id=?""",
            (
                next_retry,
                f'Transient retry {next_retry}/{self.transient_retries} queued after: {error}'[:2000],
                utcnow(),
                row['id'],
            ),
        )
        with self.store.lock:
            metrics = self.store.state.setdefault('metrics', {})
            metrics['automation_transient_retries'] = int(metrics.get('automation_transient_retries', 0)) + 1
            self.store.save()
        self.store.event(
            'AUTOMATION_RECOVERY',
            f"{'startup ' if startup else ''}transient retry {next_retry}/{self.transient_retries} queued for {row['pack_id']}",
            job_id=row['id'],
            prior_mission_id=(mission or {}).get('id'),
            error=error[:800],
        )
        return True

    def _recover(self):
        # STARTING without a mission means the host died before mission creation: safe to requeue.
        safe_auto_resume = []
        with self._connect() as con:
            con.execute("UPDATE jobs SET state='QUEUED', updated_at=?, error='Recovered after restart before mission creation' WHERE state='STARTING' AND (mission_id IS NULL OR mission_id='')", (utcnow(),))
            rows = con.execute("SELECT * FROM jobs WHERE state IN ('STARTING','RUNNING','WAITING_HUMAN','PAUSED') AND mission_id IS NOT NULL").fetchall()
            for row in rows:
                self._reconcile_row(con, row)
                mission = self._mission(row['mission_id'])
                if (
                    mission
                    and mission.get('status') == 'RUNNING'
                    and mission.get('run_mode') == 'auto'
                    and not mission.get('step_in_progress')
                    and not mission.get('active_agent')
                    and not mission.get('recovery_required')
                    and not pending_provider_runs(mission)
                ):
                    safe_auto_resume.append(str(mission['id']))
            # Repair a bounded number of already-failed transient jobs from the previous
            # runtime version. This specifically lets an upgraded ULTRON recover red Commander
            # cards caused by malformed local-model JSON/interrupted StarNet runs.
            failed = con.execute(
                "SELECT * FROM jobs WHERE state='FAILED' ORDER BY updated_at DESC LIMIT 12"
            ).fetchall()
            for row in failed:
                mission = self._mission(row['mission_id'])
                self._queue_transient_retry(con, row, mission, startup=True)
            completed_passive = con.execute(
                "SELECT mission_id FROM jobs WHERE pack_id='passive_income_factory' AND state='COMPLETE' AND mission_id IS NOT NULL ORDER BY updated_at DESC LIMIT 20"
            ).fetchall()
            completed_distribution = con.execute(
                "SELECT mission_id FROM jobs WHERE pack_id='passive_distribution_prep' AND state='COMPLETE' AND mission_id IS NOT NULL ORDER BY updated_at DESC LIMIT 20"
            ).fetchall()
            completed_etsy_demand = con.execute(
                "SELECT mission_id FROM jobs WHERE pack_id='etsy_demand_monitor' AND state='COMPLETE' AND mission_id IS NOT NULL ORDER BY updated_at DESC LIMIT 20"
            ).fetchall()
            completed_service_demand = con.execute(
                "SELECT mission_id FROM jobs WHERE pack_id='service_demand_monitor' AND state='COMPLETE' AND mission_id IS NOT NULL ORDER BY updated_at DESC LIMIT 20"
            ).fetchall()
        starter = getattr(self.engine, 'start_auto', None)
        if callable(starter):
            for mission_id in dict.fromkeys(safe_auto_resume):
                starter(mission_id)
                self.store.event('AUTOMATION_RECOVERY', 'resumed safe stage-boundary auto mission after restart', mission_id)
        for row in completed_passive:
            self._queue_passive_distribution_followup(row['mission_id'])
            self._queue_passive_content_followup(row['mission_id'])
        for row in completed_distribution:
            self._ensure_passive_publish_packet(row['mission_id'])
        for row in completed_etsy_demand:
            self._queue_etsy_product_followup(row['mission_id'])
        for row in completed_service_demand:
            self._queue_service_offer_followup(row['mission_id'])

    def start(self):
        if self.thread and self.thread.is_alive():
            return
        self.stop_event.clear()
        self.thread = threading.Thread(target=self._loop, name='ultron-automation-queue', daemon=True)
        self.thread.start()

    def stop(self):
        self.stop_event.set()
        if self.thread and self.thread.is_alive():
            self.thread.join(timeout=3)

    def _loop(self):
        while not self.stop_event.is_set():
            try:
                self.tick()
            except Exception as exc:
                self.store.event('AUTOMATION', f'queue tick error: {exc}')
            self.stop_event.wait(self.tick_seconds)

    def enqueue(self, pack_id: str, params=None, inputs=None, *, priority=50, schedule_id=None, scheduled_for=None, idempotency_key=None) -> Dict[str, Any]:
        compiled = self.packs.compile(pack_id, params or {})
        now = utcnow()
        job_id = str(uuid.uuid4())
        idem = idempotency_key or f'manual:{job_id}'
        try:
            with self._connect() as con:
                con.execute('''INSERT INTO jobs(id,pack_id,params_json,inputs_json,priority,state,created_at,updated_at,schedule_id,scheduled_for,idempotency_key,compiled_json)
                               VALUES(?,?,?,?,?,'QUEUED',?,?,?,?,?,?)''',
                            (job_id, pack_id, json.dumps(params or {}), json.dumps(inputs or []), int(priority), now, now, schedule_id, scheduled_for, idem, json.dumps(compiled)))
        except sqlite3.IntegrityError:
            with self._connect() as con:
                row = con.execute('SELECT * FROM jobs WHERE idempotency_key=?', (idem,)).fetchone()
                if row:
                    return self._job(row)
            raise
        with self.store.lock:
            metrics = self.store.state.setdefault('metrics', {})
            metrics['automation_jobs_queued'] = int(metrics.get('automation_jobs_queued', 0)) + 1
            self.store.save()
        self.store.event('AUTOMATION', f'job queued from pack {pack_id}', job_id=job_id, pack_id=pack_id)
        return self.get_job(job_id)

    def add_schedule(self, name: str, pack_id: str, params=None, *, kind='interval', interval_minutes=None, run_at=None, enabled=True, max_runs=None, priority=50, overlap_policy='SKIP_IF_OPEN') -> Dict[str, Any]:
        self.packs.compile(pack_id, params or {})
        kind = str(kind or '').lower()
        if kind not in {'once', 'interval'}:
            raise QueueError('schedule kind must be once or interval')
        now = datetime.now(timezone.utc)
        if kind == 'once':
            when = _dt(run_at)
            if not when:
                raise QueueError('once schedule requires an ISO run_at timestamp')
            next_run = when
            interval = None
        else:
            interval = int(interval_minutes or 0)
            if interval < 1 or interval > 525600:
                raise QueueError('interval_minutes must be between 1 and 525600')
            next_run = now + timedelta(minutes=interval)
        priority = max(0, min(100, int(priority or 0)))
        policy = str(overlap_policy or 'SKIP_IF_OPEN').upper()
        if policy not in {'SKIP_IF_OPEN', 'QUEUE_ANYWAY'}:
            raise QueueError('overlap_policy must be SKIP_IF_OPEN or QUEUE_ANYWAY')
        sid = str(uuid.uuid4())
        ts = utcnow()
        with self.lock, self._connect() as con:
            con.execute('BEGIN IMMEDIATE')
            held = bool(con.execute('SELECT 1 FROM schedule_quarantine_holds WHERE pack_id=? LIMIT 1', (pack_id,)).fetchone())
            con.execute('''INSERT INTO schedules(id,name,pack_id,params_json,enabled,kind,interval_minutes,run_at,next_run_at,max_runs,priority,overlap_policy,created_at,updated_at,quarantine_restore_enabled)
                           VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)''',
                        (sid, str(name or pack_id)[:120], pack_id, json.dumps(params or {}), 1 if enabled and not held else 0, kind, interval, run_at, _iso(next_run), int(max_runs) if max_runs else None, priority, policy, ts, ts, int(bool(enabled)) if held else None))
        self._sched_event('CREATED', sid, None, f'schedule created for pack {pack_id}')
        return self.get_schedule(sid)

    @staticmethod
    def _schedule_next_run(row):
        next_run = row['next_run_at']
        if not _dt(next_run):
            if row['kind'] == 'interval':
                next_run = _iso(datetime.now(timezone.utc) + timedelta(minutes=int(row['interval_minutes'] or 1)))
            elif row['run_at']:
                next_run = row['run_at']
        return next_run

    def set_schedule_enabled(self, schedule_id: str, enabled: bool) -> Dict[str, Any]:
        with self.lock, self._connect() as con:
            con.execute('BEGIN IMMEDIATE')
            row = con.execute('SELECT * FROM schedules WHERE id=?', (schedule_id,)).fetchone()
            if not row:
                raise QueueError('schedule not found')
            held = bool(con.execute('SELECT 1 FROM schedule_quarantine_holds WHERE pack_id=? LIMIT 1', (row['pack_id'],)).fetchone())
            if enabled and held:
                raise QueueError('schedule is quarantined; all recovery holds must clear before enabling')
            # An explicit pause while already host-paused is still new operator
            # intent. Never turn it back on when the last quarantine clears.
            con.execute('UPDATE schedules SET enabled=?, next_run_at=?, updated_at=?, quarantine_restore_enabled=? WHERE id=?',
                        (int(bool(enabled)), self._schedule_next_run(row) if enabled else row['next_run_at'], utcnow(), 0 if held else None, schedule_id))
        self._sched_event('ENABLED' if enabled else 'PAUSED', schedule_id, None, 'schedule enabled' if enabled else 'schedule paused')
        return self.get_schedule(schedule_id)

    def hold_schedules(self, pack_id: str, hold_id: str) -> Dict[str, Any]:
        """Durably pause a pack until every independent recovery hold clears."""
        if not pack_id or not hold_id:
            raise QueueError('pack_id and hold_id are required')
        with self.lock, self._connect() as con:
            con.execute('BEGIN IMMEDIATE')
            created = con.execute('INSERT OR IGNORE INTO schedule_quarantine_holds(pack_id,hold_id) VALUES(?,?)', (pack_id, hold_id)).rowcount == 1
            rows = con.execute('SELECT * FROM schedules WHERE pack_id=?', (pack_id,)).fetchall()
            for row in rows:
                if row['enabled'] or row['quarantine_restore_enabled'] is None:
                    con.execute('UPDATE schedules SET enabled=0, quarantine_restore_enabled=COALESCE(quarantine_restore_enabled,enabled), updated_at=? WHERE id=?', (utcnow(), row['id']))
            if created:
                self._sched_event('QUARANTINE_HOLD', None, None, f'held scheduled pack {pack_id} for {hold_id}', con=con)
        return {'created': created, 'schedule_ids': [str(row['id']) for row in rows]}

    def release_schedule_hold(self, hold_id: str) -> Dict[str, Any]:
        """Release one owner atomically; only the last owner may restore intent."""
        reopened = []
        with self.lock, self._connect() as con:
            con.execute('BEGIN IMMEDIATE')
            packs = [row['pack_id'] for row in con.execute('SELECT pack_id FROM schedule_quarantine_holds WHERE hold_id=?', (hold_id,)).fetchall()]
            con.execute('DELETE FROM schedule_quarantine_holds WHERE hold_id=?', (hold_id,))
            for pack_id in packs:
                if con.execute('SELECT 1 FROM schedule_quarantine_holds WHERE pack_id=? LIMIT 1', (pack_id,)).fetchone():
                    continue
                rows = con.execute('SELECT * FROM schedules WHERE pack_id=? AND quarantine_restore_enabled IS NOT NULL', (pack_id,)).fetchall()
                for row in rows:
                    allowed = bool(row['quarantine_restore_enabled']) and not (row['max_runs'] and int(row['runs_count']) >= int(row['max_runs']))
                    con.execute('UPDATE schedules SET enabled=?, quarantine_restore_enabled=NULL, next_run_at=?, updated_at=? WHERE id=?',
                                (int(allowed), self._schedule_next_run(row) if allowed else row['next_run_at'], utcnow(), row['id']))
                    if allowed:
                        reopened.append(str(row['id']))
                        self._sched_event('QUARANTINE_RELEASE', row['id'], None, f'all recovery holds cleared for {pack_id}; restored host-paused schedule', con=con)
        return {'reopened_schedule_ids': reopened}

    def cancel_job(self, job_id: str) -> Dict[str, Any]:
        with self._connect() as con:
            row = con.execute('SELECT * FROM jobs WHERE id=?', (job_id,)).fetchone()
            if not row:
                raise QueueError('job not found')
            if row['state'] in TERMINAL_JOB_STATES:
                return self._job(row)
            if row['mission_id']:
                try:
                    self.engine.cancel(row['mission_id'])
                except Exception:
                    pass
            con.execute("UPDATE jobs SET state='CANCELLED', finished_at=?, updated_at=? WHERE id=?", (utcnow(), utcnow(), job_id))
        return self.get_job(job_id)

    def tick(self):
        self._fire_due_schedules()
        self._reconcile_jobs()
        with self._connect() as con:
            active = con.execute("SELECT COUNT(*) n FROM jobs WHERE state IN ('STARTING','RUNNING')").fetchone()['n']
        slots = max(0, self.max_concurrency - int(active))
        for _ in range(slots):
            job = self._claim_next()
            if not job:
                break
            self._launch(job)

    def _fire_due_schedules(self):
        now = datetime.now(timezone.utc)
        with self.lock, self._connect() as con:
            rows = con.execute('SELECT * FROM schedules WHERE enabled=1 AND next_run_at IS NOT NULL ORDER BY next_run_at ASC').fetchall()
            for row in rows:
                due = _dt(row['next_run_at'])
                if not due or due > now:
                    continue
                if row['max_runs'] and int(row['runs_count']) >= int(row['max_runs']):
                    con.execute('UPDATE schedules SET enabled=0, updated_at=? WHERE id=?', (utcnow(), row['id']))
                    continue
                # Stop recurring mission loops after three consecutive failed fires.
                # Successful or human-gated work resets the streak; an operator must
                # deliberately re-enable a tripped schedule after repairing its cause.
                recent = con.execute(
                    "SELECT state FROM jobs WHERE schedule_id=? ORDER BY created_at DESC, rowid DESC LIMIT 3",
                    (row['id'],),
                ).fetchall()
                if row['kind'] == 'interval' and len(recent) == 3 and all(
                    item['state'] == 'FAILED' for item in recent
                ):
                    con.execute(
                        'UPDATE schedules SET enabled=0, updated_at=? WHERE id=?',
                        (utcnow(), row['id']),
                    )
                    self._sched_event(
                        'CIRCUIT_OPEN', row['id'], None,
                        'paused after three consecutive failed jobs; repair and manually resume',
                        con=con,
                    )
                    continue
                open_count = con.execute("SELECT COUNT(*) n FROM jobs WHERE schedule_id=? AND state IN ('QUEUED','STARTING','RUNNING','WAITING_HUMAN','PAUSED')", (row['id'],)).fetchone()['n']
                scheduled_for = _iso(due)
                if row['overlap_policy'] == 'SKIP_IF_OPEN' and open_count:
                    self._sched_event('SKIPPED', row['id'], None, f'scheduled fire {scheduled_for} skipped because prior job is still open', con=con)
                    self._advance_schedule(con, row, due, last_job_id=row['last_job_id'], increment=False)
                    continue
                idem = f'schedule:{row["id"]}:{scheduled_for}'
                try:
                    job = self.enqueue(row['pack_id'], json.loads(row['params_json']), [], priority=int(row['priority'] or 50), schedule_id=row['id'], scheduled_for=scheduled_for, idempotency_key=idem)
                except Exception as exc:
                    self._sched_event('ERROR', row['id'], None, f'failed to enqueue scheduled fire: {exc}', con=con)
                    self._advance_schedule(con, row, due, last_job_id=row['last_job_id'], increment=False)
                    continue
                with self.store.lock:
                    metrics = self.store.state.setdefault('metrics', {})
                    metrics['automation_schedule_fires'] = int(metrics.get('automation_schedule_fires', 0)) + 1
                    self.store.save()
                self._sched_event('FIRED', row['id'], job['id'], f'scheduled fire queued {scheduled_for}', con=con)
                self._advance_schedule(con, row, due, last_job_id=job['id'], increment=True)

    def _advance_schedule(self, con, row, due: datetime, *, last_job_id, increment: bool):
        runs = int(row['runs_count']) + (1 if increment else 0)
        if row['kind'] == 'once':
            next_run = None
            enabled = 0
        else:
            interval = timedelta(minutes=int(row['interval_minutes'] or 1))
            next_dt = due + interval
            now = datetime.now(timezone.utc)
            while next_dt <= now:
                next_dt += interval
            next_run = _iso(next_dt)
            enabled = 1
            if row['max_runs'] and runs >= int(row['max_runs']):
                enabled = 0
        con.execute('UPDATE schedules SET enabled=?, next_run_at=?, last_run_at=?, last_job_id=?, runs_count=?, updated_at=? WHERE id=?',
                    (enabled, next_run, _iso(due), last_job_id, runs, utcnow(), row['id']))

    def _claim_next(self) -> Optional[Dict[str, Any]]:
        with self.lock, self._connect() as con:
            with self.store.lock:
                if getattr(self.engine, '_proposal_execution_blocked_locked', lambda: False)():
                    return None
            con.execute('BEGIN IMMEDIATE')
            rows = con.execute("SELECT * FROM jobs WHERE state='QUEUED' ORDER BY created_at ASC LIMIT 200").fetchall()
            if not rows:
                con.commit(); return None
            swarm = getattr(self.engine, 'swarm', None)
            if swarm and getattr(swarm, 'enabled', False):
                row = max(rows, key=lambda r: swarm.effective_priority(r['pack_id'], int(r['priority'] or 0)))
            else:
                row = max(rows, key=lambda r: int(r['priority'] or 0))
            con.execute("UPDATE jobs SET state='STARTING', started_at=COALESCE(started_at,?), updated_at=? WHERE id=? AND state='QUEUED'", (utcnow(), utcnow(), row['id']))
            con.commit()
            return self.get_job(row['id'])

    def _launch(self, job: Dict[str, Any]):
        try:
            compiled = json.loads(job.get('compiled_json') or '{}')
            inputs = json.loads(job.get('inputs_json') or '[]')
            trigger = {'type': 'automation_queue', 'job_id': job['id'], 'pack_id': job['pack_id'], 'schedule_id': job.get('schedule_id'), 'scheduled_for': job.get('scheduled_for')}
            pack_meta = {k: compiled.get(k) for k in ('pack_id','pack_label','pack_version','pack_hash','params')}
            mission = self.engine.create_mission(
                compiled['title'], compiled['brief'], compiled['workflow_id'], compiled.get('run_mode', 'auto'), inputs=inputs,
                trigger=trigger, token_budget=compiled.get('token_budget'), stage_token_limit=compiled.get('stage_token_limit'), delivery_recipe_id=compiled.get('delivery_recipe_id'),
                workflow_pack=pack_meta, queue_job_id=job['id'],
            )
            with self._connect() as con:
                con.execute("UPDATE jobs SET state='RUNNING', mission_id=?, error=NULL, finished_at=NULL, updated_at=? WHERE id=?", (mission['id'], utcnow(), job['id']))
            with self.store.lock:
                metrics = self.store.state.setdefault('metrics', {})
                metrics['automation_jobs_started'] = int(metrics.get('automation_jobs_started', 0)) + 1
                self.store.save()
            self.store.event('AUTOMATION', f'queue job launched mission {mission["id"][:8]}', mission['id'], job_id=job['id'], pack_id=job['pack_id'])
        except Exception as exc:
            error_text = str(exc)[:2000]
            with self._connect() as con:
                con.execute(
                    "UPDATE jobs SET state='FAILED', error=?, finished_at=?, updated_at=? WHERE id=?",
                    (error_text, utcnow(), utcnow(), job['id']),
                )
                current_row = con.execute("SELECT * FROM jobs WHERE id=?", (job['id'],)).fetchone()
                if current_row is not None:
                    self._maybe_trip_schedule_host_code_circuit(con, current_row, error_text)
            self.store.event('AUTOMATION', f'queue job failed to launch: {exc}', job_id=job['id'])

    def _mission(self, mission_id: str | None):
        if not mission_id:
            return None
        return next((m for m in self.store.state.get('missions', []) if m.get('id') == mission_id), None)

    def _short_video_review_worker(self, mission_id: str, fingerprint: str, failure_key: str) -> None:
        workspace = getattr(self.engine, 'workspace', None)
        try:
            mission = self._mission(mission_id)
            if not mission or workspace is None or not hasattr(workspace, 'root'):
                return
            root = workspace.root(mission_id)
            receipt = self.short_video_review.build(mission, root)
            review_meta = {
                'version': 1,
                'status': receipt.get('status'),
                'fingerprint': receipt.get('fingerprint'),
                'video_count': receipt.get('video_count'),
                'review_root': receipt.get('review_root'),
                'warnings': receipt.get('warnings') or [],
                'external_publish_authorized': False,
            }
            action = workspace.runtime_write_json(
                mission_id,
                'meta/short_video_review.json',
                review_meta,
            )
            with self.store.lock:
                current = self._mission(mission_id)
                if current:
                    current['short_video_review'] = dict(review_meta)
                    current.setdefault('host_audit', []).append(action)
                    self.store.save()
            if not receipt.get('reused'):
                self.store.event(
                    'SHORT_VIDEO_REVIEW',
                    f"{receipt.get('video_count', 0)} rendered video(s) ready for Commander review",
                    mission_id,
                    review_root=receipt.get('review_root'),
                    external_publish_authorized=False,
                )
        except Exception as exc:
            error = str(exc)[:500]
            with self._short_video_review_lock:
                self._short_video_review_failures.add(failure_key)
            with self.store.lock:
                current = self._mission(mission_id)
                if current:
                    current['short_video_review'] = {
                        'version': 1,
                        'status': 'BLOCKED',
                        'fingerprint': fingerprint,
                        'error': error,
                        'external_publish_authorized': False,
                    }
                    self.store.save()
            self.store.event(
                'SHORT_VIDEO_REVIEW',
                f'local review render blocked: {error}',
                mission_id,
                pack_id='short_video_media_farm',
            )
        finally:
            with self._short_video_review_lock:
                self._short_video_review_inflight.discard(failure_key)

    def _ensure_short_video_review(self, mission: Dict[str, Any]) -> Dict[str, Any] | None:
        """Start an idempotent background render once WATCHDOG/host quality passes.

        The scheduler stays responsive while MP4s render. Commander approval remains
        blocked until the host-owned review receipt reaches READY_FOR_REVIEW.
        """
        if str((mission.get('workflow_pack') or {}).get('pack_id') or '') != 'short_video_media_farm':
            return None
        if str(mission.get('status') or '') != 'AWAITING_APPROVAL':
            return None
        if str((mission.get('host_quality') or {}).get('decision') or '').upper() != 'PASS':
            return None
        existing_meta = mission.get('short_video_review') or {}
        if str(existing_meta.get('status') or '') == 'READY_FOR_REVIEW':
            return existing_meta
        workspace = getattr(self.engine, 'workspace', None)
        if workspace is None or not hasattr(workspace, 'root'):
            return None
        root = workspace.root(mission['id'])
        try:
            fingerprint = self.short_video_review._fingerprint(mission, root)
        except Exception:
            fingerprint = str(mission.get('id') or '')
        failure_key = f"{mission.get('id')}:{fingerprint}"
        with self._short_video_review_lock:
            if failure_key in self._short_video_review_failures:
                return None
            if failure_key in self._short_video_review_inflight:
                return {'status': 'RENDERING', 'fingerprint': fingerprint}
            self._short_video_review_inflight.add(failure_key)

        with self.store.lock:
            current = self._mission(mission['id'])
            if current:
                current['short_video_review'] = {
                    'version': 1,
                    'status': 'RENDERING',
                    'fingerprint': fingerprint,
                    'external_publish_authorized': False,
                }
                self.store.save()

        thread = threading.Thread(
            target=self._short_video_review_worker,
            args=(mission['id'], fingerprint, failure_key),
            name=f"short-video-review-{str(mission['id'])[:8]}",
            daemon=True,
        )
        thread.start()
        self.store.event(
            'SHORT_VIDEO_REVIEW',
            'local MP4 review render started in background',
            mission.get('id'),
            pack_id='short_video_media_farm',
        )
        return {'status': 'RENDERING', 'fingerprint': fingerprint}

    def _reconcile_row(self, con, row):
        mission = self._mission(row['mission_id'])
        if not mission:
            # A missing persisted mission cannot be resumed or reviewed. Mark its
            # queue record terminal so SKIP_IF_OPEN schedules do not stall forever.
            # Legitimate PAUSED/WAITING_HUMAN missions are preserved above when
            # their mission record still exists.
            if row['state'] in {'STARTING', 'RUNNING', 'WAITING_HUMAN', 'PAUSED'}:
                con.execute(
                    "UPDATE jobs SET state='FAILED', finished_at=COALESCE(finished_at, ?), "
                    "error='Mission record unavailable after restart', updated_at=? WHERE id=?",
                    (utcnow(), utcnow(), row['id']),
                )
            return
        ms = mission.get('status')
        if ms in HUMAN_MISSION_STATES:
            if ms == 'AWAITING_APPROVAL':
                self._ensure_short_video_review(mission)
            state, finished = 'WAITING_HUMAN', None
        elif ms == 'PAUSED':
            state, finished = 'PAUSED', None
        elif ms == 'COMPLETE':
            state, finished = 'COMPLETE', utcnow()
        elif ms == 'FAILED':
            if self._queue_transient_retry(con, row, mission):
                return
            state, finished = 'FAILED', utcnow()
            self._maybe_trip_schedule_host_code_circuit(con, row, mission.get('error'))
        elif ms == 'CANCELLED':
            state, finished = 'CANCELLED', utcnow()
        else:
            state, finished = 'RUNNING', None
        if state != row['state'] or finished:
            con.execute('UPDATE jobs SET state=?, finished_at=COALESCE(finished_at,?), updated_at=?, error=? WHERE id=?',
                        (state, finished, utcnow(), mission.get('error'), row['id']))

    def _queue_passive_distribution_followup(self, mission_id: str | None):
        """Queue current storefront/distribution prep only after approved local SHIPPING."""
        mission = self._mission(mission_id)
        if not mission or str(mission.get('status') or '') != 'COMPLETE':
            return None
        if str((mission.get('workflow_pack') or {}).get('pack_id') or '') != 'passive_income_factory':
            return None
        if str((mission.get('approval') or {}).get('status') or '') != 'APPROVED':
            return None
        shipped = any(
            str(step.get('agent_id') or '').lower() == 'shipper'
            and str(step.get('status') or '').upper() == 'COMPLETE'
            for step in (mission.get('steps') or [])
        )
        if not shipped:
            return None
        workspace = getattr(self.engine, 'workspace', None)
        if workspace is None or not hasattr(workspace, 'root'):
            return None
        root = workspace.root(mission['id'])
        source_files = [
            ('passive_catalog_strategy.md', root / 'plans' / 'passive_catalog_strategy.md'),
            ('storefront_bundle.md', root / 'output' / 'storefront_bundle.md'),
            ('fulfillment_plan.md', root / 'output' / 'fulfillment_plan.md'),
            ('product_1_sales_page.md', root / 'output' / 'product_1_sales_page.md'),
            ('product_2_sales_page.md', root / 'output' / 'product_2_sales_page.md'),
        ]
        inputs = []
        for name, path in source_files:
            if path.is_file():
                inputs.append({'name': name, 'content': path.read_text(encoding='utf-8', errors='replace'), 'encoding': 'utf-8'})
        if len(inputs) < 5:
            self.store.event(
                'PASSIVE_DISTRIBUTION',
                'approved passive factory completed but distribution inputs were incomplete; no distribution prep queued',
                mission['id'],
            )
            return None
        live_distribution = self._live_distribution_context()
        site = live_distribution.get('site') or {}
        checkout = live_distribution.get('checkout') or {}
        live_note = ''
        if live_distribution:
            live_note = (
                ' An already-observed owned/direct route is configured at '
                + str(site.get('sales_page_url') or site.get('url') or '')
                + ' with live hosted checkout at '
                + str(checkout.get('url') or '')
                + '. Treat this as evidence of an available direct-sales destination, not evidence of sales. '
                + 'Prefer this route when it fits the approved catalog unless current research shows a materially better zero/low-upfront option.'
            )
        params = {
            'catalog_context': 'Approved two-product passive catalog from mission ' + str(mission['id'])[:8],
            'channel_constraints': (
                'No Etsy. Do not use Price Marketing as the storefront. $0 upfront preferred. '
                'Research current legitimate digital-product distribution options. Account creation, terms acceptance, '
                'identity/tax/payment connection, spending, and external publication remain operator-only gates.'
                + live_note
            ),
        }
        job = self.enqueue(
            'passive_distribution_prep',
            params,
            inputs,
            priority=90,
            idempotency_key=f'passive-distribution-followup:{mission["id"]}',
        )
        self.store.event(
            'PASSIVE_DISTRIBUTION',
            f'distribution prep queued from approved passive factory {mission["id"][:8]}',
            mission['id'],
            job_id=job.get('id'),
            pack_id='passive_distribution_prep',
        )
        return job

    @staticmethod
    def _etsy_candidate_score(candidate: Dict[str, Any]) -> float:
        try:
            return max(0.0, min(100.0, float(candidate.get('score_0_100') or 0)))
        except Exception:
            return 0.0

    def _record_etsy_demand_snapshot(self, mission_id: str, ranking: Dict[str, Any]):
        checked_at = str(ranking.get('checked_at') or utcnow())[:120]
        recorded_at = utcnow()
        rows = [x for x in (ranking.get('candidates') or []) if isinstance(x, dict)]
        with self._connect() as con:
            for candidate in rows:
                cid = str(candidate.get('candidate_id') or '').strip()[:160]
                if not cid:
                    continue
                sources = self._candidate_sources(candidate)
                con.execute(
                    """INSERT INTO etsy_demand_history(
                         mission_id,checked_at,candidate_id,product_name,niche,score,decision,
                         evidence_json,visible_competition,visible_price_band,recorded_at
                       ) VALUES(?,?,?,?,?,?,?,?,?,?,?)
                       ON CONFLICT(mission_id,candidate_id) DO UPDATE SET
                         checked_at=excluded.checked_at,
                         product_name=excluded.product_name,
                         niche=excluded.niche,
                         score=excluded.score,
                         decision=excluded.decision,
                         evidence_json=excluded.evidence_json,
                         visible_competition=excluded.visible_competition,
                         visible_price_band=excluded.visible_price_band,
                         recorded_at=excluded.recorded_at""",
                    (
                        str(mission_id),
                        checked_at,
                        cid,
                        str(candidate.get('product_name') or '')[:300],
                        str(candidate.get('niche') or '')[:240],
                        self._etsy_candidate_score(candidate),
                        str(candidate.get('decision') or '')[:80],
                        json.dumps(sources, sort_keys=True),
                        str(candidate.get('visible_competition') or '')[:1000],
                        str(candidate.get('visible_price_band') or '')[:500],
                        recorded_at,
                    ),
                )

    def etsy_demand_snapshot(self, *, limit: int = 50) -> Dict[str, Any]:
        limit = max(1, min(500, int(limit or 50)))
        with self._connect() as con:
            rows = [
                dict(r) for r in con.execute(
                    """SELECT * FROM etsy_demand_history
                       ORDER BY recorded_at DESC,id DESC LIMIT ?""",
                    (limit,),
                ).fetchall()
            ]
        latest = {}
        previous = {}
        for row in rows:
            cid = str(row.get('candidate_id') or '')
            if not cid:
                continue
            if cid not in latest:
                latest[cid] = row
            elif cid not in previous:
                previous[cid] = row
        used = self._etsy_factory_candidates_already_used()
        candidates = []
        for cid, row in latest.items():
            old = previous.get(cid)
            out = dict(row)
            out['evidence_urls'] = json.loads(out.pop('evidence_json') or '[]')
            out['score_delta'] = (
                round(float(row.get('score') or 0) - float(old.get('score') or 0), 1)
                if old else None
            )
            out['already_queued_or_built'] = cid in used
            candidates.append(out)
        candidates.sort(key=lambda x: (-float(x.get('score') or 0), str(x.get('candidate_id') or '')))
        return {
            'version': 1,
            'candidates': candidates,
            'history_rows': len(rows),
            'last_checked_at': candidates[0].get('checked_at') if candidates else None,
            'truth_boundary': (
                'Scores summarize public demand/competition/buildability evidence over time. '
                'They are not sales counts, revenue forecasts, or Etsy search-volume measurements.'
            ),
        }

    def _service_monitor_config(self) -> Dict[str, Any]:
        path = self.path.parent.parent / 'config' / 'service_demand_monitor.json'
        if not path.is_file():
            path = Path(__file__).resolve().parents[1] / 'config' / 'service_demand_monitor.json'
        if not path.is_file():
            return {}
        try:
            raw = json.loads(path.read_text(encoding='utf-8'))
        except Exception:
            return {}
        return raw if isinstance(raw, dict) else {}

    def _record_service_demand_snapshot(self, mission_id: str, ranking: Dict[str, Any]):
        checked_at = str(ranking.get('checked_at') or utcnow())[:120]
        recorded_at = utcnow()
        rows = [x for x in (ranking.get('candidates') or []) if isinstance(x, dict)]
        with self._connect() as con:
            for candidate in rows:
                sid = str(candidate.get('service_id') or '').strip()[:160]
                if not sid:
                    continue
                sources = self._candidate_sources(candidate)
                try:
                    score = max(0.0, min(100.0, float(candidate.get('score_0_100') or 0)))
                except Exception:
                    score = 0.0
                con.execute(
                    """INSERT INTO service_demand_history(
                         mission_id,checked_at,service_id,service_name,score,decision,evidence_json,
                         visible_competition,visible_price_band,current_price,premium_price,recorded_at
                       ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)
                       ON CONFLICT(mission_id,service_id) DO UPDATE SET
                         checked_at=excluded.checked_at,
                         service_name=excluded.service_name,
                         score=excluded.score,
                         decision=excluded.decision,
                         evidence_json=excluded.evidence_json,
                         visible_competition=excluded.visible_competition,
                         visible_price_band=excluded.visible_price_band,
                         current_price=excluded.current_price,
                         premium_price=excluded.premium_price,
                         recorded_at=excluded.recorded_at""",
                    (
                        str(mission_id), checked_at, sid,
                        str(candidate.get('service_name') or '')[:300], score,
                        str(candidate.get('decision') or '')[:80],
                        json.dumps(sources, sort_keys=True),
                        str(candidate.get('visible_competition') or '')[:1000],
                        str(candidate.get('visible_price_band') or '')[:500],
                        str(candidate.get('current_price_usd') if candidate.get('current_price_usd') is not None else '')[:120],
                        str(candidate.get('premium_price_usd') if candidate.get('premium_price_usd') is not None else '')[:120],
                        recorded_at,
                    ),
                )

    def _service_factory_usage(self) -> Dict[str, List[Dict[str, Any]]]:
        used: Dict[str, List[Dict[str, Any]]] = {}
        with self._connect() as con:
            rows = con.execute(
                "SELECT params_json,state,created_at FROM jobs WHERE pack_id='service_offer_factory' ORDER BY created_at DESC"
            ).fetchall()
        for row in rows:
            if str(row['state'] or '') == 'CANCELLED':
                continue
            try:
                params = json.loads(row['params_json'] or '{}')
            except Exception:
                continue
            sid = str(params.get('service_id') or '').strip()
            if sid:
                used.setdefault(sid, []).append({
                    'state': str(row['state'] or ''),
                    'created_at': str(row['created_at'] or ''),
                })
        return used

    def _service_factory_open_count(self) -> int:
        with self._connect() as con:
            row = con.execute(
                """SELECT COUNT(*) n FROM jobs
                   WHERE pack_id='service_offer_factory'
                     AND state IN ('QUEUED','STARTING','RUNNING','WAITING_HUMAN','PAUSED')"""
            ).fetchone()
        return int(row['n'] or 0)

    def service_demand_snapshot(self, *, limit: int = 100) -> Dict[str, Any]:
        limit = max(1, min(500, int(limit or 100)))
        with self._connect() as con:
            rows = [
                dict(r) for r in con.execute(
                    """SELECT * FROM service_demand_history
                       ORDER BY recorded_at DESC,id DESC LIMIT ?""",
                    (limit,),
                ).fetchall()
            ]
        latest = {}
        previous = {}
        for row in rows:
            sid = str(row.get('service_id') or '')
            if not sid:
                continue
            if sid not in latest:
                latest[sid] = row
            elif sid not in previous:
                previous[sid] = row
        usage = self._service_factory_usage()
        out_rows = []
        for sid, row in latest.items():
            old = previous.get(sid)
            out = dict(row)
            out['evidence_urls'] = json.loads(out.pop('evidence_json') or '[]')
            out['score_delta'] = (
                round(float(row.get('score') or 0) - float(old.get('score') or 0), 1)
                if old else None
            )
            out['prepared_before'] = sid in usage
            out['open_build'] = any(
                x.get('state') in {'QUEUED','STARTING','RUNNING','WAITING_HUMAN','PAUSED'}
                for x in usage.get(sid, [])
            )
            out_rows.append(out)
        out_rows.sort(key=lambda x: (-float(x.get('score') or 0), str(x.get('service_id') or '')))
        return {
            'version': 1,
            'services': out_rows,
            'history_rows': len(rows),
            'last_checked_at': out_rows[0].get('checked_at') if out_rows else None,
            'truth_boundary': (
                'Scores summarize public service demand, competition and fulfillment evidence. '
                'They are not sales counts, conversion rates, revenue forecasts, or proof that our offer has buyers.'
            ),
        }

    @staticmethod
    def _service_offer_catalog_params(policy: Dict[str, Any]) -> Dict[str, str]:
        """Keep catalog facts separate from a model's demand/optimization proposals."""
        name = policy.get('name')
        if not isinstance(name, str) or not name.strip() or len(name.strip()) > 240:
            raise ValueError('invalid catalog name')
        channels = policy.get('channels')
        if not isinstance(channels, list) or not channels or any(
            not isinstance(channel, str) or not channel.strip() for channel in channels
        ):
            raise ValueError('invalid catalog channels')
        channel_text = ', '.join(channel.strip() for channel in channels)
        if len(channel_text) > 500:
            raise ValueError('catalog channels exceed offer parameter limit')

        prices = {}
        for field, param in (
            ('current_public_price_usd', 'current_price'),
            ('premium_custom_price_usd', 'premium_price'),
        ):
            value = policy.get(field)
            if value is None and param == 'premium_price':
                prices[param] = 'none'
                continue
            if type(value) not in (int, float) or len(str(value)) > 40:
                raise ValueError(f'invalid catalog {field}')
            if not math.isfinite(value) or value < 0:
                raise ValueError(f'invalid catalog {field}')
            prices[param] = str(value)
        return {'service_name': name.strip(), 'channels': channel_text, **prices}

    def _queue_service_offer_followup(self, mission_id: str | None):
        mission = self._mission(mission_id)
        if not mission or str(mission.get('status') or '') != 'COMPLETE':
            return None
        if str((mission.get('workflow_pack') or {}).get('pack_id') or '') != 'service_demand_monitor':
            return None
        workspace = getattr(self.engine, 'workspace', None)
        if workspace is None or not hasattr(workspace, 'root'):
            return None
        root = workspace.root(mission['id'])
        ranking_path = root / 'output' / 'service_demand_rankings.json'
        if not ranking_path.is_file():
            self.store.event('SERVICE_DEMAND','service monitor completed without ranking JSON; no offer build queued',mission['id'])
            return None
        try:
            ranking = json.loads(ranking_path.read_text(encoding='utf-8'))
        except Exception as exc:
            self.store.event('SERVICE_DEMAND',f'invalid service demand JSON: {str(exc)[:300]}',mission['id'])
            return None
        if not isinstance(ranking, dict) or not isinstance(ranking.get('candidates'), list):
            self.store.event('SERVICE_DEMAND','service ranking JSON missing candidates; no offer build queued',mission['id'])
            return None

        self._record_service_demand_snapshot(str(mission['id']), ranking)
        cfg = self._service_monitor_config()
        monitor = cfg.get('monitor') or {}
        min_score = max(0, min(100, int(monitor.get('minimum_build_score') or 68)))
        min_sources = max(1, int(monitor.get('minimum_distinct_public_sources') or 2))
        max_open = max(1, int(monitor.get('max_offer_builds_preparing') or 2))
        reopt_delta = max(1, int(monitor.get('reoptimize_score_delta') or 10))
        if self._service_factory_open_count() >= max_open:
            self.store.event('SERVICE_DEMAND',f'service offer factory hold: {max_open} offer build(s) already open',mission['id'])
            return None

        policy_services = {
            str(x.get('id') or ''): x for x in (cfg.get('services') or [])
            if isinstance(x, dict) and x.get('id')
        }
        usage = self._service_factory_usage()
        history = self.service_demand_snapshot(limit=200)
        deltas = {str(x.get('service_id') or ''): x.get('score_delta') for x in history.get('services') or []}
        recommendation = ranking.get('recommendation') or {}
        preferred = str(recommendation.get('top_service_id') or '').strip()
        rows = [x for x in ranking.get('candidates') or [] if isinstance(x, dict)]
        rows.sort(key=lambda x:(
            0 if str(x.get('service_id') or '') == preferred else 1,
            -float(x.get('score_0_100') or 0),
            str(x.get('service_id') or ''),
        ))
        selected = None
        reasons = []
        for candidate in rows:
            sid = str(candidate.get('service_id') or '').strip()
            decision = str(candidate.get('decision') or '').upper()
            try:
                score = max(0.0,min(100.0,float(candidate.get('score_0_100') or 0)))
            except Exception:
                score = 0.0
            sources = self._candidate_sources(candidate)
            if not sid or sid not in policy_services:
                reasons.append(f'{sid or "unknown"}: not in configured five-service catalog')
                continue
            if decision not in {'OPTIMIZE_NOW','OPTIMIZE_NEXT'}:
                reasons.append(f'{sid}: decision={decision or "UNKNOWN"}')
                continue
            if score < min_score:
                reasons.append(f'{sid}: score {score:.1f} below {min_score}')
                continue
            if len(sources) < min_sources:
                reasons.append(f'{sid}: only {len(sources)} public evidence URL(s)')
                continue
            prior = usage.get(sid, [])
            if prior:
                delta = deltas.get(sid)
                if delta is None or abs(float(delta)) < reopt_delta:
                    reasons.append(f'{sid}: already prepared and score change below {reopt_delta}')
                    continue
            policy = policy_services[sid]
            try:
                catalog_params = self._service_offer_catalog_params(policy)
            except ValueError as exc:
                reasons.append(f'{sid}: {exc}')
                continue
            selected=(candidate,sid,score,sources,policy,catalog_params)
            break

        if not selected:
            self.store.event('SERVICE_DEMAND','no service met the current auto-optimization gate',mission['id'],reasons=reasons[:12])
            return None

        candidate,sid,score,sources,policy,catalog_params = selected
        evidence=(
            'DEMAND/SUPPLY SIGNALS ONLY; NOT SALES OR CONVERSION COUNTS.\n'
            + 'MODEL-REPORTED SIGNALS; SOURCES NOT INDEPENDENTLY VERIFIED BY THIS HANDOFF.\n'
            + 'NAME, PRICES AND CHANNELS ARE HOST CATALOG VALUES; LIVE LISTINGS AND CHANNEL APPROVAL ARE NOT VERIFIED HERE.\n'
            + str(candidate.get('evidence_summary') or '').strip() + '\n'
            + 'Visible competition: ' + str(candidate.get('visible_competition') or 'UNKNOWN') + '\n'
            + 'Visible price band: ' + str(candidate.get('visible_price_band') or 'UNKNOWN') + '\n'
            + '\n'.join(f'SOURCE: {u}' for u in sources)
        )
        params={
            'service_id':sid,
            **catalog_params,
            'score':str(round(score,1)),
            'evidence':evidence[:12000],
            'optimization_brief':('PROPOSED OPTIMIZATION; OWNER REVIEW REQUIRED.\n' + str(candidate.get('optimization_brief') or candidate.get('differentiation') or policy.get('positioning') or ''))[:5000],
            'hard_limits':'\n'.join('- '+str(x) for x in (policy.get('hard_limits') or []))[:5000],
        }
        job=self.enqueue(
            'service_offer_factory',params,[],priority=82,
            idempotency_key=f'service-offer-factory:{sid}:{mission["id"]}',
        )
        self.store.event(
            'SERVICE_DEMAND',
            f'queued service offer optimization for {sid} from monitor {mission["id"][:8]}',
            mission['id'],job_id=job.get('id'),service_id=sid,score=score,evidence_urls=sources,
        )
        return job

    def _etsy_monitor_config(self) -> Dict[str, Any]:
        path = self.path.parent.parent / 'config' / 'etsy_demand_monitor.json'
        if not path.is_file():
            return {}
        try:
            raw = json.loads(path.read_text(encoding='utf-8'))
        except Exception:
            return {}
        return raw if isinstance(raw, dict) else {}

    @staticmethod
    def _candidate_sources(candidate: Dict[str, Any]) -> List[str]:
        seen = []
        for raw in candidate.get('evidence_urls') or []:
            url = str(raw or '').strip()
            if url.startswith(('https://', 'http://')) and url not in seen:
                seen.append(url)
        return seen

    def _etsy_factory_candidates_already_used(self) -> set[str]:
        used = set()
        with self._connect() as con:
            rows = con.execute(
                "SELECT params_json,state FROM jobs WHERE pack_id='etsy_product_factory' ORDER BY created_at DESC"
            ).fetchall()
        for row in rows:
            if str(row['state'] or '') == 'CANCELLED':
                continue
            try:
                params = json.loads(row['params_json'] or '{}')
            except Exception:
                continue
            cid = str(params.get('candidate_id') or '').strip()
            if cid:
                used.add(cid)
        return used

    def _etsy_factory_open_count(self) -> int:
        with self._connect() as con:
            row = con.execute(
                """SELECT COUNT(*) n FROM jobs
                   WHERE pack_id='etsy_product_factory'
                     AND state IN ('QUEUED','STARTING','RUNNING','WAITING_HUMAN','PAUSED')"""
            ).fetchone()
        return int(row['n'] or 0)

    def _queue_etsy_product_followup(self, mission_id: str | None):
        """Queue one evidence-backed Etsy product after a completed demand scout."""
        mission = self._mission(mission_id)
        if not mission or str(mission.get('status') or '') != 'COMPLETE':
            return None
        if str((mission.get('workflow_pack') or {}).get('pack_id') or '') != 'etsy_demand_monitor':
            return None
        workspace = getattr(self.engine, 'workspace', None)
        if workspace is None or not hasattr(workspace, 'root'):
            return None
        root = workspace.root(mission['id'])
        ranking_path = root / 'output' / 'etsy_demand_rankings.json'
        if not ranking_path.is_file():
            self.store.event(
                'ETSY_DEMAND',
                'demand scout completed without output/etsy_demand_rankings.json; no product queued',
                mission['id'],
            )
            return None
        try:
            ranking = json.loads(ranking_path.read_text(encoding='utf-8'))
        except Exception as exc:
            self.store.event(
                'ETSY_DEMAND',
                f'invalid Etsy demand ranking JSON; no product queued: {str(exc)[:300]}',
                mission['id'],
            )
            return None
        if not isinstance(ranking, dict) or not isinstance(ranking.get('candidates'), list):
            self.store.event(
                'ETSY_DEMAND',
                'Etsy demand ranking JSON had no candidates list; no product queued',
                mission['id'],
            )
            return None

        self._record_etsy_demand_snapshot(str(mission['id']), ranking)

        cfg = self._etsy_monitor_config()
        monitor = cfg.get('monitor') or {}
        min_score = max(0, min(100, int(monitor.get('minimum_build_score') or 70)))
        min_sources = max(1, int(monitor.get('minimum_distinct_public_sources') or 2))
        max_preparing = max(1, int(monitor.get('max_products_preparing') or 2))
        if self._etsy_factory_open_count() >= max_preparing:
            self.store.event(
                'ETSY_DEMAND',
                f'Etsy product factory hold: {max_preparing} product(s) already open/preparing for review',
                mission['id'],
            )
            return None

        used = self._etsy_factory_candidates_already_used()
        recommendation = ranking.get('recommendation') or {}
        preferred = str(recommendation.get('top_candidate_id') or '').strip()
        rows = [x for x in ranking.get('candidates') or [] if isinstance(x, dict)]
        rows.sort(
            key=lambda x: (
                0 if str(x.get('candidate_id') or '') == preferred else 1,
                -self._etsy_candidate_score(x),
                str(x.get('candidate_id') or ''),
            )
        )
        selected = None
        rejection_notes = []
        for candidate in rows:
            cid = str(candidate.get('candidate_id') or '').strip()
            decision = str(candidate.get('decision') or '').upper()
            score = self._etsy_candidate_score(candidate)
            sources = self._candidate_sources(candidate)
            if not cid:
                rejection_notes.append('candidate missing candidate_id')
                continue
            if cid in used:
                rejection_notes.append(f'{cid}: already queued/built')
                continue
            if decision not in {'BUILD_NOW', 'BUILD_NEXT'}:
                rejection_notes.append(f'{cid}: decision={decision or "UNKNOWN"}')
                continue
            if score < min_score:
                rejection_notes.append(f'{cid}: score {score:.1f} below {min_score}')
                continue
            if len(sources) < min_sources:
                rejection_notes.append(f'{cid}: only {len(sources)} distinct public evidence URL(s)')
                continue
            formats = candidate.get('build_formats') or []
            if not isinstance(formats, list) or not formats:
                rejection_notes.append(f'{cid}: no physical build formats')
                continue
            selected = (candidate, cid, score, sources, formats)
            break

        if not selected:
            self.store.event(
                'ETSY_DEMAND',
                'no new Etsy product met the current auto-build gate',
                mission['id'],
                reasons=rejection_notes[:12],
            )
            return None

        candidate, cid, score, sources, formats = selected
        product_name = str(candidate.get('product_name') or cid).strip()[:240]
        niche = str(candidate.get('niche') or '').strip()[:200]
        target_price = candidate.get('target_price_usd')
        evidence_summary = str(candidate.get('evidence_summary') or '').strip()
        visible_competition = str(candidate.get('visible_competition') or '').strip()
        visible_price_band = str(candidate.get('visible_price_band') or '').strip()
        evidence = (
            f'DEMAND SIGNALS ONLY; NOT SALES COUNTS.\n'
            f'{evidence_summary}\n'
            f'Visible competition: {visible_competition or "UNKNOWN"}\n'
            f'Visible price band: {visible_price_band or "UNKNOWN"}\n'
            + '\n'.join(f'SOURCE: {url}' for url in sources)
        )
        build_brief = str(candidate.get('build_brief') or candidate.get('differentiation') or '').strip()
        params = {
            'candidate_id': cid,
            'product_name': product_name,
            'niche': niche or 'evidence-backed Etsy niche',
            'score': str(round(score, 1)),
            'target_price': str(target_price if target_price is not None else 'research-derived test price'),
            'build_formats': ', '.join(str(x) for x in formats),
            'evidence': evidence[:10000],
            'build_brief': build_brief[:5000] or 'Create an original differentiated product from the verified market structure.',
        }
        job = self.enqueue(
            'etsy_product_factory',
            params,
            [],
            priority=74,
            idempotency_key=f'etsy-product-factory:{cid}',
        )
        self.store.event(
            'ETSY_DEMAND',
            f'queued Etsy Product Factory for {cid} after demand scout {mission["id"][:8]}',
            mission['id'],
            job_id=job.get('id'),
            candidate_id=cid,
            score=score,
            evidence_urls=sources,
        )
        return job

    def _ensure_passive_publish_packet(self, distribution_mission_id: str | None):
        """Build the host-owned storefront publish handoff after approved distribution SHIPPING."""
        mission = self._mission(distribution_mission_id)
        if not mission or str(mission.get('status') or '') != 'COMPLETE':
            return None
        if str((mission.get('workflow_pack') or {}).get('pack_id') or '') != 'passive_distribution_prep':
            return None
        if str((mission.get('approval') or {}).get('status') or '') != 'APPROVED':
            return None
        shipped = any(
            str(step.get('agent_id') or '').lower() == 'shipper'
            and str(step.get('status') or '').upper() == 'COMPLETE'
            for step in (mission.get('steps') or [])
        )
        if not shipped:
            return None

        with self._connect() as con:
            row = con.execute(
                "SELECT * FROM jobs WHERE pack_id='passive_distribution_prep' AND mission_id=? ORDER BY updated_at DESC LIMIT 1",
                (distribution_mission_id,),
            ).fetchone()
        if not row:
            return None
        idem = str(row['idempotency_key'] or '')
        prefix = 'passive-distribution-followup:'
        if not idem.startswith(prefix):
            return None
        factory_mission_id = idem[len(prefix):].strip()
        factory = self._mission(factory_mission_id)
        if not factory:
            return None

        workspace = getattr(self.engine, 'workspace', None)
        if workspace is None or not hasattr(workspace, 'root'):
            return None
        factory_root = workspace.root(factory_mission_id)
        distribution_root = workspace.root(distribution_mission_id)
        packet = self.passive_publish.build(factory, mission, factory_root, distribution_root)
        old_hash = str((mission.get('passive_publish_packet') or {}).get('packet_hash') or '')
        self.passive_publish.write(packet, distribution_root)

        with self.store.lock:
            current = self._mission(distribution_mission_id)
            if current is not None:
                current['passive_publish_packet'] = {
                    'status': packet.get('status'),
                    'packet_hash': packet.get('packet_hash'),
                    'provider': packet.get('provider'),
                    'path': 'meta/passive_publish_packet.json',
                    'factory_mission_id': factory_mission_id,
                }
                self.store.save()

        if old_hash != str(packet.get('packet_hash') or ''):
            self.store.event(
                'PASSIVE_PUBLISH_PACKET',
                f"host publish packet {str(packet.get('status') or 'UNKNOWN')} for {(packet.get('provider') or {}).get('label') or 'unresolved provider'}",
                distribution_mission_id,
                factory_mission_id=factory_mission_id,
                packet_hash=packet.get('packet_hash'),
            )
        return packet

    def _queue_passive_content_followup(self, mission_id: str | None):
        """After an approved+shipped passive factory, queue one same-audience local content job.

        This is deliberately local-only. It does not publish, enroll in affiliate programs,
        create accounts, send messages, or claim revenue. The unique idempotency key makes
        restart recovery safe.
        """
        mission = self._mission(mission_id)
        if not mission or str(mission.get('status') or '') != 'COMPLETE':
            return None
        if str((mission.get('workflow_pack') or {}).get('pack_id') or '') != 'passive_income_factory':
            return None
        if str((mission.get('approval') or {}).get('status') or '') != 'APPROVED':
            return None
        shipped = any(
            str(step.get('agent_id') or '').lower() == 'shipper'
            and str(step.get('status') or '').upper() == 'COMPLETE'
            for step in (mission.get('steps') or [])
        )
        if not shipped:
            return None
        workspace = getattr(self.engine, 'workspace', None)
        if workspace is None or not hasattr(workspace, 'root'):
            return None
        root = workspace.root(mission['id'])
        source_files = [
            ('passive_catalog_strategy.md', root / 'plans' / 'passive_catalog_strategy.md'),
            ('content_cluster.md', root / 'output' / 'content_cluster.md'),
            ('storefront_bundle.md', root / 'output' / 'storefront_bundle.md'),
            ('product_1_sales_page.md', root / 'output' / 'product_1_sales_page.md'),
            ('product_2_sales_page.md', root / 'output' / 'product_2_sales_page.md'),
        ]
        inputs = []
        for name, path in source_files:
            if path.is_file():
                inputs.append({'name': name, 'content': path.read_text(encoding='utf-8', errors='replace'), 'encoding': 'utf-8'})
        if len(inputs) < 3:
            self.store.event(
                'PASSIVE_CONTINUATION',
                'approved passive factory completed but continuation inputs were incomplete; no follow-up queued',
                mission['id'],
            )
            return None
        live_distribution = self._live_distribution_context()
        site = live_distribution.get('site') or {}
        checkout = live_distribution.get('checkout') or {}
        cta_url = str(site.get('sales_page_url') or site.get('url') or '')
        params = {
            'topic': 'Execute the highest-value first buyer-intent content brief from the attached approved passive-income content cluster for the exact same audience and owned products.',
            'audience': 'Use the exact primary audience defined in attached passive_catalog_strategy.md. Do not substitute a different niche.',
            'content_id': f'PASSIVE-{mission["id"][:8].upper()}-01',
            'cta_url': cta_url,
            'evidence': (
                'Attached files are approved local product/catalog context, not proof of demand, affiliate approval, or sales. '
                'Verify any external factual claims, prices, or affiliate terms from current public/official sources. '
                + (
                    'A live owned sales destination is configured at ' + cta_url
                    + ' with hosted checkout ' + str(checkout.get('url') or '')
                    + '. This proves only that a public destination/checkout exists; it does not prove a sale, settlement, payout, or bank arrival. '
                    if cta_url else
                    'No verified public destination is configured; leave the destination unresolved and mark HUMAN ACTION REQUIRED. '
                )
                + 'Do not use Price Marketing as the publishing destination.'
            ),
        }
        job = self.enqueue(
            'content_affiliate_pilot',
            params,
            inputs,
            priority=88,
            idempotency_key=f'passive-content-followup:{mission["id"]}',
        )
        self.store.event(
            'PASSIVE_CONTINUATION',
            f'same-audience content follow-up queued from approved passive factory {mission["id"][:8]}',
            mission['id'],
            job_id=job.get('id'),
            pack_id='content_affiliate_pilot',
        )
        return job

    def _reconcile_jobs(self):
        passive_followups = []
        distribution_packets = []
        etsy_product_followups = []
        service_offer_followups = []
        with self._connect() as con:
            rows = con.execute("SELECT * FROM jobs WHERE state IN ('STARTING','RUNNING','WAITING_HUMAN','PAUSED')").fetchall()
            for row in rows:
                mission = self._mission(row['mission_id'])
                should_follow = (
                    str(row['pack_id'] or '') == 'passive_income_factory'
                    and mission is not None
                    and str(mission.get('status') or '') == 'COMPLETE'
                )
                should_packet = (
                    str(row['pack_id'] or '') == 'passive_distribution_prep'
                    and mission is not None
                    and str(mission.get('status') or '') == 'COMPLETE'
                )
                should_etsy_follow = (
                    str(row['pack_id'] or '') == 'etsy_demand_monitor'
                    and mission is not None
                    and str(mission.get('status') or '') == 'COMPLETE'
                )
                should_service_follow = (
                    str(row['pack_id'] or '') == 'service_demand_monitor'
                    and mission is not None
                    and str(mission.get('status') or '') == 'COMPLETE'
                )
                self._reconcile_row(con, row)
                if should_follow:
                    passive_followups.append(str(row['mission_id'] or ''))
                if should_packet:
                    distribution_packets.append(str(row['mission_id'] or ''))
                if should_etsy_follow:
                    etsy_product_followups.append(str(row['mission_id'] or ''))
                if should_service_follow:
                    service_offer_followups.append(str(row['mission_id'] or ''))
        for mission_id in passive_followups:
            self._queue_passive_distribution_followup(mission_id)
            self._queue_passive_content_followup(mission_id)
        for mission_id in distribution_packets:
            self._ensure_passive_publish_packet(mission_id)
        for mission_id in etsy_product_followups:
            self._queue_etsy_product_followup(mission_id)
        for mission_id in service_offer_followups:
            self._queue_service_offer_followup(mission_id)

    def _sched_event(self, kind, schedule_id, job_id, message, con=None):
        owns = con is None
        db = con or self._connect()
        db.execute('INSERT INTO scheduler_events(ts,kind,schedule_id,job_id,message) VALUES(?,?,?,?,?)', (utcnow(), kind, schedule_id, job_id, message[:2000]))
        if owns:
            db.commit(); db.close()
        self.store.event('SCHEDULE', message, job_id=job_id, schedule_id=schedule_id)

    @staticmethod
    def _failure_kind(error: str | None) -> str:
        msg = str(error or '').lower()
        if not msg:
            return ''
        if is_context_admission_failure(error):
            return 'CONTEXT'
        if 'invalid action json' in msg or 'unterminated string' in msg or 'jsondecode' in msg:
            return 'JSON_OUTPUT'
        if 'may not write workspace path' in msg or 'out-of-scope workspace path' in msg:
            return 'ROLE_SCOPE'
        if 'run ended interrupted' in msg or 'completed without output' in msg:
            return 'PROVIDER_INTERRUPTED'
        if (
            'unavailable at' in msg
            or 'connection reset' in msg
            or 'connection refused' in msg
            or 'forcibly closed by the remote host' in msg
            or 'winerror 10054' in msg
            or 'connection aborted' in msg
            or 'timed out' in msg
        ):
            return 'PROVIDER_CONNECTIVITY'
        if 'web research' in msg or 'web.search' in msg or 'web.fetch' in msg or 'web evidence' in msg:
            return 'WEB_RESEARCH'
        if '401' in msg or '403' in msg or 'unauthorized' in msg or 'api key' in msg:
            return 'AUTH'
        if 'token budget' in msg or 'token limit' in msg:
            return 'BUDGET'
        if 'approval' in msg or 'external action' in msg or 'payment' in msg or 'payout' in msg:
            return 'EXTERNAL_GATE'
        return 'OTHER'

    def _job(self, row) -> Dict[str, Any]:
        out = dict(row)
        retry_count = int(out.get('retry_count') or 0)
        state = str(out.get('state') or '')
        kind = self._failure_kind(out.get('error'))
        if state == 'FAILED' and kind == 'CONTEXT':
            recovery = 'CONTEXT_BLOCKED'
        elif retry_count and state == 'QUEUED':
            recovery = 'RETRY_QUEUED'
        elif retry_count and state in {'STARTING','RUNNING'}:
            recovery = 'RETRY_RUNNING'
        elif state == 'FAILED' and retry_count >= self.transient_retries and self.transient_retries > 0:
            recovery = 'RETRY_EXHAUSTED'
        elif state == 'FAILED' and self._retryable_transient_error(out.get('error')):
            recovery = 'RETRY_ELIGIBLE'
        else:
            recovery = ''
        out['failure_kind'] = kind
        out['recovery_state'] = recovery
        swarm = getattr(self.engine, 'swarm', None)
        if swarm and getattr(swarm, 'enabled', False):
            lane = swarm.lane_for_pack(out.get('pack_id'))
            out['swarm_lane'] = lane.get('id')
            out['swarm_lane_label'] = lane.get('label')
            out['effective_priority'] = swarm.effective_priority(out.get('pack_id'), int(out.get('priority') or 0))
        else:
            out['swarm_lane'] = 'disabled'
            out['effective_priority'] = int(out.get('priority') or 0)
        return out

    def _schedule(self, row) -> Dict[str, Any]:
        d = dict(row); d['enabled'] = bool(d['enabled']); return d

    def find_job_by_idempotency_key(self, idempotency_key: str) -> Dict[str, Any] | None:
        """Read a durable enqueue result even after it leaves the snapshot window."""
        with self._connect() as con:
            row = con.execute('SELECT * FROM jobs WHERE idempotency_key=?', (idempotency_key,)).fetchone()
            return self._job(row) if row else None

    def get_job(self, job_id: str) -> Dict[str, Any]:
        with self._connect() as con:
            row = con.execute('SELECT * FROM jobs WHERE id=?', (job_id,)).fetchone()
            if not row: raise QueueError('job not found')
            return self._job(row)

    def get_schedule(self, schedule_id: str) -> Dict[str, Any]:
        with self._connect() as con:
            row = con.execute('SELECT * FROM schedules WHERE id=?', (schedule_id,)).fetchone()
            if not row: raise QueueError('schedule not found')
            return self._schedule(row)

    def snapshot(self, *, job_limit=100, event_limit=80) -> Dict[str, Any]:
        """Bound job details, but count every job in the same SQLite read snapshot.

        This is an activity observation, not a maintenance lock or an idle lease.
        """
        self._reconcile_jobs()
        with self._connect() as con:
            # SELECT alone does not start a transaction with sqlite3's default
            # isolation mode. Keep totals and detail rows consistent while the
            # worker commits changes through a different WAL connection.
            con.execute('BEGIN')
            jobs = [self._job(r) for r in con.execute('SELECT * FROM jobs ORDER BY created_at DESC LIMIT ?', (int(job_limit),)).fetchall()]
            counts = {row['state']: row['n'] for row in con.execute(
                'SELECT state, COUNT(*) AS n FROM jobs GROUP BY state'
            ).fetchall()}
            schedules = [self._schedule(r) for r in con.execute('SELECT * FROM schedules ORDER BY created_at DESC').fetchall()]
            events = [dict(r) for r in con.execute('SELECT * FROM scheduler_events ORDER BY id DESC LIMIT ?', (int(event_limit),)).fetchall()]
            schedule_holds = [dict(r) for r in con.execute('SELECT pack_id,hold_id FROM schedule_quarantine_holds ORDER BY pack_id,hold_id').fetchall()]
        job_total = sum(counts.values())
        swarm = getattr(self.engine, 'swarm', None)
        return {'jobs': jobs, 'schedules': schedules, 'schedule_holds': schedule_holds, 'events': events, 'counts': counts, 'counts_scope': 'all_jobs', 'job_total': job_total, 'jobs_truncated': len(jobs) < job_total, 'max_concurrency': self.max_concurrency, 'transient_retries': self.transient_retries, 'active': bool(self.thread and self.thread.is_alive()), 'swarm_lanes': (swarm.summary().get('money_lanes', []) if swarm and getattr(swarm, 'enabled', False) else [])}
