"""Local marketplace truth ledger for the digital-product pilot.

No Etsy API access is performed. Publication, sales, fees and refunds are recorded only
from explicit Commander observations and remain labeled as user-attested.
"""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from .sqlite_utils import connect
import threading
from contextlib import closing
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path
from urllib.parse import urlparse

from .digital_product import validate as validate_buyer_zip


class MarketplaceError(ValueError):
    pass


def _now():
    return datetime.now(timezone.utc).isoformat()


def _money(value, field, *, allow_zero=False):
    if isinstance(value, bool):
        raise MarketplaceError(f'{field} must be a money amount')
    try:
        d = Decimal(str(value)).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
    except (InvalidOperation, ValueError):
        raise MarketplaceError(f'{field} must be a money amount')
    if d < 0 or (d == 0 and not allow_zero):
        raise MarketplaceError(f'{field} must be {"zero or positive" if allow_zero else "positive"}')
    return d


def _timestamp(value, field):
    try:
        dt = datetime.fromisoformat(str(value or '').replace('Z', '+00:00'))
        if dt.tzinfo is None or dt.utcoffset() is None:
            raise ValueError()
        dt = dt.astimezone(timezone.utc)
        if dt > datetime.now(timezone.utc):
            raise ValueError()
        return dt
    except (ValueError, TypeError):
        raise MarketplaceError(f'{field} must include a timezone and cannot be in the future')


