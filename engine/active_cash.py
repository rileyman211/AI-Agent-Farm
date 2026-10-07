"""ULTRON non-Price-Marketing Active Cash Engine.

Host-owned ledger and ranking logic for fast-turn online service opportunities.
It never sends outreach, charges a customer, or treats a quote/invoice as collected cash.
"""
from __future__ import annotations

import json
import os
import sqlite3
import threading
import time
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

from .sqlite_utils import connect


class ActiveCashError(ValueError):
    pass


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


OPEN_STATES = {
    'IDENTIFIED', 'PREPARING_LOCAL', 'DRAFT_READY', 'OUTREACH_REPORTED', 'REPLIED_REPORTED',
    'PAYMENT_REQUESTED_REPORTED', 'PAID_RECORDED', 'FULFILLMENT_RUNNING',
}
HOLD_STATES = {'HOLD_INPUT'}
FINAL_STATES = {'FULFILLED_RECORDED', 'LOST'}
ALL_STATES = OPEN_STATES | HOLD_STATES | FINAL_STATES

WARMTH = {'cold': 10, 'warm': 24, 'inbound': 36, 'existing': 44}
STATUS_SCORE = {
    'IDENTIFIED': 0,
    'PREPARING_LOCAL': 4,
    'DRAFT_READY': 6,
    'OUTREACH_REPORTED': 10,
    'REPLIED_REPORTED': 22,
    'PAYMENT_REQUESTED_REPORTED': 30,
    'PAID_RECORDED': 90,
    'FULFILLMENT_RUNNING': 80,
    'FULFILLED_RECORDED': -50,
    'HOLD_INPUT': -80,
    'LOST': -100,
}


