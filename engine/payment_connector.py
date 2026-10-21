"""Connector handoff bridge for Stripe Payment Links and recoverable settlement reconciliation.

ULTRON never stores Stripe credentials. It creates deterministic connector requests and records
provider IDs returned by an external connector. A Payment Link is not settlement. Settlement
receipts are journaled before the payment router is advanced so a crash can be reconciled without
inventing or double-applying cash.
"""
from __future__ import annotations

import hashlib
import json
import math
import sqlite3
import threading
from contextlib import closing
from pathlib import Path
from typing import Any, Dict
from urllib.parse import urlparse

from .sqlite_utils import connect
from .state import utcnow


class PaymentConnectorError(ValueError):
    pass


def _text(value: Any, limit: int) -> str:
    return str(value or '').strip()[:limit]


def _sha(obj: Any) -> str:
    raw=json.dumps(obj,sort_keys=True,separators=(',',':'),ensure_ascii=False)
    return hashlib.sha256(raw.encode('utf-8')).hexdigest()


def _https(value: str) -> str:
    value=_text(value,2000); u=urlparse(value)
    if not value or u.scheme!='https' or not u.netloc:
        raise PaymentConnectorError('payment_url must be a valid https URL')
    return value


class PaymentConnectorBridge:
    def __init__(self,path:Path,payment_router):
        self.path=Path(path); self.path.parent.mkdir(parents=True,exist_ok=True)
        self.payment_router=payment_router; self.lock=threading.RLock()
        with closing(self.db()) as c,c:
            c.executescript('''
            CREATE TABLE IF NOT EXISTS payment_connector_handoffs(
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              payment_case_id INTEGER NOT NULL UNIQUE,
              opportunity_id INTEGER NOT NULL,
              provider TEXT NOT NULL DEFAULT 'stripe',
              requested_mode TEXT NOT NULL DEFAULT 'test',
              currency TEXT NOT NULL,
              amount_cents INTEGER NOT NULL,
              product_name TEXT NOT NULL,
              product_description TEXT NOT NULL,
              request_sha256 TEXT NOT NULL,
              status TEXT NOT NULL,
              stripe_context TEXT NOT NULL DEFAULT '',
              stripe_livemode INTEGER NOT NULL DEFAULT 0,
              stripe_product_id TEXT NOT NULL DEFAULT '',
              stripe_price_id TEXT NOT NULL DEFAULT '',
              stripe_payment_link_id TEXT NOT NULL DEFAULT '',
              stripe_payment_link_url TEXT NOT NULL DEFAULT '',
              created_at TEXT NOT NULL,
              updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS payment_connector_events(
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              handoff_id INTEGER NOT NULL,
              event TEXT NOT NULL,
              detail TEXT NOT NULL DEFAULT '',
              created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS stripe_payout_observations(
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              payout_reference TEXT NOT NULL UNIQUE,
              status TEXT NOT NULL,
              amount REAL NOT NULL,
              currency TEXT NOT NULL,
              settlement_payment_reference TEXT NOT NULL,
              external_reference TEXT NOT NULL,
              observed_at TEXT NOT NULL,
              created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS stripe_settlement_receipts(
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              handoff_id INTEGER NOT NULL UNIQUE,
              payment_case_id INTEGER NOT NULL,
              payment_reference TEXT NOT NULL UNIQUE,
              payment_amount REAL NOT NULL,
              currency TEXT NOT NULL,
              livemode INTEGER NOT NULL DEFAULT 0,
              status TEXT NOT NULL,
              router_status TEXT NOT NULL DEFAULT '',
              fulfillment_job_id TEXT NOT NULL DEFAULT '',
              last_error TEXT NOT NULL DEFAULT '',
              created_at TEXT NOT NULL,
              updated_at TEXT NOT NULL,
              applied_at TEXT NOT NULL DEFAULT ''
            );
            ''')

    def db(self):
        c=connect(self.path); c.row_factory=sqlite3.Row; return c

    def _event(self,c,hid,event,detail=''):
        c.execute('INSERT INTO payment_connector_events(handoff_id,event,detail,created_at) VALUES(?,?,?,?)',(int(hid),event,_text(detail,4000),utcnow()))

    def prepare(self,data:Dict[str,Any]):
        cid=int(data.get('payment_case_id') or data.get('id') or 0)
        if cid<=0: raise PaymentConnectorError('payment_case_id is required')
        case=self.payment_router.get(cid)
        if case.get('status')!='PAYMENT_HANDOFF_READY':
            raise PaymentConnectorError('Stripe handoff requires PAYMENT_HANDOFF_READY')
        if str(case.get('provider') or '').lower()!='stripe':
            raise PaymentConnectorError('this connector bridge only handles provider=stripe')
        requested_mode=_text(data.get('mode') or 'test',10).lower()
        if requested_mode not in {'test','live'}: raise PaymentConnectorError('mode must be test or live')
        requested=float(case.get('requested_amount') or 0)
        if not math.isfinite(requested): raise PaymentConnectorError('finite amount is required')
        amount_cents=int(round(requested*100))
        if amount_cents<=0: raise PaymentConnectorError('positive amount is required')
        offer=_text(case.get('offer_label') or case.get('offer_id') or 'ULTRON Service',120)
        buyer=_text(case.get('buyer') or f'Opportunity {case.get("opportunity_id")}',120)
        scope=_text(case.get('agreed_scope'),1200)
        product_name=_text(f'{offer} — {buyer}',120)
        product_description=_text(scope or offer,500)
        metadata={'ultron_payment_case_id':str(cid),'ultron_opportunity_id':str(case.get('opportunity_id')),'ultron_request_sha_pending':'true'}
        payload={
          'provider':'stripe','operation':'create_one_time_payment_link','requested_mode':requested_mode,
          'currency':str(case.get('currency') or 'USD').lower(),'amount_cents':amount_cents,'quantity':1,
          'product':{'name':product_name,'description':product_description,'metadata':metadata},
          'price':{'currency':str(case.get('currency') or 'USD').lower(),'unit_amount':amount_cents,'metadata':metadata},
          'payment_link':{'line_items':[{'quantity':1,'price':'<RETURNED_STRIPE_PRICE_ID>'}], 'metadata':metadata},
          'payment_case_id':cid,'opportunity_id':int(case.get('opportunity_id')),
        }
        sha=_sha(payload); payload['request_sha256']=sha
        now=utcnow()
        with self.lock,closing(self.db()) as c,c:
            c.execute('BEGIN IMMEDIATE')
            row=c.execute('SELECT * FROM payment_connector_handoffs WHERE payment_case_id=?',(cid,)).fetchone()
            if row and row['status'] in {'STRIPE_LINK_CREATED','STRIPE_SETTLEMENT_PENDING','STRIPE_SETTLEMENT_RECORDED'}: return self._public(dict(row))
            if row:
                c.execute("UPDATE payment_connector_handoffs SET requested_mode=?,currency=?,amount_cents=?,product_name=?,product_description=?,request_sha256=?,status='HANDOFF_READY',updated_at=? WHERE id=?",(requested_mode,payload['currency'],amount_cents,product_name,product_description,sha,now,row['id']))
                hid=int(row['id']); self._event(c,hid,'HANDOFF_REFRESHED',sha)
            else:
                cur=c.execute("""INSERT INTO payment_connector_handoffs(payment_case_id,opportunity_id,requested_mode,currency,amount_cents,product_name,product_description,request_sha256,status,created_at,updated_at)
                    VALUES(?,?,?,?,?,?,?,?,'HANDOFF_READY',?,?)""",(cid,int(case.get('opportunity_id')),requested_mode,payload['currency'],amount_cents,product_name,product_description,sha,now,now))
                hid=int(cur.lastrowid); self._event(c,hid,'HANDOFF_READY',sha)
        return self.get(hid)

    def record_link_created(self,data:Dict[str,Any]):
        if data.get('confirm')!='RECORD STRIPE PAYMENT LINK CREATED':
            raise PaymentConnectorError('recording requires confirm="RECORD STRIPE PAYMENT LINK CREATED"')
        hid=int(data.get('id') or 0)
        context=_text(data.get('stripe_context'),300); product=_text(data.get('product_id'),300); price=_text(data.get('price_id'),300); link=_text(data.get('payment_link_id'),300); url=_https(data.get('payment_url') or '')
        livemode=data.get('livemode',False)
        if type(livemode) is not bool: raise PaymentConnectorError('livemode must be a boolean')
        if not all([context,product,price,link]): raise PaymentConnectorError('stripe_context, product_id, price_id, and payment_link_id are required')
        with self.lock,closing(self.db()) as c,c:
            c.execute('BEGIN IMMEDIATE')
            row=c.execute('SELECT * FROM payment_connector_handoffs WHERE id=?',(hid,)).fetchone()
            if not row: raise PaymentConnectorError('handoff not found')
            if row['requested_mode']=='live' and not livemode: raise PaymentConnectorError('cannot satisfy a live handoff with a testmode Stripe link')
            if row['status'] in {'STRIPE_LINK_CREATED','STRIPE_SETTLEMENT_PENDING','STRIPE_SETTLEMENT_RECORDED'}:
                same=(row['stripe_context']==context and row['stripe_product_id']==product and row['stripe_price_id']==price and row['stripe_payment_link_id']==link and row['stripe_payment_link_url']==url and bool(row['stripe_livemode'])==livemode)
                if not same: raise PaymentConnectorError('Stripe Payment Link already recorded with different provider evidence')
            elif row['status']=='HANDOFF_READY':
                c.execute("""UPDATE payment_connector_handoffs SET status='STRIPE_LINK_CREATED',stripe_context=?,stripe_livemode=?,stripe_product_id=?,stripe_price_id=?,stripe_payment_link_id=?,stripe_payment_link_url=?,updated_at=? WHERE id=?""",(context,1 if livemode else 0,product,price,link,url,utcnow(),hid))
                self._event(c,hid,'STRIPE_LINK_CREATED',f'livemode={livemode}; product={product}; price={price}; link={link}')
            else:
                raise PaymentConnectorError('handoff is not awaiting link creation')
            payment_case_id=int(row['payment_case_id'])
            expected_amount=float(row['amount_cents'])/100.0
            expected_currency=str(row['currency'])
        if livemode:
            self.payment_router.record_request_created({'id':payment_case_id,'provider_reference':f'stripe-payment-link:{link}','payment_url':url,'expected_amount':expected_amount,'expected_currency':expected_currency,'confirm':'RECORD EXTERNAL PAYMENT REQUEST'})
        return self.get(hid)

    def _validate_settlement(self,hid:int,amount:float,payment_ref:str,currency:str,livemode:bool):
        with closing(self.db()) as c:
            row=c.execute('SELECT * FROM payment_connector_handoffs WHERE id=?',(hid,)).fetchone()
        if not row: raise PaymentConnectorError('handoff not found')
        row=dict(row)
        if row['status'] not in {'STRIPE_LINK_CREATED','STRIPE_SETTLEMENT_PENDING','STRIPE_SETTLEMENT_RECORDED'} or not bool(row['stripe_livemode']):
            raise PaymentConnectorError('verified settlement requires a previously recorded live Stripe Payment Link')
        expected=float(row['amount_cents'])/100.0
        if abs(amount-expected)>0.0001:
            raise PaymentConnectorError(f'payment_amount must exactly match requested amount {expected:.2f}')
        if currency != str(row['currency']).lower():
            raise PaymentConnectorError('settlement currency must match the payment request')
        if not livemode:
            raise PaymentConnectorError('testmode Stripe activity cannot be recorded as settlement')
        return row

    def _receipt(self,hid:int):
        with closing(self.db()) as c:
            row=c.execute('SELECT * FROM stripe_settlement_receipts WHERE handoff_id=?',(int(hid),)).fetchone()
        return dict(row) if row else None

    def _mark_receipt(self,hid:int,status:str,router_result:Dict[str,Any]|None=None,error:str=''):
        router_result=router_result or {}
        now=utcnow(); applied_at=now if status=='APPLIED' else ''
        with self.lock,closing(self.db()) as c,c:
            c.execute("UPDATE stripe_settlement_receipts SET status=?,router_status=?,fulfillment_job_id=?,last_error=?,updated_at=?,applied_at=? WHERE handoff_id=?",(status,_text(router_result.get('status'),80),_text(router_result.get('fulfillment_job_id'),300),_text(error,2000),now,applied_at,int(hid)))
            if status=='APPLIED':
                c.execute("UPDATE payment_connector_handoffs SET status='STRIPE_SETTLEMENT_RECORDED',updated_at=? WHERE id=?",(now,int(hid)))
                receipt=c.execute('SELECT * FROM stripe_settlement_receipts WHERE handoff_id=?',(int(hid),)).fetchone()
                self._event(c,hid,'STRIPE_SETTLEMENT_RECORDED',f'{float(receipt["payment_amount"]):.2f} {receipt["currency"]}: {receipt["payment_reference"]}')
            else:
                c.execute("UPDATE payment_connector_handoffs SET status='STRIPE_SETTLEMENT_PENDING',updated_at=? WHERE id=?",(now,int(hid)))
        return self._receipt(hid)

    def record_settlement_observed(self,data:Dict[str,Any]):
        """Journal an operator-observed Stripe receipt before reconciling it into payment/fulfillment."""
        if data.get('confirm')!='RECORD VERIFIED STRIPE SETTLEMENT':
            raise PaymentConnectorError('settlement recording requires confirm="RECORD VERIFIED STRIPE SETTLEMENT"')
        hid=int(data.get('id') or 0)
        payment_ref=_text(data.get('payment_reference'),1000)
        amount=float(data.get('payment_amount') or 0)
        currency=_text(data.get('currency'),10).lower()
        livemode=data.get('livemode',False)
        if type(livemode) is not bool: raise PaymentConnectorError('livemode must be a boolean')
        if not payment_ref or not math.isfinite(amount) or amount<=0:
            raise PaymentConnectorError('positive payment_amount and payment_reference are required')
        handoff=self._validate_settlement(hid,amount,payment_ref,currency,livemode)
        now=utcnow()
        with self.lock,closing(self.db()) as c,c:
            c.execute('BEGIN IMMEDIATE')
            existing=c.execute('SELECT * FROM stripe_settlement_receipts WHERE handoff_id=?',(hid,)).fetchone()
            if existing:
                if existing['payment_reference']!=payment_ref or abs(float(existing['payment_amount'])-amount)>0.0001 or existing['currency']!=currency or not bool(existing['livemode']):
                    raise PaymentConnectorError('a different settlement receipt is already journaled for this Stripe handoff')
            else:
                try:
                    c.execute("""INSERT INTO stripe_settlement_receipts(handoff_id,payment_case_id,payment_reference,payment_amount,currency,livemode,status,created_at,updated_at)
                               VALUES(?,?,?,?,?,1,'RECEIPT_RECORDED',?,?)""",(hid,int(handoff['payment_case_id']),payment_ref,amount,currency,now,now))
                except sqlite3.IntegrityError as exc:
                    raise PaymentConnectorError('this Stripe payment_reference is already bound to another ULTRON payment case') from exc
                c.execute("UPDATE payment_connector_handoffs SET status='STRIPE_SETTLEMENT_PENDING',updated_at=? WHERE id=?",(now,hid))
                self._event(c,hid,'STRIPE_SETTLEMENT_RECEIPT_RECORDED',f'{amount:.2f} {currency}: {payment_ref}')
        return self.reconcile_settlement({'id':hid})

    def reconcile_settlement(self,data:Dict[str,Any]):
        """Idempotently reconcile a journaled receipt into payment truth and paid fulfillment."""
        hid=int(data.get('id') or data.get('handoff_id') or 0)
        if hid<=0: raise PaymentConnectorError('handoff id is required')
        receipt=self._receipt(hid)
        if not receipt: raise PaymentConnectorError('no journaled Stripe settlement receipt exists for this handoff')
        case=self.payment_router.get(int(receipt['payment_case_id']))
        existing_ref=str(case.get('payment_observed_reference') or '')
        existing_amount=float(case.get('payment_observed_amount') or 0)
        if existing_ref and (existing_ref!=receipt['payment_reference'] or not math.isfinite(existing_amount) or abs(existing_amount-float(receipt['payment_amount']))>0.0001):
            self._mark_receipt(hid,'CONFLICT',error='payment router contains different verified payment evidence')
            raise PaymentConnectorError('payment router contains different verified payment evidence; reconciliation stopped')
        try:
            result=self.payment_router.record_payment_observed({'id':int(receipt['payment_case_id']),'payment_amount':float(receipt['payment_amount']),'payment_reference':receipt['payment_reference'],'currency':receipt['currency'],'confirm':'RECORD VERIFIED PAYMENT'})
        except Exception as exc:
            self._mark_receipt(hid,'ROUTER_APPLY_FAILED',error=str(exc))
            raise
        receipt=self._mark_receipt(hid,'APPLIED',router_result=result)
        out=self.get(hid); out['settlement_receipt']=receipt; out['payment_router_result']=result; return out


    def record_payout_observed(self,data:Dict[str,Any]):
        """Record a host-observed Stripe payout fact without inferring bank availability."""
        if data.get('confirm')!='RECORD OBSERVED STRIPE PAYOUT':
            raise PaymentConnectorError('payout recording requires confirm="RECORD OBSERVED STRIPE PAYOUT"')
        payout_ref=_text(data.get('payout_reference'),1000)
        settlement_ref=_text(data.get('settlement_payment_reference'),1000)
        external_ref=_text(data.get('external_reference'),1500)
        status=_text(data.get('status'),40).upper()
        currency=_text(data.get('currency'),10).lower()
        amount=float(data.get('amount') or 0)
        if status not in {'PAID','IN_TRANSIT'}: raise PaymentConnectorError('status must be PAID or IN_TRANSIT as observed in Stripe')
        if not payout_ref or not settlement_ref or not external_ref or not math.isfinite(amount) or amount<=0 or not currency:
            raise PaymentConnectorError('payout_reference, settlement_payment_reference, external_reference, positive amount, and currency are required')
        with self.lock,closing(self.db()) as c,c:
            receipt=c.execute("SELECT * FROM stripe_settlement_receipts WHERE payment_reference=? AND status='APPLIED'",(settlement_ref,)).fetchone()
            if not receipt: raise PaymentConnectorError('payout observation requires an APPLIED settlement receipt')
            if currency!=str(receipt['currency']).lower(): raise PaymentConnectorError('payout currency must match linked settlement currency')
            existing=c.execute('SELECT * FROM stripe_payout_observations WHERE payout_reference=?',(payout_ref,)).fetchone()
            if existing:
                same=(existing['status']==status and abs(float(existing['amount'])-amount)<=0.0001 and existing['currency']==currency and existing['settlement_payment_reference']==settlement_ref and existing['external_reference']==external_ref)
                if same:return dict(existing)
                raise PaymentConnectorError('payout_reference is already recorded with different observed evidence')
            now=utcnow(); c.execute('INSERT INTO stripe_payout_observations(payout_reference,status,amount,currency,settlement_payment_reference,external_reference,observed_at,created_at) VALUES(?,?,?,?,?,?,?,?)',(payout_ref,status,amount,currency,settlement_ref,external_ref,now,now))
            return dict(c.execute('SELECT * FROM stripe_payout_observations WHERE payout_reference=?',(payout_ref,)).fetchone())

    def payout_snapshot(self):
        with closing(self.db()) as c:
            rows=[dict(x) for x in c.execute('SELECT * FROM stripe_payout_observations ORDER BY id DESC')]
        return {'version':'0.50','observations':rows,'summary':{'observed':len(rows),'paid':sum(x['status']=='PAID' for x in rows),'in_transit':sum(x['status']=='IN_TRANSIT' for x in rows)},'truth_boundary':'A payout observation is an explicit host report of Stripe UI/API evidence. It is not proof of bank deposit, payout availability at the bank, delivery, buyer acceptance, or withdrawable cash.'}

    def get(self,handoff_id:int):
        with closing(self.db()) as c:
            row=c.execute('SELECT * FROM payment_connector_handoffs WHERE id=?',(int(handoff_id),)).fetchone()
        if not row: raise PaymentConnectorError('handoff not found')
        out=self._public(dict(row)); out['settlement_receipt']=self._receipt(int(handoff_id)); return out

    def _public(self,row:dict):
        metadata={'ultron_payment_case_id':str(row['payment_case_id']),'ultron_opportunity_id':str(row['opportunity_id']),'ultron_request_sha256':row['request_sha256']}
        row['stripe_tool_request']={
          'provider':'stripe','requested_mode':row['requested_mode'],'amount_cents':int(row['amount_cents']),'currency':row['currency'],'quantity':1,
          'create_product':{'name':row['product_name'],'description':row['product_description'],'metadata':metadata},
          'create_price':{'currency':row['currency'],'unit_amount':int(row['amount_cents']),'product':'<RETURNED_STRIPE_PRODUCT_ID>','metadata':metadata},
          'create_payment_link':{'line_items':[{'price':'<RETURNED_STRIPE_PRICE_ID>','quantity':1}], 'metadata':metadata},
          'payment_case_id':int(row['payment_case_id']),'opportunity_id':int(row['opportunity_id']),'request_sha256':row['request_sha256']
        }
        if row['status']=='STRIPE_SETTLEMENT_RECORDED': row['cash_truth']='STRIPE_SETTLEMENT_RECORDED'
        elif row['status']=='STRIPE_SETTLEMENT_PENDING': row['cash_truth']='SETTLEMENT_RECEIPT_PENDING_RECONCILIATION'
        elif row['status']!='STRIPE_LINK_CREATED': row['cash_truth']='NO_PAYMENT_LINK_PROVED'
        elif not bool(row['stripe_livemode']): row['cash_truth']='TESTMODE_LINK_ONLY'
        else: row['cash_truth']='LIVE_PAYMENT_REQUEST_EXISTS_NOT_PAID'
        row['stripe_livemode']=bool(row['stripe_livemode'])
        row['amount_cents']=int(row['amount_cents'])
        return row

    def snapshot(self):
        with closing(self.db()) as c:
            raw=[dict(x) for x in c.execute('SELECT * FROM payment_connector_handoffs ORDER BY updated_at DESC,id DESC')]
            receipts=[dict(x) for x in c.execute('SELECT * FROM stripe_settlement_receipts ORDER BY updated_at DESC,id DESC')]
        rows=[]
        receipt_map={int(x['handoff_id']):x for x in receipts}
        for x in raw:
            row=self._public(x); row['settlement_receipt']=receipt_map.get(int(row['id'])); rows.append(row)
        return {'version':'0.50','handoffs':rows,'settlement_receipts':receipts,'ready':[x for x in rows if x['status']=='HANDOFF_READY'],'created':[x for x in rows if x['status']=='STRIPE_LINK_CREATED'],'settlement_pending':[x for x in rows if x['status']=='STRIPE_SETTLEMENT_PENDING'],'summary':{'handoffs':len(rows),'ready':sum(x['status']=='HANDOFF_READY' for x in rows),'test_links':sum(x['status']=='STRIPE_LINK_CREATED' and not x['stripe_livemode'] for x in rows),'live_links':sum(x['status'] in {'STRIPE_LINK_CREATED','STRIPE_SETTLEMENT_PENDING','STRIPE_SETTLEMENT_RECORDED'} and x['stripe_livemode'] for x in rows),'settlements_recorded':sum(x['status']=='STRIPE_SETTLEMENT_RECORDED' for x in rows),'settlement_reconcile_pending':sum(x['status']=='STRIPE_SETTLEMENT_PENDING' for x in rows),'settlement_conflicts':sum((x.get('status')=='CONFLICT') for x in receipts)},'truth_boundary':'A Stripe receipt is journaled before local payment/fulfillment reconciliation. Journaled or reconciled local state does not independently prove payout availability, delivery, buyer acceptance, or withdrawable cash.'}