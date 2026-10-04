from __future__ import annotations

import json
import sqlite3
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from .packs import WorkflowPackRegistry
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
        self.lock = threading.RLock()
        self.stop_event = threading.Event()
        self.thread: threading.Thread | None = None
        self._init_db()
        self._recover()

    def _connect(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        con = sqlite3.connect(self.path, timeout=10, factory=ClosingConnection)
        con.row_factory = sqlite3.Row
        con.execute('PRAGMA journal_mode=WAL')
        con.execute('PRAGMA synchronous=FULL')
        return con

    def _init_db(self):
        with self._connect() as con:
            con.executescript('''
            CREATE TABLE IF NOT EXISTS jobs (
              id TEXT PRIMARY KEY, pack_id TEXT NOT NULL, params_json TEXT NOT NULL, inputs_json TEXT NOT NULL,
              priority INTEGER NOT NULL DEFAULT 50, state TEXT NOT NULL, created_at TEXT NOT NULL,
              updated_at TEXT NOT NULL, started_at TEXT, finished_at TEXT, mission_id TEXT,
              error TEXT, schedule_id TEXT, scheduled_for TEXT, idempotency_key TEXT UNIQUE, compiled_json TEXT
            );
            CREATE INDEX IF NOT EXISTS jobs_state_priority ON jobs(state, priority DESC, created_at ASC);
            CREATE TABLE IF NOT EXISTS schedules (
              id TEXT PRIMARY KEY, name TEXT NOT NULL, pack_id TEXT NOT NULL, params_json TEXT NOT NULL,
              enabled INTEGER NOT NULL, kind TEXT NOT NULL, interval_minutes INTEGER, run_at TEXT,
              next_run_at TEXT, last_run_at TEXT, last_job_id TEXT, runs_count INTEGER NOT NULL DEFAULT 0,
              max_runs INTEGER, overlap_policy TEXT NOT NULL DEFAULT 'SKIP_IF_OPEN', created_at TEXT NOT NULL, updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS scheduler_events (
              id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT NOT NULL, kind TEXT NOT NULL, schedule_id TEXT, job_id TEXT, message TEXT NOT NULL
            );
            ''')

    def _recover(self):
        # STARTING without a mission means the host died before mission creation: safe to requeue.
        with self._connect() as con:
            con.execute("UPDATE jobs SET state='QUEUED', updated_at=?, error='Recovered after restart before mission creation' WHERE state='STARTING' AND (mission_id IS NULL OR mission_id='')", (utcnow(),))
            rows = con.execute("SELECT * FROM jobs WHERE state IN ('STARTING','RUNNING','WAITING_HUMAN','PAUSED') AND mission_id IS NOT NULL").fetchall()
            for row in rows:
                self._reconcile_row(con, row)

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

    def add_schedule(self, name: str, pack_id: str, params=None, *, kind='interval', interval_minutes=None, run_at=None, enabled=True, max_runs=None, overlap_policy='SKIP_IF_OPEN') -> Dict[str, Any]:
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
        policy = str(overlap_policy or 'SKIP_IF_OPEN').upper()
        if policy not in {'SKIP_IF_OPEN', 'QUEUE_ANYWAY'}:
            raise QueueError('overlap_policy must be SKIP_IF_OPEN or QUEUE_ANYWAY')
        sid = str(uuid.uuid4())
        ts = utcnow()
        with self._connect() as con:
            con.execute('''INSERT INTO schedules(id,name,pack_id,params_json,enabled,kind,interval_minutes,run_at,next_run_at,max_runs,overlap_policy,created_at,updated_at)
                           VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)''',
                        (sid, str(name or pack_id)[:120], pack_id, json.dumps(params or {}), 1 if enabled else 0, kind, interval, run_at, _iso(next_run), int(max_runs) if max_runs else None, policy, ts, ts))
        self._sched_event('CREATED', sid, None, f'schedule created for pack {pack_id}')
        return self.get_schedule(sid)

    def set_schedule_enabled(self, schedule_id: str, enabled: bool) -> Dict[str, Any]:
        with self._connect() as con:
            row = con.execute('SELECT * FROM schedules WHERE id=?', (schedule_id,)).fetchone()
            if not row:
                raise QueueError('schedule not found')
            next_run = row['next_run_at']
            if enabled and not _dt(next_run):
                now = datetime.now(timezone.utc)
                if row['kind'] == 'interval':
                    next_run = _iso(now + timedelta(minutes=int(row['interval_minutes'] or 1)))
                elif row['run_at']:
                    next_run = row['run_at']
            con.execute('UPDATE schedules SET enabled=?, next_run_at=?, updated_at=? WHERE id=?', (1 if enabled else 0, next_run, utcnow(), schedule_id))
        self._sched_event('ENABLED' if enabled else 'PAUSED', schedule_id, None, 'schedule enabled' if enabled else 'schedule paused')
        return self.get_schedule(schedule_id)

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
        with self._connect() as con:
            rows = con.execute('SELECT * FROM schedules WHERE enabled=1 AND next_run_at IS NOT NULL ORDER BY next_run_at ASC').fetchall()
            for row in rows:
                due = _dt(row['next_run_at'])
                if not due or due > now:
                    continue
                if row['max_runs'] and int(row['runs_count']) >= int(row['max_runs']):
                    con.execute('UPDATE schedules SET enabled=0, updated_at=? WHERE id=?', (utcnow(), row['id']))
                    continue
                open_count = con.execute("SELECT COUNT(*) n FROM jobs WHERE schedule_id=? AND state IN ('QUEUED','STARTING','RUNNING','WAITING_HUMAN','PAUSED')", (row['id'],)).fetchone()['n']
                scheduled_for = _iso(due)
                if row['overlap_policy'] == 'SKIP_IF_OPEN' and open_count:
                    self._sched_event('SKIPPED', row['id'], None, f'scheduled fire {scheduled_for} skipped because prior job is still open', con=con)
                    self._advance_schedule(con, row, due, last_job_id=row['last_job_id'], increment=False)
                    continue
                idem = f'schedule:{row["id"]}:{scheduled_for}'
                try:
                    job = self.enqueue(row['pack_id'], json.loads(row['params_json']), [], schedule_id=row['id'], scheduled_for=scheduled_for, idempotency_key=idem)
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
            con.execute('BEGIN IMMEDIATE')
            row = con.execute("SELECT * FROM jobs WHERE state='QUEUED' ORDER BY priority DESC, created_at ASC LIMIT 1").fetchone()
            if not row:
                con.commit(); return None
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
                con.execute("UPDATE jobs SET state='RUNNING', mission_id=?, updated_at=? WHERE id=?", (mission['id'], utcnow(), job['id']))
            with self.store.lock:
                metrics = self.store.state.setdefault('metrics', {})
                metrics['automation_jobs_started'] = int(metrics.get('automation_jobs_started', 0)) + 1
                self.store.save()
            self.store.event('AUTOMATION', f'queue job launched mission {mission["id"][:8]}', mission['id'], job_id=job['id'], pack_id=job['pack_id'])
        except Exception as exc:
            with self._connect() as con:
                con.execute("UPDATE jobs SET state='FAILED', error=?, finished_at=?, updated_at=? WHERE id=?", (str(exc)[:2000], utcnow(), utcnow(), job['id']))
            self.store.event('AUTOMATION', f'queue job failed to launch: {exc}', job_id=job['id'])

    def _mission(self, mission_id: str | None):
        if not mission_id:
            return None
        return next((m for m in self.store.state.get('missions', []) if m.get('id') == mission_id), None)

    def _reconcile_row(self, con, row):
        mission = self._mission(row['mission_id'])
        if not mission:
            if row['state'] in {'RUNNING','WAITING_HUMAN','PAUSED'}:
                con.execute("UPDATE jobs SET state='PAUSED', error='Mission record unavailable after restart', updated_at=? WHERE id=?", (utcnow(), row['id']))
            return
        ms = mission.get('status')
        if ms in HUMAN_MISSION_STATES:
            state, finished = 'WAITING_HUMAN', None
        elif ms == 'PAUSED':
            state, finished = 'PAUSED', None
        elif ms == 'COMPLETE':
            state, finished = 'COMPLETE', utcnow()
        elif ms == 'FAILED':
            state, finished = 'FAILED', utcnow()
        elif ms == 'CANCELLED':
            state, finished = 'CANCELLED', utcnow()
        else:
            state, finished = 'RUNNING', None
        if state != row['state'] or finished:
            con.execute('UPDATE jobs SET state=?, finished_at=COALESCE(finished_at,?), updated_at=?, error=? WHERE id=?',
                        (state, finished, utcnow(), mission.get('error'), row['id']))

    def _reconcile_jobs(self):
        with self._connect() as con:
            rows = con.execute("SELECT * FROM jobs WHERE state IN ('STARTING','RUNNING','WAITING_HUMAN','PAUSED')").fetchall()
            for row in rows:
                self._reconcile_row(con, row)

    def _sched_event(self, kind, schedule_id, job_id, message, con=None):
        owns = con is None
        db = con or self._connect()
        db.execute('INSERT INTO scheduler_events(ts,kind,schedule_id,job_id,message) VALUES(?,?,?,?,?)', (utcnow(), kind, schedule_id, job_id, message[:2000]))
        if owns:
            db.commit(); db.close()
        self.store.event('SCHEDULE', message, job_id=job_id, schedule_id=schedule_id)

    def _job(self, row) -> Dict[str, Any]:
        return dict(row)

    def _schedule(self, row) -> Dict[str, Any]:
        d = dict(row); d['enabled'] = bool(d['enabled']); return d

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
        self._reconcile_jobs()
        with self._connect() as con:
            jobs = [self._job(r) for r in con.execute('SELECT * FROM jobs ORDER BY created_at DESC LIMIT ?', (int(job_limit),)).fetchall()]
            schedules = [self._schedule(r) for r in con.execute('SELECT * FROM schedules ORDER BY created_at DESC').fetchall()]
            events = [dict(r) for r in con.execute('SELECT * FROM scheduler_events ORDER BY id DESC LIMIT ?', (int(event_limit),)).fetchall()]
        counts = {}
        for j in jobs: counts[j['state']] = counts.get(j['state'], 0) + 1
        return {'jobs': jobs, 'schedules': schedules, 'events': events, 'counts': counts, 'max_concurrency': self.max_concurrency, 'active': bool(self.thread and self.thread.is_alive())}