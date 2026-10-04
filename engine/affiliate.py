"""Observed affiliate program/commission ledger for the content engine.

The ledger records operator-observed facts only. It never fetches affiliate accounts,
creates affiliate links, infers conversions, or predicts earnings.
"""
from __future__ import annotations

import json
import re
import sqlite3
from .sqlite_utils import connect
import threading
import uuid
from contextlib import closing
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from urllib.parse import urlparse


class AffiliateError(ValueError):
    pass


def _now(): return datetime.now(timezone.utc).isoformat()


def _timestamp(value, field):
    try:
        dt=datetime.fromisoformat(str(value or '').replace('Z','+00:00'))
        if dt.tzinfo is None or dt.utcoffset() is None or dt.astimezone(timezone.utc)>datetime.now(timezone.utc): raise ValueError()
        return dt.astimezone(timezone.utc)
    except (ValueError,TypeError): raise AffiliateError(f'{field} must include a timezone and cannot be in the future')


def _money(value, field):
    if isinstance(value,bool): raise AffiliateError(f'{field} must be a positive money amount')
    try:d=Decimal(str(value)).quantize(Decimal('0.01'),rounding=ROUND_HALF_UP)
    except (InvalidOperation,ValueError):raise AffiliateError(f'{field} must be a positive money amount')
    if d<=0:raise AffiliateError(f'{field} must be a positive money amount')
    return d


def _public_https(url):
    u=urlparse(str(url or '').strip());host=(u.hostname or '').lower().rstrip('.')
    if u.scheme!='https' or not host or u.username or u.password or host in {'localhost'} or host.endswith(('.local','.internal','.localhost')):
        raise AffiliateError('Use a public HTTPS offer URL without credentials')
    return u.geturl()


