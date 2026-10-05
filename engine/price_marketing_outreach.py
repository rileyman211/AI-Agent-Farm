from __future__ import annotations

import json
import re
import sqlite3
import threading
import time
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List

from .sqlite_utils import connect
from .state import utcnow


class PriceMarketingOutreachError(ValueError):
    pass


def _text(value: Any, limit: int) -> str:
    return str(value or '').strip()[:limit]


def _safe_business_name(value: str) -> str:
    value = re.sub(r'[^A-Za-z0-9]+', '_', str(value or '').strip()).strip('_')
    return value[:90] or 'Prospect'


def _email(value: str) -> str:
    m = re.search(r'(?i)(?<![\w.+-])([A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,})(?![\w.-])', str(value or ''))
    return (m.group(1) if m else '').lower()


class PriceMarketingOutreachQueue:
    """Host-owned bridge from proofed Price Marketing assets to Gmail-ready draft payloads.

    This queue never sends email. It materializes deterministic draft requests only after:
    - the prospect is already in the Price Marketing CRM,
    - a public professional email and source URL are present,
    - the prospect's A/B/C mission reached host QA PASS,
    - all three business-named PDFs physically exist.

    Asset A + B are attached to the preferred Riley email. Asset C remains internal.
    """

    def __init__(self, path: Path, config_path: Path, revenue, runs_dir: Path, store):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.config_path = Path(config_path)
        self.revenue = revenue
        self.runs_dir = Path(runs_dir)
        self.store = store
        self.lock = threading.RLock()
        self.stop_event = threading.Event()
        self.thread: threading.Thread | None = None
        self.missions_provider = None
        self.interval_seconds = 15.0
        self.config = json.loads(self.config_path.read_text(encoding='utf-8'))
        self.snapshot_path = self.path.parent / 'price_marketing_online_outreach_queue.json'
        with closing(self.db()) as c, c:
            c.executescript(
                """
                CREATE TABLE IF NOT EXISTS price_marketing_outreach(
                  id INTEGER PRIMARY KEY AUTOINCREMENT,
                  prospect_id TEXT NOT NULL UNIQUE,
                  mission_id TEXT NOT NULL,
                  business_name TEXT NOT NULL,
                  recipient TEXT NOT NULL,
                  recipient_source_url TEXT NOT NULL,
                  subject TEXT NOT NULL,
                  body TEXT NOT NULL,
                  asset_a_path TEXT NOT NULL,
                  asset_b_path TEXT NOT NULL,
                  asset_c_path TEXT NOT NULL,
                  status TEXT NOT NULL,
                  follow_up_number INTEGER NOT NULL DEFAULT 0,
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
                CREATE TABLE IF NOT EXISTS price_marketing_outreach_events(
                  id INTEGER PRIMARY KEY AUTOINCREMENT,
                  outreach_id INTEGER NOT NULL,
                  event TEXT NOT NULL,
                  detail TEXT NOT NULL DEFAULT '',
                  created_at TEXT NOT NULL
                );
                """
            )

    def start(self, missions_provider, *, interval_seconds: float = 15.0):
        """Start a lightweight local reconciler.

        This creates/refreshes Gmail-ready payloads automatically after proofed missions reach
        REVIEW/READY_TO_VISIT. It never sends email and does not call external connectors.
        """
        self.missions_provider = missions_provider
        self.interval_seconds = max(3.0, min(float(interval_seconds or 15.0), 300.0))
        if self.thread and self.thread.is_alive():
            return
        self.stop_event.clear()
        self.thread = threading.Thread(target=self._run_loop, name='price-marketing-outreach', daemon=True)
        self.thread.start()

    def stop(self):
        self.stop_event.set()
        if self.thread and self.thread.is_alive():
            self.thread.join(timeout=2)

    def _run_loop(self):
        while not self.stop_event.is_set():
            try:
                missions = list(self.missions_provider() or []) if self.missions_provider else []
                # Revenue reconciliation moves completed prospect jobs into REVIEW/READY stages.
                self.revenue.snapshot(missions)
                self.reconcile(missions)
            except Exception as exc:
                try:
                    self.store.event('PRICE_OUTREACH', f'background reconcile error: {exc}')
                except Exception:
                    pass
            self.stop_event.wait(self.interval_seconds)

    def db(self):
        c = connect(self.path)
        c.row_factory = sqlite3.Row
        return c

    def _event(self, c, outreach_id: int, event: str, detail: str = ''):
        c.execute(
            'INSERT INTO price_marketing_outreach_events(outreach_id,event,detail,created_at) VALUES(?,?,?,?)',
            (int(outreach_id), _text(event, 80), _text(detail, 4000), utcnow()),
        )

    def _asset_paths(self, prospect: Dict[str, Any]) -> Dict[str, Path]:
        mission_id = _text(prospect.get('mission_id'), 200)
        if not mission_id:
            return {}
        out = self.runs_dir / mission_id / 'workspace' / 'output'
        business = _safe_business_name(prospect.get('business_name') or '')
        candidates = {
            'a': [
                out / f'{business}_Asset_A_Sales_Growth_Plan.pdf',
                out / 'asset_a_service_sheet.pdf',
            ],
            'b': [
                out / f'{business}_Asset_B_Customer_Media.pdf',
                out / 'asset_b_media_concept.pdf',
            ],
            'c': [
                out / f'{business}_Asset_C_Personalized_Pitch.pdf',
                out / 'asset_c_personalized_pitch.pdf',
            ],
        }
        resolved = {}
        for key, rows in candidates.items():
            match = next((p for p in rows if p.is_file() and p.stat().st_size > 500), None)
            if match:
                resolved[key] = match
        return resolved

    def _body(self, business_name: str) -> str:
        template = (
            ((self.config.get('outreach') or {}).get('email_template') or {}).get('body')
            or "Hey, this is Riley with Price Marketing. I put together a couple marketing pieces for {business_name} and wanted to share them with you.\n\nI've attached them here so you can take a look. If you like the direction, reply here and we can talk about putting something together for your business.\n\nWebsite: https://rileyfinnprice.wixsite.com/price-marketing\n\nSave my contact: https://hihello.com/p/f3ef5729-fc83-4418-b4cf-d8431e12e6b0\n\nRiley Price\nPrice Marketing\n727-337-8964"
        )
        # Keep the approved base template deterministic. The optional observation is omitted by
        # the host unless a later reviewed drafting layer intentionally supplies one.
        template = str(template).replace('{optional_one_sentence_specific_observation}', '').replace('{business_name}', business_name)
        template = re.sub(r'\n{3,}', '\n\n', template).strip()
        return template

    def _subject(self, business_name: str) -> str:
        pattern = (((self.config.get('outreach') or {}).get('email_template') or {}).get('subject_pattern') or 'A couple ideas for {business_name}')
        return _text(str(pattern).replace('{business_name}', business_name), 240)

    def prepare_for_prospect(self, prospect: Dict[str, Any], mission: Dict[str, Any]) -> Dict[str, Any] | None:
        pid = _text(prospect.get('id'), 200)
        business = _text(prospect.get('business_name'), 240)
        recipient = _email(prospect.get('public_email') or prospect.get('contact_email') or '')
        source_url = _text(prospect.get('public_email_source_url'), 2000)
        if not pid or not business or not recipient or not source_url:
            return None
        if str(prospect.get('crm_stage') or '') in {'CONTACTED', 'INTERESTED', 'FOLLOW_UP', 'CLIENT', 'NOT_A_FIT'}:
            return None
        host_quality = mission.get('host_quality') or {}
        if str(host_quality.get('decision') or '').upper() != 'PASS':
            return None
        paths = self._asset_paths(prospect)
        if set(paths) != {'a', 'b', 'c'}:
            return None

        subject = self._subject(business)
        body = self._body(business)
        now = utcnow()

        with self.lock, closing(self.db()) as c, c:
            row = c.execute('SELECT * FROM price_marketing_outreach WHERE prospect_id=?', (pid,)).fetchone()
            if row and row['status'] in {'GMAIL_DRAFT_CREATED', 'SEND_OBSERVED', 'REPLY_OBSERVED', 'DECLINED', 'SUPPRESSED'}:
                return self._public(dict(row))
            values = (
                _text(prospect.get('mission_id'), 200), business, recipient, source_url, subject, body,
                str(paths['a']), str(paths['b']), str(paths['c']), now, pid,
            )
            if row:
                c.execute(
                    """UPDATE price_marketing_outreach
                       SET mission_id=?,business_name=?,recipient=?,recipient_source_url=?,subject=?,body=?,
                           asset_a_path=?,asset_b_path=?,asset_c_path=?,status='DRAFT_READY',updated_at=?
                       WHERE prospect_id=?""",
                    values,
                )
                outreach_id = int(row['id'])
                self._event(c, outreach_id, 'DRAFT_REFRESHED', 'Proofed A/B/C assets and public contact revalidated.')
            else:
                cur = c.execute(
                    """INSERT INTO price_marketing_outreach(
                         prospect_id,mission_id,business_name,recipient,recipient_source_url,subject,body,
                         asset_a_path,asset_b_path,asset_c_path,status,created_at,updated_at
                       ) VALUES(?,?,?,?,?,?,?,?,?,?,'DRAFT_READY',?,?)""",
                    (pid, *values[:-2], now, now),
                )
                outreach_id = int(cur.lastrowid)
                self._event(c, outreach_id, 'DRAFT_READY', 'Proofed A/B/C assets exist; Asset A+B selected for Gmail draft.')

        self.store.event(
            'PRICE_OUTREACH',
            f'{business}: Gmail-ready draft payload prepared from proofed Asset A+B',
            prospect_id=pid,
            mission_id=prospect.get('mission_id'),
        )
        row = self.get(outreach_id)
        self._write_snapshot()
        return row

    def reconcile(self, missions: List[Dict[str, Any]] | None = None):
        mission_map = {str(x.get('id') or ''): x for x in (missions or [])}
        prepared = 0
        for prospect in self.revenue.list():
            if str(prospect.get('crm_stage') or '') not in {'REVIEW', 'READY_TO_VISIT'}:
                continue
            mid = str(prospect.get('mission_id') or '')
            mission = mission_map.get(mid)
            if not mission:
                continue
            try:
                if self.prepare_for_prospect(prospect, mission):
                    prepared += 1
            except Exception as exc:
                self.store.event(
                    'PRICE_OUTREACH',
                    f"{prospect.get('business_name')}: outreach queue prep failed: {exc}",
                    prospect_id=prospect.get('id'),
                    mission_id=mid,
                )
        self._write_snapshot()
        return {'prepared_or_existing': prepared}

    def get(self, outreach_id: int):
        with closing(self.db()) as c:
            row = c.execute('SELECT * FROM price_marketing_outreach WHERE id=?', (int(outreach_id),)).fetchone()
        if not row:
            raise PriceMarketingOutreachError('outreach row not found')
        return self._public(dict(row))

    def record_draft_created(self, data: Dict[str, Any]):
        if data.get('confirm') != 'RECORD PRICE MARKETING GMAIL DRAFT CREATED':
            raise PriceMarketingOutreachError('draft recording requires exact confirmation')
        oid = int(data.get('id') or 0)
        draft = _text(data.get('draft_id'), 300)
        msg = _text(data.get('message_id'), 300)
        thread = _text(data.get('thread_id'), 300)
        if not draft or not msg or not thread:
            raise PriceMarketingOutreachError('draft_id, message_id, and thread_id are required')
        with self.lock, closing(self.db()) as c, c:
            row = c.execute('SELECT * FROM price_marketing_outreach WHERE id=?', (oid,)).fetchone()
            if not row:
                raise PriceMarketingOutreachError('outreach row not found')
            if row['status'] not in {'DRAFT_READY', 'GMAIL_DRAFT_CREATED'}:
                raise PriceMarketingOutreachError('outreach row is not awaiting Gmail draft creation')
            c.execute(
                """UPDATE price_marketing_outreach
                   SET status='GMAIL_DRAFT_CREATED',gmail_draft_id=?,gmail_message_id=?,gmail_thread_id=?,gmail_web_url=?,updated_at=?
                   WHERE id=?""",
                (draft, msg, thread, _text(data.get('web_url'), 2000), utcnow(), oid),
            )
            self._event(c, oid, 'GMAIL_DRAFT_CREATED', f'draft={draft}; message={msg}; thread={thread}')
        self._write_snapshot()
        return self.get(oid)

    def record_send_observed(self, data: Dict[str, Any]):
        if data.get('confirm') != 'RECORD PRICE MARKETING GMAIL SEND OBSERVED':
            raise PriceMarketingOutreachError('send recording requires exact confirmation')
        oid = int(data.get('id') or 0)
        msg = _text(data.get('sent_message_id'), 300)
        thread = _text(data.get('sent_thread_id'), 300)
        if not msg or not thread:
            raise PriceMarketingOutreachError('sent_message_id and sent_thread_id are required')
        with self.lock, closing(self.db()) as c, c:
            row = c.execute('SELECT * FROM price_marketing_outreach WHERE id=?', (oid,)).fetchone()
            if not row:
                raise PriceMarketingOutreachError('outreach row not found')
            if row['status'] not in {'DRAFT_READY', 'GMAIL_DRAFT_CREATED'}:
                raise PriceMarketingOutreachError('outreach row is not awaiting a send observation')
            c.execute(
                "UPDATE price_marketing_outreach SET status='SEND_OBSERVED',sent_message_id=?,sent_thread_id=?,updated_at=? WHERE id=?",
                (msg, thread, utcnow(), oid),
            )
            self._event(c, oid, 'SEND_OBSERVED', f'message={msg}; thread={thread}')
            prospect_id = row['prospect_id']
        follow_up = datetime.now(timezone.utc) + timedelta(days=3)
        self.revenue.set_stage(prospect_id, 'CONTACTED', note='Observed Gmail send from Price Marketing online outreach queue.')
        self.revenue.set_follow_up(prospect_id, follow_up.isoformat(), note='First online follow-up due 3 days after observed send.')
        self._write_snapshot()
        return self.get(oid)

    def _public(self, row: Dict[str, Any]):
        row['attachment_paths'] = [row.get('asset_a_path'), row.get('asset_b_path')]
        row['internal_asset_c_path'] = row.get('asset_c_path')
        row['gmail_tool_request'] = {
            'operation': 'create_draft',
            'to': row.get('recipient'),
            'subject': row.get('subject'),
            'body': row.get('body'),
            'attachment_paths': row['attachment_paths'],
            'sender_account': (self.config.get('sender') or {}).get('account') or 'rileyfinprice@gmail.com',
            'outreach_id': row.get('id'),
            'prospect_id': row.get('prospect_id'),
        }
        row['truth_boundary'] = (
            'DRAFT_READY and GMAIL_DRAFT_CREATED are not sends. SEND_OBSERVED is not a reply or sale. '
            'Asset C is internal and is not part of the default cold email.'
        )
        return row

    def snapshot(self):
        with closing(self.db()) as c:
            rows = [self._public(dict(x)) for x in c.execute(
                'SELECT * FROM price_marketing_outreach ORDER BY updated_at DESC,id DESC'
            )]
            events = [dict(x) for x in c.execute(
                'SELECT * FROM price_marketing_outreach_events ORDER BY id DESC LIMIT 100'
            )]
        counts: Dict[str, int] = {}
        for row in rows:
            counts[row['status']] = counts.get(row['status'], 0) + 1
        return {
            'version': 1,
            'sender_account': (self.config.get('sender') or {}).get('account') or 'rileyfinprice@gmail.com',
            'rows': rows,
            'draft_ready': [x for x in rows if x['status'] == 'DRAFT_READY'],
            'gmail_drafts': [x for x in rows if x['status'] == 'GMAIL_DRAFT_CREATED'],
            'sent': [x for x in rows if x['status'] == 'SEND_OBSERVED'],
            'summary': {'total': len(rows), **{k.lower(): v for k, v in counts.items()}},
            'events': events,
            'background_reconciler_active': bool(self.thread and self.thread.is_alive()),
            'truth_boundary': 'Queue preparation is automatic; Gmail sending remains operator-approved and externally observed.',
        }

    def _write_snapshot(self):
        payload = self.snapshot()
        tmp = self.snapshot_path.with_suffix('.json.tmp')
        tmp.write_text(json.dumps(payload, indent=2), encoding='utf-8')
        tmp.replace(self.snapshot_path)
