from __future__ import annotations

import hashlib
import json
import secrets
import sqlite3
import threading
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict

from .price_marketing_reconciliation import PriceMarketingReconciliationError
from .sqlite_utils import connect
from .state import utcnow


class OutcomeObserverError(ValueError):
    pass


def _text(value: Any, limit: int = 1000) -> str:
    return str(value or '').strip()[:limit]


def _sha(value: Any) -> str:
    raw = json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False)
    return hashlib.sha256(raw.encode('utf-8')).hexdigest()


def _parse(ts: str) -> datetime:
    try:
        dt = datetime.fromisoformat(str(ts or '').replace('Z', '+00:00'))
    except Exception as exc:
        raise OutcomeObserverError('invalid observer timestamp') from exc
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


class PriceMarketingOutcomeObserver:
    """Durable read-only Gmail observation queue.

    Observer jobs may search/read provider state and report receipts. They can never
    authorize or execute a send.
    """

    ALLOWED_KINDS = {'SEND_CHECK', 'REPLY_CHECK'}

    def __init__(self, path: Path, reconciliation, *, recheck_seconds: int = 300):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.reconciliation = reconciliation
        self.recheck_seconds = max(60, min(86400, int(recheck_seconds or 300)))
        self.lock = threading.RLock()
        with closing(self.db()) as c, c:
            c.executescript(
                """
                CREATE TABLE IF NOT EXISTS price_marketing_observer_jobs(
                  id INTEGER PRIMARY KEY AUTOINCREMENT,
                  kind TEXT NOT NULL,
                  handoff_id INTEGER NOT NULL,
                  state_sha256 TEXT NOT NULL,
                  payload_json TEXT NOT NULL,
                  status TEXT NOT NULL,
                  attempts INTEGER NOT NULL DEFAULT 0,
                  lease_worker TEXT NOT NULL DEFAULT '',
                  lease_token_sha256 TEXT NOT NULL DEFAULT '',
                  lease_expires_at TEXT,
                  next_check_at TEXT,
                  receipt_json TEXT NOT NULL DEFAULT '',
                  receipt_sha256 TEXT NOT NULL DEFAULT '',
                  last_error TEXT NOT NULL DEFAULT '',
                  created_at TEXT NOT NULL,
                  updated_at TEXT NOT NULL,
                  completed_at TEXT,
                  UNIQUE(kind,handoff_id,state_sha256)
                );
                CREATE INDEX IF NOT EXISTS idx_pm_observer_status
                  ON price_marketing_observer_jobs(status,next_check_at,updated_at,id);
                CREATE TABLE IF NOT EXISTS price_marketing_observer_events(
                  id INTEGER PRIMARY KEY AUTOINCREMENT,
                  job_id INTEGER NOT NULL,
                  event TEXT NOT NULL,
                  detail TEXT NOT NULL DEFAULT '',
                  created_at TEXT NOT NULL
                );
                """
            )

    def db(self):
        c = connect(self.path)
        c.row_factory = sqlite3.Row
        return c

    def _event(self, c, job_id: int, event: str, detail: str = ''):
        c.execute(
            'INSERT INTO price_marketing_observer_events(job_id,event,detail,created_at) VALUES(?,?,?,?)',
            (int(job_id), event, _text(detail, 4000), utcnow()),
        )

    def _row(self, c, job_id: int):
        row = c.execute('SELECT * FROM price_marketing_observer_jobs WHERE id=?', (int(job_id),)).fetchone()
        if not row:
            raise OutcomeObserverError('observer job not found')
        return row

    def _public(self, row: dict):
        out = dict(row)
        out.pop('lease_token_sha256', None)
        try:
            out['payload'] = json.loads(out.pop('payload_json', '{}') or '{}')
        except Exception:
            out['payload'] = {}
            out.pop('payload_json', None)
        try:
            out['receipt'] = json.loads(out.pop('receipt_json', '{}') or '{}')
        except Exception:
            out['receipt'] = {}
            out.pop('receipt_json', None)
        out['read_only'] = True
        out['forbidden_actions'] = ['send', 'send_draft', 'modify_draft', 'approve_send']
        return out

    def _payload_from_check(self, check: dict) -> dict:
        kind = _text(check.get('kind'), 40)
        if kind not in self.ALLOWED_KINDS:
            raise OutcomeObserverError('unsupported observer check kind')
        payload = {
            'provider': 'gmail',
            'operation': 'observe_send' if kind == 'SEND_CHECK' else 'observe_reply',
            'read_only': True,
            'handoff_id': int(check.get('handoff_id') or 0),
            'recipient': _text(check.get('recipient'), 320),
            'observe_not_before': _text(check.get('observe_not_before'), 80),
            'reason': _text(check.get('reason'), 1000),
        }
        if kind == 'SEND_CHECK':
            payload.update({
                'request_sha256': _text(check.get('request_sha256'), 128),
                'gmail_draft_id': _text(check.get('gmail_draft_id'), 300),
                'gmail_message_id': _text(check.get('gmail_message_id'), 300),
                'gmail_thread_id': _text(check.get('gmail_thread_id'), 300),
                'approval_valid': bool(check.get('approval_valid')),
            })
        else:
            payload.update({
                'sent_message_id': _text(check.get('sent_message_id'), 300),
                'sent_thread_id': _text(check.get('sent_thread_id'), 300),
                'authorization_status': _text(check.get('authorization_status'), 100),
            })
        if payload['handoff_id'] <= 0:
            raise OutcomeObserverError('observer check requires handoff_id')
        return payload

    def sync(self):
        reconciliation = self.reconciliation.snapshot()
        checks = list(reconciliation.get('gmail_checks') or [])
        now = utcnow()
        active_pairs = set()
        created = 0
        with self.lock, closing(self.db()) as c, c:
            for check in checks:
                payload = self._payload_from_check(check)
                kind = _text(check.get('kind'), 40)
                handoff_id = int(payload['handoff_id'])
                active_pairs.add((kind, handoff_id))
                state_sha = _sha(payload)
                payload_json = json.dumps(payload, sort_keys=True, separators=(',', ':'), ensure_ascii=False)
                existing = c.execute(
                    'SELECT * FROM price_marketing_observer_jobs WHERE kind=? AND handoff_id=? AND state_sha256=?',
                    (kind, handoff_id, state_sha),
                ).fetchone()
                if existing:
                    continue
                c.execute(
                    """UPDATE price_marketing_observer_jobs
                       SET status='CANCELLED',updated_at=?,last_error='superseded by new provider-observation state'
                       WHERE kind=? AND handoff_id=? AND state_sha256<>?
                         AND status IN ('QUEUED','LEASED','WAITING_RECHECK','FAILED')""",
                    (now, kind, handoff_id, state_sha),
                )
                cur = c.execute(
                    """INSERT INTO price_marketing_observer_jobs(
                         kind,handoff_id,state_sha256,payload_json,status,next_check_at,created_at,updated_at
                       ) VALUES(?,?,?,?, 'QUEUED', ?,?,?)""",
                    (kind, handoff_id, state_sha, payload_json, now, now, now),
                )
                self._event(c, int(cur.lastrowid), 'QUEUED', state_sha)
                created += 1

            open_rows = c.execute(
                """SELECT id,kind,handoff_id FROM price_marketing_observer_jobs
                   WHERE status IN ('QUEUED','LEASED','WAITING_RECHECK','FAILED')"""
            ).fetchall()
            for row in open_rows:
                pair = (str(row['kind']), int(row['handoff_id']))
                if pair not in active_pairs:
                    c.execute(
                        "UPDATE price_marketing_observer_jobs SET status='CANCELLED',updated_at=?,last_error='observation no longer pending' WHERE id=?",
                        (now, int(row['id'])),
                    )
                    self._event(c, int(row['id']), 'CANCELLED_STATE_RESOLVED')
        return {'created': created, 'pending_checks': len(checks)}

    def lease(self, data: Dict[str, Any]):
        self.sync()
        worker = _text(data.get('worker'), 160)
        if not worker:
            raise OutcomeObserverError('worker is required')
        seconds = max(30, min(900, int(data.get('lease_seconds') or 300)))
        now_dt = datetime.now(timezone.utc)
        now = now_dt.isoformat()
        expires = (now_dt + timedelta(seconds=seconds)).isoformat()
        token = secrets.token_urlsafe(24)
        token_sha = hashlib.sha256(token.encode('utf-8')).hexdigest()

        with self.lock, closing(self.db()) as c, c:
            rows = c.execute(
                """SELECT * FROM price_marketing_observer_jobs
                   WHERE status IN ('QUEUED','LEASED','WAITING_RECHECK')
                   ORDER BY created_at,id"""
            ).fetchall()
            chosen = None
            for row in rows:
                status = str(row['status'])
                if status == 'QUEUED':
                    chosen = row
                    break
                if status == 'WAITING_RECHECK':
                    try:
                        if not row['next_check_at'] or _parse(row['next_check_at']) <= now_dt:
                            chosen = row
                            break
                    except OutcomeObserverError:
                        chosen = row
                        break
                if status == 'LEASED':
                    try:
                        if not row['lease_expires_at'] or _parse(row['lease_expires_at']) <= now_dt:
                            chosen = row
                            break
                    except OutcomeObserverError:
                        chosen = row
                        break
            if chosen is None:
                return {'version': 1, 'work': None, 'truth_boundary': self.truth_boundary()}
            job_id = int(chosen['id'])
            c.execute(
                """UPDATE price_marketing_observer_jobs
                   SET status='LEASED',attempts=attempts+1,lease_worker=?,lease_token_sha256=?,
                       lease_expires_at=?,updated_at=?,last_error=''
                   WHERE id=?""",
                (worker, token_sha, expires, now, job_id),
            )
            self._event(c, job_id, 'LEASED', f'worker={worker}; expires={expires}')
            row = self._row(c, job_id)
            public = self._public(dict(row))
            public['lease_token'] = token
        return {'version': 1, 'work': public, 'truth_boundary': self.truth_boundary()}

    def _validate_lease(self, c, job_id: int, token: str):
        row = self._row(c, job_id)
        if row['status'] == 'COMPLETED':
            return row
        if row['status'] != 'LEASED':
            raise OutcomeObserverError('observer job is not leased')
        expected = str(row['lease_token_sha256'] or '')
        actual = hashlib.sha256(_text(token, 500).encode('utf-8')).hexdigest()
        if not token or not secrets.compare_digest(expected, actual):
            raise OutcomeObserverError('invalid observer lease token')
        if not row['lease_expires_at'] or _parse(row['lease_expires_at']) <= datetime.now(timezone.utc):
            raise OutcomeObserverError('observer lease expired')
        return row

    def complete(self, data: Dict[str, Any]):
        if data.get('confirm') != 'RECORD READ ONLY OBSERVATION RECEIPT':
            raise OutcomeObserverError('completion requires confirm="RECORD READ ONLY OBSERVATION RECEIPT"')
        job_id = int(data.get('id') or 0)
        token = _text(data.get('lease_token'), 500)
        receipt = dict(data.get('receipt') or {})
        found = receipt.get('found') is True

        with self.lock, closing(self.db()) as c:
            row = self._validate_lease(c, job_id, token)
            if row['status'] == 'COMPLETED':
                return self._public(dict(row))
            job = self._public(dict(row))
        payload = dict(job.get('payload') or {})
        kind = str(job.get('kind') or '')

        if not found:
            next_check = (datetime.now(timezone.utc) + timedelta(seconds=self.recheck_seconds)).isoformat()
            receipt_json = json.dumps({'found': False}, sort_keys=True)
            with self.lock, closing(self.db()) as c, c:
                self._validate_lease(c, job_id, token)
                c.execute(
                    """UPDATE price_marketing_observer_jobs
                       SET status='WAITING_RECHECK',receipt_json=?,receipt_sha256=?,next_check_at=?,
                           lease_token_sha256='',lease_expires_at=NULL,updated_at=?
                       WHERE id=?""",
                    (receipt_json, _sha({'found': False}), next_check, utcnow(), job_id),
                )
                self._event(c, job_id, 'NO_CHANGE', next_check)
            return self.get(job_id)

        if kind == 'SEND_CHECK':
            result = self.reconciliation.record_gmail_send({
                'confirm': 'RECONCILE GMAIL SEND OBSERVED',
                'handoff_id': payload.get('handoff_id'),
                'request_sha256': payload.get('request_sha256'),
                'gmail_draft_id': payload.get('gmail_draft_id'),
                'gmail_message_id': payload.get('gmail_message_id'),
                'gmail_thread_id': payload.get('gmail_thread_id'),
                'sent_message_id': _text(receipt.get('sent_message_id'), 300),
                'sent_thread_id': _text(receipt.get('sent_thread_id'), 300),
                'observation_source': _text(receipt.get('observation_source'), 160),
                'provider_receipt_id': _text(receipt.get('provider_receipt_id'), 500),
            })
        elif kind == 'REPLY_CHECK':
            result = self.reconciliation.record_gmail_reply({
                'confirm': 'RECONCILE GMAIL REPLY OBSERVED',
                'handoff_id': payload.get('handoff_id'),
                'reply_message_id': _text(receipt.get('reply_message_id'), 300),
                'reply_thread_id': _text(receipt.get('reply_thread_id'), 300),
                'reply_summary': _text(receipt.get('reply_summary'), 4000),
                'reply_outcome': _text(receipt.get('reply_outcome'), 40),
            })
        else:
            raise OutcomeObserverError('unsupported observer job kind')

        normalized = {
            'found': True,
            'provider_receipt_id': _text(receipt.get('provider_receipt_id'), 500),
            'result_status': _text(result.get('status'), 120),
        }
        receipt_json = json.dumps(normalized, sort_keys=True, separators=(',', ':'))
        now = utcnow()
        with self.lock, closing(self.db()) as c, c:
            self._validate_lease(c, job_id, token)
            c.execute(
                """UPDATE price_marketing_observer_jobs
                   SET status='COMPLETED',receipt_json=?,receipt_sha256=?,lease_token_sha256='',
                       lease_expires_at=NULL,updated_at=?,completed_at=?
                   WHERE id=?""",
                (receipt_json, _sha(normalized), now, now, job_id),
            )
            self._event(c, job_id, 'COMPLETED', normalized['result_status'])
        return self.get(job_id)

    def fail(self, data: Dict[str, Any]):
        if data.get('confirm') != 'RECORD OBSERVER FAILURE':
            raise OutcomeObserverError('failure requires confirm="RECORD OBSERVER FAILURE"')
        job_id = int(data.get('id') or 0)
        token = _text(data.get('lease_token'), 500)
        error = _text(data.get('error'), 4000)
        if not error:
            raise OutcomeObserverError('error is required')
        with self.lock, closing(self.db()) as c, c:
            self._validate_lease(c, job_id, token)
            c.execute(
                """UPDATE price_marketing_observer_jobs
                   SET status='FAILED',last_error=?,lease_token_sha256='',lease_expires_at=NULL,updated_at=?
                   WHERE id=?""",
                (error, utcnow(), job_id),
            )
            self._event(c, job_id, 'FAILED', error)
        return self.get(job_id)

    def retry(self, data: Dict[str, Any]):
        if data.get('confirm') != 'REQUEUE OBSERVER JOB':
            raise OutcomeObserverError('retry requires confirm="REQUEUE OBSERVER JOB"')
        job_id = int(data.get('id') or 0)
        with self.lock, closing(self.db()) as c, c:
            row = self._row(c, job_id)
            if row['status'] != 'FAILED':
                raise OutcomeObserverError('only failed observer jobs can be requeued')
            c.execute(
                """UPDATE price_marketing_observer_jobs
                   SET status='QUEUED',last_error='',next_check_at=?,updated_at=?
                   WHERE id=?""",
                (utcnow(), utcnow(), job_id),
            )
            self._event(c, job_id, 'REQUEUED')
        return self.get(job_id)

    def get(self, job_id: int):
        with closing(self.db()) as c:
            row = self._row(c, job_id)
        return self._public(dict(row))

    def truth_boundary(self):
        return (
            'Outcome Observer is read-only. It may search/read Gmail provider state and report observations, '
            'but it cannot send, approve, edit, or authorize email. No-change checks are not sends or replies.'
        )

    def snapshot(self):
        sync = self.sync()
        with closing(self.db()) as c:
            rows = [self._public(dict(x)) for x in c.execute(
                'SELECT * FROM price_marketing_observer_jobs ORDER BY updated_at DESC,id DESC LIMIT 250'
            )]
        counts = {}
        for row in rows:
            counts[row['status']] = counts.get(row['status'], 0) + 1
        return {
            'version': 1,
            'work': rows,
            'queued': [x for x in rows if x['status'] == 'QUEUED'],
            'waiting_recheck': [x for x in rows if x['status'] == 'WAITING_RECHECK'],
            'leased': [x for x in rows if x['status'] == 'LEASED'],
            'failed': [x for x in rows if x['status'] == 'FAILED'],
            'completed': [x for x in rows if x['status'] == 'COMPLETED'],
            'summary': {
                'total': len(rows),
                'pending_checks': sync.get('pending_checks', 0),
                **{k.lower(): v for k, v in counts.items()},
            },
            'truth_boundary': self.truth_boundary(),
        }
