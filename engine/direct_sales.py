from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict

from .sqlite_utils import connect
from .state import utcnow


class DirectSaleError(ValueError):
    pass


def _text(value: Any, limit: int) -> str:
    return str(value or '').strip()[:limit]


def _provider_event(value: Any, kind: Any) -> tuple[str, str]:
    raw = _text(value, 80)
    event_kind = _text(kind, 80)
    if not raw and not event_kind:
        return '', ''
    if not raw or not event_kind:
        raise DirectSaleError('provider_event_at and provider_event_kind must be supplied together')
    if event_kind != 'stripe_checkout_session_created':
        raise DirectSaleError('unsupported provider_event_kind')
    try:
        dt = datetime.fromisoformat(raw.replace('Z', '+00:00'))
    except Exception as exc:
        raise DirectSaleError('provider_event_at must be an ISO-8601 timestamp') from exc
    if dt.tzinfo is None:
        raise DirectSaleError('provider_event_at must include a timezone')
    return dt.astimezone(timezone.utc).isoformat(), event_kind


class DirectSaleIntakeRouter:
    """Truth-gated intake for successful Stripe Payment Link sales that bypass CRM cases."""

    def __init__(self, path: Path, config_path: Path, automation, store):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.config_path = Path(config_path)
        self.automation = automation
        self.store = store
        self.lock = threading.RLock()
        self.config = json.loads(self.config_path.read_text(encoding='utf-8-sig'))
        self.offers = {
            str(x.get('stripe_payment_link_id') or ''): x
            for x in self.config.get('offers', [])
            if x.get('stripe_payment_link_id')
        }
        with closing(self.db()) as c, c:
            c.executescript(
                """
                CREATE TABLE IF NOT EXISTS direct_sale_receipts(
                  id INTEGER PRIMARY KEY AUTOINCREMENT,
                  payment_reference TEXT NOT NULL UNIQUE,
                  checkout_session_id TEXT NOT NULL DEFAULT '',
                  payment_link_id TEXT NOT NULL,
                  offer_id TEXT NOT NULL,
                  offer_label TEXT NOT NULL,
                  amount_cents INTEGER NOT NULL,
                  currency TEXT NOT NULL,
                  buyer TEXT NOT NULL,
                  customer_email TEXT NOT NULL DEFAULT '',
                  intake_json TEXT NOT NULL DEFAULT '{}',
                  fulfillment_job_id TEXT NOT NULL DEFAULT '',
                  status TEXT NOT NULL,
                  created_at TEXT NOT NULL,
                  updated_at TEXT NOT NULL
                );
                """
            )
            cols = {str(x['name']) for x in c.execute('PRAGMA table_info(direct_sale_receipts)')}
            if 'provider_event_at' not in cols:
                c.execute("ALTER TABLE direct_sale_receipts ADD COLUMN provider_event_at TEXT NOT NULL DEFAULT ''")
            if 'provider_event_kind' not in cols:
                c.execute("ALTER TABLE direct_sale_receipts ADD COLUMN provider_event_kind TEXT NOT NULL DEFAULT ''")
            if 'provider_paid_at' in cols:
                c.execute(
                    "UPDATE direct_sale_receipts SET provider_event_at=provider_paid_at,provider_event_kind='stripe_checkout_session_created' "
                    "WHERE provider_event_at='' AND provider_paid_at<>''"
                )

    def db(self):
        c = connect(self.path)
        c.row_factory = sqlite3.Row
        return c

    def _offer(self, payment_link_id: str) -> Dict[str, Any]:
        offer = self.offers.get(_text(payment_link_id, 300))
        if not offer:
            raise DirectSaleError('unknown Stripe Payment Link ID')
        return offer

    def record(self, data: Dict[str, Any]):
        if data.get('confirm') != 'RECORD VERIFIED LIVE DIRECT SALE':
            raise DirectSaleError('recording requires confirm="RECORD VERIFIED LIVE DIRECT SALE"')
        if data.get('livemode') is not True:
            raise DirectSaleError('testmode activity cannot be recorded as a direct sale')
        if _text(data.get('payment_status'), 30).lower() != 'paid':
            raise DirectSaleError('payment_status must be paid')

        payment_link_id = _text(data.get('payment_link_id'), 300)
        offer = self._offer(payment_link_id)
        payment_ref = _text(data.get('payment_reference'), 1000)
        if not payment_ref:
            raise DirectSaleError('payment_reference is required')
        amount_cents = int(data.get('amount_cents') or 0)
        expected = int(offer.get('expected_amount_cents') or 0)
        if amount_cents != expected:
            raise DirectSaleError(f'amount_cents must exactly match {expected}')
        currency = _text(data.get('currency') or '', 10).upper()
        expected_currency = _text(self.config.get('currency') or 'USD', 10).upper()
        if currency != expected_currency:
            raise DirectSaleError(f'currency must be {expected_currency}')

        intake = data.get('intake') or {}
        if not isinstance(intake, dict):
            raise DirectSaleError('intake must be an object')
        clean_intake = {}
        for key, value in intake.items():
            k = _text(key, 80)
            if not k:
                continue
            clean_intake[k] = _text(value, 1000)
        for key in offer.get('required_intake_keys') or []:
            if not clean_intake.get(str(key)):
                raise DirectSaleError(f'missing required intake field: {key}')

        buyer = _text(data.get('buyer') or clean_intake.get('business') or data.get('customer_email') or 'Direct Stripe buyer', 240)
        email = _text(data.get('customer_email'), 320)
        checkout_session_id = _text(data.get('checkout_session_id'), 300)
        provider_event_at, provider_event_kind = _provider_event(
            data.get('provider_event_at'), data.get('provider_event_kind')
        )
        now = utcnow()

        with self.lock, closing(self.db()) as c, c:
            existing = c.execute(
                'SELECT * FROM direct_sale_receipts WHERE payment_reference=?',
                (payment_ref,),
            ).fetchone()
            if existing:
                row = dict(existing)
                same = (
                    row['payment_link_id'] == payment_link_id
                    and int(row['amount_cents']) == amount_cents
                    and row['currency'] == currency
                )
                if not same:
                    raise DirectSaleError('payment_reference is already bound to different sale evidence')
                existing_event_at = _text(row.get('provider_event_at'), 80)
                existing_event_kind = _text(row.get('provider_event_kind'), 80)
                if existing_event_at and provider_event_at and existing_event_at != provider_event_at:
                    raise DirectSaleError('payment_reference is already bound to a different provider event time')
                if existing_event_kind and provider_event_kind and existing_event_kind != provider_event_kind:
                    raise DirectSaleError('payment_reference is already bound to a different provider event kind')
                if (provider_event_at and not existing_event_at) or (provider_event_kind and not existing_event_kind):
                    new_event_at = existing_event_at or provider_event_at
                    new_event_kind = existing_event_kind or provider_event_kind
                    c.execute(
                        'UPDATE direct_sale_receipts SET provider_event_at=?,provider_event_kind=?,updated_at=? WHERE payment_reference=?',
                        (new_event_at, new_event_kind, now, payment_ref),
                    )
                    row['provider_event_at'] = new_event_at
                    row['provider_event_kind'] = new_event_kind
                    row['updated_at'] = now
                return self._public(row)

            c.execute(
                """INSERT INTO direct_sale_receipts(
                     payment_reference,checkout_session_id,payment_link_id,offer_id,offer_label,
                     amount_cents,currency,buyer,customer_email,intake_json,status,created_at,updated_at,
                     provider_event_at,provider_event_kind
                   ) VALUES(?,?,?,?,?,?,?,?,?,?, 'PAYMENT_RECORDED',?,?,?,?)""",
                (
                    payment_ref, checkout_session_id, payment_link_id,
                    str(offer.get('offer_id') or ''), str(offer.get('label') or ''),
                    amount_cents, currency, buyer, email,
                    json.dumps(clean_intake, sort_keys=True), now, now, provider_event_at, provider_event_kind,
                ),
            )

        job_id = ''
        pack = _text(offer.get('fulfillment_pack_id'), 160)
        status = 'PAYMENT_RECORDED_AUTO_DELIVERY_CONFIGURED' if not pack else 'PAYMENT_RECORDED'
        if pack:
            intake_lines = [f'{k}: {v}' for k, v in clean_intake.items() if v]
            source_context = '\n'.join(
                [
                    f'Customer email: {email}' if email else '',
                    f'Checkout session: {checkout_session_id}' if checkout_session_id else '',
                    *intake_lines,
                ]
            ).strip() or 'No additional buyer context supplied.'
            job = self.automation.enqueue(
                pack,
                {
                    'buyer': buyer,
                    'offer': str(offer.get('label') or offer.get('offer_id') or ''),
                    'scope': str(offer.get('scope') or ''),
                    'payment_reference': payment_ref,
                    'source_context': source_context[:3000],
                },
                [],
                priority=100,
                idempotency_key=f'direct-sale:{payment_ref}',
            )
            job_id = str(job.get('id') or '')
            status = 'FULFILLMENT_QUEUED'

        with self.lock, closing(self.db()) as c, c:
            c.execute(
                'UPDATE direct_sale_receipts SET fulfillment_job_id=?,status=?,updated_at=? WHERE payment_reference=?',
                (job_id, status, utcnow(), payment_ref),
            )
            row = c.execute(
                'SELECT * FROM direct_sale_receipts WHERE payment_reference=?',
                (payment_ref,),
            ).fetchone()

        self.store.event(
            'DIRECT_SALE',
            f'{offer.get("label")} live Stripe payment recorded; status={status}',
        )
        return self._public(dict(row))

    def _public(self, row: Dict[str, Any]):
        out = dict(row)
        out['amount'] = float(out.get('amount_cents') or 0) / 100.0
        try:
            out['intake'] = json.loads(out.pop('intake_json', '{}') or '{}')
        except Exception:
            out['intake'] = {}
            out.pop('intake_json', None)
        out['cash_truth'] = 'SUCCESSFUL_LIVE_PAYMENT_OBSERVED'
        return out

    def snapshot(self):
        with closing(self.db()) as c:
            rows = [self._public(dict(x)) for x in c.execute(
                'SELECT * FROM direct_sale_receipts ORDER BY created_at DESC,id DESC'
            )]
        total = sum(float(x.get('amount') or 0) for x in rows)
        return {
            'version': 1,
            'offers': [
                {
                    'offer_id': x.get('offer_id'),
                    'label': x.get('label'),
                    'stripe_payment_link_id': x.get('stripe_payment_link_id'),
                    'expected_amount': float(x.get('expected_amount_cents') or 0) / 100.0,
                    'fulfillment_pack_id': x.get('fulfillment_pack_id') or '',
                    'external_delivery_configured': bool(x.get('external_delivery_configured')),
                }
                for x in self.config.get('offers', [])
            ],
            'sales': rows,
            'summary': {
                'payments_observed': len(rows),
                'payment_total': round(total, 2),
                'fulfillment_queued': sum(bool(x.get('fulfillment_job_id')) for x in rows),
                'auto_delivery_configured_sales': sum(x.get('status') == 'PAYMENT_RECORDED_AUTO_DELIVERY_CONFIGURED' for x in rows),
            },
            'truth_boundary': self.config.get('truth_boundary'),
        }