def _sha(path: Path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


class DigitalMarketplaceDesk:
    PRODUCT_ID = 'corporate_lunch_catering_kit'

    def __init__(self, root, db_path):
        self.root = Path(root).resolve()
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        with closing(self.db()) as c, c:
            c.execute('''CREATE TABLE IF NOT EXISTS marketplace_listings(
                id TEXT PRIMARY KEY, product_id TEXT NOT NULL, marketplace TEXT NOT NULL,
                state TEXT NOT NULL, price_cents INTEGER NOT NULL, buyer_sha256 TEXT NOT NULL,
                listing_copy_sha256 TEXT NOT NULL, listing_url TEXT, marketplace_ref TEXT,
                created_at TEXT NOT NULL, published_at TEXT, evidence TEXT, verified INTEGER NOT NULL DEFAULT 0
            )''')
            c.execute('''CREATE TABLE IF NOT EXISTS marketplace_sales(
                ref TEXT PRIMARY KEY, listing_id TEXT NOT NULL, observed_at TEXT NOT NULL,
                quantity INTEGER NOT NULL, gross_cents INTEGER NOT NULL, fee_cents INTEGER NOT NULL,
                evidence TEXT NOT NULL, verified INTEGER NOT NULL DEFAULT 0
            )''')
            c.execute('''CREATE TABLE IF NOT EXISTS marketplace_refunds(
                ref TEXT PRIMARY KEY, sale_ref TEXT NOT NULL, observed_at TEXT NOT NULL,
                amount_cents INTEGER NOT NULL, evidence TEXT NOT NULL, verified INTEGER NOT NULL DEFAULT 0
            )''')
            c.execute('''CREATE TABLE IF NOT EXISTS marketplace_audit(
                id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL, ref TEXT NOT NULL,
                data TEXT NOT NULL, created_at TEXT NOT NULL
            )''')

    def db(self):
        c = connect(self.db_path, timeout=5); c.row_factory = sqlite3.Row; return c

    def _launch_files(self):
        launch = self.root / 'digital_product_launch'
        buyer = launch / 'BUYER_DOWNLOAD.zip'; copy = launch / 'LISTING_COPY.txt'
        if not buyer.is_file() or not copy.is_file():
            raise MarketplaceError('Digital-product launch files are missing')
        check = validate_buyer_zip(buyer)
        if not check['structural_check_passed']:
            raise MarketplaceError('Buyer download failed structural preflight')
        return buyer, copy

    def prepare(self, data):
        if not isinstance(data, dict) or set(data) != {'marketplace', 'price'}:
            raise MarketplaceError('Invalid listing draft fields')
        market = str(data['marketplace'] or '').strip().lower()
        if market != 'etsy':
            raise MarketplaceError('This pilot currently supports the Etsy launch desk only')
        price = _money(data['price'], 'price')
        buyer, copy = self._launch_files()
        buyer_sha, copy_sha = _sha(buyer), _sha(copy)
        identity = hashlib.sha256(f'{self.PRODUCT_ID}|{market}|{buyer_sha}|{copy_sha}'.encode()).hexdigest()[:20]
        listing_id = 'listing_' + identity
        with self.lock, closing(self.db()) as c, c:
            row = c.execute('SELECT * FROM marketplace_listings WHERE id=?', (listing_id,)).fetchone()
            if row:
                row = dict(row)
                if row['price_cents'] != int(price * 100):
                    raise MarketplaceError('A draft already exists for these exact product files at a different price; revise manually rather than overwriting history')
                return self._public_listing(row)
            record = dict(id=listing_id, product_id=self.PRODUCT_ID, marketplace=market, state='DRAFT_READY',
                          price_cents=int(price * 100), buyer_sha256=buyer_sha, listing_copy_sha256=copy_sha,
                          listing_url=None, marketplace_ref=None, created_at=_now(), published_at=None, evidence=None, verified=0)
            c.execute('''INSERT INTO marketplace_listings(id,product_id,marketplace,state,price_cents,buyer_sha256,listing_copy_sha256,listing_url,marketplace_ref,created_at,published_at,evidence,verified)
                         VALUES(:id,:product_id,:marketplace,:state,:price_cents,:buyer_sha256,:listing_copy_sha256,:listing_url,:marketplace_ref,:created_at,:published_at,:evidence,:verified)''', record)
            c.execute('INSERT INTO marketplace_audit(kind,ref,data,created_at) VALUES(?,?,?,?)', ('LISTING_PREPARED', listing_id, json.dumps({'price_cents':record['price_cents'],'buyer_sha256':buyer_sha,'listing_copy_sha256':copy_sha}), _now()))
        return self._public_listing(record)

    def _public_listing(self, row):
        row = dict(row)
        row['price'] = row.pop('price_cents') / 100
        row['verified'] = bool(row['verified'])
        return row

    def publish(self, data):
        required = {'listing_id','listing_url','marketplace_ref','evidence','confirm'}
        if not isinstance(data, dict) or set(data) != required:
            raise MarketplaceError('Invalid publication fields')
        if data['confirm'] != 'LISTING PUBLISHED':
            raise MarketplaceError('Publication requires confirm="LISTING PUBLISHED"')
        url = str(data['listing_url'] or '').strip()
        u = urlparse(url)
        host = (u.hostname or '').lower().rstrip('.')
        if u.scheme != 'https' or host not in {'etsy.com','www.etsy.com'} or u.username or u.password:
            raise MarketplaceError('Use the public HTTPS Etsy listing URL')
        ref = str(data['marketplace_ref'] or '').strip()
        if not re.fullmatch(r'[A-Za-z0-9_-]{1,100}', ref):
            raise MarketplaceError('Use a nonsecret marketplace listing reference')
        evidence = str(data['evidence'] or '').strip()
        if not evidence or len(evidence) > 2000:
            raise MarketplaceError('Describe how publication was observed')
        listing_id = str(data['listing_id'] or '')
        buyer, copy = self._launch_files()
        with self.lock, closing(self.db()) as c, c:
            row = c.execute('SELECT * FROM marketplace_listings WHERE id=?', (listing_id,)).fetchone()
            if not row: raise MarketplaceError('Unknown listing draft')
            row = dict(row)
            if row['state'] == 'PUBLISHED_REPORTED':
                if row['listing_url'] == url and row['marketplace_ref'] == ref: return self._public_listing(row)
                raise MarketplaceError('Listing is already recorded as published')
            if row['buyer_sha256'] != _sha(buyer) or row['listing_copy_sha256'] != _sha(copy):
                raise MarketplaceError('Launch files changed after listing preparation; prepare a new listing draft')
            now = _now()
            c.execute('UPDATE marketplace_listings SET state=?,listing_url=?,marketplace_ref=?,published_at=?,evidence=? WHERE id=?',
                      ('PUBLISHED_REPORTED', url, ref, now, evidence, listing_id))
            c.execute('INSERT INTO marketplace_audit(kind,ref,data,created_at) VALUES(?,?,?,?)', ('PUBLISHED_REPORTED', listing_id, json.dumps({'url':url,'marketplace_ref':ref,'evidence':evidence}), now))
            row.update(state='PUBLISHED_REPORTED',listing_url=url,marketplace_ref=ref,published_at=now,evidence=evidence)
        return self._public_listing(row)

    def sale(self, data):
        required = {'listing_id','sale_ref','observed_at','quantity','gross','fees','evidence','confirm'}
        if not isinstance(data, dict) or set(data) != required: raise MarketplaceError('Invalid sale fields')
        if data['confirm'] != 'SALE OBSERVED': raise MarketplaceError('Sale requires confirm="SALE OBSERVED"')
        ref = str(data['sale_ref'] or '')
        if not re.fullmatch(r'[A-Za-z0-9_-]{1,100}', ref): raise MarketplaceError('Use a nonpersonal sale reference')
        if type(data['quantity']) is not int or not 1 <= data['quantity'] <= 100: raise MarketplaceError('Quantity must be an integer from 1 to 100')
        gross = _money(data['gross'], 'gross'); fees = _money(data['fees'], 'fees', allow_zero=True)
        if fees > gross: raise MarketplaceError('Fees cannot exceed gross sale amount in this ledger')
        evidence = str(data['evidence'] or '').strip()
        if not evidence or len(evidence) > 2000: raise MarketplaceError('Describe the observed marketplace/payment evidence')
        at = _timestamp(data['observed_at'], 'observed_at')
        with self.lock, closing(self.db()) as c, c:
            listing = c.execute('SELECT * FROM marketplace_listings WHERE id=?', (str(data['listing_id'] or ''),)).fetchone()
            if not listing or listing['state'] != 'PUBLISHED_REPORTED': raise MarketplaceError('Record publication before sales')
            if at < datetime.fromisoformat(listing['published_at']): raise MarketplaceError('Sale cannot predate recorded publication')
            existing = c.execute('SELECT * FROM marketplace_sales WHERE ref=?', (ref,)).fetchone()
            record = dict(ref=ref, listing_id=listing['id'], observed_at=at.isoformat(), quantity=data['quantity'], gross_cents=int(gross*100), fee_cents=int(fees*100), evidence=evidence, verified=0)
            if existing:
                if dict(existing) == record: return self._public_sale(record)
                raise MarketplaceError('Sale reference already exists with different data')
            c.execute('''INSERT INTO marketplace_sales(ref,listing_id,observed_at,quantity,gross_cents,fee_cents,evidence,verified)
                         VALUES(:ref,:listing_id,:observed_at,:quantity,:gross_cents,:fee_cents,:evidence,:verified)''', record)
            c.execute('INSERT INTO marketplace_audit(kind,ref,data,created_at) VALUES(?,?,?,?)', ('SALE_OBSERVED', ref, json.dumps({'listing_id':listing['id'],'gross_cents':record['gross_cents'],'fee_cents':record['fee_cents'],'quantity':record['quantity']}), _now()))
        return self._public_sale(record)

    def _public_sale(self, row):
        row = dict(row); row['gross']=row.pop('gross_cents')/100; row['fees']=row.pop('fee_cents')/100; row['verified']=bool(row['verified']); return row

    def refund(self, data):
        required={'sale_ref','refund_ref','observed_at','amount','evidence','confirm'}
        if not isinstance(data,dict) or set(data)!=required: raise MarketplaceError('Invalid refund fields')
        if data['confirm']!='REFUND OBSERVED': raise MarketplaceError('Refund requires confirm="REFUND OBSERVED"')
        ref=str(data['refund_ref'] or '')
        if not re.fullmatch(r'[A-Za-z0-9_-]{1,100}',ref): raise MarketplaceError('Use a nonpersonal refund reference')
        amount=_money(data['amount'],'amount'); at=_timestamp(data['observed_at'],'observed_at')
        evidence=str(data['evidence'] or '').strip()
        if not evidence or len(evidence)>2000: raise MarketplaceError('Describe the observed refund evidence')
        with self.lock,closing(self.db()) as c,c:
            sale=c.execute('SELECT * FROM marketplace_sales WHERE ref=?',(str(data['sale_ref'] or ''),)).fetchone()
            if not sale: raise MarketplaceError('Unknown sale reference')
            if at<datetime.fromisoformat(sale['observed_at']): raise MarketplaceError('Refund cannot predate the sale')
            prior=c.execute('SELECT COALESCE(SUM(amount_cents),0) FROM marketplace_refunds WHERE sale_ref=?',(sale['ref'],)).fetchone()[0]
            if prior+int(amount*100)>sale['gross_cents']: raise MarketplaceError('Refunds cannot exceed observed gross sale amount')
            existing=c.execute('SELECT * FROM marketplace_refunds WHERE ref=?',(ref,)).fetchone()
            record=dict(ref=ref,sale_ref=sale['ref'],observed_at=at.isoformat(),amount_cents=int(amount*100),evidence=evidence,verified=0)
            if existing:
                if dict(existing)==record:return self._public_refund(record)
                raise MarketplaceError('Refund reference already exists with different data')
            c.execute('INSERT INTO marketplace_refunds(ref,sale_ref,observed_at,amount_cents,evidence,verified) VALUES(:ref,:sale_ref,:observed_at,:amount_cents,:evidence,:verified)',record)
            c.execute('INSERT INTO marketplace_audit(kind,ref,data,created_at) VALUES(?,?,?,?)',('REFUND_OBSERVED',ref,json.dumps({'sale_ref':sale['ref'],'amount_cents':record['amount_cents']}),_now()))
        return self._public_refund(record)

    def _public_refund(self,row):
        row=dict(row);row['amount']=row.pop('amount_cents')/100;row['verified']=bool(row['verified']);return row

    def snapshot(self):
        with self.lock,closing(self.db()) as c:
            listings=[self._public_listing(dict(r)) for r in c.execute('SELECT * FROM marketplace_listings ORDER BY created_at DESC')]
            sales=[self._public_sale(dict(r)) for r in c.execute('SELECT * FROM marketplace_sales ORDER BY observed_at DESC')]
            refunds=[self._public_refund(dict(r)) for r in c.execute('SELECT * FROM marketplace_refunds ORDER BY observed_at DESC')]
            audit=[dict(r) for r in c.execute('SELECT kind,ref,data,created_at FROM marketplace_audit ORDER BY id DESC LIMIT 100')]
        gross=sum(Decimal(str(s['gross'])) for s in sales);fees=sum(Decimal(str(s['fees'])) for s in sales);refund_total=sum(Decimal(str(r['amount'])) for r in refunds)
        return {'listings':listings,'sales':sales,'refunds':refunds,'audit':audit,
                'observed':{'orders':len(sales),'units':sum(s['quantity'] for s in sales),'gross':float(gross),'fees':float(fees),'refunds':float(refund_total),'net_cash_before_taxes_and_costs':float(gross-fees-refund_total)},
                'note':'All publication/sale/refund records are Commander-reported and unverified by Etsy. Net cash is not profit.'}