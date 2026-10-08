from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
from contextlib import closing
from pathlib import Path
from typing import Any, Dict

from .direct_sales import DirectSaleError
from .outreach_bridge import OutreachBridgeError
from .sqlite_utils import connect
from .state import utcnow


class PriceMarketingReconciliationError(ValueError):
    pass


def _text(value: Any, limit: int = 1000) -> str:
    return str(value or '').strip()[:limit]


def _sha(value: Any) -> str:
    raw = json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False)
    return hashlib.sha256(raw.encode('utf-8')).hexdigest()


class PriceMarketingReconciliation:
    """Durable truth-first reconciliation for Gmail outcomes and verified Stripe sales."""

    def __init__(self, path: Path, outreach_bridge, direct_sales):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.outreach_bridge = outreach_bridge
        self.direct_sales = direct_sales
        self.lock = threading.RLock()
        with closing(self.db()) as c, c:
            c.executescript(
                """
                CREATE TABLE IF NOT EXISTS price_marketing_reconciliation_events(
                  id INTEGER PRIMARY KEY AUTOINCREMENT,
                  kind TEXT NOT NULL,
                  provider TEXT NOT NULL,
                  external_key TEXT NOT NULL,
                  handoff_id INTEGER NOT NULL DEFAULT 0,
                  status TEXT NOT NULL,
                  payload_sha256 TEXT NOT NULL,
                  detail_json TEXT NOT NULL DEFAULT '{}',
                  created_at TEXT NOT NULL,
                  UNIQUE(kind, provider, external_key)
                );
                CREATE INDEX IF NOT EXISTS idx_pm_reconcile_status
                  ON price_marketing_reconciliation_events(status, created_at, id);
                """
            )

    def db(self):
        c = connect(self.path)
        c.row_factory = sqlite3.Row
        return c

    def _existing(self, kind: str, provider: str, external_key: str):
        with closing(self.db()) as c:
            row = c.execute(
                "SELECT * FROM price_marketing_reconciliation_events WHERE kind=? AND provider=? AND external_key=?",
                (kind, provider, external_key),
            ).fetchone()
        return dict(row) if row else None

    def _idempotent_or_conflict(self, existing: dict | None, payload: dict, label: str):
        if not existing:
            return None
        if _text(existing.get('payload_sha256'), 128) != _sha(payload):
            raise PriceMarketingReconciliationError(f'{label} is already bound to different reconciliation evidence')
        return self._public_event(existing)

    def _record(self, *, kind: str, provider: str, external_key: str, handoff_id: int, status: str, payload: dict, detail: dict):
        now = utcnow()
        with self.lock, closing(self.db()) as c, c:
            c.execute(
                """INSERT OR IGNORE INTO price_marketing_reconciliation_events(
                     kind,provider,external_key,handoff_id,status,payload_sha256,detail_json,created_at
                   ) VALUES(?,?,?,?,?,?,?,?)""",
                (
                    kind, provider, external_key, int(handoff_id or 0), status,
                    _sha(payload), json.dumps(detail, sort_keys=True), now,
                ),
            )
            row = c.execute(
                "SELECT * FROM price_marketing_reconciliation_events WHERE kind=? AND provider=? AND external_key=?",
                (kind, provider, external_key),
            ).fetchone()
        return self._public_event(dict(row))

    def _public_event(self, row: dict):
        out = dict(row)
        try:
            out['detail'] = json.loads(out.pop('detail_json', '{}') or '{}')
        except Exception:
            out['detail'] = {}
            out.pop('detail_json', None)
        return out

    def record_gmail_send(self, data: Dict[str, Any]):
        if data.get('confirm') != 'RECONCILE GMAIL SEND OBSERVED':
            raise PriceMarketingReconciliationError('gmail send reconciliation requires confirm="RECONCILE GMAIL SEND OBSERVED"')
        sent_message_id = _text(data.get('sent_message_id'), 300)
        if not sent_message_id:
            raise PriceMarketingReconciliationError('sent_message_id is required')
        payload = {
            'id': int(data.get('handoff_id') or data.get('id') or 0),
            'request_sha256': _text(data.get('request_sha256'), 128),
            'gmail_draft_id': _text(data.get('gmail_draft_id'), 300),
            'gmail_message_id': _text(data.get('gmail_message_id'), 300),
            'gmail_thread_id': _text(data.get('gmail_thread_id'), 300),
            'sent_message_id': sent_message_id,
            'sent_thread_id': _text(data.get('sent_thread_id'), 300),
            'observation_source': _text(data.get('observation_source'), 160),
            'provider_receipt_id': _text(data.get('provider_receipt_id'), 500),
            'followup_hours': int(data.get('followup_hours') or 48),
            'confirm': 'RECORD PROVIDER GMAIL SEND OBSERVED',
        }
        existing = self._existing('GMAIL_SEND', 'gmail', sent_message_id)
        prior = self._idempotent_or_conflict(existing, payload, 'sent_message_id')
        if prior:
            return prior
        handoff = self.outreach_bridge.record_provider_send_observed(payload)
        auth = _text(handoff.get('send_authorization_status'), 80)
        status = 'APPLIED_AUTHORIZED_SEND' if auth == 'APPROVED_EXACT_DRAFT' else 'APPLIED_UNAUTHORIZED_SEND'
        return self._record(
            kind='GMAIL_SEND', provider='gmail', external_key=sent_message_id,
            handoff_id=int(handoff.get('id') or 0), status=status, payload=payload,
            detail={
                'sent_thread_id': handoff.get('sent_thread_id') or '',
                'authorization_status': auth,
            },
        )

    def record_gmail_reply(self, data: Dict[str, Any]):
        if data.get('confirm') != 'RECONCILE GMAIL REPLY OBSERVED':
            raise PriceMarketingReconciliationError('gmail reply reconciliation requires confirm="RECONCILE GMAIL REPLY OBSERVED"')
        handoff_id = int(data.get('handoff_id') or data.get('id') or 0)
        reply_message_id = _text(data.get('reply_message_id'), 300)
        reply_thread_id = _text(data.get('reply_thread_id'), 300)
        if handoff_id <= 0 or not reply_message_id or not reply_thread_id:
            raise PriceMarketingReconciliationError('handoff_id, reply_message_id, and reply_thread_id are required')
        payload = {
            'handoff_id': handoff_id,
            'reply_message_id': reply_message_id,
            'reply_thread_id': reply_thread_id,
            'reply_summary': _text(data.get('reply_summary'), 4000),
            'reply_outcome': _text(data.get('reply_outcome'), 40).lower(),
        }
        existing = self._existing('GMAIL_REPLY', 'gmail', reply_message_id)
        prior = self._idempotent_or_conflict(existing, payload, 'reply_message_id')
        if prior:
            return prior

        handoff = self.outreach_bridge.get(handoff_id)
        sent_thread = _text(handoff.get('sent_thread_id'), 300)
        if handoff.get('status') == 'REPLY_OBSERVED':
            if _text(handoff.get('reply_message_id'), 300) == reply_message_id:
                return self._record(
                    kind='GMAIL_REPLY', provider='gmail', external_key=reply_message_id,
                    handoff_id=handoff_id, status='ALREADY_APPLIED', payload=payload,
                    detail={'reply_outcome': handoff.get('reply_outcome') or ''},
                )
            raise PriceMarketingReconciliationError('handoff already has different reply evidence')
        if handoff.get('status') != 'SEND_OBSERVED':
            raise PriceMarketingReconciliationError('reply cannot be reconciled before an observed send')
        if not sent_thread or reply_thread_id != sent_thread:
            raise PriceMarketingReconciliationError('reply thread does not match the observed sent Gmail thread')

        outcome = payload['reply_outcome']
        summary = payload['reply_summary']
        updated = self.outreach_bridge.record_reply_observed({
            'id': handoff_id,
            'reply_message_id': reply_message_id,
            'reply_summary': summary,
            'reply_outcome': outcome,
            'confirm': 'RECORD GMAIL REPLY OBSERVED',
        })
        return self._record(
            kind='GMAIL_REPLY', provider='gmail', external_key=reply_message_id,
            handoff_id=handoff_id, status='APPLIED_REPLY', payload=payload,
            detail={'reply_outcome': updated.get('reply_outcome') or ''},
        )

    def record_stripe_sale(self, data: Dict[str, Any]):
        if data.get('confirm') != 'RECONCILE VERIFIED LIVE STRIPE SALE':
            raise PriceMarketingReconciliationError('stripe reconciliation requires confirm="RECONCILE VERIFIED LIVE STRIPE SALE"')
        payment_reference = _text(data.get('payment_reference'), 1000)
        if not payment_reference:
            raise PriceMarketingReconciliationError('payment_reference is required')
        payload = dict(data)
        payload['confirm'] = 'RECORD VERIFIED LIVE DIRECT SALE'
        existing = self._existing('STRIPE_SALE', 'stripe', payment_reference)
        prior = self._idempotent_or_conflict(existing, payload, 'payment_reference')
        if prior:
            return prior
        sale = self.direct_sales.record(payload)
        return self._record(
            kind='STRIPE_SALE', provider='stripe', external_key=payment_reference,
            handoff_id=0, status='APPLIED_VERIFIED_SALE', payload=payload,
            detail={
                'offer_id': sale.get('offer_id') or '',
                'customer_email': sale.get('customer_email') or '',
                'amount': sale.get('amount') or 0,
                'provider_event_at': sale.get('provider_event_at') or '',
                'provider_event_kind': sale.get('provider_event_kind') or '',
                'cash_truth': sale.get('cash_truth') or '',
            },
        )

    def snapshot(self):
        outreach = self.outreach_bridge.snapshot()
        checks = []
        for handoff in outreach.get('handoffs') or []:
            status = str(handoff.get('status') or '')
            if not handoff.get('gmail_draft_id'):
                continue
            if status == 'GMAIL_DRAFT_CREATED':
                checks.append({
                    'kind': 'SEND_CHECK',
                    'handoff_id': handoff.get('id'),
                    'recipient': handoff.get('recipient'),
                    'gmail_draft_id': handoff.get('gmail_draft_id'),
                    'gmail_message_id': handoff.get('gmail_message_id'),
                    'gmail_thread_id': handoff.get('gmail_thread_id'),
                    'request_sha256': handoff.get('request_sha256'),
                    'approval_valid': bool((handoff.get('send_approval') or {}).get('valid_for_current_draft')),
                    'observe_not_before': handoff.get('updated_at') or '',
                    'reason': 'Observe provider state only; this check does not authorize sending.',
                })
            elif status == 'SEND_OBSERVED':
                checks.append({
                    'kind': 'REPLY_CHECK',
                    'handoff_id': handoff.get('id'),
                    'recipient': handoff.get('recipient'),
                    'sent_message_id': handoff.get('sent_message_id'),
                    'sent_thread_id': handoff.get('sent_thread_id'),
                    'authorization_status': handoff.get('send_authorization_status') or '',
                    'observe_not_before': handoff.get('updated_at') or '',
                    'reason': 'Look for a real reply in the exact observed Gmail thread.',
                })

        with closing(self.db()) as c:
            rows = [self._public_event(dict(x)) for x in c.execute(
                'SELECT * FROM price_marketing_reconciliation_events ORDER BY created_at DESC,id DESC LIMIT 200'
            )]
        counts = {}
        for row in rows:
            counts[row['status']] = counts.get(row['status'], 0) + 1
        direct = self.direct_sales.snapshot()
        return {
            'version': 1,
            'gmail_checks': checks,
            'events': rows,
            'summary': {
                'pending_send_checks': sum(x['kind'] == 'SEND_CHECK' for x in checks),
                'pending_reply_checks': sum(x['kind'] == 'REPLY_CHECK' for x in checks),
                'authorized_sends_observed': counts.get('APPLIED_AUTHORIZED_SEND', 0),
                'unauthorized_sends_observed': counts.get('APPLIED_UNAUTHORIZED_SEND', 0),
                'replies_observed': counts.get('APPLIED_REPLY', 0),
                'verified_sales_reconciled': counts.get('APPLIED_VERIFIED_SALE', 0),
                'verified_sales_total': (direct.get('summary') or {}).get('payments_observed', 0),
            },
            'truth_boundary': (
                'Reconciliation observes external facts; it never authorizes or performs a cold email send. '
                'A provider-observed send is recorded even when approval is missing, and is explicitly flagged as unauthorized. '
                'Stripe events are accepted only through the existing verified-live direct-sale gate.'
            ),
        }
