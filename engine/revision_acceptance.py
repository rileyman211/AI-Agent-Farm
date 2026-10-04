"""Host-owned acceptance gate for revision candidates.

Revision agents may draft work, but only the Commander can install a candidate over a
catalog resource. Installation is version-bound, backed up, audited, and resets the
resource to UNREVIEWED so the new bytes still require a fresh human review.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import shutil
import sqlite3
import tempfile
import uuid
import zipfile
from datetime import datetime, timezone
from pathlib import Path

from .workspace import MAX_INPUT_BYTES


class RevisionAcceptanceError(ValueError):
    pass


def _utcnow():
    return datetime.now(timezone.utc).isoformat()


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class RevisionAcceptanceDesk:
    def __init__(self, resources, data_dir):
        self.resources = resources
        self.data_dir = Path(data_dir)
        self.candidates_dir = self.data_dir / 'revision_candidates'
        self.backups_dir = self.data_dir / 'revision_backups'
        self.candidates_dir.mkdir(parents=True, exist_ok=True)
        self.backups_dir.mkdir(parents=True, exist_ok=True)
        with resources.connect() as con:
            con.execute('''CREATE TABLE IF NOT EXISTS resource_revision_candidates (
                id TEXT PRIMARY KEY,
                resource_id TEXT NOT NULL,
                review_id INTEGER NOT NULL,
                source_sha256 TEXT NOT NULL,
                candidate_sha256 TEXT NOT NULL,
                candidate_path TEXT NOT NULL,
                note TEXT NOT NULL,
                state TEXT NOT NULL,
                created_at TEXT NOT NULL,
                installed_at TEXT,
                installed_sha256 TEXT,
                backup_path TEXT,
                UNIQUE(resource_id, review_id, candidate_sha256)
            )''')
            con.execute('''CREATE TABLE IF NOT EXISTS resource_revision_acceptance_audit (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                candidate_id TEXT NOT NULL,
                action TEXT NOT NULL,
                data_json TEXT NOT NULL,
                created_at TEXT NOT NULL
            )''')

    def _latest_review(self, con, resource_id):
        return con.execute(
            'SELECT * FROM resource_reviews WHERE resource_id=? ORDER BY id DESC LIMIT 1',
            (resource_id,),
        ).fetchone()

    def _validate_source_binding(self, con, resource_id, review_id, expected_source_sha256):
        if not isinstance(resource_id, str) or resource_id not in self.resources.entries:
            raise RevisionAcceptanceError('Unknown resource')
        if type(review_id) is not int or review_id < 1:
            raise RevisionAcceptanceError('Invalid revision request')
        path = self.resources.resolve(resource_id)
        current = self.resources.digest(path)
        if current != expected_source_sha256:
            raise RevisionAcceptanceError('Source changed; reload the revision desk')
        review = self._latest_review(con, resource_id)
        if not review or review['id'] != review_id or review['status'] != 'NEEDS_REVISION':
            raise RevisionAcceptanceError('Revision request changed; reload the revision desk')
        if review['sha256'] != current:
            raise RevisionAcceptanceError('Current source no longer matches the reviewed revision request')
        return path, review, current

    def _decode_candidate(self, data):
        if not isinstance(data, dict):
            raise RevisionAcceptanceError('Invalid candidate payload')
        allowed = {'resource_id', 'review_id', 'expected_source_sha256', 'candidate_name', 'encoding', 'content', 'note'}
        if set(data) != allowed:
            raise RevisionAcceptanceError('Invalid candidate fields')
        name = data['candidate_name']
        if not isinstance(name, str) or not name or Path(name).name != name or '/' in name or '\\' in name:
            raise RevisionAcceptanceError('Candidate name must be a plain filename')
        if data['encoding'] != 'base64' or not isinstance(data['content'], str):
            raise RevisionAcceptanceError('Candidate content must be base64 encoded')
        try:
            raw = base64.b64decode(data['content'], validate=True)
        except Exception as exc:
            raise RevisionAcceptanceError('Invalid base64 candidate content') from exc
        if not raw or len(raw) > MAX_INPUT_BYTES:
            raise RevisionAcceptanceError('Candidate is empty or exceeds the workflow input limit')
        note = data['note']
        if not isinstance(note, str) or not note.strip() or len(note) > 2000:
            raise RevisionAcceptanceError('Candidate note is required; maximum 2000 characters')
        return name, raw, note.strip()

    def _structural_check(self, suffix: str, raw: bytes):
        suffix = suffix.lower()
        if suffix == '.pdf' and not raw.startswith(b'%PDF-'):
            raise RevisionAcceptanceError('Candidate is not a recognizable PDF')
        if suffix == '.zip':
            import io
            try:
                with zipfile.ZipFile(io.BytesIO(raw)) as z:
                    names = z.namelist()
                    if not names or len(names) != len(set(names)) or z.testzip() is not None:
                        raise RevisionAcceptanceError('Candidate ZIP failed structural inspection')
                    for name in names:
                        p = Path(name)
                        if p.is_absolute() or '..' in p.parts or '\\' in name:
                            raise RevisionAcceptanceError('Candidate ZIP contains an unsafe path')
            except RevisionAcceptanceError:
                raise
            except Exception as exc:
                raise RevisionAcceptanceError('Candidate is not a readable ZIP') from exc
        if suffix in {'.txt', '.html', '.md', '.json'}:
            try:
                raw.decode('utf-8')
            except UnicodeDecodeError as exc:
                raise RevisionAcceptanceError('Text candidate must be UTF-8') from exc

    def stage(self, data):
        name, raw, note = self._decode_candidate(data)
        resource_id = data['resource_id']
        review_id = data['review_id']
        expected = data['expected_source_sha256']
        with self.resources.connect() as con:
            con.execute('BEGIN IMMEDIATE')
            source, review, current = self._validate_source_binding(con, resource_id, review_id, expected)
            if Path(name).suffix.lower() != source.suffix.lower():
                raise RevisionAcceptanceError('Candidate file type must match the catalog resource')
            self._structural_check(source.suffix, raw)
            candidate_sha = _sha(raw)
            if candidate_sha == current:
                raise RevisionAcceptanceError('Candidate is identical to the current source')
            existing = con.execute(
                'SELECT * FROM resource_revision_candidates WHERE resource_id=? AND review_id=? AND candidate_sha256=?',
                (resource_id, review_id, candidate_sha),
            ).fetchone()
            if existing:
                return dict(existing)
            ident = 'cand_' + uuid.uuid4().hex[:20]
            dest = self.candidates_dir / f'{ident}{source.suffix.lower()}'
            dest.write_bytes(raw)
            row = dict(
                id=ident, resource_id=resource_id, review_id=review_id,
                source_sha256=current, candidate_sha256=candidate_sha,
                candidate_path=str(dest.relative_to(self.data_dir.parent)), note=note,
                state='STAGED_REVIEW_REQUIRED', created_at=_utcnow(), installed_at=None,
                installed_sha256=None, backup_path=None,
            )
            con.execute('''INSERT INTO resource_revision_candidates
                (id,resource_id,review_id,source_sha256,candidate_sha256,candidate_path,note,state,created_at,installed_at,installed_sha256,backup_path)
                VALUES(:id,:resource_id,:review_id,:source_sha256,:candidate_sha256,:candidate_path,:note,:state,:created_at,:installed_at,:installed_sha256,:backup_path)''', row)
            con.execute('INSERT INTO resource_revision_acceptance_audit(candidate_id,action,data_json,created_at) VALUES(?,?,?,?)',
                        (ident, 'STAGE', json.dumps({'source_sha256': current, 'candidate_sha256': candidate_sha, 'note': note}), _utcnow()))
        return row

    def install(self, data):
        if not isinstance(data, dict) or set(data) != {'candidate_id', 'expected_source_sha256', 'confirm'}:
            raise RevisionAcceptanceError('Invalid install fields')
        if data['confirm'] != 'INSTALL REVISION':
            raise RevisionAcceptanceError('Install requires confirm="INSTALL REVISION"')
        ident = data['candidate_id']
        if not isinstance(ident, str) or not re.fullmatch(r'cand_[0-9a-f]{20}', ident):
            raise RevisionAcceptanceError('Invalid candidate ID')
        with self.resources.connect() as con:
            con.execute('BEGIN IMMEDIATE')
            row = con.execute('SELECT * FROM resource_revision_candidates WHERE id=?', (ident,)).fetchone()
            if not row:
                raise RevisionAcceptanceError('Unknown candidate')
            row = dict(row)
            if row['state'] != 'STAGED_REVIEW_REQUIRED':
                raise RevisionAcceptanceError('Candidate is no longer installable')
            source, review, current = self._validate_source_binding(con, row['resource_id'], row['review_id'], data['expected_source_sha256'])
            if current != row['source_sha256']:
                raise RevisionAcceptanceError('Candidate was prepared against an older source')
            candidate = self.data_dir.parent / row['candidate_path']
            raw = candidate.read_bytes()
            if _sha(raw) != row['candidate_sha256']:
                raise RevisionAcceptanceError('Candidate bytes changed after staging')
            self._structural_check(source.suffix, raw)
            backup = self.backups_dir / f"{row['resource_id']}_{row['review_id']}_{current[:16]}{source.suffix.lower()}"
            if not backup.exists():
                shutil.copy2(source, backup)
            fd, tmp_name = tempfile.mkstemp(prefix='.revision-', suffix=source.suffix, dir=source.parent)
            try:
                with os.fdopen(fd, 'wb') as fh:
                    fh.write(raw)
                    fh.flush()
                    os.fsync(fh.fileno())
                os.replace(tmp_name, source)
            finally:
                if os.path.exists(tmp_name):
                    os.unlink(tmp_name)
            installed_sha = self.resources.digest(source)
            if installed_sha != row['candidate_sha256']:
                shutil.copy2(backup, source)
                raise RevisionAcceptanceError('Installed bytes failed checksum verification; original restored')
            now = _utcnow()
            con.execute('''UPDATE resource_revision_candidates SET state=?,installed_at=?,installed_sha256=?,backup_path=? WHERE id=?''',
                        ('INSTALLED_UNREVIEWED', now, installed_sha, str(backup.relative_to(self.data_dir.parent)), ident))
            con.execute('INSERT INTO resource_reviews(resource_id,status,notes,sha256,reviewed_at) VALUES(?,?,?,?,?)',
                        (row['resource_id'], 'UNREVIEWED', 'Commander installed a revision candidate; fresh review required before use.', installed_sha, now))
            con.execute('INSERT INTO resource_revision_acceptance_audit(candidate_id,action,data_json,created_at) VALUES(?,?,?,?)',
                        (ident, 'INSTALL', json.dumps({'old_sha256': current, 'new_sha256': installed_sha, 'backup_path': str(backup.relative_to(self.data_dir.parent))}), now))
        return self.get(ident)

    def get(self, ident):
        with self.resources.connect() as con:
            row = con.execute('SELECT * FROM resource_revision_candidates WHERE id=?', (ident,)).fetchone()
            if not row:
                raise RevisionAcceptanceError('Unknown candidate')
            return dict(row)

    def snapshot(self):
        with self.resources.connect() as con:
            rows = [dict(r) for r in con.execute('SELECT * FROM resource_revision_candidates ORDER BY created_at DESC')]
            audit = [dict(r) for r in con.execute('SELECT candidate_id,action,data_json,created_at FROM resource_revision_acceptance_audit ORDER BY id DESC LIMIT 100')]
        for event in audit:
            event['data'] = json.loads(event.pop('data_json'))
        return {'candidates': rows, 'audit': audit, 'note': 'Installing a candidate never marks it READY_INTERNAL; the new bytes require a fresh review.'}