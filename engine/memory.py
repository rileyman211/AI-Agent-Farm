from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import threading
from contextlib import closing
from pathlib import Path
from typing import Any, Dict, Iterable, List

from .state import utcnow

TOKEN_RE = re.compile(r"[a-z0-9][a-z0-9_-]{2,}", re.I)
SECRET_PATTERNS = [
    re.compile(r"\bsk-[A-Za-z0-9_-]{12,}\b"),
    re.compile(r"\b(?:api[_ -]?key|password|passwd|secret|bearer|authorization)\s*[:=]\s*\S+", re.I),
    re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----"),
]


def _tokens(text: str) -> set[str]:
    return {m.group(0).lower() for m in TOKEN_RE.finditer(str(text or ''))}


class MemoryStore:
    """Host-owned durable role memory.

    Agents may *propose* memory candidates in their structured output, but they cannot write this
    database directly. Candidates remain mission-local until an approved mission is actually shipped.
    This prevents a failed/hallucinated run from poisoning future context.
    """

    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        with self._db() as db:
            db.execute('PRAGMA journal_mode=WAL')
            db.execute('PRAGMA foreign_keys=ON')
            db.execute(
                '''CREATE TABLE IF NOT EXISTS memories (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    agent_id TEXT NOT NULL,
                    mission_id TEXT NOT NULL,
                    stage_id TEXT NOT NULL,
                    kind TEXT NOT NULL,
                    text TEXT NOT NULL,
                    tags_json TEXT NOT NULL,
                    confidence REAL NOT NULL,
                    fingerprint TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    UNIQUE(agent_id, fingerprint)
                )'''
            )
            db.execute('CREATE INDEX IF NOT EXISTS idx_mem_agent ON memories(agent_id, id DESC)')
            db.commit()

    def _db(self):
        return closing(sqlite3.connect(self.path, timeout=10))

    @staticmethod
    def _contains_secret(text: str) -> bool:
        return any(p.search(text) for p in SECRET_PATTERNS)

    @staticmethod
    def normalize_candidate(candidate: Any) -> Dict[str, Any] | None:
        if isinstance(candidate, str):
            candidate = {'text': candidate}
        if not isinstance(candidate, dict):
            return None
        text = ' '.join(str(candidate.get('text') or '').split()).strip()
        if len(text) < 12:
            return None
        text = text[:900]
        if MemoryStore._contains_secret(text):
            return None
        kind = re.sub(r'[^a-z0-9_-]+', '-', str(candidate.get('kind') or 'lesson').lower()).strip('-')[:40] or 'lesson'
        try:
            confidence = float(candidate.get('confidence', 0.7))
        except Exception:
            confidence = 0.7
        confidence = max(0.0, min(1.0, confidence))
        if confidence < 0.55:
            return None
        tags = candidate.get('tags') or []
        if not isinstance(tags, list):
            tags = [tags]
        clean_tags = []
        for tag in tags[:10]:
            t = re.sub(r'[^a-z0-9_-]+', '-', str(tag).lower()).strip('-')[:40]
            if t and t not in clean_tags:
                clean_tags.append(t)
        fp = hashlib.sha256((kind + '\n' + text.lower()).encode('utf-8')).hexdigest()
        return {'kind': kind, 'text': text, 'tags': clean_tags, 'confidence': confidence, 'fingerprint': fp}

    def commit_candidates(self, mission_id: str, candidates: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
        committed = []
        with self.lock, self._db() as db:
            for row in list(candidates or [])[:50]:
                if not isinstance(row, dict):
                    continue
                agent_id = str(row.get('agent_id') or '').strip().lower()
                stage_id = str(row.get('stage_id') or '').strip().lower()
                norm = self.normalize_candidate(row.get('candidate'))
                if not agent_id or not stage_id or not norm:
                    continue
                before = db.total_changes
                db.execute(
                    '''INSERT OR IGNORE INTO memories
                       (agent_id, mission_id, stage_id, kind, text, tags_json, confidence, fingerprint, created_at)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)''',
                    (agent_id, mission_id, stage_id, norm['kind'], norm['text'], json.dumps(norm['tags']), norm['confidence'], norm['fingerprint'], utcnow()),
                )
                if db.total_changes > before:
                    committed.append(dict(norm, agent_id=agent_id, stage_id=stage_id, mission_id=mission_id))
            db.commit()
        return committed

    def query(self, agent_id: str, query: str, limit: int = 6) -> List[Dict[str, Any]]:
        aid = str(agent_id or '').strip().lower()
        qtokens = _tokens(query)
        with self.lock, self._db() as db:
            rows = db.execute(
                'SELECT id, mission_id, stage_id, kind, text, tags_json, confidence, created_at FROM memories WHERE agent_id=? ORDER BY id DESC LIMIT 300',
                (aid,),
            ).fetchall()
        scored = []
        for rid, mid, sid, kind, text, tags_json, confidence, created_at in rows:
            try:
                tags = json.loads(tags_json or '[]')
            except Exception:
                tags = []
            mtokens = _tokens(text) | {str(x).lower() for x in tags}
            overlap = len(qtokens & mtokens)
            # When nothing overlaps, keep a small recent-memory lane so general operating lessons can survive.
            score = overlap * 10 + float(confidence) * 2
            if overlap == 0:
                score = float(confidence) * 0.15
            scored.append((score, rid, {
                'id': rid, 'mission_id': mid, 'stage_id': sid, 'kind': kind, 'text': text,
                'tags': tags, 'confidence': float(confidence), 'created_at': created_at,
            }))
        scored.sort(key=lambda x: (x[0], x[1]), reverse=True)
        return [x[2] for x in scored[:max(0, int(limit))]]

    def list(self, agent_id: str | None = None, limit: int = 100) -> List[Dict[str, Any]]:
        with self.lock, self._db() as db:
            if agent_id:
                rows = db.execute(
                    'SELECT id, agent_id, mission_id, stage_id, kind, text, tags_json, confidence, created_at FROM memories WHERE agent_id=? ORDER BY id DESC LIMIT ?',
                    (str(agent_id).lower(), int(limit)),
                ).fetchall()
            else:
                rows = db.execute(
                    'SELECT id, agent_id, mission_id, stage_id, kind, text, tags_json, confidence, created_at FROM memories ORDER BY id DESC LIMIT ?',
                    (int(limit),),
                ).fetchall()
        out = []
        for rid, aid, mid, sid, kind, text, tags_json, confidence, created_at in rows:
            try:
                tags = json.loads(tags_json or '[]')
            except Exception:
                tags = []
            out.append({'id': rid, 'agent_id': aid, 'mission_id': mid, 'stage_id': sid, 'kind': kind, 'text': text, 'tags': tags, 'confidence': confidence, 'created_at': created_at})
        return out

    def stats(self) -> Dict[str, Any]:
        with self.lock, self._db() as db:
            total = int(db.execute('SELECT COUNT(*) FROM memories').fetchone()[0])
            by_agent = {row[0]: int(row[1]) for row in db.execute('SELECT agent_id, COUNT(*) FROM memories GROUP BY agent_id')}
        return {'total': total, 'by_agent': by_agent, 'path': str(self.path)}