class ActiveCashEngine:
    def __init__(self, db_path: Path, config_path: Path):
        self.path = Path(db_path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.config_path = Path(config_path)
        self.lock = threading.RLock()
        self.config = self._load_config()
        with closing(self.db()) as c, c:
            c.execute('''CREATE TABLE IF NOT EXISTS active_cash_opportunities(
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                offer_id TEXT NOT NULL,
                channel TEXT NOT NULL,
                source_url TEXT NOT NULL DEFAULT '',
                contact_reference TEXT NOT NULL DEFAULT '',
                warmth TEXT NOT NULL,
                status TEXT NOT NULL,
                expected_value REAL NOT NULL DEFAULT 0,
                payment_amount REAL NOT NULL DEFAULT 0,
                payment_reference TEXT NOT NULL DEFAULT '',
                note TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )''')
            c.execute('''CREATE TABLE IF NOT EXISTS active_cash_events(
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                opportunity_id INTEGER,
                event TEXT NOT NULL,
                data TEXT NOT NULL,
                created_at TEXT NOT NULL
            )''')

    def db(self):
        c = connect(self.path)
        c.row_factory = sqlite3.Row
        return c

    @staticmethod
    def _validate_config_payload(raw):
        if not isinstance(raw, dict):
            raise ActiveCashError('active cash offer registry must be a JSON object')
        offers = raw.get('offers') or []
        if not offers:
            raise ActiveCashError('active cash offer registry is empty')
        seen = set()
        for offer in offers:
            if not isinstance(offer, dict):
                raise ActiveCashError('active cash offers must be JSON objects')
            oid = str(offer.get('id') or '').strip()
            if not oid or oid in seen:
                raise ActiveCashError('active cash offer ids must be unique')
            seen.add(oid)
        return raw

    def _last_good_path(self):
        return self.config_path.with_name(self.config_path.stem + '.last_good.json')

    @staticmethod
    def _atomic_write_text(path: Path, text: str):
        path = Path(path)
        tmp = path.with_name(f'.{path.name}.{os.getpid()}.{threading.get_ident()}.tmp')
        tmp.write_text(text, encoding='utf-8')
        os.replace(tmp, path)

    def _load_json_file(self, path: Path):
        text = Path(path).read_text(encoding='utf-8-sig')
        return self._validate_config_payload(json.loads(text))

    def _load_config(self):
        # Config files can be updated while the unattended runtime is starting.
        # A half-written JSON file must never take down the whole farm.
        last_error = None
        for attempt in range(8):
            try:
                raw = self._load_json_file(self.config_path)
                try:
                    self._atomic_write_text(
                        self._last_good_path(),
                        json.dumps(raw, ensure_ascii=False, indent=2) + '\n',
                    )
                except Exception:
                    pass
                return raw
            except (OSError, json.JSONDecodeError, ActiveCashError) as exc:
                last_error = exc
                time.sleep(0.05 * (attempt + 1))

        backup = self._last_good_path()
        if backup.is_file():
            try:
                raw = self._load_json_file(backup)
                # Restore the primary registry atomically so the next restart is clean.
                try:
                    self._atomic_write_text(
                        self.config_path,
                        json.dumps(raw, ensure_ascii=False, indent=2) + '\n',
                    )
                except Exception:
                    pass
                return raw
            except (OSError, json.JSONDecodeError, ActiveCashError) as exc:
                last_error = exc

        raise ActiveCashError(
            f'active cash offer registry could not be loaded safely: {last_error}'
        )

    def _offer_map(self):
        return {x['id']: dict(x) for x in self.config.get('offers', [])}

    @staticmethod
    def _url(value: str) -> str:
        value = str(value or '').strip()
        if not value:
            return ''
        u = urlparse(value)
        if u.scheme not in {'http', 'https'} or not u.netloc:
            raise ActiveCashError('source_url must be an http(s) URL')
        return value[:1000]

    def create(self, data: dict):
        if not isinstance(data, dict):
            raise ActiveCashError('invalid opportunity payload')
        offers = self._offer_map()
        offer_id = str(data.get('offer_id') or '').strip()
        if offer_id not in offers:
            raise ActiveCashError('unknown active cash offer')
        name = str(data.get('name') or '').strip()
        if not name or len(name) > 240:
            raise ActiveCashError('name is required (max 240 characters)')
        channel = str(data.get('channel') or 'direct').strip().lower()
        if channel not in {'direct', 'email', 'dm', 'marketplace', 'referral', 'existing_client'}:
            raise ActiveCashError('unsupported channel')
        warmth = str(data.get('warmth') or 'cold').strip().lower()
        if warmth not in WARMTH:
            raise ActiveCashError('warmth must be cold, warm, inbound, or existing')
        expected = float(data.get('expected_value') or 0)
        if expected < 0 or expected > 100000:
            raise ActiveCashError('expected_value is out of range')
        note = str(data.get('note') or '').strip()
        contact = str(data.get('contact_reference') or '').strip()
        if len(note) > 4000 or len(contact) > 1000:
            raise ActiveCashError('note/contact_reference is too long')
        source_url = self._url(data.get('source_url') or '')
        if source_url:
            host = (urlparse(source_url).hostname or '').lower()
            blocked_hosts = {'upwork.com', 'www.upwork.com', 'fiverr.com', 'www.fiverr.com', 'etsy.com', 'www.etsy.com'}
            if host in blocked_hosts or any(host.endswith('.' + x) for x in {'upwork.com','fiverr.com','etsy.com'}):
                raise ActiveCashError(f'blocked paid marketplace source host: {host}')
        if channel == 'marketplace':
            raise ActiveCashError('marketplace opportunities are disabled in zero-upfront cash mode')
        now = _now()
        row = {
            'name': name, 'offer_id': offer_id, 'channel': channel,
            'source_url': source_url,
            'contact_reference': contact, 'warmth': warmth,
            'status': 'IDENTIFIED', 'expected_value': expected,
            'payment_amount': 0.0, 'payment_reference': '', 'note': note,
            'created_at': now, 'updated_at': now,
        }
        with self.lock, closing(self.db()) as c, c:
            cur = c.execute('''INSERT INTO active_cash_opportunities
                (name,offer_id,channel,source_url,contact_reference,warmth,status,expected_value,payment_amount,payment_reference,note,created_at,updated_at)
                VALUES(:name,:offer_id,:channel,:source_url,:contact_reference,:warmth,:status,:expected_value,:payment_amount,:payment_reference,:note,:created_at,:updated_at)''', row)
            oid = int(cur.lastrowid)
            c.execute('INSERT INTO active_cash_events(opportunity_id,event,data,created_at) VALUES(?,?,?,?)',
                      (oid, 'CREATED', json.dumps({'offer_id': offer_id, 'expected_value': expected}), now))
        return self.get(oid)


    def ensure_seed(self, data: dict):
        """Idempotently add one operator-approved local opportunity seed."""
        if not isinstance(data, dict):
            raise ActiveCashError('invalid seed payload')
        name = str(data.get('name') or '').strip()
        offer_id = str(data.get('offer_id') or '').strip()
        channel = str(data.get('channel') or 'direct').strip().lower()
        contact = str(data.get('contact_reference') or '').strip()
        if not name or not offer_id:
            raise ActiveCashError('seed requires name and offer_id')
        with closing(self.db()) as c:
            row = c.execute(
                '''SELECT id FROM active_cash_opportunities
                   WHERE name=? AND offer_id=? AND channel=? AND contact_reference=?
                   ORDER BY id ASC LIMIT 1''',
                (name, offer_id, channel, contact),
            ).fetchone()
        if row:
            return self.get(int(row['id']))
        return self.create(data)

    def seed_from_file(self, path: Path):
        """Load a local launch queue without creating duplicates or sending anything."""
        path = Path(path)
        if not path.is_file():
            return {'seeded': 0, 'existing': 0, 'items': []}
        raw = json.loads(path.read_text(encoding='utf-8'))
        seeds = raw.get('opportunities') or []
        if not isinstance(seeds, list):
            raise ActiveCashError('launch queue opportunities must be a list')
        items = []
        seeded = 0
        existing = 0
        for seed in seeds:
            if not isinstance(seed, dict):
                continue
            name = str(seed.get('name') or '').strip()
            offer_id = str(seed.get('offer_id') or '').strip()
            channel = str(seed.get('channel') or 'direct').strip().lower()
            contact = str(seed.get('contact_reference') or '').strip()
            with closing(self.db()) as c:
                found = c.execute(
                    '''SELECT id FROM active_cash_opportunities
                       WHERE name=? AND offer_id=? AND channel=? AND contact_reference=?
                       ORDER BY id ASC LIMIT 1''',
                    (name, offer_id, channel, contact),
                ).fetchone()
            item = self.ensure_seed(seed)
            send_ref = str(seed.get('observed_send_reference') or '').strip()
            if send_ref and item.get('status') in {'IDENTIFIED','PREPARING_LOCAL','DRAFT_READY'}:
                item = self.update_status({
                    'id': int(item['id']),
                    'status': 'OUTREACH_REPORTED',
                    'external_reference': send_ref,
                    'confirm': 'RECORD EXTERNAL SEND',
                    'note': str(seed.get('note') or 'External outreach send was observed and recorded.'),
                })
            items.append(item)
            if found:
                existing += 1
            else:
                seeded += 1
        return {'seeded': seeded, 'existing': existing, 'items': items}

    def update_status(self, data: dict):
        if not isinstance(data, dict):
            raise ActiveCashError('invalid status payload')
        oid = int(data.get('id') or 0)
        status = str(data.get('status') or '').strip().upper()
        if status not in ALL_STATES:
            raise ActiveCashError('unknown active cash status')
        with self.lock, closing(self.db()) as c, c:
            row = c.execute('SELECT * FROM active_cash_opportunities WHERE id=?', (oid,)).fetchone()
            if not row:
                raise ActiveCashError('opportunity not found')
            payment_amount = float(row['payment_amount'] or 0)
            payment_reference = str(row['payment_reference'] or '')
            external_reference = str(data.get('external_reference') or '').strip()
            if status == 'OUTREACH_REPORTED':
                if data.get('confirm') != 'RECORD EXTERNAL SEND' or not external_reference:
                    raise ActiveCashError('outreach recording requires confirm="RECORD EXTERNAL SEND" and a non-secret external_reference')
                if len(external_reference) > 1000:
                    raise ActiveCashError('external_reference is too long')
            if status == 'REPLIED_REPORTED':
                if data.get('confirm') != 'RECORD EXTERNAL REPLY' or not external_reference:
                    raise ActiveCashError('reply recording requires confirm="RECORD EXTERNAL REPLY" and a non-secret external_reference')
                if len(external_reference) > 1000:
                    raise ActiveCashError('external_reference is too long')
            if status == 'PAYMENT_REQUESTED_REPORTED':
                if data.get('confirm') != 'RECORD EXTERNAL PAYMENT REQUEST' or not external_reference:
                    raise ActiveCashError('payment-request recording requires confirm="RECORD EXTERNAL PAYMENT REQUEST" and a non-secret external_reference')
                if len(external_reference) > 1000:
                    raise ActiveCashError('external_reference is too long')
            if status == 'PAID_RECORDED':
                if data.get('confirm') != 'RECORD VERIFIED PAYMENT':
                    raise ActiveCashError('payment recording requires confirm="RECORD VERIFIED PAYMENT"')
                payment_amount = float(data.get('payment_amount') or 0)
                payment_reference = str(data.get('payment_reference') or '').strip()
                if payment_amount <= 0 or payment_amount > 100000:
                    raise ActiveCashError('positive payment_amount is required')
                if not payment_reference or len(payment_reference) > 1000:
                    raise ActiveCashError('non-secret payment_reference is required')
            note = str(data.get('note') or '').strip()
            if len(note) > 4000:
                raise ActiveCashError('note is too long')
            now = _now()
            c.execute('''UPDATE active_cash_opportunities SET status=?,payment_amount=?,payment_reference=?,note=?,updated_at=? WHERE id=?''',
                      (status, payment_amount, payment_reference, note or row['note'], now, oid))
            c.execute('INSERT INTO active_cash_events(opportunity_id,event,data,created_at) VALUES(?,?,?,?)',
                      (oid, status, json.dumps({'payment_amount': payment_amount if status == 'PAID_RECORDED' else None,
                                               'payment_reference': payment_reference if status == 'PAID_RECORDED' else None,
                                               'external_reference': external_reference if status in {'OUTREACH_REPORTED','REPLIED_REPORTED','PAYMENT_REQUESTED_REPORTED'} else None,
                                               'note': note}), now))
        return self.get(oid)

    def get(self, opportunity_id: int):
        with closing(self.db()) as c:
            row = c.execute('SELECT * FROM active_cash_opportunities WHERE id=?', (int(opportunity_id),)).fetchone()
        if not row:
            raise ActiveCashError('opportunity not found')
        return self._public(dict(row))

    def _source_blocked(self, row: dict) -> bool:
        value = str(row.get('source_url') or '').strip()
        if not value:
            return False
        try:
            host = (urlparse(value).hostname or '').lower().strip('.')
        except Exception:
            return False
        if not host:
            return False
        blocked = {
            str(x or '').lower().strip().strip('.')
            for x in (self.config.get('blocked_source_hosts') or [])
            if str(x or '').strip()
        }
        return any(host == item or host.endswith('.' + item) for item in blocked)

    def _score(self, row: dict, offer: dict) -> int:
        if not bool(offer.get('enabled', True)):
            return -1000
        if row.get('status') in FINAL_STATES or self._source_blocked(row):
            return -1000
        score = int(offer.get('cash_priority', 0) or 0)
        score += WARMTH.get(str(row.get('warmth') or '').lower(), 0)
        score += STATUS_SCORE.get(str(row.get('status') or '').upper(), 0)
        score += min(25, int(float(row.get('expected_value') or 0) / 20))
        score += int(offer.get('speed_score', 0) or 0)
        if offer.get('price_marketing_acquisition'):
            score -= 100
        return score

    def _public(self, row: dict):
        offer = self._offer_map().get(row['offer_id'], {'label': row['offer_id'], 'enabled': False})
        row['score'] = self._score(row, offer)
        row['offer_enabled'] = bool(offer.get('enabled', True))
        row['source_policy_allowed'] = not self._source_blocked(row)
        row['offer_label'] = offer.get('label', row['offer_id'])
        row['workflow_pack_id'] = offer.get('workflow_pack_id')
        row['checkout_url'] = str(offer.get('checkout_url') or '')
        row['checkout_provider'] = str(offer.get('checkout_provider') or '')
        row['payment_amount'] = float(row.get('payment_amount') or 0)
        row['expected_value'] = float(row.get('expected_value') or 0)
        row['cash_truth'] = 'OPERATOR_REPORTED_PAYMENT' if row['payment_amount'] > 0 else 'NO_PAYMENT_RECORDED'
        return row

    def snapshot(self):
        offers = [dict(x) for x in self.config.get('offers', [])]
        offer_map = {x['id']: x for x in offers}
        with closing(self.db()) as c:
            rows = [dict(x) for x in c.execute('SELECT * FROM active_cash_opportunities ORDER BY updated_at DESC,id DESC')]
        items = [self._public(x) for x in rows]
        actionable = [
            x for x in items
            if x['status'] not in FINAL_STATES
            and x['status'] not in HOLD_STATES
            and x.get('offer_enabled')
            and x.get('source_policy_allowed', True)
        ]
        history = [x for x in items if x not in actionable]
        ranked = sorted((x for x in actionable if x['status'] in OPEN_STATES), key=lambda x: (-x['score'], x['id']))
        paid = sum(float(x.get('payment_amount') or 0) for x in items if x.get('payment_amount'))
        non_pm_offers = [x for x in offers if bool(x.get('enabled', True)) and not x.get('price_marketing_acquisition')]
        actions = []
        for item in ranked[:5]:
            actions.append({
                'kind': 'OPPORTUNITY', 'opportunity_id': item['id'], 'score': item['score'],
                'title': item['name'], 'offer_id': item['offer_id'], 'workflow_pack_id': item.get('workflow_pack_id'),
                'action': self._next_action(item),
            })
        if not actions:
            for offer in sorted(non_pm_offers, key=lambda x: (-int(x.get('cash_priority', 0) or 0), x['id']))[:3]:
                actions.append({
                    'kind': 'COLD_START', 'offer_id': offer['id'], 'workflow_pack_id': offer.get('workflow_pack_id'),
                    'score': int(offer.get('cash_priority', 0) or 0) + int(offer.get('speed_score', 0) or 0),
                    'title': offer['label'], 'action': offer.get('cold_start_action') or 'Prepare a buyer-ready offer and prospect list.',
                })
        return {
            'version': '0.50',
            'mode': 'NON_PRICE_ACTIVE_CASH_FIRST',
            'offers': offers,
            'opportunities': actionable,
            'history': history,
            'ranked_open': ranked,
            'recommended_actions': actions,
            'summary': {
                'open_opportunities': len(ranked),
                'payment_reported_total': round(paid, 2),
                'paid_or_fulfillment': sum(x['status'] in {'PAID_RECORDED', 'FULFILLMENT_RUNNING'} for x in items),
                'non_price_offers_enabled': sum(bool(x.get('enabled', True)) and not x.get('price_marketing_acquisition') for x in offers),
            },
            'truth_boundary': 'This ledger prioritizes work and stores explicit operator reports. It never sends outreach, charges buyers, or treats quotes/invoices as collected cash. Payment entries require an exact operator confirmation and a non-secret external reference.',
        }

    @staticmethod
    def _next_action(item: dict) -> str:
        status = item.get('status')
        if status == 'IDENTIFIED': return 'Run the matching workflow pack and prepare a personalized buyer-ready draft.'
        if status == 'PREPARING_LOCAL': return 'Local buyer-specific package is queued/running; wait for QA and the human review gate.'
        if status == 'DRAFT_READY': return 'Review the draft. For email opportunities, prepare the Gmail connector handoff; a created draft still does not prove a send.'
        if status == 'OUTREACH_REPORTED': return 'Wait for/review the reply; do not fabricate engagement.'
        if status == 'REPLIED_REPORTED': return 'Resolve scope and prepare a real payment request or checkout link.'
        if status == 'PAYMENT_REQUESTED_REPORTED': return 'Check the real payment channel; record payment only after it is observed.'
        if status == 'PAID_RECORDED': return 'Start fulfillment immediately and move the opportunity to FULFILLMENT_RUNNING.'
        if status == 'FULFILLMENT_RUNNING': return 'Finish QA, deliver through an approved channel, then record fulfillment.'
        return 'Review the opportunity.'