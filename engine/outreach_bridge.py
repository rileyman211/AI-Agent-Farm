"""Connector handoff bridge for Active Cash outreach.

ULTRON cannot directly invoke ChatGPT's Gmail connector from the local runtime. This bridge
creates deterministic connector requests and records the connector's returned IDs after the
external action actually occurs. Draft creation, approval, sending, replies, and payments remain
separate. Cold email sending is approval-gated at the exact draft/content-hash level.
"""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import threading
from contextlib import closing
from pathlib import Path
from typing import Any, Dict

from .sqlite_utils import connect
from .state import utcnow


class OutreachBridgeError(ValueError):
    pass


def _text(value: Any, limit: int) -> str:
    return str(value or '').strip()[:limit]


def _email(value: str) -> str:
    m = re.search(r'(?i)(?<![\w.+-])([A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,})(?![\w.-])', str(value or ''))
    return (m.group(1) if m else '').lower()


def _sha(obj: Any) -> str:
    raw = json.dumps(obj, sort_keys=True, separators=(',', ':'), ensure_ascii=False)
    return hashlib.sha256(raw.encode('utf-8')).hexdigest()


class OutreachConnectorBridge:
    def __init__(self, path: Path, active_cash, cash_closer):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.active_cash = active_cash
        self.cash_closer = cash_closer
        self.lock = threading.RLock()
        with closing(self.db()) as c, c:
            c.executescript(
                '''
                CREATE TABLE IF NOT EXISTS outreach_handoffs(
                  id INTEGER PRIMARY KEY AUTOINCREMENT,
                  case_id INTEGER NOT NULL UNIQUE,
                  opportunity_id INTEGER NOT NULL,
                  provider TEXT NOT NULL DEFAULT 'gmail',
                  recipient TEXT NOT NULL,
                  subject TEXT NOT NULL,
                  body TEXT NOT NULL,
                  request_sha256 TEXT NOT NULL,
                  status TEXT NOT NULL,
                  account_reference TEXT NOT NULL DEFAULT '',
                  gmail_draft_id TEXT NOT NULL DEFAULT '',
                  gmail_message_id TEXT NOT NULL DEFAULT '',
                  gmail_thread_id TEXT NOT NULL DEFAULT '',
                  gmail_web_url TEXT NOT NULL DEFAULT '',
                  sent_message_id TEXT NOT NULL DEFAULT '',
                  sent_thread_id TEXT NOT NULL DEFAULT '',
                  reply_message_id TEXT NOT NULL DEFAULT '',
                  created_at TEXT NOT NULL,
                  updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS outreach_handoff_events(
                  id INTEGER PRIMARY KEY AUTOINCREMENT,
                  handoff_id INTEGER NOT NULL,
                  event TEXT NOT NULL,
                  detail TEXT NOT NULL DEFAULT '',
                  created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS outreach_send_approvals(
                  handoff_id INTEGER PRIMARY KEY,
                  request_sha256 TEXT NOT NULL,
                  gmail_draft_id TEXT NOT NULL,
                  approval_scope TEXT NOT NULL DEFAULT 'single_exact_draft',
                  operator_note TEXT NOT NULL DEFAULT '',
                  approved_at TEXT NOT NULL,
                  revoked_at TEXT NOT NULL DEFAULT ''
                );
                '''
            )
            cols = {str(x['name']) for x in c.execute('PRAGMA table_info(outreach_handoffs)')}
            if 'reply_outcome' not in cols:
                c.execute("ALTER TABLE outreach_handoffs ADD COLUMN reply_outcome TEXT NOT NULL DEFAULT ''")
            if 'reply_summary' not in cols:
                c.execute("ALTER TABLE outreach_handoffs ADD COLUMN reply_summary TEXT NOT NULL DEFAULT ''")
            if 'send_authorization_status' not in cols:
                c.execute("ALTER TABLE outreach_handoffs ADD COLUMN send_authorization_status TEXT NOT NULL DEFAULT ''")
            if 'sent_observed_at' not in cols:
                c.execute("ALTER TABLE outreach_handoffs ADD COLUMN sent_observed_at TEXT NOT NULL DEFAULT ''")
            if 'reply_observed_at' not in cols:
                c.execute("ALTER TABLE outreach_handoffs ADD COLUMN reply_observed_at TEXT NOT NULL DEFAULT ''")
            if 'origin' not in cols:
                c.execute("ALTER TABLE outreach_handoffs ADD COLUMN origin TEXT NOT NULL DEFAULT 'cash_closer'")
            if 'business_name_override' not in cols:
                c.execute("ALTER TABLE outreach_handoffs ADD COLUMN business_name_override TEXT NOT NULL DEFAULT ''")
            if 'offer_id_override' not in cols:
                c.execute("ALTER TABLE outreach_handoffs ADD COLUMN offer_id_override TEXT NOT NULL DEFAULT ''")
            if 'provider_observed_at' not in cols:
                c.execute("ALTER TABLE outreach_handoffs ADD COLUMN provider_observed_at TEXT NOT NULL DEFAULT ''")
            c.execute(
                "CREATE INDEX IF NOT EXISTS outreach_handoffs_gmail_draft ON outreach_handoffs(gmail_draft_id)"
            )

    def db(self):
        c = connect(self.path)
        c.row_factory = sqlite3.Row
        return c

    def _event(self, c, hid: int, event: str, detail: str = ''):
        c.execute(
            'INSERT INTO outreach_handoff_events(handoff_id,event,detail,created_at) VALUES(?,?,?,?)',
            (int(hid), event, _text(detail, 4000), utcnow()),
        )

    def _approval(self, c, handoff_id: int):
        row = c.execute(
            'SELECT * FROM outreach_send_approvals WHERE handoff_id=?',
            (int(handoff_id),),
        ).fetchone()
        return dict(row) if row else None

    def _approval_valid(self, handoff: dict, approval: dict | None) -> bool:
        if not approval or approval.get('revoked_at'):
            return False
        return (
            str(approval.get('request_sha256') or '') == str(handoff.get('request_sha256') or '')
            and str(approval.get('gmail_draft_id') or '') == str(handoff.get('gmail_draft_id') or '')
            and bool(handoff.get('gmail_draft_id'))
        )

    def prepare(self, data: Dict[str, Any]):
        cid = int(data.get('case_id') or data.get('id') or 0)
        if cid <= 0:
            raise OutreachBridgeError('case_id is required')
        case = self.cash_closer.get(cid)
        if case.get('status') not in {'READY_FOR_REVIEW', 'FOLLOWUP_DUE'}:
            raise OutreachBridgeError('closer case is not ready for a Gmail handoff')
        opp = self.active_cash.get(int(case['opportunity_id']))
        if str(opp.get('channel') or '').lower() != 'email':
            raise OutreachBridgeError('Gmail handoff requires an email-channel opportunity')
        recipient = _email(opp.get('contact_reference') or '')
        if not recipient:
            raise OutreachBridgeError('no valid public recipient email found in contact_reference')
        followup = case.get('status') == 'FOLLOWUP_DUE'
        subject = _text(case.get('subject'), 240)
        body = _text(case.get('body'), 40000)
        payload = {
            'provider': 'gmail',
            'operation': 'create_draft',
            'to': recipient,
            'subject': subject,
            'body': body,
            'content_type': 'text/markdown',
            'reply_message_id': case.get('sent_reference')
            if followup and str(case.get('sent_reference') or '').startswith('gmail-message:')
            else None,
            'case_id': cid,
            'opportunity_id': int(case['opportunity_id']),
            'followup': followup,
        }
        if payload['reply_message_id']:
            payload['reply_message_id'] = payload['reply_message_id'].split(':', 1)[1]
        sha = _sha(payload)
        now = utcnow()
        with self.lock, closing(self.db()) as c, c:
            c.execute('BEGIN IMMEDIATE')
            row = c.execute('SELECT * FROM outreach_handoffs WHERE case_id=?', (cid,)).fetchone()
            if row and row['status'] in {'GMAIL_DRAFT_CREATED', 'SEND_OBSERVED', 'REPLY_OBSERVED'}:
                return self._public(dict(row), self._approval(c, int(row['id'])))
            if row:
                c.execute(
                    """UPDATE outreach_handoffs
                       SET recipient=?,subject=?,body=?,request_sha256=?,status='HANDOFF_READY',
                           gmail_draft_id='',gmail_message_id='',gmail_thread_id='',gmail_web_url='',
                           updated_at=?
                       WHERE id=?""",
                    (recipient, subject, body, sha, now, row['id']),
                )
                hid = int(row['id'])
                c.execute(
                    "UPDATE outreach_send_approvals SET revoked_at=? WHERE handoff_id=? AND revoked_at=''",
                    (now, hid),
                )
                self._event(c, hid, 'HANDOFF_REFRESHED', sha)
                self._event(c, hid, 'SEND_APPROVAL_INVALIDATED', 'handoff content refreshed')
            else:
                cur = c.execute(
                    """INSERT INTO outreach_handoffs(
                         case_id,opportunity_id,recipient,subject,body,request_sha256,status,created_at,updated_at
                       ) VALUES(?,?,?,?,?,?,'HANDOFF_READY',?,?)""",
                    (cid, int(case['opportunity_id']), recipient, subject, body, sha, now, now),
                )
                hid = int(cur.lastrowid)
                self._event(c, hid, 'HANDOFF_READY', sha)
        return self.get(hid)

    def import_verified_existing_draft(self, data: Dict[str, Any]):
        if data.get('confirm') != 'IMPORT VERIFIED EXISTING GMAIL DRAFT FOR REVIEW':
            raise OutreachBridgeError(
                'existing draft import requires confirm="IMPORT VERIFIED EXISTING GMAIL DRAFT FOR REVIEW"'
            )
        recipient = _email(data.get('recipient') or '')
        subject = _text(data.get('subject'), 240)
        body = _text(data.get('body'), 40000)
        draft_id = _text(data.get('gmail_draft_id'), 300)
        message_id = _text(data.get('gmail_message_id'), 300)
        thread_id = _text(data.get('gmail_thread_id'), 300)
        account = _email(data.get('account_reference') or '')
        business = _text(data.get('business'), 240)
        offer_id = _text(data.get('offer_id'), 120)
        observed_at = _text(data.get('provider_observed_at'), 120)
        if not all([
            recipient, subject, body, draft_id, message_id, thread_id,
            account, business, offer_id, observed_at,
        ]):
            raise OutreachBridgeError(
                'recipient, subject, body, gmail_draft_id, gmail_message_id, gmail_thread_id, '
                'account_reference, business, offer_id, and provider_observed_at are required'
            )
        payload = {
            'provider': 'gmail',
            'operation': 'verified_existing_draft_review',
            'to': recipient,
            'subject': subject,
            'body': body,
            'gmail_draft_id': draft_id,
            'gmail_message_id': message_id,
            'gmail_thread_id': thread_id,
            'account_reference': account,
        }
        request_sha = _sha(payload)
        now = utcnow()
        with self.lock, closing(self.db()) as c, c:
            existing = c.execute(
                'SELECT * FROM outreach_handoffs WHERE gmail_draft_id=? ORDER BY id DESC LIMIT 1',
                (draft_id,),
            ).fetchone()
            if existing:
                row = dict(existing)
                hid = int(row['id'])
                if str(row.get('origin') or 'cash_closer') != 'verified_existing_gmail_draft':
                    raise OutreachBridgeError(
                        'gmail draft id is already bound to a different outreach origin'
                    )
                changed = any([
                    str(row.get('request_sha256') or '') != request_sha,
                    str(row.get('gmail_message_id') or '') != message_id,
                    str(row.get('gmail_thread_id') or '') != thread_id,
                    str(row.get('recipient') or '').lower() != recipient,
                ])
                if row.get('status') in {'SEND_OBSERVED', 'REPLY_OBSERVED'} and changed:
                    raise OutreachBridgeError(
                        'cannot replace exact draft facts after a send/reply was observed'
                    )
                c.execute(
                    """UPDATE outreach_handoffs
                       SET recipient=?,subject=?,body=?,request_sha256=?,status='GMAIL_DRAFT_CREATED',
                           account_reference=?,gmail_message_id=?,gmail_thread_id=?,
                           business_name_override=?,offer_id_override=?,provider_observed_at=?,
                           updated_at=?
                       WHERE id=?""",
                    (
                        recipient, subject, body, request_sha, account, message_id, thread_id,
                        business, offer_id, observed_at, now, hid,
                    ),
                )
                if changed:
                    c.execute(
                        "UPDATE outreach_send_approvals SET revoked_at=? WHERE handoff_id=? AND revoked_at=''",
                        (now, hid),
                    )
                    self._event(
                        c,
                        hid,
                        'SEND_APPROVAL_INVALIDATED',
                        'verified provider draft facts changed',
                    )
                self._event(
                    c,
                    hid,
                    'VERIFIED_EXISTING_GMAIL_DRAFT_REFRESHED',
                    f'draft={draft_id}; message={message_id}; thread={thread_id}',
                )
            else:
                min_case = c.execute(
                    'SELECT MIN(case_id) AS n FROM outreach_handoffs WHERE case_id < 0'
                ).fetchone()
                case_id = int((min_case['n'] if min_case and min_case['n'] is not None else 0) or 0) - 1
                cur = c.execute(
                    """INSERT INTO outreach_handoffs(
                         case_id,opportunity_id,provider,recipient,subject,body,request_sha256,status,
                         account_reference,gmail_draft_id,gmail_message_id,gmail_thread_id,
                         origin,business_name_override,offer_id_override,provider_observed_at,
                         created_at,updated_at
                       ) VALUES(0 + ?,0,'gmail',?,?,?,?, 'GMAIL_DRAFT_CREATED',?,?,?,?,?,?,?, ?,?,?)""",
                    (
                        case_id, recipient, subject, body, request_sha, account, draft_id,
                        message_id, thread_id, 'verified_existing_gmail_draft',
                        business, offer_id, observed_at, now, now,
                    ),
                )
                hid = int(cur.lastrowid)
                self._event(
                    c,
                    hid,
                    'VERIFIED_EXISTING_GMAIL_DRAFT_IMPORTED',
                    f'draft={draft_id}; message={message_id}; thread={thread_id}; provider_observed_at={observed_at}',
                )
        return self.get(hid)

    def record_draft_created(self, data: Dict[str, Any]):
        if data.get('confirm') != 'RECORD GMAIL DRAFT CREATED':
            raise OutreachBridgeError('draft recording requires confirm="RECORD GMAIL DRAFT CREATED"')
        hid = int(data.get('id') or 0)
        draft = _text(data.get('draft_id'), 300)
        msg = _text(data.get('message_id'), 300)
        thread = _text(data.get('thread_id'), 300)
        if not draft or not msg or not thread:
            raise OutreachBridgeError('draft_id, message_id, and thread_id are required')
        account = _text(data.get('account_reference'), 500)
        web = _text(data.get('web_url'), 2000)
        now = utcnow()
        with self.lock, closing(self.db()) as c, c:
            c.execute('BEGIN IMMEDIATE')
            row = c.execute('SELECT * FROM outreach_handoffs WHERE id=?', (hid,)).fetchone()
            if not row:
                raise OutreachBridgeError('handoff not found')
            if row['status'] not in {'HANDOFF_READY', 'GMAIL_DRAFT_CREATED'}:
                raise OutreachBridgeError('handoff is not awaiting draft creation')
            expected = data.get('request_sha256')
            if expected is not None:
                if not expected or expected != str(row['request_sha256'] or ''):
                    raise OutreachBridgeError('draft receipt does not match the current handoff request')
                if row['status'] == 'GMAIL_DRAFT_CREATED' and any(
                    str(row[field] or '') != value for field, value in (
                        ('gmail_draft_id', draft), ('gmail_message_id', msg), ('gmail_thread_id', thread),
                        ('account_reference', account),
                    )
                ):
                    raise OutreachBridgeError('different provider draft evidence already exists for this request')
            old_draft = str(row['gmail_draft_id'] or '')
            c.execute(
                """UPDATE outreach_handoffs
                   SET status='GMAIL_DRAFT_CREATED',account_reference=?,gmail_draft_id=?,
                       gmail_message_id=?,gmail_thread_id=?,gmail_web_url=?,updated_at=?
                   WHERE id=?""",
                (account, draft, msg, thread, web, now, hid),
            )
            if old_draft and old_draft != draft:
                c.execute(
                    "UPDATE outreach_send_approvals SET revoked_at=? WHERE handoff_id=? AND revoked_at=''",
                    (now, hid),
                )
                self._event(c, hid, 'SEND_APPROVAL_INVALIDATED', 'provider draft id changed')
            self._event(c, hid, 'GMAIL_DRAFT_CREATED', f'draft={draft}; message={msg}; thread={thread}')
        return self.get(hid)

    def approve_send(self, data: Dict[str, Any]):
        if data.get('confirm') != 'APPROVE EXACT GMAIL DRAFT SEND':
            raise OutreachBridgeError('send approval requires confirm="APPROVE EXACT GMAIL DRAFT SEND"')
        hid = int(data.get('id') or 0)
        request_sha = _text(data.get('request_sha256'), 128)
        draft_id = _text(data.get('gmail_draft_id'), 300)
        note = _text(data.get('operator_note'), 2000)
        if not request_sha or not draft_id:
            raise OutreachBridgeError('request_sha256 and gmail_draft_id are required')
        now = utcnow()
        with self.lock, closing(self.db()) as c, c:
            row = c.execute('SELECT * FROM outreach_handoffs WHERE id=?', (hid,)).fetchone()
            if not row:
                raise OutreachBridgeError('handoff not found')
            handoff = dict(row)
            if handoff['status'] != 'GMAIL_DRAFT_CREATED':
                raise OutreachBridgeError('only a recorded Gmail draft can be approved for send')
            if request_sha != str(handoff.get('request_sha256') or ''):
                raise OutreachBridgeError('approval hash does not match current draft content')
            if draft_id != str(handoff.get('gmail_draft_id') or ''):
                raise OutreachBridgeError('approval draft_id does not match current Gmail draft')
            c.execute(
                """INSERT INTO outreach_send_approvals(
                     handoff_id,request_sha256,gmail_draft_id,approval_scope,operator_note,approved_at,revoked_at
                   ) VALUES(?,?,?,?,?,?,'')
                   ON CONFLICT(handoff_id) DO UPDATE SET
                     request_sha256=excluded.request_sha256,
                     gmail_draft_id=excluded.gmail_draft_id,
                     approval_scope='single_exact_draft',
                     operator_note=excluded.operator_note,
                     approved_at=excluded.approved_at,
                     revoked_at=''""",
                (hid, request_sha, draft_id, 'single_exact_draft', note, now),
            )
            self._event(c, hid, 'SEND_APPROVED', f'draft={draft_id}; sha={request_sha}')
        return self.get(hid)

    def approve_send_batch(self, data: Dict[str, Any]):
        if data.get('confirm') != 'APPROVE EXACT GMAIL DRAFT BATCH':
            raise OutreachBridgeError(
                'batch send approval requires confirm="APPROVE EXACT GMAIL DRAFT BATCH"'
            )
        items = data.get('items') or []
        if not isinstance(items, list) or not items:
            raise OutreachBridgeError('batch approval requires a non-empty items list')
        if len(items) > 7:
            raise OutreachBridgeError('batch approval is limited to 7 exact drafts')
        note = _text(data.get('operator_note'), 2000)
        now = utcnow()
        validated = []
        seen = set()
        with self.lock, closing(self.db()) as c, c:
            for raw in items:
                if not isinstance(raw, dict):
                    raise OutreachBridgeError('every batch approval item must be an object')
                hid = int(raw.get('id') or 0)
                request_sha = _text(raw.get('request_sha256'), 128)
                draft_id = _text(raw.get('gmail_draft_id'), 300)
                if hid <= 0 or not request_sha or not draft_id:
                    raise OutreachBridgeError(
                        'each batch item requires id, request_sha256, and gmail_draft_id'
                    )
                if hid in seen:
                    raise OutreachBridgeError('duplicate handoff id in batch approval')
                seen.add(hid)
                row = c.execute(
                    'SELECT * FROM outreach_handoffs WHERE id=?',
                    (hid,),
                ).fetchone()
                if not row:
                    raise OutreachBridgeError(f'handoff {hid} not found')
                handoff = dict(row)
                if handoff['status'] != 'GMAIL_DRAFT_CREATED':
                    raise OutreachBridgeError(
                        f'handoff {hid} is not a recorded Gmail draft'
                    )
                if request_sha != str(handoff.get('request_sha256') or ''):
                    raise OutreachBridgeError(
                        f'handoff {hid} request hash does not match current draft content'
                    )
                if draft_id != str(handoff.get('gmail_draft_id') or ''):
                    raise OutreachBridgeError(
                        f'handoff {hid} draft_id does not match current Gmail draft'
                    )
                validated.append((hid, request_sha, draft_id))

            for hid, request_sha, draft_id in validated:
                c.execute(
                    """INSERT INTO outreach_send_approvals(
                         handoff_id,request_sha256,gmail_draft_id,approval_scope,operator_note,approved_at,revoked_at
                       ) VALUES(?,?,?,?,?,?,'')
                       ON CONFLICT(handoff_id) DO UPDATE SET
                         request_sha256=excluded.request_sha256,
                         gmail_draft_id=excluded.gmail_draft_id,
                         approval_scope='single_exact_draft',
                         operator_note=excluded.operator_note,
                         approved_at=excluded.approved_at,
                         revoked_at=''""",
                    (hid, request_sha, draft_id, 'single_exact_draft', note, now),
                )
                self._event(
                    c,
                    hid,
                    'SEND_APPROVED_BATCH',
                    f'draft={draft_id}; sha={request_sha}',
                )

        return {
            'approved_count': len(validated),
            'approved': [self.get(hid) for hid, _, _ in validated],
            'truth_boundary': (
                'Batch approval records explicit authorization for only the enumerated exact drafts. '
                'It does not send email, prove a send, or authorize changed/replaced drafts.'
            ),
        }

    def revoke_send_approval(self, data: Dict[str, Any]):
        if data.get('confirm') != 'REVOKE GMAIL DRAFT SEND APPROVAL':
            raise OutreachBridgeError('revoke requires confirm="REVOKE GMAIL DRAFT SEND APPROVAL"')
        hid = int(data.get('id') or 0)
        with self.lock, closing(self.db()) as c, c:
            row = c.execute('SELECT * FROM outreach_handoffs WHERE id=?', (hid,)).fetchone()
            if not row:
                raise OutreachBridgeError('handoff not found')
            c.execute(
                "UPDATE outreach_send_approvals SET revoked_at=? WHERE handoff_id=? AND revoked_at=''",
                (utcnow(), hid),
            )
            self._event(c, hid, 'SEND_APPROVAL_REVOKED')
        return self.get(hid)

    def record_send_observed(self, data: Dict[str, Any]):
        if data.get('confirm') != 'RECORD GMAIL SEND OBSERVED':
            raise OutreachBridgeError('send sync requires confirm="RECORD GMAIL SEND OBSERVED"')
        hid = int(data.get('id') or 0)
        msg = _text(data.get('sent_message_id'), 300)
        thread = _text(data.get('sent_thread_id'), 300)
        if not msg or not thread:
            raise OutreachBridgeError('sent_message_id and sent_thread_id are required')
        followup_hours = max(1, min(336, int(data.get('followup_hours') or 48)))
        with self.lock, closing(self.db()) as c, c:
            row = c.execute('SELECT * FROM outreach_handoffs WHERE id=?', (hid,)).fetchone()
            if not row:
                raise OutreachBridgeError('handoff not found')
            handoff = dict(row)
            if handoff['status'] != 'GMAIL_DRAFT_CREATED':
                raise OutreachBridgeError('handoff is not awaiting an approved send observation')
            approval = self._approval(c, hid)
            if not self._approval_valid(handoff, approval):
                raise OutreachBridgeError('no valid approval exists for this exact Gmail draft/content hash')
            c.execute(
                "UPDATE outreach_handoffs SET status='SEND_OBSERVED',sent_message_id=?,sent_thread_id=?,send_authorization_status='APPROVED_EXACT_DRAFT',sent_observed_at=?,updated_at=? WHERE id=?",
                (msg, thread, utcnow(), utcnow(), hid),
            )
            self._event(c, hid, 'SEND_OBSERVED', f'message={msg}; thread={thread}')
            case_id = int(row['case_id'])
            origin = str(row['origin'] or 'cash_closer')
        if origin == 'cash_closer':
            self.cash_closer.report_sent(
                {
                    'id': case_id,
                    'sent_reference': f'gmail-message:{msg}',
                    'followup_hours': followup_hours,
                    'confirm': 'RECORD EXTERNAL SEND',
                }
            )
        return self.get(hid)

    def record_provider_send_observed(self, data: Dict[str, Any]):
        """Record a provider-observed Gmail send without converting authorization into truth.

        This path does not authorize or perform a send. It exists so a real provider-side send
        remains observable even when no ULTRON approval receipt exists (for example, a manual
        send outside ULTRON). Exact current draft/message/thread/hash identifiers are required.
        """
        if data.get('confirm') != 'RECORD PROVIDER GMAIL SEND OBSERVED':
            raise OutreachBridgeError('provider send reconciliation requires confirm="RECORD PROVIDER GMAIL SEND OBSERVED"')
        hid = int(data.get('id') or 0)
        request_sha = _text(data.get('request_sha256'), 128)
        draft_id = _text(data.get('gmail_draft_id'), 300)
        draft_message_id = _text(data.get('gmail_message_id'), 300)
        draft_thread_id = _text(data.get('gmail_thread_id'), 300)
        msg = _text(data.get('sent_message_id'), 300)
        thread = _text(data.get('sent_thread_id'), 300)
        source = _text(data.get('observation_source'), 160)
        receipt = _text(data.get('provider_receipt_id'), 500)
        if not all([request_sha, draft_id, draft_message_id, draft_thread_id, msg, thread, source, receipt]):
            raise OutreachBridgeError(
                'request_sha256, gmail_draft_id, gmail_message_id, gmail_thread_id, '
                'sent_message_id, sent_thread_id, observation_source, and provider_receipt_id are required'
            )
        now = utcnow()
        with self.lock, closing(self.db()) as c, c:
            row = c.execute('SELECT * FROM outreach_handoffs WHERE id=?', (hid,)).fetchone()
            if not row:
                raise OutreachBridgeError('handoff not found')
            handoff = dict(row)
            if request_sha != str(handoff.get('request_sha256') or ''):
                raise OutreachBridgeError('provider observation hash does not match current handoff content')
            if draft_id != str(handoff.get('gmail_draft_id') or ''):
                raise OutreachBridgeError('provider observation draft_id does not match current Gmail draft')
            if draft_message_id != str(handoff.get('gmail_message_id') or ''):
                raise OutreachBridgeError('provider observation message_id does not match current Gmail draft message')
            if draft_thread_id != str(handoff.get('gmail_thread_id') or ''):
                raise OutreachBridgeError('provider observation thread_id does not match current Gmail draft thread')
            if thread != draft_thread_id:
                raise OutreachBridgeError('observed sent thread does not match the tracked Gmail thread')

            if handoff['status'] in {'SEND_OBSERVED', 'REPLY_OBSERVED'}:
                if (
                    str(handoff.get('sent_message_id') or '') == msg
                    and str(handoff.get('sent_thread_id') or '') == thread
                ):
                    return self._public(handoff, self._approval(c, hid))
                raise OutreachBridgeError('handoff already has different observed send evidence')
            if handoff['status'] != 'GMAIL_DRAFT_CREATED':
                raise OutreachBridgeError('handoff is not awaiting provider send reconciliation')

            approval = self._approval(c, hid)
            approved = self._approval_valid(handoff, approval)
            auth_status = 'APPROVED_EXACT_DRAFT' if approved else 'NO_RECORDED_APPROVAL_AT_OBSERVATION'
            c.execute(
                "UPDATE outreach_handoffs SET status='SEND_OBSERVED',sent_message_id=?,sent_thread_id=?,send_authorization_status=?,sent_observed_at=?,updated_at=? WHERE id=?",
                (msg, thread, auth_status, now, now, hid),
            )
            event = 'SEND_OBSERVED' if approved else 'UNAUTHORIZED_SEND_OBSERVED'
            self._event(c, hid, event, f'source={source}; receipt={receipt}; message={msg}; thread={thread}')
            case_id = int(row['case_id'])
            origin = str(row['origin'] or 'cash_closer')

        if origin == 'cash_closer':
            self.cash_closer.report_sent(
                {
                    'id': case_id,
                    'sent_reference': f'gmail-message:{msg}',
                    'followup_hours': max(1, min(336, int(data.get('followup_hours') or 48))),
                    'confirm': 'RECORD EXTERNAL SEND',
                }
            )
        return self.get(hid)

    def record_reply_observed(self, data: Dict[str, Any]):
        if data.get('confirm') != 'RECORD GMAIL REPLY OBSERVED':
            raise OutreachBridgeError('reply sync requires confirm="RECORD GMAIL REPLY OBSERVED"')
        hid = int(data.get('id') or 0)
        msg = _text(data.get('reply_message_id'), 300)
        summary = _text(data.get('reply_summary'), 4000)
        outcome = _text(data.get('reply_outcome'), 40).lower()
        if not msg or not summary:
            raise OutreachBridgeError('reply_message_id and reply_summary are required')
        if outcome not in {'positive', 'question', 'neutral', 'decline', 'no_fit'}:
            raise OutreachBridgeError('unsupported reply_outcome')
        with self.lock, closing(self.db()) as c, c:
            row = c.execute('SELECT * FROM outreach_handoffs WHERE id=?', (hid,)).fetchone()
            if not row:
                raise OutreachBridgeError('handoff not found')
            if row['status'] != 'SEND_OBSERVED':
                raise OutreachBridgeError('handoff has no observed send to attach a reply to')
            c.execute(
                "UPDATE outreach_handoffs SET status='REPLY_OBSERVED',reply_message_id=?,reply_outcome=?,reply_summary=?,reply_observed_at=?,updated_at=? WHERE id=?",
                (msg, outcome, summary, utcnow(), utcnow(), hid),
            )
            self._event(c, hid, 'REPLY_OBSERVED', f'{outcome}: {msg}: {summary}')
            case_id = int(row['case_id'])
            origin = str(row['origin'] or 'cash_closer')
        if origin == 'cash_closer':
            self.cash_closer.report_reply(
                {
                    'id': case_id,
                    'reply_reference': f'gmail-message:{msg}',
                    'reply_summary': summary,
                    'reply_outcome': outcome,
                    'confirm': 'RECORD EXTERNAL REPLY',
                }
            )
        return self.get(hid)

    def get(self, handoff_id: int):
        with closing(self.db()) as c:
            row = c.execute('SELECT * FROM outreach_handoffs WHERE id=?', (int(handoff_id),)).fetchone()
            if not row:
                raise OutreachBridgeError('handoff not found')
            approval = self._approval(c, int(handoff_id))
        return self._public(dict(row), approval)

    def _public(self, row: dict, approval: dict | None = None):
        try:
            opp = self.active_cash.get(int(row.get('opportunity_id') or 0))
        except Exception:
            opp = {}
        row['opportunity_name'] = _text(
            row.get('business_name_override') or opp.get('name'),
            240,
        )
        row['offer_id'] = _text(
            row.get('offer_id_override') or opp.get('offer_id'),
            120,
        )
        row['offer_label'] = _text(
            opp.get('offer_label') or row.get('offer_id_override') or opp.get('offer_id'),
            240,
        )
        row['gmail_tool_request'] = {
            'tool': (
                'Gmail.verify_existing_draft'
                if str(row.get('origin') or '') == 'verified_existing_gmail_draft'
                else 'Gmail.create_draft'
            ),
            'to': row['recipient'],
            'subject': row['subject'],
            'body': row['body'],
            'content_type': 'text/markdown',
            'case_id': row['case_id'],
            'opportunity_id': row['opportunity_id'],
            'request_sha256': row['request_sha256'],
        }
        valid = self._approval_valid(row, approval)
        row['send_approval'] = {
            'required': True,
            'valid_for_current_draft': valid,
            'approved_at': approval.get('approved_at') if valid and approval else '',
            'approval_scope': approval.get('approval_scope') if valid and approval else '',
        }
        if valid and row['status'] == 'GMAIL_DRAFT_CREATED':
            row['gmail_send_tool_request'] = {
                'tool': 'Gmail.send_draft',
                'draft_id': row['gmail_draft_id'],
                'request_sha256': row['request_sha256'],
                'approval_scope': 'single_exact_draft',
            }
        else:
            row['gmail_send_tool_request'] = None
        row['cash_truth'] = (
            'NO_SEND_PROVED'
            if row['status'] in {'HANDOFF_READY', 'GMAIL_DRAFT_CREATED'}
            else ('SEND_OBSERVED' if row['status'] == 'SEND_OBSERVED' else 'REPLY_OBSERVED')
        )
        return row

    def snapshot(self):
        with closing(self.db()) as c:
            rows_raw = [dict(x) for x in c.execute('SELECT * FROM outreach_handoffs ORDER BY updated_at DESC,id DESC')]
            approvals = {
                int(x['handoff_id']): dict(x)
                for x in c.execute('SELECT * FROM outreach_send_approvals')
            }
        rows = [self._public(x, approvals.get(int(x['id']))) for x in rows_raw]
        counts = {}
        by_offer = {}
        for row in rows:
            counts[row['status']] = counts.get(row['status'], 0) + 1
            offer_id = row.get('offer_id') or 'unknown'
            bucket = by_offer.setdefault(
                offer_id,
                {
                    'offer_id': offer_id,
                    'offer_label': row.get('offer_label') or offer_id,
                    'handoffs': 0,
                    'drafts': 0,
                    'approved': 0,
                    'sent': 0,
                    'replied': 0,
                },
            )
            bucket['handoffs'] += 1
            if row['status'] in {'GMAIL_DRAFT_CREATED', 'SEND_OBSERVED', 'REPLY_OBSERVED'}:
                bucket['drafts'] += 1
            if row['status'] == 'GMAIL_DRAFT_CREATED' and row['send_approval']['valid_for_current_draft']:
                bucket['approved'] += 1
            if row['status'] in {'SEND_OBSERVED', 'REPLY_OBSERVED'}:
                bucket['sent'] += 1
            if row['status'] == 'REPLY_OBSERVED':
                bucket['replied'] += 1
        return {
            'version': '0.61',
            'handoffs': rows,
            'ready': [x for x in rows if x['status'] == 'HANDOFF_READY'],
            'gmail_drafts': [x for x in rows if x['status'] == 'GMAIL_DRAFT_CREATED'],
            'approved_to_send': [
                x for x in rows
                if x['status'] == 'GMAIL_DRAFT_CREATED' and x['send_approval']['valid_for_current_draft']
            ],
            'sent': [x for x in rows if x['status'] == 'SEND_OBSERVED'],
            'replied': [x for x in rows if x['status'] == 'REPLY_OBSERVED'],
            'by_offer': list(by_offer.values()),
            'summary': {
                'handoffs': len(rows),
                'approved_to_send': sum(
                    x['status'] == 'GMAIL_DRAFT_CREATED' and x['send_approval']['valid_for_current_draft']
                    for x in rows
                ),
                **{k.lower(): v for k, v in counts.items()},
            },
            'truth_boundary': (
                'ULTRON may prepare Gmail drafts automatically, but cold email send authorization '
                'must be explicitly bound to the exact current draft ID and request hash. '
                'Draft, approval, send, reply, and payment are separate observed states.'
            ),
        }
