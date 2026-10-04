"""Host-owned external evidence vault for ULTRON.

The vault stores local copies of non-secret evidence and binds them by SHA-256.  It
never decides whether an external fact is true; a human operator must separately
attest a checkpoint after reviewing the evidence.
"""
from __future__ import annotations

import hashlib
import json
import re
import shutil
import sqlite3
import threading
import uuid
from contextlib import closing
from datetime import datetime, timezone, timedelta
from pathlib import Path

from .sqlite_utils import connect


class ExternalEvidenceError(ValueError):
    pass


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open('rb') as fh:
        for block in iter(lambda: fh.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


_ALLOWED_KEYS = {
    'github_repository_ready',
    'etsy_seller_ready',
    'content_channel_ready',
    'affiliate_program_ready',
}
_BLOCKED_SUFFIXES = {
    '.env', '.pem', '.key', '.p12', '.pfx', '.crt', '.cer', '.der',
    '.exe', '.dll', '.msi', '.bat', '.cmd', '.ps1', '.sh', '.com', '.scr',
}
_SECRET_RE = re.compile(
    r'(?i)(?:api[_-]?key|access[_-]?token|refresh[_-]?token|password|passwd|secret|authorization)\s*[:=]\s*[^\s,;]{6,}'
)

DEFAULT_ATTESTATION_MAX_AGE_DAYS = 30
MAX_FUTURE_CLOCK_SKEW_SECONDS = 300


def _parse_ts(value: str):
    try:
        dt = datetime.fromisoformat(str(value or '').replace('Z', '+00:00'))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except Exception:
        return None


class ExternalEvidenceVault:
    MAX_BYTES = 25 * 1024 * 1024

    def __init__(self, storage_root, db_path):
        self.root = Path(storage_root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.path = Path(db_path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        with closing(self.db()) as c, c:
            c.execute('''CREATE TABLE IF NOT EXISTS external_evidence(
                id TEXT PRIMARY KEY,
                checkpoint_key TEXT NOT NULL,
                original_name TEXT NOT NULL,
                stored_relpath TEXT NOT NULL,
                sha256 TEXT NOT NULL,
                size_bytes INTEGER NOT NULL,
                note TEXT NOT NULL,
                recorded_at TEXT NOT NULL,
                attested_at TEXT,
                status TEXT NOT NULL
            )''')
            c.execute('''CREATE TABLE IF NOT EXISTS external_evidence_audit(
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                evidence_id TEXT NOT NULL,
                action TEXT NOT NULL,
                data TEXT NOT NULL,
                created_at TEXT NOT NULL
            )''')

    def db(self):
        c = connect(self.path)
        c.row_factory = sqlite3.Row
        return c

    @staticmethod
    def _clean_note(note) -> str:
        note = str(note or '').strip()
        if len(note) > 2000:
            raise ExternalEvidenceError('Evidence note maximum 2000 characters')
        if _SECRET_RE.search(note):
            raise ExternalEvidenceError('Do not store credentials or secrets in evidence notes')
        return note

    @staticmethod
    def _safe_name(name: str) -> str:
        name = Path(name).name.strip()
        if not name or name in {'.', '..'}:
            raise ExternalEvidenceError('Evidence filename is invalid')
        cleaned = re.sub(r'[^A-Za-z0-9._ -]+', '_', name)[:180].strip(' .')
        if not cleaned:
            raise ExternalEvidenceError('Evidence filename is invalid')
        return cleaned

    @staticmethod
    def _scan_text_for_secrets(path: Path) -> None:
        # Only scan plausibly textual files; binary screenshots/PDFs are accepted but
        # the operator is explicitly warned not to capture secrets in them.
        if path.suffix.lower() not in {'.txt', '.md', '.json', '.csv', '.html', '.htm', '.log'}:
            return
        raw = path.read_bytes()[:1024 * 1024]
        text = raw.decode('utf-8', errors='ignore')
        if _SECRET_RE.search(text):
            raise ExternalEvidenceError('Evidence file appears to contain a credential or secret')

    def add_file(self, checkpoint_key: str, source, note: str = '') -> dict:
        key = str(checkpoint_key or '').strip()
        if key not in _ALLOWED_KEYS:
            raise ExternalEvidenceError('Unknown external checkpoint key')
        source = Path(source).expanduser()
        if source.is_symlink():
            raise ExternalEvidenceError('Evidence source must not be a symbolic link')
        source = source.resolve()
        if not source.is_file():
            raise ExternalEvidenceError('Evidence source must be an existing regular file')
        size = source.stat().st_size
        if size <= 0 or size > self.MAX_BYTES:
            raise ExternalEvidenceError(f'Evidence file must be between 1 byte and {self.MAX_BYTES} bytes')
        if source.suffix.lower() in _BLOCKED_SUFFIXES:
            raise ExternalEvidenceError('Executable, certificate, key, and environment files are not accepted as evidence')
        self._scan_text_for_secrets(source)
        note = self._clean_note(note)
        evidence_id = 'ev_' + uuid.uuid4().hex[:20]
        safe_name = self._safe_name(source.name)
        dest_dir = (self.root / evidence_id).resolve()
        if self.root != dest_dir and self.root not in dest_dir.parents:
            raise ExternalEvidenceError('Evidence destination escaped the vault')
        dest_dir.mkdir(parents=True, exist_ok=False)
        dest = dest_dir / safe_name
        try:
            shutil.copyfile(source, dest)
            digest = _sha256(dest)
            rel = dest.relative_to(self.root).as_posix()
            record = {
                'id': evidence_id,
                'checkpoint_key': key,
                'original_name': source.name,
                'stored_relpath': rel,
                'sha256': digest,
                'size_bytes': size,
                'note': note,
                'recorded_at': _now(),
                'attested_at': None,
                'status': 'RECORDED_UNATTESTED',
            }
            with self.lock, closing(self.db()) as c, c:
                c.execute('''INSERT INTO external_evidence(
                    id,checkpoint_key,original_name,stored_relpath,sha256,size_bytes,note,recorded_at,attested_at,status
                ) VALUES(:id,:checkpoint_key,:original_name,:stored_relpath,:sha256,:size_bytes,:note,:recorded_at,:attested_at,:status)''', record)
                c.execute('INSERT INTO external_evidence_audit(evidence_id,action,data,created_at) VALUES(?,?,?,?)',
                          (evidence_id, 'IMPORTED', json.dumps({'checkpoint_key': key, 'sha256': digest, 'size_bytes': size}), record['recorded_at']))
            return self._public(record)
        except Exception:
            shutil.rmtree(dest_dir, ignore_errors=True)
            raise

    def _row(self, evidence_id: str):
        with closing(self.db()) as c:
            row = c.execute('SELECT * FROM external_evidence WHERE id=?', (str(evidence_id or ''),)).fetchone()
        return dict(row) if row else None

    def _resolve_record_path(self, record: dict) -> Path:
        rel = Path(str(record.get('stored_relpath') or ''))
        if rel.is_absolute() or '..' in rel.parts:
            raise ExternalEvidenceError('Stored evidence path is invalid')
        path = (self.root / rel).resolve()
        if self.root != path and self.root not in path.parents:
            raise ExternalEvidenceError('Stored evidence path escaped the vault')
        return path

    @staticmethod
    def _freshness(record: dict) -> dict:
        max_days = DEFAULT_ATTESTATION_MAX_AGE_DAYS
        attested_at = record.get('attested_at')
        if record.get('status') != 'OPERATOR_ATTESTED_WITH_EVIDENCE' or not attested_at:
            return {
                'fresh': False, 'stale': False, 'max_age_days': max_days,
                'attested_at': attested_at, 'expires_at': None, 'age_seconds': None,
                'reason': 'NOT_ATTESTED',
            }
        dt = _parse_ts(attested_at)
        if dt is None:
            return {
                'fresh': False, 'stale': True, 'max_age_days': max_days,
                'attested_at': attested_at, 'expires_at': None, 'age_seconds': None,
                'reason': 'INVALID_ATTESTATION_TIMESTAMP',
            }
        now = datetime.now(timezone.utc)
        age = (now - dt).total_seconds()
        expires = dt + timedelta(days=max_days)
        if age < -MAX_FUTURE_CLOCK_SKEW_SECONDS:
            return {
                'fresh': False, 'stale': True, 'max_age_days': max_days,
                'attested_at': attested_at, 'expires_at': expires.isoformat(),
                'age_seconds': int(age), 'reason': 'ATTESTATION_TIMESTAMP_IN_FUTURE',
            }
        fresh = now <= expires
        return {
            'fresh': bool(fresh), 'stale': not bool(fresh), 'max_age_days': max_days,
            'attested_at': attested_at, 'expires_at': expires.isoformat(),
            'age_seconds': max(0, int(age)),
            'reason': None if fresh else 'ATTESTATION_EXPIRED',
        }

    def verify(self, evidence_id: str) -> dict:
        record = self._row(evidence_id)
        if not record:
            raise ExternalEvidenceError('Evidence record not found')
        try:
            path = self._resolve_record_path(record)
            exists = path.is_file()
            size_ok = exists and path.stat().st_size == int(record['size_bytes'])
            actual = _sha256(path) if exists else None
            hash_ok = bool(exists and size_ok and actual == record['sha256'])
            error = None if hash_ok else 'Evidence bytes no longer match the recorded SHA-256/size'
        except Exception as exc:
            exists = size_ok = hash_ok = False
            actual = None
            error = str(exc)
        public = self._public(record)
        public['integrity'] = {
            'ok': hash_ok,
            'exists': exists,
            'size_ok': size_ok,
            'recorded_sha256': record['sha256'],
            'actual_sha256': actual,
            'error': error,
        }
        public['freshness'] = self._freshness(record)
        return public

    def mark_attested(self, evidence_id: str) -> dict:
        checked = self.verify(evidence_id)
        if not checked['integrity']['ok']:
            raise ExternalEvidenceError('Evidence integrity check failed; re-import fresh evidence')
        now = _now()
        with self.lock, closing(self.db()) as c, c:
            row = c.execute('SELECT * FROM external_evidence WHERE id=?', (evidence_id,)).fetchone()
            if not row:
                raise ExternalEvidenceError('Evidence record not found')
            prior_attested_at = row['attested_at']
            action = 'OPERATOR_REATTESTED' if prior_attested_at else 'OPERATOR_ATTESTED'
            c.execute('UPDATE external_evidence SET attested_at=?,status=? WHERE id=?',
                      (now, 'OPERATOR_ATTESTED_WITH_EVIDENCE', evidence_id))
            c.execute('INSERT INTO external_evidence_audit(evidence_id,action,data,created_at) VALUES(?,?,?,?)',
                      (evidence_id, action, json.dumps({'sha256': row['sha256'], 'previous_attested_at': prior_attested_at}), now))
        return self.verify(evidence_id)

    def revoke_attestation(self, evidence_id: str, reason: str = "") -> dict:
        """Demote an attested evidence record without deleting its bytes or history."""
        reason = self._clean_note(reason)
        now = _now()
        with self.lock, closing(self.db()) as c, c:
            row = c.execute('SELECT * FROM external_evidence WHERE id=?', (str(evidence_id or ''),)).fetchone()
            if not row:
                raise ExternalEvidenceError('Evidence record not found')
            c.execute('UPDATE external_evidence SET attested_at=NULL,status=? WHERE id=?',
                      ('RECORDED_UNATTESTED', evidence_id))
            c.execute('INSERT INTO external_evidence_audit(evidence_id,action,data,created_at) VALUES(?,?,?,?)',
                      (evidence_id, 'OPERATOR_REVOKED', json.dumps({'reason': reason}), now))
        return self.verify(evidence_id)

    def snapshot(self) -> dict:
        with closing(self.db()) as c:
            rows = [dict(r) for r in c.execute('SELECT * FROM external_evidence ORDER BY recorded_at DESC')]
            audit = [dict(r) for r in c.execute('SELECT evidence_id,action,data,created_at FROM external_evidence_audit ORDER BY id DESC LIMIT 200')]
        records = []
        for row in rows:
            try:
                records.append(self.verify(row['id']))
            except ExternalEvidenceError:
                records.append(self._public(row))
        return {
            'records': records,
            'audit': audit,
            'counts': {
                'records': len(records),
                'integrity_ok': sum(bool((x.get('integrity') or {}).get('ok')) for x in records),
                'attested': sum(x.get('status') == 'OPERATOR_ATTESTED_WITH_EVIDENCE' for x in records),
                'attested_fresh': sum(bool((x.get('freshness') or {}).get('fresh')) for x in records),
                'attested_stale': sum(bool((x.get('freshness') or {}).get('stale')) for x in records),
            },
            'truth_boundary': 'Vault integrity proves only that locally stored evidence bytes are unchanged. External readiness also requires an explicit operator attestation that is no more than 30 days old; ULTRON does not independently verify external facts.',
        }

    @staticmethod
    def _public(record: dict) -> dict:
        return {
            'id': record['id'],
            'checkpoint_key': record['checkpoint_key'],
            'original_name': record['original_name'],
            'sha256': record['sha256'],
            'size_bytes': int(record['size_bytes']),
            'note': record['note'],
            'recorded_at': record['recorded_at'],
            'attested_at': record.get('attested_at'),
            'status': record['status'],
        }