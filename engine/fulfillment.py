"""Price Marketing intake. Queue retries reuse an immutable client-order snapshot."""
import hashlib
import json
import re
import sqlite3
import threading
from .state import utcnow

PACKAGES = {
    'brand_refresh': ('Brand Refresh', 450),
    'lead_generation_pro': ('Lead Generation Pro', 950),
    'growth_engine_suite': ('Growth Engine Suite', 1650),
    'market_leader': ('Market Leader', 2800),
}

class FulfillmentError(ValueError):
    pass

class FulfillmentService:
    def __init__(self, queue):
        self.queue = queue
        self.lock = threading.RLock()
        with queue._connect() as con:
            con.execute('CREATE TABLE IF NOT EXISTS client_orders (order_id TEXT PRIMARY KEY, intake_json TEXT NOT NULL, intake_hash TEXT NOT NULL, created_at TEXT NOT NULL)')

    def normalize(self, data):
        if not isinstance(data, dict):
            raise FulfillmentError('intake must be an object')
        allowed = {'order_id','business','package_id','scope','contact','deadline','sources','notes','agreement_confirmed','payment_confirmed','asset_count','website_required','photo_pack_required'}
        if set(data) - allowed:
            raise FulfillmentError('unknown intake fields')
        result = {}
        limits = {'order_id':80,'business':160,'package_id':80,'scope':4000,'contact':300,'deadline':100,'sources':2000,'notes':2000}
        for field, limit in limits.items():
            value = data.get(field, '')
            if not isinstance(value, str) or len(value) > limit:
                raise FulfillmentError(f'invalid {field}; maximum {limit} characters')
            result[field] = value.strip()
        for field in ('order_id','business','package_id','scope','contact'):
            if not result[field]:
                raise FulfillmentError(f'{field} is required')
        if not re.fullmatch(r'[A-Za-z0-9_-]+', result['order_id']):
            raise FulfillmentError('order_id must contain letters, numbers, underscores or hyphens')
        if result['package_id'] not in PACKAGES:
            raise FulfillmentError('unknown package')
        for field in ('agreement_confirmed','payment_confirmed'):
            if data.get(field) is not True:
                raise FulfillmentError(f'{field} must be confirmed before starting')
            result[field] = True
        count = data.get('asset_count', 0)
        if type(count) is not int or not 0 <= count <= 10:
            raise FulfillmentError('asset_count must be an integer from 0 to 10')
        website = data.get('website_required', False)
        if type(website) is not bool:
            raise FulfillmentError('website_required must be a boolean')
        photo_pack = data.get('photo_pack_required', False)
        if type(photo_pack) is not bool:
            raise FulfillmentError('photo_pack_required must be a boolean')
        if photo_pack and count:
            raise FulfillmentError('select either A/B/C photo pack or numbered text assets')
        result['photo_pack_required'] = photo_pack
        result['asset_count'] = count
        result['website_required'] = website
        result['required_outputs'] = ['output/deliverable.md','output/audit.md','output/client_update.md','output/reporting_plan.md'] + [f'output/asset_{i}.md' for i in range(1,count+1)] + (['output/website/index.html'] if website else [])
        if photo_pack:
            result['required_outputs'] += ['output/media_pack/asset_'+i+'.pdf' for i in 'abc']
        result['package_name'], result['reference_price'] = PACKAGES[result['package_id']]
        return result

    def start(self, data, inputs=None):
        intake = self.normalize(data)
        inputs = inputs or []
        if not isinstance(inputs, list) or any(not isinstance(x, dict) for x in inputs):
            raise FulfillmentError('inputs must be a list of file objects')
        if intake['photo_pack_required']:
            from .queued_media import validate_media_inputs
            validate_media_inputs(inputs, intake['business'])
        canonical = json.dumps(intake, sort_keys=True)
        digest = hashlib.sha256(json.dumps({'intake':intake, 'inputs':inputs}, sort_keys=True).encode()).hexdigest()
        with self.lock:
            with self.queue._connect() as con:
                con.execute('INSERT OR IGNORE INTO client_orders VALUES(?,?,?,?)', (intake['order_id'], canonical, digest, utcnow()))
                row = con.execute('SELECT * FROM client_orders WHERE order_id=?', (intake['order_id'],)).fetchone()
                if row['intake_hash'] != digest:
                    raise FulfillmentError('order ID already exists with different intake or source files; use a new order ID for changed scope')
            return self.queue.enqueue('pm_' + intake['package_id'], {'subject':intake['business'], 'instructions':canonical}, inputs or [], idempotency_key='pm-order:' + intake['order_id'])

    def list(self):
        with self.queue._connect() as con:
            orders = con.execute('SELECT * FROM client_orders ORDER BY created_at DESC').fetchall()
            jobs = con.execute("SELECT * FROM jobs WHERE idempotency_key LIKE 'pm-order:%'").fetchall()
        by_order = {r['idempotency_key'][9:]: self.queue._job(r) for r in jobs}
        return [{'intake': json.loads(r['intake_json']), 'created_at':r['created_at'], 'job':by_order.get(r['order_id'])} for r in orders]