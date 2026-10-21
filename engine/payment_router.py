"""Truth-gated payment-request and paid-fulfillment router for Active Cash."""
from __future__ import annotations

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


class PaymentRouterError(ValueError):
    pass


def _text(v: Any, limit: int) -> str:
    return str(v or '').strip()[:limit]


def _https(value: str) -> str:
    value = _text(value, 2000)
    u = urlparse(value)
    if not value or u.scheme != 'https' or not u.netloc:
        raise PaymentRouterError('payment_url must be a valid https URL')
    return value


class PaymentCloseRouter:
    def __init__(self, path: Path, config_path: Path, active_cash, automation):
        self.path=Path(path); self.path.parent.mkdir(parents=True,exist_ok=True)
        self.config_path=Path(config_path); self.active_cash=active_cash; self.automation=automation; self.lock=threading.RLock()
        self.config=json.loads(self.config_path.read_text(encoding='utf-8'))
        with closing(self.db()) as c, c:
            c.executescript('''
            CREATE TABLE IF NOT EXISTS payment_close_cases(
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              opportunity_id INTEGER NOT NULL UNIQUE,
              provider TEXT NOT NULL,
              currency TEXT NOT NULL DEFAULT 'USD',
              requested_amount REAL NOT NULL,
              agreed_scope TEXT NOT NULL,
              status TEXT NOT NULL,
              provider_reference TEXT NOT NULL DEFAULT '',
              payment_url TEXT NOT NULL DEFAULT '',
              payment_observed_amount REAL NOT NULL DEFAULT 0,
              payment_observed_reference TEXT NOT NULL DEFAULT '',
              fulfillment_pack_id TEXT NOT NULL DEFAULT '',
              fulfillment_job_id TEXT NOT NULL DEFAULT '',
              created_at TEXT NOT NULL,
              updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS payment_close_events(
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              case_id INTEGER NOT NULL,
              event TEXT NOT NULL,
              detail TEXT NOT NULL DEFAULT '',
              created_at TEXT NOT NULL
            );
            ''')

    def db(self):
        c=connect(self.path); c.row_factory=sqlite3.Row; return c

    def _event(self,c,cid,event,detail=''):
        c.execute('INSERT INTO payment_close_events(case_id,event,detail,created_at) VALUES(?,?,?,?)',(int(cid),event,_text(detail,4000),utcnow()))

    def prepare(self,data:Dict[str,Any]):
        oid=int(data.get('opportunity_id') or data.get('id') or 0)
        if oid<=0: raise PaymentRouterError('opportunity_id is required')
        opp=self.active_cash.get(oid)
        if opp.get('status')!='REPLIED_REPORTED':
            raise PaymentRouterError('payment handoff requires a real reported buyer reply first')
        provider=_text(data.get('provider'),40).lower()
        if provider not in set(self.config.get('providers') or []): raise PaymentRouterError('unsupported payment provider')
        amount=float(data.get('amount') or 0)
        if not math.isfinite(amount) or amount<=0 or amount>100000: raise PaymentRouterError('positive amount is required')
        scope=_text(data.get('agreed_scope'),5000)
        if not scope: raise PaymentRouterError('agreed_scope is required before requesting payment')
        pack=(self.config.get('fulfillment_packs') or {}).get(opp.get('offer_id')) or ''
        now=utcnow()
        with self.lock, closing(self.db()) as c, c:
            c.execute('BEGIN IMMEDIATE')
            row=c.execute('SELECT * FROM payment_close_cases WHERE opportunity_id=?',(oid,)).fetchone()
            if row and row['status'] in {'PAYMENT_REQUEST_CREATED','PAYMENT_OBSERVED','FULFILLMENT_QUEUED'}:
                return self._public(dict(row),opp)
            if row:
                c.execute("UPDATE payment_close_cases SET provider=?,requested_amount=?,agreed_scope=?,fulfillment_pack_id=?,status='PAYMENT_HANDOFF_READY',updated_at=? WHERE id=?",(provider,amount,scope,pack,now,row['id']))
                cid=int(row['id']); self._event(c,cid,'PAYMENT_HANDOFF_REFRESHED',f'{provider} {amount:.2f}')
            else:
                cur=c.execute("""INSERT INTO payment_close_cases(opportunity_id,provider,currency,requested_amount,agreed_scope,status,fulfillment_pack_id,created_at,updated_at)
                                 VALUES(?,?,?, ?,?,'PAYMENT_HANDOFF_READY',?,?,?)""",(oid,provider,self.config.get('currency','USD'),amount,scope,pack,now,now))
                cid=int(cur.lastrowid); self._event(c,cid,'PAYMENT_HANDOFF_READY',f'{provider} {amount:.2f}')
        return self.get(cid)

    def record_request_created(self,data:Dict[str,Any]):
        if data.get('confirm')!='RECORD EXTERNAL PAYMENT REQUEST':
            raise PaymentRouterError('payment request recording requires confirm="RECORD EXTERNAL PAYMENT REQUEST"')
        cid=int(data.get('id') or 0); ref=_text(data.get('provider_reference'),1000); url=_https(data.get('payment_url') or '')
        if not ref: raise PaymentRouterError('provider_reference is required')
        with self.lock, closing(self.db()) as c, c:
            c.execute('BEGIN IMMEDIATE')
            row=c.execute('SELECT * FROM payment_close_cases WHERE id=?',(cid,)).fetchone()
            if not row: raise PaymentRouterError('payment close case not found')
            if data.get('expected_amount') is not None:
                expected=float(data['expected_amount'])
                if not math.isfinite(expected) or abs(expected-float(row['requested_amount']))>0.0001:
                    raise PaymentRouterError('payment link amount does not match the current request')
            if data.get('expected_currency') is not None and str(data['expected_currency']).upper()!=str(row['currency']).upper():
                raise PaymentRouterError('payment link currency does not match the current request')
            if row['status'] not in {'PAYMENT_HANDOFF_READY','PAYMENT_REQUEST_CREATED','PAYMENT_OBSERVED','FULFILLMENT_QUEUED'}:
                raise PaymentRouterError('case is not awaiting payment-request creation')
            if row['provider_reference']:
                if row['provider_reference']!=ref or row['payment_url']!=url:
                    raise PaymentRouterError('payment request already recorded with different provider evidence')
            else:
                c.execute("UPDATE payment_close_cases SET status='PAYMENT_REQUEST_CREATED',provider_reference=?,payment_url=?,updated_at=? WHERE id=?",(ref,url,utcnow(),cid))
                self._event(c,cid,'PAYMENT_REQUEST_CREATED',f'{row["provider"]}: {ref}')
        # The receipt may have committed before a downstream projection failed.
        # Replays repair that projection; a later paid state must never regress.
        current=self.get(cid)
        if not current['payment_observed_reference']:
            opp=self.active_cash.get(int(current['opportunity_id']))
            status=str(opp.get('status') or '')
            if not opp.get('payment_reference') and status!='PAYMENT_REQUESTED_REPORTED':
                if status not in {'REPLIED_REPORTED'}:
                    raise PaymentRouterError('Active Cash state requires review before payment-request projection')
                self.active_cash.update_status({'id':int(current['opportunity_id']),'status':'PAYMENT_REQUESTED_REPORTED','external_reference':ref,'confirm':'RECORD EXTERNAL PAYMENT REQUEST','note':f'Real payment request created via {current["provider"]}; settlement not yet observed.'})
        return self.get(cid)

    def _sync_paid_projection(self,row):
        oid=int(row['opportunity_id']); ref=str(row['payment_observed_reference'] or '')
        amount=float(row['payment_observed_amount'] or 0)
        opp=self.active_cash.get(oid)
        if opp.get('payment_reference'):
            observed=float(opp.get('payment_amount') or 0)
            if str(opp['payment_reference'])!=ref or not math.isfinite(observed) or abs(observed-amount)>0.0001:
                raise PaymentRouterError('Active Cash already contains different payment evidence')
        else:
            if str(opp.get('status') or '') in {'FULFILLED_RECORDED','LOST','HOLD_INPUT'}:
                raise PaymentRouterError('Active Cash final/held state requires review before repairing payment evidence')
            self.active_cash.update_status({'id':oid,'status':'PAID_RECORDED','payment_amount':amount,'payment_reference':ref,'confirm':'RECORD VERIFIED PAYMENT','note':'Verified payment observation recorded; paid fulfillment may now be queued.'})
        return self.active_cash.get(oid)

    def _ensure_paid_fulfillment(self,cid:int):
        """Repair payment projections before ensuring the same durable queue job."""
        with self.lock, closing(self.db()) as c:
            row=c.execute('SELECT * FROM payment_close_cases WHERE id=?',(int(cid),)).fetchone()
        if not row: raise PaymentRouterError('payment close case not found')
        row=dict(row)
        ref=str(row.get('payment_observed_reference') or '')
        amount=float(row.get('payment_observed_amount') or 0)
        if not ref or not math.isfinite(amount) or amount<=0 or abs(amount-float(row['requested_amount']))>0.0001:
            raise PaymentRouterError('matching verified payment must exist before paid fulfillment reconciliation')
        opp=self._sync_paid_projection(row)
        oid=int(row['opportunity_id']); pack=row['fulfillment_pack_id']
        if not pack:
            return self.get(cid)
        job_id=str(row.get('fulfillment_job_id') or '')
        if not job_id:
            if str(opp.get('status') or '') in {'FULFILLED_RECORDED','LOST','HOLD_INPUT'}:
                raise PaymentRouterError('Active Cash final/held state requires review before queuing fulfillment')
            job=self.automation.enqueue(pack,{
                'buyer':opp.get('name') or f'Opportunity {oid}',
                'offer':opp.get('offer_label') or opp.get('offer_id') or '',
                'scope':row['agreed_scope'],
                'payment_reference':ref,
                'source_context':_text((opp.get('note') or '')+' '+(opp.get('source_url') or '')+' '+(opp.get('contact_reference') or ''),3000)
            },[],priority=100,idempotency_key=f'active-cash-paid:{oid}:{ref}')
            with self.lock, closing(self.db()) as c, c:
                c.execute('BEGIN IMMEDIATE')
                current=c.execute('SELECT fulfillment_job_id FROM payment_close_cases WHERE id=?',(cid,)).fetchone()
                job_id=str(current['fulfillment_job_id'] or '') if current else ''
                if not job_id:
                    job_id=str(job['id'])
                    c.execute("UPDATE payment_close_cases SET status='FULFILLMENT_QUEUED',fulfillment_job_id=?,updated_at=? WHERE id=?",(job_id,utcnow(),cid))
                    self._event(c,cid,'FULFILLMENT_QUEUED',job_id)
        latest=self.active_cash.get(oid)
        if str(latest.get('status') or '') not in {'FULFILLMENT_RUNNING','FULFILLED_RECORDED','LOST','HOLD_INPUT'}:
            self.active_cash.update_status({'id':oid,'status':'FULFILLMENT_RUNNING','note':f'Paid fulfillment job queued: {job_id}. External delivery/acceptance not yet recorded.'})
        return self.get(cid)

    def record_payment_observed(self,data:Dict[str,Any]):
        if data.get('confirm')!='RECORD VERIFIED PAYMENT':
            raise PaymentRouterError('payment recording requires confirm="RECORD VERIFIED PAYMENT"')
        cid=int(data.get('id') or 0); amount=float(data.get('payment_amount') or 0); ref=_text(data.get('payment_reference'),1000)
        if not math.isfinite(amount) or amount<=0 or amount>100000 or not ref: raise PaymentRouterError('positive payment_amount and payment_reference are required')
        with self.lock, closing(self.db()) as c, c:
            c.execute('BEGIN IMMEDIATE')
            row=c.execute('SELECT * FROM payment_close_cases WHERE id=?',(cid,)).fetchone()
            if not row: raise PaymentRouterError('payment close case not found')
            if abs(amount-float(row['requested_amount']))>0.0001:
                raise PaymentRouterError('payment_amount must exactly match requested amount')
            if data.get('currency') is not None and str(data['currency']).upper()!=str(row['currency']).upper():
                raise PaymentRouterError('payment currency must match the request')
            duplicate=c.execute("SELECT id FROM payment_close_cases WHERE provider=? AND payment_observed_reference=? AND id<>?",(row['provider'],ref,cid)).fetchone()
            if duplicate:
                raise PaymentRouterError('payment reference is already bound to another case')
            existing_ref=str(row['payment_observed_reference'] or '')
            existing_amount=float(row['payment_observed_amount'] or 0)
            if existing_ref:
                if existing_ref!=ref or abs(existing_amount-amount)>0.0001:
                    raise PaymentRouterError('a different verified payment is already recorded for this case')
                oid=int(row['opportunity_id'])
            else:
                if row['status'] not in {'PAYMENT_REQUEST_CREATED','PAYMENT_OBSERVED'}:
                    raise PaymentRouterError('payment request must exist before settlement can be recorded')
                c.execute("UPDATE payment_close_cases SET status='PAYMENT_OBSERVED',payment_observed_amount=?,payment_observed_reference=?,updated_at=? WHERE id=?",(amount,ref,utcnow(),cid))
                self._event(c,cid,'PAYMENT_OBSERVED',f'{amount:.2f}: {ref}')
                oid=int(row['opportunity_id'])
        return self._ensure_paid_fulfillment(cid)

    def reconcile_paid_fulfillment(self,case_id:int):
        """Recover a partially applied payment by ensuring its fulfillment job exists exactly once."""
        return self._ensure_paid_fulfillment(int(case_id))

    def get(self,case_id:int):
        with closing(self.db()) as c:
            row=c.execute('SELECT * FROM payment_close_cases WHERE id=?',(int(case_id),)).fetchone()
        if not row: raise PaymentRouterError('payment close case not found')
        return self._public(dict(row),self.active_cash.get(int(row['opportunity_id'])))

    def _public(self,row:dict,opp:dict):
        row['requested_amount']=float(row.get('requested_amount') or 0); row['payment_observed_amount']=float(row.get('payment_observed_amount') or 0)
        row['buyer']=opp.get('name'); row['offer_id']=opp.get('offer_id'); row['offer_label']=opp.get('offer_label')
        row['provider_handoff']={'provider':row['provider'],'currency':row['currency'],'amount':row['requested_amount'],'buyer':row['buyer'],'memo':f'{row["offer_label"]}: {row["agreed_scope"][:500]}','opportunity_id':row['opportunity_id']}
        row['cash_truth']='PAYMENT_OBSERVED' if row['payment_observed_reference'] else ('PAYMENT_REQUEST_EXISTS' if row['payment_url'] else 'NO_PAYMENT_REQUEST_PROVED')
        row['fulfillment_reconciled']=bool(row.get('fulfillment_job_id')) or not bool(row.get('fulfillment_pack_id'))
        return row

    def snapshot(self):
        with closing(self.db()) as c:
            raw=[dict(x) for x in c.execute('SELECT * FROM payment_close_cases ORDER BY updated_at DESC,id DESC')]
        rows=[]
        for r in raw:
            try: rows.append(self._public(r,self.active_cash.get(int(r['opportunity_id']))))
            except Exception: continue
        return {'version':'0.50','cases':rows,
                'ready':[x for x in rows if x['status']=='PAYMENT_HANDOFF_READY'],
                'requests':[x for x in rows if x['status']=='PAYMENT_REQUEST_CREATED'],
                'paid':[x for x in rows if x['status'] in {'PAYMENT_OBSERVED','FULFILLMENT_QUEUED'}],
                'summary':{'cases':len(rows),'handoff_ready':sum(x['status']=='PAYMENT_HANDOFF_READY' for x in rows),'payment_requests':sum(x['status']=='PAYMENT_REQUEST_CREATED' for x in rows),'payments_observed':sum(bool(x['payment_observed_reference']) for x in rows),'fulfillment_queued':sum(bool(x['fulfillment_job_id']) for x in rows),'fulfillment_reconcile_needed':sum(bool(x['payment_observed_reference']) and bool(x['fulfillment_pack_id']) and not bool(x['fulfillment_job_id']) for x in rows)},
                'truth_boundary':self.config.get('truth_boundary')}