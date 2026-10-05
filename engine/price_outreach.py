"""Reviewed Price Marketing asset-first emails. No external calls or sending."""
import base64
import hashlib
import json
import re
import sqlite3
import uuid
from contextlib import closing
from email.message import EmailMessage
from pathlib import Path
from datetime import datetime, timezone

WEBSITE='https://rileyfinnprice.wixsite.com/price-marketing'
HIHELLO='https://hihello.com/p/f3ef5729-fc83-4418-b4cf-d8431e12e6b0'
ASSETS=('asset_a_service_sheet.pdf','asset_b_media_concept.pdf')
MAX_BYTES=5*1024*1024
BODY="""Hey, this is Riley with Price Marketing. I put together a couple marketing pieces for {business} and wanted to share them with you.

I’ve attached them here so you can take a look. If you like the direction, reply here and we can talk about putting something together for your business.

Website: {website}

Save my contact: {hihello}

Riley Price
Price Marketing
727-337-8964"""

def sha(raw):return hashlib.sha256(raw).hexdigest()
def canonical(data):return json.dumps(data,sort_keys=True,ensure_ascii=False,separators=(',',':'))
def now():return datetime.now(timezone.utc).isoformat()

class PriceOutreach:
    def __init__(self,root,db,revenue,engine):
        self.root=Path(root).resolve();self.db=Path(db);self.revenue=revenue;self.engine=engine
        self.db.parent.mkdir(parents=True,exist_ok=True)
        with closing(self.connect()) as con,con:
            con.execute('CREATE TABLE IF NOT EXISTS price_outreach(id INTEGER PRIMARY KEY,payload TEXT NOT NULL,sha256 TEXT UNIQUE NOT NULL,status TEXT NOT NULL,review_note TEXT NOT NULL,created_at TEXT NOT NULL,approved_at TEXT)')
    def connect(self):
        con=sqlite3.connect(self.db,timeout=10);con.row_factory=sqlite3.Row;return con
    def material(self,pid,recipient):
        p=self.revenue.get(pid)
        name=p['business_name']
        if not isinstance(name,str) or not name.strip() or len(name)>180 or any(ord(c)<32 for c in name):raise ValueError('Invalid business name')
        if not isinstance(recipient,str) or not re.fullmatch(r'[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}',recipient):raise ValueError('Use one verified bare email address')
        if recipient.lower()!=(p.get('contact_email') or p.get('public_email') or '').strip().lower():raise ValueError('Recipient does not match this prospect record')
        if p.get('crm_stage')=='NOT_A_FIT':raise ValueError('Prospect is marked Not a fit')
        mid=p.get('mission_id')
        try:uuid.UUID(mid)
        except (ValueError,TypeError,AttributeError):raise ValueError('This business has no generated asset mission yet')
        with self.engine.store.lock:
            mission=next((dict(m) for m in self.engine.store.state['missions'] if m['id']==mid),None)
        if not mission or mission.get('step_in_progress') or mission.get('status') not in {'AWAITING_APPROVAL','COMPLETE','COMPLETED'}:raise ValueError('Wait for this business asset mission to reach review')
        if (mission.get('host_quality') or {}).get('decision')!='PASS':raise ValueError('Asset quality gate has not passed')
        if self.engine.runtime_mode=='simulation':raise ValueError('Simulation assets are not real outreach material')
        output=self.root/'runs'/mid/'workspace/output';resolved=output.resolve()
        if resolved!=output or not resolved.is_relative_to(self.root):raise ValueError('Unsafe asset workspace')
        assets=[]
        for filename in ASSETS:
            path=output/filename
            if path.is_symlink() or not path.is_file() or path.stat().st_size>MAX_BYTES:raise ValueError('Missing, unsafe or oversized reviewed PDF: '+filename)
            raw=path.read_bytes()
            if len(raw)>MAX_BYTES or not raw.startswith(b'%PDF-'):raise ValueError('Asset is not a supported PDF')
            assets.append({'filename':filename,'sha256':sha(raw),'bytes':len(raw),'content':base64.b64encode(raw).decode('ascii')})
        return {'prospect_id':pid,'business_name':name,'mission_id':mid,'to':recipient.lower(),'subject':'A couple marketing ideas for '+name,
            'body':BODY.format(business=name,website=WEBSITE,hihello=HIHELLO),'attachments':assets}
    def prepare(self,data):
        if not isinstance(data,dict) or set(data)!={'prospect_id','recipient','review_note','confirm'}:raise ValueError('Invalid preparation fields')
        if data['confirm']!='PREPARE REVIEWED OUTREACH':raise ValueError('Confirm you verified the recipient and reviewed both PDFs')
        note=data['review_note']
        if not isinstance(note,str) or not note.strip() or len(note)>2000:raise ValueError('Record how you verified the contact and checked the assets')
        payload=self.material(data['prospect_id'],data['recipient'])
        return self.save_pending(payload,note.strip())
    def save_pending(self,payload,note):
        encoded=canonical(payload);digest=sha(encoded.encode())
        with closing(self.connect()) as con,con:
            con.execute('INSERT OR IGNORE INTO price_outreach(payload,sha256,status,review_note,created_at) VALUES(?,?,\'PENDING_REVIEW\',?,?)',(encoded,digest,note,now()))
            row=con.execute('SELECT * FROM price_outreach WHERE sha256=?',(digest,)).fetchone()
        return self.public(row)
    def row(self,con,identity):
        if type(identity) is not int or identity<1:raise ValueError('Invalid queue ID')
        row=con.execute('SELECT * FROM price_outreach WHERE id=?',(identity,)).fetchone()
        if not row:raise ValueError('Queue item not found')
        return row
    def validate(self,row):
        if sha(row['payload'].encode())!=row['sha256']:raise ValueError('Stored email failed integrity check')
        payload=json.loads(row['payload'])
        if canonical(self.material(payload['prospect_id'],payload['to']))!=row['payload']:raise ValueError('Recipient, business or assets changed; prepare and review again')
        return payload
    def approve(self,data):
        if not isinstance(data,dict) or set(data)!={'id','expected_sha256','confirm'} or data['confirm']!='APPROVE OUTREACH HANDOFF':raise ValueError('Explicit email approval required')
        with closing(self.connect()) as con,con:
            con.execute('BEGIN IMMEDIATE');row=self.row(con,data['id'])
            if row['sha256']!=data['expected_sha256']:raise ValueError('Email changed; reload before approval')
            self.validate(row)
            con.execute('UPDATE price_outreach SET status=\'APPROVED_FOR_HANDOFF\',approved_at=COALESCE(approved_at,?) WHERE id=?',(now(),data['id']))
            return self.public(self.row(con,data['id']))
    def export(self,identity):
        with closing(self.connect()) as con:row=self.row(con,identity)
        if row['status']!='APPROVED_FOR_HANDOFF':raise ValueError('Review and approve the exact email first')
        payload=self.validate(row)
        msg=EmailMessage();msg['To']=payload['to'];msg['Subject']=payload['subject'];msg.set_content(payload['body'])
        for a in payload['attachments']:msg.add_attachment(base64.b64decode(a['content']),maintype='application',subtype='pdf',filename=a['filename'])
        return msg.as_bytes()
    def public(self,row):
        p=json.loads(row['payload']);p['attachments']=[{k:v for k,v in a.items() if k!='content'} for a in p['attachments']]
        truth='NOT_SENT'
        with closing(self.connect()) as con:
            if con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='price_send_plans'").fetchone():
                sent=con.execute('SELECT status FROM price_send_plans WHERE email_id=?',(row['id'],)).fetchone()
                if sent and sent['status'] in {'STARTED','SMTP_ACCEPTED','UNCERTAIN','FAILED'}:truth=sent['status']
        return dict(p,id=row['id'],sha256=row['sha256'],status=row['status'],review_note=row['review_note'],created_at=row['created_at'],truth=truth)
    def snapshot(self):
        with closing(self.connect()) as con:rows=con.execute('SELECT * FROM price_outreach ORDER BY id DESC LIMIT 200').fetchall()
        return {'items':[self.public(r) for r in rows],'prospects':[{'id':p['id'],'business_name':p['business_name'],'recipient':p.get('contact_email') or p.get('public_email') or ''} for p in self.revenue.list()],
            'truth':'Preparation, approval and EML export do not send email or create a Gmail draft. Check pipeline send receipts for actual dispatch status.'}
