"""Persisted processing controls and operator-attested recovery. Never infers."""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone

from .price_marketing_enquiries import EnquiryConflict, EnquiryError, _positive_int, _text


MAX_MODEL_ATTEMPTS = 3


class EnquiryRecovery:
    def __init__(self, store):
        self.store = store
        with store._db() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS price_enquiry_processing_control(
                    id INTEGER PRIMARY KEY CHECK(id=1), paused INTEGER NOT NULL CHECK(paused IN (0,1)),
                    version INTEGER NOT NULL, owner TEXT NOT NULL, note TEXT NOT NULL, updated_at TEXT NOT NULL
                );
                INSERT OR IGNORE INTO price_enquiry_processing_control VALUES(1,0,1,'Not set','Processing remains explicit.','');
                CREATE TABLE IF NOT EXISTS price_enquiry_control_events(
                    id INTEGER PRIMARY KEY, version INTEGER NOT NULL UNIQUE, paused INTEGER NOT NULL,
                    owner TEXT NOT NULL, note TEXT NOT NULL, created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS price_enquiry_model_attempts(
                    id INTEGER PRIMARY KEY, run_id INTEGER NOT NULL REFERENCES price_enquiry_model_runs(id),
                    attempt INTEGER NOT NULL, claim_sha256 TEXT NOT NULL, status TEXT NOT NULL,
                    evidence_mode TEXT NOT NULL, proposal_json TEXT NOT NULL, error_code TEXT NOT NULL,
                    usage_json TEXT NOT NULL, authorization_json TEXT NOT NULL,
                    created_at TEXT NOT NULL, expires_at TEXT NOT NULL, completed_at TEXT,
                    UNIQUE(run_id,attempt)
                );
            """)
            db.execute("BEGIN IMMEDIATE")
            columns = {row['name'] for row in db.execute('PRAGMA table_info(price_enquiry_model_runs)')}
            upgrading = 'attempt_count' not in columns
            if upgrading:
                db.execute("ALTER TABLE price_enquiry_model_runs ADD COLUMN attempt_count INTEGER NOT NULL DEFAULT 1")
                db.execute("UPDATE price_enquiry_model_runs SET attempt_count=0 WHERE evidence_mode='NOT_CALLED'")
            if 'resolution_json' not in columns:
                db.execute("ALTER TABLE price_enquiry_model_runs ADD COLUMN resolution_json TEXT NOT NULL DEFAULT 'null'")
            if upgrading:
                for row in db.execute('SELECT id FROM price_enquiry_model_runs WHERE attempt_count>0').fetchall():
                    self.sync_attempt(db, row['id'])

    @staticmethod
    def paused(db):
        return bool(db.execute('SELECT paused FROM price_enquiry_processing_control WHERE id=1').fetchone()['paused'])

    def control(self):
        with self.store._db() as db:
            result = dict(db.execute('SELECT * FROM price_enquiry_processing_control WHERE id=1').fetchone())
            result['paused'] = bool(result['paused'])
            result['max_attempts'] = MAX_MODEL_ATTEMPTS
            result['history'] = [dict(row, paused=bool(row['paused'])) for row in db.execute(
                'SELECT version,paused,owner,note,created_at FROM price_enquiry_control_events ORDER BY id DESC LIMIT 50')]
            return result

    def set_paused(self, *, paused: bool, expected_version: int, owner: str, note: str):
        if type(paused) is not bool:
            raise EnquiryError('paused must be explicitly true or false')
        expected_version = _positive_int(expected_version, 'expected_version')
        owner = _text(owner, 'owner', 240, required=True)
        note = _text(note, 'note', 2000, required=True, multiline=True)
        now = datetime.now(timezone.utc).isoformat()
        with self.store._db() as db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute('SELECT * FROM price_enquiry_processing_control WHERE id=1').fetchone()
            if row['version'] != expected_version:
                raise EnquiryConflict('processing control changed; reload before changing it')
            db.execute('UPDATE price_enquiry_processing_control SET paused=?,version=version+1,owner=?,note=?,updated_at=? WHERE id=1',
                       (paused, owner, note, now))
            db.execute('INSERT INTO price_enquiry_control_events(version,paused,owner,note,created_at) VALUES(?,?,?,?,?)',
                       (expected_version + 1, paused, owner, note, now))
        return self.control()

    @staticmethod
    def sync_attempt(db, run_id, started_at=None):
        row = db.execute('SELECT * FROM price_enquiry_model_runs WHERE id=?', (run_id,)).fetchone()
        if not row['attempt_count']:
            return
        db.execute("""INSERT INTO price_enquiry_model_attempts(run_id,attempt,claim_sha256,status,evidence_mode,
            proposal_json,error_code,usage_json,authorization_json,created_at,expires_at,completed_at)
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(run_id,attempt) DO UPDATE SET
            status=excluded.status,evidence_mode=excluded.evidence_mode,proposal_json=excluded.proposal_json,
            error_code=excluded.error_code,usage_json=excluded.usage_json,completed_at=excluded.completed_at""",
            (run_id, row['attempt_count'], row['claim_sha256'], row['status'], row['evidence_mode'], row['proposal_json'],
             row['error_code'], row['usage_json'], row['resolution_json'], started_at or row['created_at'], row['expires_at'], row['completed_at']))

    def attempts(self, db, run_id):
        result = []
        for row in db.execute('SELECT * FROM price_enquiry_model_attempts WHERE run_id=? ORDER BY attempt', (run_id,)):
            item = dict(row); item.pop('claim_sha256')
            for source, target in (('proposal_json','proposal'),('usage_json','usage'),('authorization_json','authorization')):
                item[target] = json.loads(item.pop(source))
            result.append(item)
        return result

    def resolve(self, enquiry_id: int, *, run_id: int, expected_attempt: int, expected_version: int,
                request_sha256: str, disposition: str, owner: str, note: str,
                evidence_reference: str, prior_attempt_resolved: bool):
        enquiry_id = _positive_int(enquiry_id, 'enquiry_id')
        run_id = _positive_int(run_id, 'run_id')
        expected_attempt = _positive_int(expected_attempt, 'expected_attempt')
        expected_version = _positive_int(expected_version, 'expected_version')
        if disposition not in ('AUTHORIZE_RETRY', 'CONTINUE_MANUALLY') or type(prior_attempt_resolved) is not bool:
            raise EnquiryError('invalid resolution or prior-attempt attestation')
        if not isinstance(request_sha256, str) or not re.fullmatch('[0-9a-f]{64}', request_sha256):
            raise EnquiryError('an exact request hash is required')
        owner = _text(owner, 'owner', 240, required=True)
        note = _text(note, 'note', 2000, required=True, multiline=True)
        reference = _text(evidence_reference, 'evidence_reference', 1000, required=True)
        now = datetime.now(timezone.utc).isoformat()
        with self.store._db() as db:
            db.execute('BEGIN IMMEDIATE')
            run = db.execute('SELECT * FROM price_enquiry_model_runs WHERE id=? AND enquiry_id=?', (run_id,enquiry_id)).fetchone()
            record = db.execute('SELECT * FROM price_enquiries WHERE id=?', (enquiry_id,)).fetchone()
            if not run or not record:
                raise EnquiryError('model run or enquiry not found')
            if run['attempt_count'] != expected_attempt or record['version'] != expected_version or run['request_sha256'] != request_sha256:
                raise EnquiryConflict('run or enquiry changed; reload before resolving it')
            if run['status'] not in ('FAILED','UNCERTAIN','RETRY_AUTHORIZED'):
                raise EnquiryConflict('this model outcome is not eligible for recovery')
            if disposition == 'AUTHORIZE_RETRY':
                if run['status'] == 'RETRY_AUTHORIZED':
                    raise EnquiryConflict('a retry is already authorized; no extra authorization was recorded')
                if not prior_attempt_resolved:
                    raise EnquiryError('verify the previous attempt ended and no usable result remains before authorizing retry')
                if run['attempt_count'] >= MAX_MODEL_ATTEMPTS:
                    raise EnquiryConflict('retry limit reached; continue with the manual fallback')
                if record['status'] != 'AWAITING_REVIEW':
                    raise EnquiryConflict('a human decision already exists; review the enquiry before authorizing processing')
            resolution = dict(disposition=disposition, owner=owner, note=note, evidence_reference=reference,
                prior_attempt_resolved=prior_attempt_resolved, after_attempt=expected_attempt, created_at=now,
                evidence_boundary='Operator attestation, not independent provider verification.')
            status = 'RETRY_AUTHORIZED' if disposition == 'AUTHORIZE_RETRY' else 'RESOLVED_MANUALLY'
            db.execute("UPDATE price_enquiry_model_runs SET status=?,resolution_json=?,record_version=? WHERE id=?",
                       (status, json.dumps(resolution), expected_version + 1, run_id))
            db.execute("UPDATE price_enquiries SET model_status=?,model_proposal_json='null',version=version+1,updated_at=? WHERE id=?",
                       (status, now, enquiry_id))
            self.store._event(db, enquiry_id, 'MODEL_' + status, owner,
                dict(resolution, run_id=run_id, attempt=expected_attempt), now)
            return db.execute('SELECT * FROM price_enquiry_model_runs WHERE id=?', (run_id,)).fetchone()
