"""Human-approved outreach/reply desk for non-Price Active Cash opportunities.

The desk can discover a QA-complete local outreach draft from Buyer Scout preparation jobs,
make it reviewable, and record externally observed sends/replies. It never sends a message,
logs into a buyer account, accepts work, invoices, charges, or fabricates engagement.
"""
from __future__ import annotations

import hashlib
import re
import sqlite3
import threading
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict

from .sqlite_utils import connect
from .state import utcnow


class CashCloserError(ValueError):
    pass


def _text(v: Any, limit: int) -> str:
    return str(v or '').strip()[:limit]


def _dt(v: str | None):
    if not v:
        return None
    try:
        d = datetime.fromisoformat(v.replace('Z', '+00:00'))
        return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
    except Exception:
        return None


class CashCloserDesk:
    def __init__(self, path: Path, active_cash, buyer_scout, automation, runs_dir: Path):
        self.path = Path(path); self.path.parent.mkdir(parents=True, exist_ok=True)
        self.active_cash = active_cash; self.buyer_scout = buyer_scout; self.automation = automation
        self.runs_dir = Path(runs_dir); self.lock = threading.RLock()
        with closing(self.db()) as c, c:
            c.executescript('''
            CREATE TABLE IF NOT EXISTS cash_closer_cases(
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              opportunity_id INTEGER NOT NULL UNIQUE,
              buyer_fingerprint TEXT NOT NULL DEFAULT '',
              source_job_id TEXT NOT NULL DEFAULT '',
              source_mission_id TEXT NOT NULL DEFAULT '',
              draft_sha256 TEXT NOT NULL DEFAULT '',
              subject TEXT NOT NULL DEFAULT '',
              body TEXT NOT NULL DEFAULT '',
              status TEXT NOT NULL,
              sent_reference TEXT NOT NULL DEFAULT '',
              sent_at TEXT,
              next_followup_at TEXT,
              reply_reference TEXT NOT NULL DEFAULT '',
              reply_summary TEXT NOT NULL DEFAULT '',
              reply_outcome TEXT NOT NULL DEFAULT '',
              replied_at TEXT,
              created_at TEXT NOT NULL,
              updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS cash_closer_events(
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              case_id INTEGER NOT NULL,
              event TEXT NOT NULL,
              detail TEXT NOT NULL DEFAULT '',
              created_at TEXT NOT NULL
            );
            ''')

    def db(self):
        c = connect(self.path); c.row_factory = sqlite3.Row; return c

    @staticmethod
    def _parse_draft(text: str, buyer: str):
        text = text.strip()
        subject = ''
        m = re.search(r'(?im)^\s*(?:#{1,3}\s*)?subject\s*:\s*(.+?)\s*$', text)
        if m:
            subject = _text(m.group(1), 240)
            body = (text[:m.start()] + text[m.end():]).strip()
            body = re.sub(r'(?im)^\s*body\s*:\s*', '', body, count=1).strip()
        else:
            subject = _text(f'Quick idea for {buyer}', 240)
            body = text
        return subject, _text(body, 40000)

    def _event(self, c, case_id: int, event: str, detail: str = ''):
        c.execute('INSERT INTO cash_closer_events(case_id,event,detail,created_at) VALUES(?,?,?,?)',
                  (case_id, event, _text(detail, 4000), utcnow()))

    def _sync_ready_drafts(self):
        scout = self.buyer_scout.snapshot()
        jobs = {str(x.get('id')): x for x in (self.automation.snapshot(job_limit=300).get('jobs') or [])}
        for candidate in scout.get('qualified') or []:
            opp_id = candidate.get('opportunity_id'); job_id = candidate.get('pack_job_id')
            if not opp_id or not job_id: continue
            job = jobs.get(str(job_id)) or {}
            if str(job.get('state') or '') not in {'WAITING_HUMAN', 'COMPLETE'}: continue
            mission_id = _text(job.get('mission_id'), 120)
            if not mission_id: continue
            draft = self.runs_dir / mission_id / 'workspace' / 'output' / 'outreach_draft.md'
            qa = self.runs_dir / mission_id / 'workspace' / 'qa' / 'active_cash_report.md'
            if not draft.is_file() or not qa.is_file(): continue
            raw = draft.read_text(encoding='utf-8', errors='replace')
            if not raw.strip() or len(raw) > 200000: continue
            subject, body = self._parse_draft(raw, candidate.get('buyer_name') or 'your team')
            sha = hashlib.sha256(raw.encode('utf-8')).hexdigest()
            now = utcnow()
            with self.lock, closing(self.db()) as c, c:
                old = c.execute('SELECT * FROM cash_closer_cases WHERE opportunity_id=?', (int(opp_id),)).fetchone()
                if not old:
                    cur = c.execute('''INSERT INTO cash_closer_cases(opportunity_id,buyer_fingerprint,source_job_id,source_mission_id,draft_sha256,subject,body,status,created_at,updated_at)
                                     VALUES(?,?,?,?,?,?,?,'READY_FOR_REVIEW',?,?)''',
                                    (int(opp_id), _text(candidate.get('fingerprint'), 80), str(job_id), mission_id, sha, subject, body, now, now))
                    self._event(c, int(cur.lastrowid), 'DRAFT_READY', 'QA-complete local outreach draft discovered; no external send occurred.')
                elif old['status'] == 'READY_FOR_REVIEW' and old['draft_sha256'] != sha:
                    c.execute('UPDATE cash_closer_cases SET draft_sha256=?,subject=?,body=?,source_mission_id=?,updated_at=? WHERE id=?',
                              (sha, subject, body, mission_id, now, old['id']))
                    self._event(c, int(old['id']), 'DRAFT_REFRESHED', 'Local draft changed before external send; review again.')
            try:
                opp = self.active_cash.get(int(opp_id))
                if opp.get('status') == 'PREPARING_LOCAL':
                    self.active_cash.update_status({'id': int(opp_id), 'status': 'DRAFT_READY', 'note': 'QA-complete outreach draft is ready for human review. No message has been sent.'})
            except Exception:
                pass

        # Warm launch preparation jobs are local-only, idempotent startup work.
        # They bypass Buyer Scout but should enter the same human review gate after QA.
        for job in jobs.values():
            idem = _text(job.get('idempotency_key'), 240)
            if not idem.startswith('warm-launch:'):
                continue
            try:
                opp_id = int(idem.split(':', 1)[1])
            except Exception:
                continue
            if str(job.get('state') or '') not in {'WAITING_HUMAN', 'COMPLETE'}:
                continue
            mission_id = _text(job.get('mission_id'), 120)
            if not mission_id:
                continue
            draft = self.runs_dir / mission_id / 'workspace' / 'output' / 'outreach_draft.md'
            qa = self.runs_dir / mission_id / 'workspace' / 'qa' / 'active_cash_report.md'
            if not draft.is_file() or not qa.is_file():
                continue
            try:
                opp = self.active_cash.get(opp_id)
            except Exception:
                continue
            raw = draft.read_text(encoding='utf-8', errors='replace')
            if not raw.strip() or len(raw) > 200000:
                continue
            subject, body = self._parse_draft(raw, opp.get('name') or 'your team')
            sha = hashlib.sha256(raw.encode('utf-8')).hexdigest()
            now = utcnow()
            with self.lock, closing(self.db()) as c, c:
                old = c.execute('SELECT * FROM cash_closer_cases WHERE opportunity_id=?', (opp_id,)).fetchone()
                if not old:
                    cur = c.execute(
                        '''INSERT INTO cash_closer_cases(opportunity_id,buyer_fingerprint,source_job_id,source_mission_id,draft_sha256,subject,body,status,created_at,updated_at)
                           VALUES(?,?,?,?,?,?,?,'READY_FOR_REVIEW',?,?)''',
                        (opp_id, idem, str(job.get('id') or ''), mission_id, sha, subject, body, now, now),
                    )
                    self._event(c, int(cur.lastrowid), 'DRAFT_READY', 'Warm-launch QA-complete local outreach draft discovered; no external send occurred.')
                elif old['status'] == 'READY_FOR_REVIEW' and old['draft_sha256'] != sha:
                    c.execute(
                        'UPDATE cash_closer_cases SET draft_sha256=?,subject=?,body=?,source_job_id=?,source_mission_id=?,updated_at=? WHERE id=?',
                        (sha, subject, body, str(job.get('id') or ''), mission_id, now, old['id']),
                    )
                    self._event(c, int(old['id']), 'DRAFT_REFRESHED', 'Warm-launch local draft changed before external send; review again.')
            try:
                if opp.get('status') == 'PREPARING_LOCAL':
                    self.active_cash.update_status({
                        'id': opp_id,
                        'status': 'DRAFT_READY',
                        'note': 'QA-complete warm-launch outreach draft is ready for human review. No message has been sent.',
                    })
            except Exception:
                pass

    def _sync_active_cash_ready_drafts(self):
        """Promote QA-complete Active Cash packages into the closer desk without another scout run."""
        if not hasattr(self.active_cash, 'snapshot'):
            return
        active = self.active_cash.snapshot()
        jobs = list(self.automation.snapshot(job_limit=500).get('jobs') or [])
        for opp in active.get('opportunities') or []:
            if str(opp.get('status') or '').upper() != 'DRAFT_READY':
                continue
            try:
                opp_id = int(opp.get('id') or 0)
            except Exception:
                continue
            if not opp_id:
                continue
            source = _text(opp.get('source_url'), 2000)
            if not source:
                continue
            matches = []
            for job in jobs:
                if str(job.get('state') or '').upper() not in {'WAITING_HUMAN', 'COMPLETE'}:
                    continue
                if str(job.get('pack_id') or '') not in {'active_cash_microservice', 'white_label_fulfillment'}:
                    continue
                if source not in str(job.get('params_json') or '') and source not in str(job.get('compiled_json') or ''):
                    continue
                matches.append(job)
            if not matches:
                continue
            matches.sort(key=lambda x: str(x.get('updated_at') or x.get('created_at') or ''), reverse=True)
            job = matches[0]
            mission_id = _text(job.get('mission_id'), 120)
            if not mission_id:
                continue
            base = self.runs_dir / mission_id / 'workspace'
            draft = base / 'output' / 'outreach_draft.md'
            qa = base / 'qa' / 'active_cash_report.md'
            if not draft.is_file() or not qa.is_file():
                continue
            raw = draft.read_text(encoding='utf-8', errors='replace')
            if not raw.strip() or len(raw) > 200000:
                continue
            subject, body = self._parse_draft(raw, opp.get('name') or 'your team')
            sha = hashlib.sha256(raw.encode('utf-8')).hexdigest()
            now = utcnow()
            with self.lock, closing(self.db()) as c, c:
                old = c.execute('SELECT * FROM cash_closer_cases WHERE opportunity_id=?', (opp_id,)).fetchone()
                if not old:
                    cur = c.execute(
                        """INSERT INTO cash_closer_cases(opportunity_id,buyer_fingerprint,source_job_id,source_mission_id,draft_sha256,subject,body,status,created_at,updated_at)
                           VALUES(?,?,?,?,?,?,?,'READY_FOR_REVIEW',?,?)""",
                        (opp_id, f'active-cash:{opp_id}', str(job.get('id') or ''), mission_id, sha, subject, body, now, now),
                    )
                    self._event(c, int(cur.lastrowid), 'DRAFT_READY', 'QA-complete Active Cash package promoted into conversion mode; no external send occurred.')
                elif old['status'] == 'READY_FOR_REVIEW' and old['draft_sha256'] != sha:
                    c.execute(
                        'UPDATE cash_closer_cases SET draft_sha256=?,subject=?,body=?,source_job_id=?,source_mission_id=?,updated_at=? WHERE id=?',
                        (sha, subject, body, str(job.get('id') or ''), mission_id, now, old['id']),
                    )
                    self._event(c, int(old['id']), 'DRAFT_REFRESHED', 'Active Cash package changed before external send; review again.')

    def report_sent(self, data: Dict[str, Any]):
        if data.get('confirm') != 'RECORD EXTERNAL SEND':
            raise CashCloserError('send recording requires confirm="RECORD EXTERNAL SEND"')
        cid = int(data.get('id') or 0); ref = _text(data.get('sent_reference'), 1000)
        if not ref: raise CashCloserError('non-secret sent_reference is required')
        hours = max(1, min(336, int(data.get('followup_hours') or 48)))
        now_dt = datetime.now(timezone.utc); now = now_dt.isoformat(); due = (now_dt + timedelta(hours=hours)).isoformat()
        with self.lock, closing(self.db()) as c, c:
            row = c.execute('SELECT * FROM cash_closer_cases WHERE id=?', (cid,)).fetchone()
            if not row: raise CashCloserError('closer case not found')
            if row['status'] not in {'READY_FOR_REVIEW', 'FOLLOWUP_DUE'}: raise CashCloserError('case is not awaiting an external send/follow-up')
            c.execute("UPDATE cash_closer_cases SET status='SEND_REPORTED',sent_reference=?,sent_at=?,next_followup_at=?,updated_at=? WHERE id=?", (ref, now, due, now, cid))
            self._event(c, cid, 'SEND_REPORTED', ref)
            opp_id = int(row['opportunity_id'])
        self.active_cash.update_status({'id': opp_id, 'status': 'OUTREACH_REPORTED', 'external_reference': ref, 'confirm': 'RECORD EXTERNAL SEND', 'note': 'External outreach send was explicitly reported with a non-secret reference.'})
        return self.get(cid)

    def report_reply(self, data: Dict[str, Any]):
        if data.get('confirm') != 'RECORD EXTERNAL REPLY':
            raise CashCloserError('reply recording requires confirm="RECORD EXTERNAL REPLY"')
        cid = int(data.get('id') or 0); ref = _text(data.get('reply_reference'), 1000); summary = _text(data.get('reply_summary'), 4000)
        outcome = _text(data.get('reply_outcome'), 40).lower()
        if not ref or not summary: raise CashCloserError('reply_reference and reply_summary are required')
        if outcome not in {'positive','question','neutral','decline','no_fit'}: raise CashCloserError('unsupported reply_outcome')
        now = utcnow()
        with self.lock, closing(self.db()) as c, c:
            row = c.execute('SELECT * FROM cash_closer_cases WHERE id=?', (cid,)).fetchone()
            if not row: raise CashCloserError('closer case not found')
            c.execute("UPDATE cash_closer_cases SET status='REPLY_REPORTED',reply_reference=?,reply_summary=?,reply_outcome=?,replied_at=?,next_followup_at=NULL,updated_at=? WHERE id=?",
                      (ref, summary, outcome, now, now, cid))
            self._event(c, cid, 'REPLY_REPORTED', f'{outcome}: {summary}')
            opp_id = int(row['opportunity_id'])
        target = 'LOST' if outcome in {'decline','no_fit'} else 'REPLIED_REPORTED'
        self.active_cash.update_status({'id': opp_id, 'status': target, 'external_reference': ref if target == 'REPLIED_REPORTED' else '', 'confirm': 'RECORD EXTERNAL REPLY' if target == 'REPLIED_REPORTED' else '', 'note': f'External reply reported ({outcome}): {summary}'})
        return self.get(cid)

    def mark_followup_due(self):
        now_dt = datetime.now(timezone.utc); changed = 0
        with self.lock, closing(self.db()) as c, c:
            rows = c.execute("SELECT * FROM cash_closer_cases WHERE status='SEND_REPORTED' AND next_followup_at IS NOT NULL").fetchall()
            for row in rows:
                due = _dt(row['next_followup_at'])
                if due and due <= now_dt:
                    c.execute("UPDATE cash_closer_cases SET status='FOLLOWUP_DUE',updated_at=? WHERE id=?", (utcnow(), row['id']))
                    self._event(c, int(row['id']), 'FOLLOWUP_DUE', 'No reply has been recorded by the scheduled follow-up time.')
                    changed += 1
        return changed

    def get(self, case_id: int):
        with closing(self.db()) as c:
            row = c.execute('SELECT * FROM cash_closer_cases WHERE id=?', (int(case_id),)).fetchone()
        if not row: raise CashCloserError('closer case not found')
        return dict(row)

    def snapshot(self):
        self._sync_ready_drafts(); self._sync_active_cash_ready_drafts(); self.mark_followup_due()
        with closing(self.db()) as c:
            cases = [dict(x) for x in c.execute('SELECT * FROM cash_closer_cases ORDER BY updated_at DESC,id DESC')]
        ready = [x for x in cases if x['status']=='READY_FOR_REVIEW']
        due = [x for x in cases if x['status']=='FOLLOWUP_DUE']
        replies = [x for x in cases if x['status']=='REPLY_REPORTED']
        return {
            'version':'0.50','cases':cases,'ready_for_review':ready,'followups_due':due,'replies':replies,
            'summary':{'cases':len(cases),'ready_for_review':len(ready),'followups_due':len(due),'replies':len(replies)},
            'truth_boundary':'The closer desk prepares and organizes local drafts and records explicit external observations. It never sends messages, fabricates replies, accepts work, invoices, charges, or records payment.'
        }