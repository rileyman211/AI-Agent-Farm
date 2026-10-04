"""Local content pilot queue and observed-result ledger. Never publishes."""
import csv
import io
import uuid
from datetime import datetime, timezone
import json
import sqlite3
from .sqlite_utils import connect
import threading
from contextlib import closing
from decimal import Decimal, InvalidOperation
from pathlib import Path
from urllib.parse import urlparse

class ContentPilot:
    def __init__(self, path, queue, seed=None, prepared_directory=None):
        self.path=Path(path); self.path.parent.mkdir(parents=True,exist_ok=True)
        self.queue=queue; self.lock=threading.RLock()
        self.prepared_directory=Path(prepared_directory) if prepared_directory else None
        with closing(self.db()) as c, c:
            c.execute('CREATE TABLE IF NOT EXISTS topics(id TEXT PRIMARY KEY, topic TEXT NOT NULL, audience TEXT NOT NULL, state TEXT NOT NULL, job_id TEXT)')
            c.execute('CREATE TABLE IF NOT EXISTS results(content_id TEXT, period TEXT, data TEXT NOT NULL, PRIMARY KEY(content_id,period), FOREIGN KEY(content_id) REFERENCES topics(id))')
            c.execute('CREATE TABLE IF NOT EXISTS result_audit(id INTEGER PRIMARY KEY, content_id TEXT, period TEXT, revision INTEGER, previous TEXT, updated TEXT, reason TEXT, timestamp TEXT)')
            if seed and Path(seed).exists():
                # Windows/legacy compatibility: accept UTF-8 BOM files and older
                # topic queues that predate the content_id column. A missing ID
                # must never crash the entire ULTRON runtime.
                with Path(seed).open(newline='', encoding='utf-8-sig') as seed_file:
                    for row_index, r in enumerate(csv.DictReader(seed_file), start=1):
                        topic=str(r.get('topic') or '').strip()
                        audience=str(r.get('audience') or '').strip()
                        if not topic or not audience:
                            continue
                        content_id=str(r.get('content_id') or r.get('id') or '').strip()
                        if not content_id:
                            raw_index=str(r.get('index') or '').strip()
                            try:
                                ordinal=int(raw_index)+1 if raw_index else row_index
                            except ValueError:
                                ordinal=row_index
                            content_id=f'PM-C{ordinal:03d}'
                        c.execute('INSERT OR IGNORE INTO topics VALUES(?,?,?,\'READY\',NULL)',(content_id,topic,audience))
    def db(self):
        c=connect(self.path);c.row_factory=sqlite3.Row;c.execute('PRAGMA foreign_keys=ON');return c
    def enqueue(self, content_id, evidence=None, *, prepared=False):
        inputs=[]; overrides={}
        if prepared:
            if content_id!='PM-C001' or not self.prepared_directory:raise ValueError('No prepared batch for this content ID')
            packet=json.loads((self.prepared_directory/'ready_job.json').read_text())
            if packet.get('pack_id')!='content_affiliate_pilot' or packet['params'].get('content_id')!=content_id:raise ValueError('Prepared batch identity mismatch')
            overrides=dict(packet['params']);evidence=overrides['evidence']
            self.queue.packs.compile('content_affiliate_pilot',overrides)
            for name in ['guide.md','social_post_1.md','social_post_2.md','sources.json','tracking_plan.md','publishing_checklist.md']:
                file=self.prepared_directory/name
                if file.is_symlink() or file.stat().st_size>100000:raise ValueError('Invalid prepared source file')
                inputs.append({'name':name,'content':file.read_text(encoding='utf-8')})
        if not isinstance(evidence,str) or not evidence.strip() or len(evidence)>12000: raise ValueError('Supply 1–12000 characters of evidence or explicit research instructions')
        with self.lock, closing(self.db()) as c:
            with c:
                c.execute('BEGIN IMMEDIATE')
                row=c.execute('SELECT * FROM topics WHERE id=?',(content_id,)).fetchone()
                if not row: raise ValueError('Unknown content ID')
                if row['state']!='READY': raise ValueError('Topic already reserved; inspect its linked job before retrying')
                c.execute('UPDATE topics SET state=\'RESERVED\' WHERE id=?',(content_id,))
            # Reservation remains after an ambiguous failure; never silently enqueue twice.
            params={'topic':row['topic'],'content_id':row['id'],'audience':row['audience'],'evidence':evidence}
            params.update(overrides)
            job=self.queue.enqueue('content_affiliate_pilot',params,inputs)
            with c: c.execute('UPDATE topics SET state=\'QUEUED\',job_id=? WHERE id=?',(job['id'],content_id))
            return job
    def add_topic(self, data):
        topic=str(data.get('topic') or '').strip(); audience=str(data.get('audience') or '').strip()
        if not topic or len(topic)>200 or not audience or len(audience)>200:raise ValueError('Topic and audience each require 1–200 characters')
        content_id='PM-C-'+uuid.uuid4().hex[:12]
        with self.lock,closing(self.db()) as c,c:
            c.execute("INSERT INTO topics VALUES(?,?,?,'READY',NULL)",(content_id,topic,audience))
        return {'id':content_id,'topic':topic,'audience':audience,'state':'READY'}

    def record(self, data, *, correction_reason=None, expected_revision=None):
        if correction_reason is not None and (not isinstance(correction_reason,str) or not correction_reason.strip() or len(correction_reason)>1000):raise ValueError('A correction requires a reason of 1–1000 characters')
        content_id=str(data.get('content_id','')); period=str(data.get('period','')).strip()
        if not period or len(period)>100: raise ValueError('A period label of 1–100 characters is required')
        result={'content_id':content_id,'period':period}
        for field in ['visits','affiliate_clicks','audit_inquiries','review_minutes']:
            val=data.get(field)
            if val is None or val=='':
                result[field]=None;continue
            if isinstance(val,bool) or not isinstance(val,int) or val<0 or val>1000000000:raise ValueError(field+' must be a nonnegative integer')
            result[field]=val
        for field in ['confirmed_commissions_usd','refunds_usd','production_cost_usd']:
            if data.get(field) is None or data.get(field)=='':
                result[field.replace('_usd','_cents')]=None;continue
            try: val=Decimal(str(data[field]))
            except (KeyError,InvalidOperation):raise ValueError(field+' is required as a dollar amount')
            if not val.is_finite() or val<0 or val>Decimal('1000000000') or val!=val.quantize(Decimal('.01')):raise ValueError(field+' must be a nonnegative finite amount with at most two decimals')
            result[field.replace('_usd','_cents')]=int(val*100)
        if all(result.get(f) is None for f in ['visits','affiliate_clicks','audit_inquiries','review_minutes','confirmed_commissions_cents','refunds_cents','production_cost_cents']):raise ValueError('Record at least one observed measurement')
        for field in ['published_url','evidence_reference']:
            val=str(data.get(field,'')).strip()
            if not val or len(val)>2000:raise ValueError(field+' is required (maximum 2000 characters)')
            result[field]=val
        u=urlparse(result['published_url'])
        if u.scheme not in ('https','http') or not u.netloc:raise ValueError('Published URL must use http or https')
        with self.lock, closing(self.db()) as c,c:
            if not c.execute('SELECT 1 FROM topics WHERE id=?',(content_id,)).fetchone():raise ValueError('Unknown content ID')
            existing=c.execute('SELECT data FROM results WHERE content_id=? AND period=?',(content_id,period)).fetchone()
            prior=existing['data'] if existing else None
            revision=json.loads(prior).get('revision',1) if prior else 0
            if correction_reason is not None:
                if prior is None:raise ValueError('No existing period to correct')
                if isinstance(expected_revision,bool) or not isinstance(expected_revision,int) or expected_revision!=revision:raise ValueError('Stale or missing revision; reload observations before correcting')
            elif prior is not None:raise ValueError('Results already recorded for this content and period; use correction with a reason')
            result['revision']=revision+1
            encoded=json.dumps(result)
            c.execute('INSERT OR REPLACE INTO results VALUES(?,?,?)',(content_id,period,encoded))
            c.execute('INSERT INTO result_audit(content_id,period,revision,previous,updated,reason,timestamp) VALUES(?,?,?,?,?,?,?)',(content_id,period,revision+1,prior,encoded,correction_reason or 'Initial observation',datetime.now(timezone.utc).isoformat()))
        return result
    def snapshot(self):
        with self.lock,closing(self.db()) as c:
            topics=[dict(r) for r in c.execute('SELECT * FROM topics ORDER BY id')]
            results=[json.loads(r['data']) for r in c.execute('SELECT data FROM results ORDER BY content_id,period')]
            audit=[dict(r) for r in c.execute('SELECT id,content_id,period,revision,reason,timestamp FROM result_audit ORDER BY id DESC LIMIT 100')]
        for t in topics:
            if t['job_id']:
                try:t['job_state']=self.queue.get_job(t['job_id'])['state']
                except Exception:t['job_state']='UNKNOWN'
        financial_complete=bool(results) and all(all(r.get(f) is not None for f in ['confirmed_commissions_cents','refunds_cents','production_cost_cents']) for r in results)
        net=sum(r['confirmed_commissions_cents']-r['refunds_cents']-r['production_cost_cents'] for r in results) if financial_complete else None
        for t in topics:t['prepared_available']=t['id']=='PM-C001' and self.prepared_directory is not None
        return {'version':'0.4','audit':audit,'topics':topics,'results':results,'net_contribution_cents':net,'measurement_count':len(results),'note':'Only supplied observations. Blank measurements and incomplete financial totals remain unknown. Net excludes review labor, taxes and other unrecorded costs. Record nonoverlapping periods.'}

    def export_csv(self):
        rows=self.snapshot()['results'];out=io.StringIO(newline='')
        fields=['content_id','period','revision','published_url','evidence_reference','visits','affiliate_clicks','audit_inquiries','review_minutes','confirmed_commissions_cents','refunds_cents','production_cost_cents']
        writer=csv.DictWriter(out,fieldnames=fields);writer.writeheader()
        for row in rows:
            safe={}
            for f in fields:
                value=row.get(f)
                if isinstance(value,str) and value.lstrip().startswith(('=','+','-','@')):value="'"+value
                if isinstance(value,str) and value.startswith(('\t','\r','\n')):value="'"+value
                safe[f]=value
            writer.writerow(safe)
        return out.getvalue()