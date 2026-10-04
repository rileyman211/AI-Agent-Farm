"""Durable evidence-renewal tasks for external readiness checkpoints.

Tasks are host-owned reminders. They do not prove an external fact and cannot be
completed by a model response or by merely re-attesting the same evidence bytes.
"""
from __future__ import annotations

import sqlite3
import threading
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from .sqlite_utils import connect

REVIEW_AGE_DAYS = 21


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class EvidenceRenewalLedger:
    def __init__(self, db_path):
        self.path = Path(db_path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        with closing(self.db()) as c, c:
            c.execute('''CREATE TABLE IF NOT EXISTS evidence_renewal_tasks(
                id TEXT PRIMARY KEY,
                checkpoint_key TEXT NOT NULL,
                prior_evidence_id TEXT NOT NULL,
                reason TEXT NOT NULL,
                status TEXT NOT NULL,
                created_at TEXT NOT NULL,
                completed_at TEXT,
                replacement_evidence_id TEXT
            )''')
            c.execute('''CREATE INDEX IF NOT EXISTS idx_evidence_renewal_status
                         ON evidence_renewal_tasks(status, checkpoint_key)''')

    def db(self):
        c = connect(self.path)
        c.row_factory = sqlite3.Row
        return c

    @staticmethod
    def _task_id(checkpoint_key: str, evidence_id: str) -> str:
        return f"renew:{checkpoint_key}:{evidence_id}"

    def sync(self, checkpoints: dict, evidence_vault) -> dict:
        """Create/complete durable tasks from current host checkpoint state.

        A task opens once linked attested evidence reaches the review threshold or
        becomes stale. It completes only when the checkpoint is linked to a
        different, intact, fresh, attested evidence record.
        """
        created = completed = 0
        with self.lock, closing(self.db()) as c, c:
            open_rows = {r['checkpoint_key']: dict(r) for r in c.execute(
                "SELECT * FROM evidence_renewal_tasks WHERE status='OPEN'"
            )}
            for key, cp in (checkpoints or {}).items():
                current_id = str((cp or {}).get('evidence_id') or '').strip()
                open_task = open_rows.get(key)
                current = None
                if current_id:
                    try:
                        current = evidence_vault.verify(current_id)
                    except Exception:
                        current = None

                if open_task and current_id and current_id != open_task['prior_evidence_id'] and current:
                    integrity_ok = bool((current.get('integrity') or {}).get('ok'))
                    fresh = bool((current.get('freshness') or {}).get('fresh'))
                    attested = current.get('status') == 'OPERATOR_ATTESTED_WITH_EVIDENCE'
                    if integrity_ok and fresh and attested:
                        c.execute('''UPDATE evidence_renewal_tasks
                                     SET status='COMPLETED',completed_at=?,replacement_evidence_id=?
                                     WHERE id=? AND status='OPEN' ''',
                                  (_now(), current_id, open_task['id']))
                        completed += 1
                        open_task = None

                if not current or open_task:
                    continue
                freshness = current.get('freshness') or {}
                age_seconds = freshness.get('age_seconds')
                age_days = (float(age_seconds) / 86400.0) if isinstance(age_seconds, (int, float)) else None
                stale = bool(freshness.get('stale'))
                due = stale or (age_days is not None and age_days >= REVIEW_AGE_DAYS)
                if not due or current.get('status') != 'OPERATOR_ATTESTED_WITH_EVIDENCE':
                    continue
                task_id = self._task_id(key, current_id)
                existing = c.execute('SELECT id FROM evidence_renewal_tasks WHERE id=?', (task_id,)).fetchone()
                if existing:
                    continue
                reason = 'ATTESTATION_EXPIRED' if stale else 'EVIDENCE_REVIEW_DUE'
                c.execute('''INSERT INTO evidence_renewal_tasks(
                    id,checkpoint_key,prior_evidence_id,reason,status,created_at,completed_at,replacement_evidence_id
                ) VALUES(?,?,?,?,?,?,NULL,NULL)''',
                          (task_id, key, current_id, reason, 'OPEN', _now()))
                created += 1
        return {'created': created, 'completed': completed}

    def snapshot(self) -> dict:
        with closing(self.db()) as c:
            rows = [dict(r) for r in c.execute(
                '''SELECT * FROM evidence_renewal_tasks
                   ORDER BY CASE status WHEN 'OPEN' THEN 0 ELSE 1 END, created_at DESC'''
            )]
        return {
            'tasks': rows,
            'open_count': sum(r['status'] == 'OPEN' for r in rows),
            'completed_count': sum(r['status'] == 'COMPLETED' for r in rows),
            'truth_boundary': 'Renewal tasks are local reminders only. Completion requires a different fresh attested evidence record and does not independently verify the external platform fact.',
        }