class AffiliateLedger:
    def __init__(self,path,campaign_links):
        self.path=path;self.links=campaign_links;self.lock=threading.RLock()
        with closing(self.db()) as c,c:
            c.execute('''CREATE TABLE IF NOT EXISTS affiliate_offers(
                id TEXT PRIMARY KEY, network TEXT NOT NULL, merchant TEXT NOT NULL,
                offer_ref TEXT NOT NULL, destination TEXT NOT NULL, disclosure TEXT NOT NULL,
                state TEXT NOT NULL, created_at TEXT NOT NULL, verified INTEGER NOT NULL DEFAULT 0,
                UNIQUE(network,offer_ref))''')
            c.execute('''CREATE TABLE IF NOT EXISTS affiliate_campaign_map(
                campaign_link_id TEXT PRIMARY KEY, offer_id TEXT NOT NULL, created_at TEXT NOT NULL)''')
            c.execute('''CREATE TABLE IF NOT EXISTS affiliate_commissions(
                ref TEXT PRIMARY KEY, offer_id TEXT NOT NULL, campaign_link_id TEXT NOT NULL,
                observed_at TEXT NOT NULL, amount_cents INTEGER NOT NULL, status TEXT NOT NULL,
                evidence TEXT NOT NULL, verified INTEGER NOT NULL DEFAULT 0)''')
            c.execute('''CREATE TABLE IF NOT EXISTS affiliate_reversals(
                ref TEXT PRIMARY KEY, commission_ref TEXT NOT NULL, observed_at TEXT NOT NULL,
                amount_cents INTEGER NOT NULL, evidence TEXT NOT NULL, verified INTEGER NOT NULL DEFAULT 0)''')
            c.execute('''CREATE TABLE IF NOT EXISTS affiliate_audit(
                id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL, ref TEXT NOT NULL,
                data TEXT NOT NULL, created_at TEXT NOT NULL)''')
    def db(self):
        c=connect(self.path);c.row_factory=sqlite3.Row;return c
    def offer(self,data):
        if not isinstance(data,dict) or set(data)!={'network','merchant','offer_ref','destination','disclosure','confirmed_terms_reviewed'}:raise AffiliateError('Invalid affiliate offer fields')
        if data['confirmed_terms_reviewed'] is not True:raise AffiliateError('Confirm that you reviewed the affiliate program terms')
        network=str(data['network'] or '').strip();merchant=str(data['merchant'] or '').strip();ref=str(data['offer_ref'] or '').strip()
        if not all((network,merchant,ref)) or any(len(v)>120 for v in (network,merchant,ref)):raise AffiliateError('Network, merchant and offer reference are required')
        if not re.fullmatch(r'[A-Za-z0-9_.:-]{1,120}',ref):raise AffiliateError('Offer reference must be nonsecret letters/numbers/punctuation')
        destination=_public_https(data['destination']);disclosure=str(data['disclosure'] or '').strip()
        if not disclosure or len(disclosure)>1000:raise AffiliateError('Record the disclosure language/requirement you reviewed')
        ident='offer_'+uuid.uuid5(uuid.NAMESPACE_URL,network.lower()+'|'+ref).hex[:20]
        record=dict(id=ident,network=network,merchant=merchant,offer_ref=ref,destination=destination,disclosure=disclosure,state='ACTIVE_REPORTED',created_at=_now(),verified=0)
        with self.lock,closing(self.db()) as c,c:
            existing=c.execute('SELECT * FROM affiliate_offers WHERE network=? AND offer_ref=?',(network,ref)).fetchone()
            if existing:return self._offer(dict(existing))
            c.execute('INSERT INTO affiliate_offers(id,network,merchant,offer_ref,destination,disclosure,state,created_at,verified) VALUES(:id,:network,:merchant,:offer_ref,:destination,:disclosure,:state,:created_at,:verified)',record)
            c.execute('INSERT INTO affiliate_audit(kind,ref,data,created_at) VALUES(?,?,?,?)',('OFFER_RECORDED',ident,json.dumps({'network':network,'merchant':merchant}),_now()))
        return self._offer(record)
    def attach(self,data):
        if not isinstance(data,dict) or set(data)!={'offer_id','campaign_link_id','confirm'}:raise AffiliateError('Invalid campaign attachment fields')
        if data['confirm']!='ATTACH AFFILIATE OFFER':raise AffiliateError('Attachment requires confirm="ATTACH AFFILIATE OFFER"')
        offer_id=str(data['offer_id'] or '');link_id=str(data['campaign_link_id'] or '')
        links={x['id']:x for x in self.links.snapshot()['campaign_links']};link=links.get(link_id)
        if not link:raise AffiliateError('Unknown campaign link')
        if link['state']!='ACTIVE':raise AffiliateError('Campaign link must be active when attached')
        with self.lock,closing(self.db()) as c,c:
            offer=c.execute('SELECT * FROM affiliate_offers WHERE id=?',(offer_id,)).fetchone()
            if not offer or offer['state']!='ACTIVE_REPORTED':raise AffiliateError('Unknown or inactive affiliate offer')
            existing=c.execute('SELECT * FROM affiliate_campaign_map WHERE campaign_link_id=?',(link_id,)).fetchone()
            if existing:
                if existing['offer_id']==offer_id:return dict(existing)
                raise AffiliateError('Campaign link is already attached to another offer')
            rec={'campaign_link_id':link_id,'offer_id':offer_id,'created_at':_now()}
            c.execute('INSERT INTO affiliate_campaign_map(campaign_link_id,offer_id,created_at) VALUES(:campaign_link_id,:offer_id,:created_at)',rec)
            c.execute('INSERT INTO affiliate_audit(kind,ref,data,created_at) VALUES(?,?,?,?)',('CAMPAIGN_ATTACHED',link_id,json.dumps({'offer_id':offer_id}),_now()))
            return rec
    def commission(self,data):
        required={'offer_id','campaign_link_id','commission_ref','observed_at','amount','status','evidence','confirm'}
        if not isinstance(data,dict) or set(data)!=required:raise AffiliateError('Invalid commission fields')
        if data['confirm']!='COMMISSION OBSERVED':raise AffiliateError('Commission requires confirm="COMMISSION OBSERVED"')
        ref=str(data['commission_ref'] or '')
        if not re.fullmatch(r'[A-Za-z0-9_-]{1,100}',ref):raise AffiliateError('Use a nonpersonal commission reference')
        status=str(data['status'] or '').upper()
        if status not in {'PENDING','PAID'}:raise AffiliateError('Commission status must be PENDING or PAID')
        amount=_money(data['amount'],'amount');at=_timestamp(data['observed_at'],'observed_at');evidence=str(data['evidence'] or '').strip()
        if not evidence or len(evidence)>2000:raise AffiliateError('Describe the observed affiliate evidence')
        offer_id=str(data['offer_id'] or '');link_id=str(data['campaign_link_id'] or '')
        with self.lock,closing(self.db()) as c,c:
            mapping=c.execute('SELECT * FROM affiliate_campaign_map WHERE campaign_link_id=?',(link_id,)).fetchone()
            if not mapping or mapping['offer_id']!=offer_id:raise AffiliateError('Campaign link is not attached to this offer')
            rec=dict(ref=ref,offer_id=offer_id,campaign_link_id=link_id,observed_at=at.isoformat(),amount_cents=int(amount*100),status=status,evidence=evidence,verified=0)
            old=c.execute('SELECT * FROM affiliate_commissions WHERE ref=?',(ref,)).fetchone()
            if old:
                if dict(old)==rec:return self._commission(rec)
                raise AffiliateError('Commission reference already exists with different data')
            c.execute('INSERT INTO affiliate_commissions(ref,offer_id,campaign_link_id,observed_at,amount_cents,status,evidence,verified) VALUES(:ref,:offer_id,:campaign_link_id,:observed_at,:amount_cents,:status,:evidence,:verified)',rec)
            c.execute('INSERT INTO affiliate_audit(kind,ref,data,created_at) VALUES(?,?,?,?)',('COMMISSION_OBSERVED',ref,json.dumps({'amount_cents':rec['amount_cents'],'status':status}),_now()))
        return self._commission(rec)
    def reversal(self,data):
        required={'commission_ref','reversal_ref','observed_at','amount','evidence','confirm'}
        if not isinstance(data,dict) or set(data)!=required:raise AffiliateError('Invalid reversal fields')
        if data['confirm']!='REVERSAL OBSERVED':raise AffiliateError('Reversal requires confirm="REVERSAL OBSERVED"')
        ref=str(data['reversal_ref'] or '')
        if not re.fullmatch(r'[A-Za-z0-9_-]{1,100}',ref):raise AffiliateError('Use a nonpersonal reversal reference')
        at=_timestamp(data['observed_at'],'observed_at');amount=_money(data['amount'],'amount');evidence=str(data['evidence'] or '').strip()
        if not evidence or len(evidence)>2000:raise AffiliateError('Describe the observed reversal evidence')
        with self.lock,closing(self.db()) as c,c:
            commission=c.execute('SELECT * FROM affiliate_commissions WHERE ref=?',(str(data['commission_ref'] or ''),)).fetchone()
            if not commission:raise AffiliateError('Unknown commission')
            if at<datetime.fromisoformat(commission['observed_at']):raise AffiliateError('Reversal cannot predate commission observation')
            prior=c.execute('SELECT COALESCE(SUM(amount_cents),0) FROM affiliate_reversals WHERE commission_ref=?',(commission['ref'],)).fetchone()[0]
            if prior+int(amount*100)>commission['amount_cents']:raise AffiliateError('Reversals cannot exceed the observed commission')
            rec=dict(ref=ref,commission_ref=commission['ref'],observed_at=at.isoformat(),amount_cents=int(amount*100),evidence=evidence,verified=0)
            old=c.execute('SELECT * FROM affiliate_reversals WHERE ref=?',(ref,)).fetchone()
            if old:
                if dict(old)==rec:return self._reversal(rec)
                raise AffiliateError('Reversal reference already exists with different data')
            c.execute('INSERT INTO affiliate_reversals(ref,commission_ref,observed_at,amount_cents,evidence,verified) VALUES(:ref,:commission_ref,:observed_at,:amount_cents,:evidence,:verified)',rec)
            c.execute('INSERT INTO affiliate_audit(kind,ref,data,created_at) VALUES(?,?,?,?)',('REVERSAL_OBSERVED',ref,json.dumps({'commission_ref':commission['ref'],'amount_cents':rec['amount_cents']}),_now()))
        return self._reversal(rec)
    def _offer(self,r):r=dict(r);r['verified']=bool(r['verified']);return r
    def _commission(self,r):r=dict(r);r['amount']=r.pop('amount_cents')/100;r['verified']=bool(r['verified']);return r
    def _reversal(self,r):r=dict(r);r['amount']=r.pop('amount_cents')/100;r['verified']=bool(r['verified']);return r
    def snapshot(self):
        with self.lock,closing(self.db()) as c:
            offers=[self._offer(dict(r)) for r in c.execute('SELECT * FROM affiliate_offers ORDER BY created_at DESC')]
            mappings=[dict(r) for r in c.execute('SELECT * FROM affiliate_campaign_map ORDER BY created_at DESC')]
            commissions=[self._commission(dict(r)) for r in c.execute('SELECT * FROM affiliate_commissions ORDER BY observed_at DESC')]
            reversals=[self._reversal(dict(r)) for r in c.execute('SELECT * FROM affiliate_reversals ORDER BY observed_at DESC')]
        pending=sum(Decimal(str(x['amount'])) for x in commissions if x['status']=='PENDING');paid=sum(Decimal(str(x['amount'])) for x in commissions if x['status']=='PAID');rev=sum(Decimal(str(x['amount'])) for x in reversals)
        return {'offers':offers,'campaign_attachments':mappings,'commissions':commissions,'reversals':reversals,
                'observed':{'pending_commissions':float(pending),'paid_commissions':float(paid),'reversals':float(rev),'net_paid_after_reversals':float(paid-rev)},
                'note':'Operator-reported affiliate observations only. Link attachment is not proof that content caused a commission; totals are not profit.'}