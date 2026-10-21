"""Durable connector work queue for external plugin/tool execution.

The local ULTRON runtime cannot call ChatGPT plugins directly. This queue exposes
idempotent action requests that an approved connector worker may lease and execute,
then accepts provider receipts. A queued or leased request never proves an external
action happened.
"""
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

from .sqlite_utils import connect
from .state import utcnow


class ConnectorWorkError(ValueError):
    pass


def _text(value: Any, limit: int) -> str:
    return str(value or '').strip()[:limit]


def _sha_text(value: str) -> str:
    return hashlib.sha256(value.encode('utf-8')).hexdigest()


def _sha_obj(value: Any) -> str:
    raw = json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False)
    return _sha_text(raw)


def _parse(ts: str) -> datetime:
    try:
        dt = datetime.fromisoformat(str(ts or '').replace('Z', '+00:00'))
    except Exception as exc:
        raise ConnectorWorkError('invalid queue timestamp') from exc
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


class ConnectorWorkQueue:
    ALLOWED_OPERATIONS = {'create_draft'}

    def __init__(self, path: Path, outreach_bridge):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.outreach_bridge = outreach_bridge
        self.lock = threading.RLock()
        with closing(self.db()) as c, c:
            c.executescript('''
            CREATE TABLE IF NOT EXISTS connector_work(
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              handoff_id INTEGER NOT NULL,
              provider TEXT NOT NULL,
              operation TEXT NOT NULL,
              request_sha256 TEXT NOT NULL,
              payload_json TEXT NOT NULL,
              status TEXT NOT NULL,
              attempts INTEGER NOT NULL DEFAULT 0,
              lease_worker TEXT NOT NULL DEFAULT '',
              lease_token_sha256 TEXT NOT NULL DEFAULT '',
              lease_expires_at TEXT,
              receipt_json TEXT NOT NULL DEFAULT '',
              receipt_sha256 TEXT NOT NULL DEFAULT '',
              last_error TEXT NOT NULL DEFAULT '',
              created_at TEXT NOT NULL,
              updated_at TEXT NOT NULL,
              completed_at TEXT,
              UNIQUE(handoff_id, operation, request_sha256)
            );
            CREATE TABLE IF NOT EXISTS connector_work_events(
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              work_id INTEGER NOT NULL,
              event TEXT NOT NULL,
              detail TEXT NOT NULL DEFAULT '',
              created_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_connector_work_status ON connector_work(status, updated_at, id);
            ''')

    def db(self):
        c = connect(self.path)
        c.row_factory = sqlite3.Row
        return c

    def _event(self, c, work_id: int, event: str, detail: str = ''):
        c.execute(
            'INSERT INTO connector_work_events(work_id,event,detail,created_at) VALUES(?,?,?,?)',
            (int(work_id), event, _text(detail, 4000), utcnow()),
        )

    def _public(self, row: dict, *, include_payload: bool = True) -> dict:
        out = dict(row)
        out.pop('lease_token_sha256', None)
        try:
            payload = json.loads(out.pop('payload_json', '') or '{}')
        except Exception:
            payload = {}
        try:
            receipt = json.loads(out.pop('receipt_json', '') or '{}')
        except Exception:
            receipt = {}
        if include_payload:
            out['payload'] = payload
        out['receipt'] = receipt
        out['truth_boundary'] = 'Queue state proves only local orchestration. External action is recognized only from an accepted provider receipt.'
        return out

    def _row(self, c, work_id: int):
        row = c.execute('SELECT * FROM connector_work WHERE id=?', (int(work_id),)).fetchone()
        if not row:
            raise ConnectorWorkError('connector work item not found')
        return row

    def enqueue(self, data: Dict[str, Any]):
        handoff_id = int(data.get('handoff_id') or data.get('id') or 0)
        if handoff_id <= 0:
            raise ConnectorWorkError('handoff_id is required')
        handoff = self.outreach_bridge.get(handoff_id)
        if handoff.get('status') == 'GMAIL_DRAFT_CREATED':
            # If a prior receipt already proved the draft, do not create new work.
            with closing(self.db()) as c:
                row = c.execute(
                    "SELECT * FROM connector_work WHERE handoff_id=? AND operation='create_draft' AND status='COMPLETED' ORDER BY id DESC LIMIT 1",
                    (handoff_id,),
                ).fetchone()
            if row:
                return self._public(dict(row))
            raise ConnectorWorkError('handoff already has a recorded Gmail draft')
        if handoff.get('status') != 'HANDOFF_READY':
            raise ConnectorWorkError('handoff is not ready for connector execution')
        payload = dict(handoff.get('gmail_tool_request') or {})
        operation = _text(payload.get('operation') or 'create_draft', 80)
        if operation not in self.ALLOWED_OPERATIONS:
            raise ConnectorWorkError('unsupported connector operation')
        payload['provider'] = 'gmail'
        payload['operation'] = operation
        # Bind queue work to the handoff request hash so refreshed drafts cannot reuse stale work.
        payload['handoff_id'] = handoff_id
        payload['request_sha256'] = handoff.get('request_sha256')
        payload_json = json.dumps(payload, sort_keys=True, separators=(',', ':'), ensure_ascii=False)
        sha = _sha_text(payload_json)
        now = utcnow()
        with self.lock, closing(self.db()) as c, c:
            c.execute("BEGIN IMMEDIATE")
            existing = c.execute(
                'SELECT * FROM connector_work WHERE handoff_id=? AND operation=? AND request_sha256=?',
                (handoff_id, operation, sha),
            ).fetchone()
            if existing:
                return self._public(dict(existing))
            unresolved = c.execute(
                "SELECT id FROM connector_work WHERE handoff_id=? AND operation=? AND attempts>0 AND status IN ('LEASED','UNCERTAIN','FAILED','RECEIPT_RECORDED') LIMIT 1",
                (handoff_id, operation),
            ).fetchone()
            if unresolved:
                raise ConnectorWorkError('prior connector attempt requires outcome reconciliation before replacement')
            for prior in c.execute(
                "SELECT * FROM connector_work WHERE handoff_id=? AND status='QUEUED' AND attempts>0",
                (handoff_id,),
            ).fetchall():
                if not self._retry_is_reconciled(c, prior):
                    raise ConnectorWorkError('legacy queued retry requires outcome reconciliation before replacement')
            stale = c.execute(
                "SELECT id FROM connector_work WHERE handoff_id=? AND operation=? AND request_sha256<>? AND status='QUEUED'",
                (handoff_id, operation, sha),
            ).fetchall()
            for old in stale:
                c.execute(
                    "UPDATE connector_work SET status='CANCELLED',updated_at=?,last_error='superseded by refreshed handoff' WHERE id=?",
                    (now, int(old['id'])),
                )
                self._event(c, int(old['id']), 'CANCELLED_SUPERSEDED', sha)
            cur = c.execute(
                '''INSERT INTO connector_work(handoff_id,provider,operation,request_sha256,payload_json,status,created_at,updated_at)
                   VALUES(?,?,?,?,?,'QUEUED',?,?)''',
                (handoff_id, 'gmail', operation, sha, payload_json, now, now),
            )
            wid = int(cur.lastrowid)
            self._event(c, wid, 'QUEUED', sha)
        return self.get(wid)

    @staticmethod
    def _retry_is_reconciled(c, row):
        if not row['attempts']:
            return True
        event = c.execute('SELECT event FROM connector_work_events WHERE work_id=? ORDER BY id DESC LIMIT 1', (row['id'],)).fetchone()
        return bool(event and event['event'] == 'REQUEUED_NO_ACTION')

    def _handoff_matches(self, row):
        payload = json.loads(row['payload_json'])
        handoff = self.outreach_bridge.get(int(row['handoff_id']))
        return bool(payload.get('request_sha256') and
                    payload['request_sha256'] == handoff.get('request_sha256') and
                    handoff.get('status') == 'HANDOFF_READY')

    def lease(self, data: Dict[str, Any]):
        worker = _text(data.get('worker'), 160)
        if not worker:
            raise ConnectorWorkError('worker is required')
        seconds = max(30, min(900, int(data.get('lease_seconds') or 300)))
        now_dt = datetime.now(timezone.utc)
        now = now_dt.isoformat()
        expires = (now_dt + timedelta(seconds=seconds)).isoformat()
        token = secrets.token_urlsafe(24)
        with self.lock, closing(self.db()) as c, c:
            c.execute('BEGIN IMMEDIATE')
            for row in c.execute("SELECT * FROM connector_work WHERE status='LEASED'").fetchall():
                try:
                    expired = not row['lease_expires_at'] or _parse(row['lease_expires_at']) <= now_dt
                except ConnectorWorkError:
                    expired = True
                if expired:
                    c.execute("UPDATE connector_work SET status='UNCERTAIN',updated_at=?,last_error='lease expired; external outcome requires reconciliation' WHERE id=?", (now, row['id']))
                    self._event(c, row['id'], 'UNCERTAIN', 'lease expiration does not prove no provider action')
            for row in c.execute("SELECT * FROM connector_work WHERE status='QUEUED' AND attempts>0").fetchall():
                if not self._retry_is_reconciled(c, row):
                    c.execute("UPDATE connector_work SET status='UNCERTAIN',updated_at=?,last_error='legacy queued retry lacks no-action reconciliation' WHERE id=?", (now, row['id']))
                    self._event(c, row['id'], 'UNCERTAIN', 'legacy queued retry requires outcome reconciliation')
            chosen = None
            for row in c.execute("SELECT * FROM connector_work WHERE status='QUEUED' ORDER BY created_at,id").fetchall():
                if c.execute(
                    "SELECT 1 FROM connector_work WHERE handoff_id=? AND id<>? AND attempts>0 AND status IN ('LEASED','UNCERTAIN','FAILED','RECEIPT_RECORDED') LIMIT 1",
                    (row['handoff_id'], row['id']),
                ).fetchone():
                    # Fence duplicate queued rows left by older runtimes too.
                    continue
                try:
                    current = self._handoff_matches(row)
                except Exception:
                    current = False
                if not current:
                    c.execute("UPDATE connector_work SET status='CANCELLED',updated_at=?,last_error='queued handoff no longer current' WHERE id=?", (now, row['id']))
                    self._event(c, row['id'], 'CANCELLED_SUPERSEDED')
                    continue
                chosen = row
                break
            if chosen is None:
                return {'version': '0.50', 'work': None, 'truth_boundary': 'No connector work is currently leaseable; uncertain outcomes require reconciliation.'}
            wid = int(chosen['id'])
            c.execute(
                "UPDATE connector_work SET status='LEASED',attempts=attempts+1,lease_worker=?,lease_token_sha256=?,lease_expires_at=?,updated_at=?,last_error='' WHERE id=? AND status='QUEUED'",
                (worker, _sha_text(token), expires, now, wid),
            )
            self._event(c, wid, 'LEASED', f'worker={worker}; expires={expires}')
            public = self._public(dict(self._row(c, wid)))
            public['lease_token'] = token
        return {'version': '0.50', 'work': public, 'truth_boundary': 'A lease authorizes one connector attempt; it does not prove the provider action succeeded.'}

    def _validate_lease(self, c, work_id: int, token: str, *, allow_expired=False):
        row = self._row(c, work_id)
        allowed = {'LEASED', 'UNCERTAIN'} if allow_expired else {'LEASED'}
        if row['status'] not in allowed:
            raise ConnectorWorkError('connector work item is not leased')
        if not token or not secrets.compare_digest(_sha_text(token), str(row['lease_token_sha256'] or '')):
            raise ConnectorWorkError('invalid lease token')
        if not allow_expired and (not row['lease_expires_at'] or _parse(row['lease_expires_at']) <= datetime.now(timezone.utc)):
            raise ConnectorWorkError('connector work lease expired')
        return row

    @staticmethod
    def _normalize_receipt(receipt):
        normalized = {key: _text(receipt.get(key), limit) for key, limit in (
            ('draft_id', 300), ('message_id', 300), ('thread_id', 300),
            ('web_url', 2000), ('account_reference', 500),
        )}
        if not all(normalized[key] for key in ('draft_id', 'message_id', 'thread_id')):
            raise ConnectorWorkError('provider receipt requires draft_id, message_id, and thread_id')
        return normalized

    def complete(self, data: Dict[str, Any]):
        if data.get('confirm') != 'RECORD CONNECTOR RECEIPT':
            raise ConnectorWorkError('completion requires confirm="RECORD CONNECTOR RECEIPT"')
        work_id = int(data.get('id') or 0)
        receipt = self._normalize_receipt(dict(data.get('receipt') or {}))
        receipt_json = json.dumps(receipt, sort_keys=True, separators=(',', ':'), ensure_ascii=False)
        receipt_sha = _sha_text(receipt_json)
        with self.lock, closing(self.db()) as c, c:
            c.execute('BEGIN IMMEDIATE')
            row = self._row(c, work_id)
            if row['operation'] not in self.ALLOWED_OPERATIONS:
                raise ConnectorWorkError('unsupported connector operation')
            if row['receipt_sha256']:
                if row['receipt_sha256'] != receipt_sha:
                    raise ConnectorWorkError('a different connector receipt is already journaled')
                if row['status'] == 'COMPLETED':
                    return self._public(dict(row))
                if row['status'] != 'RECEIPT_RECORDED':
                    raise ConnectorWorkError('connector receipt journal has an invalid state')
            else:
                self._validate_lease(c, work_id, _text(data.get('lease_token'), 500), allow_expired=True)
                # Persist before touching the separate bridge database. A crash
                # cannot make this provider action leaseable a second time.
                c.execute("UPDATE connector_work SET status='RECEIPT_RECORDED',receipt_json=?,receipt_sha256=?,updated_at=?,last_error='' WHERE id=?",
                          (receipt_json, receipt_sha, utcnow(), work_id))
                self._event(c, work_id, 'RECEIPT_RECORDED', receipt_sha)
        return self.reconcile_receipt({'id': work_id, 'confirm': 'RECONCILE CONNECTOR RECEIPT'})

    def reconcile_receipt(self, data: Dict[str, Any]):
        if data.get('confirm') != 'RECONCILE CONNECTOR RECEIPT':
            raise ConnectorWorkError('reconciliation requires confirm="RECONCILE CONNECTOR RECEIPT"')
        work_id = int(data.get('id') or 0)
        with self.lock, closing(self.db()) as c:
            row = self._row(c, work_id)
            if row['status'] == 'COMPLETED':
                return self._public(dict(row))
            if row['status'] != 'RECEIPT_RECORDED' or not row['receipt_sha256']:
                raise ConnectorWorkError('no journaled connector receipt exists')
            if row['operation'] not in self.ALLOWED_OPERATIONS:
                raise ConnectorWorkError('unsupported connector operation')
            if _sha_text(row['receipt_json']) != row['receipt_sha256']:
                raise ConnectorWorkError('connector receipt journal integrity mismatch')
            receipt = self._normalize_receipt(json.loads(row['receipt_json']))
            payload = json.loads(row['payload_json'])
            handoff_id = int(row['handoff_id'])
        try:
            self.outreach_bridge.record_draft_created({
                'id': handoff_id, **receipt,
                'request_sha256': payload.get('request_sha256'),
                'confirm': 'RECORD GMAIL DRAFT CREATED',
            })
        except Exception as exc:
            with self.lock, closing(self.db()) as c, c:
                c.execute("UPDATE connector_work SET last_error=?,updated_at=? WHERE id=? AND status='RECEIPT_RECORDED'", (_text(exc, 4000), utcnow(), work_id))
                self._event(c, work_id, 'RECEIPT_APPLY_FAILED', _text(exc, 4000))
            raise ConnectorWorkError('connector receipt is journaled; bridge reconciliation failed') from exc
        with self.lock, closing(self.db()) as c, c:
            c.execute('BEGIN IMMEDIATE')
            current = self._row(c, work_id)
            if current['status'] == 'COMPLETED':
                return self._public(dict(current))
            if current['status'] != 'RECEIPT_RECORDED' or current['receipt_sha256'] != row['receipt_sha256']:
                raise ConnectorWorkError('connector receipt changed during reconciliation')
            now = utcnow()
            c.execute("UPDATE connector_work SET status='COMPLETED',updated_at=?,completed_at=?,last_error='',lease_token_sha256='',lease_expires_at=NULL WHERE id=?", (now, now, work_id))
            self._event(c, work_id, 'COMPLETED', row['receipt_sha256'])
        return self.get(work_id)

    def fail(self, data: Dict[str, Any]):
        if data.get('confirm') != 'RECORD CONNECTOR FAILURE':
            raise ConnectorWorkError('failure recording requires confirm="RECORD CONNECTOR FAILURE"')
        work_id = int(data.get('id') or 0)
        error = _text(data.get('error'), 4000)
        if not error:
            raise ConnectorWorkError('error is required')
        with self.lock, closing(self.db()) as c, c:
            c.execute('BEGIN IMMEDIATE')
            row = self._row(c, work_id)
            if row['status'] == 'COMPLETED':
                return self._public(dict(row))
            self._validate_lease(c, work_id, _text(data.get('lease_token'), 500))
            c.execute("UPDATE connector_work SET status='UNCERTAIN',last_error=?,updated_at=? WHERE id=?", (error, utcnow(), work_id))
            self._event(c, work_id, 'UNCERTAIN', error)
        return self.get(work_id)

    def retry(self, data: Dict[str, Any]):
        if data.get('confirm') != 'REQUEUE CONNECTOR JOB':
            raise ConnectorWorkError('retry requires confirm="REQUEUE CONNECTOR JOB"')
        work_id = int(data.get('id') or 0)
        evidence = _text(data.get('evidence_reference'), 2000)
        with self.lock, closing(self.db()) as c, c:
            c.execute('BEGIN IMMEDIATE')
            row = self._row(c, work_id)
            if row['status'] not in {'FAILED', 'UNCERTAIN'}:
                raise ConnectorWorkError('only failed or uncertain connector work can be reconciled for retry')
            if data.get('verified_no_side_effect') is not True or not evidence or data.get('request_sha256') != row['request_sha256']:
                raise ConnectorWorkError('retry requires explicit no-side-effect evidence bound to the queue request_sha256')
            try:
                current = self._handoff_matches(row)
            except Exception:
                current = False
            status = 'QUEUED' if current else 'CANCELLED'
            c.execute("UPDATE connector_work SET status=?,last_error='',lease_worker='',lease_token_sha256='',lease_expires_at=NULL,updated_at=? WHERE id=?", (status, utcnow(), work_id))
            self._event(c, work_id, 'REQUEUED_NO_ACTION' if current else 'RESOLVED_NO_ACTION_SUPERSEDED', evidence)
        return self.get(work_id)

    def get(self, work_id: int):
        with closing(self.db()) as c:
            row = self._row(c, work_id)
        return self._public(dict(row))

    def snapshot(self):
        with closing(self.db()) as c:
            rows = [self._public(dict(x)) for x in c.execute('SELECT * FROM connector_work ORDER BY updated_at DESC,id DESC')]
        counts = {}
        for row in rows:
            counts[row['status']] = counts.get(row['status'], 0) + 1
        return {
            'version': '0.50',
            'work': rows,
            'queued': [x for x in rows if x['status'] == 'QUEUED'],
            'leased': [x for x in rows if x['status'] == 'LEASED'],
            'failed': [x for x in rows if x['status'] == 'FAILED'],
            'completed': [x for x in rows if x['status'] == 'COMPLETED'],
            'uncertain': [x for x in rows if x['status'] == 'UNCERTAIN'],
            'receipt_pending': [x for x in rows if x['status'] == 'RECEIPT_RECORDED'],
            'summary': {'total': len(rows), **{k.lower(): v for k, v in counts.items()}},
            'truth_boundary': 'Queued, leased, or failed connector work is local orchestration only. COMPLETED means a provider receipt was accepted; for Gmail create_draft this proves a draft record, not a send, reply, or payment.',
        }
