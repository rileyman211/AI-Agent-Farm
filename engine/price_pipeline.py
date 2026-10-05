"""Scout -> existing asset workflow -> pending emails -> explicit SMTP send.

No background sending. Sender credentials stay in existing local connectors.
"""
import json
import threading
from contextlib import closing
from datetime import datetime, timedelta, timezone
from .price_outreach import canonical, sha, now, ASSETS

SENDER='Pricemarketing727@gmail.com'
EXCLUDED={"crystal nails","slizzy mcgee's","slizzy mcgees","super buffet"}

class PricePipeline:
    def __init__(self, desk, broker):
        self.desk=desk; self.revenue=desk.revenue; self.broker=broker
        self.lock=threading.RLock(); self.worker=None; self.stop_event=threading.Event(); self.last_error=''
        with closing(desk.connect()) as con, con:
            con.execute('CREATE TABLE IF NOT EXISTS price_pipeline_runs(id TEXT PRIMARY KEY, created_at TEXT NOT NULL)')
            con.execute('CREATE TABLE IF NOT EXISTS price_send_plans(email_id INTEGER PRIMARY KEY, plan TEXT NOT NULL, plan_hash TEXT NOT NULL, prospect_id TEXT NOT NULL, status TEXT NOT NULL, receipt TEXT, send_day TEXT)')
            con.execute("UPDATE price_send_plans SET status='UNCERTAIN' WHERE status='STARTED'")
    def start(self,data):
        if set(data)!={'area','quantity','asset_count','confirm'} or data['confirm']!='START PRICE ASSET PIPELINE':raise ValueError('Confirm the scout and asset workflow')
        if not isinstance(data['area'],str) or not data['area'].strip() or len(data['area'])>160:raise ValueError('Enter a local area')
        if type(data['quantity']) is not int or not 1<=data['quantity']<=30 or type(data['asset_count']) is not int or not 1<=data['asset_count']<=5:raise ValueError('Use 1-30 prospects and 1-5 asset sets')
        run=self.revenue.start_scout(data['area'],data['quantity'],"restaurants, automotive, contractors, local retail, local services; exclude Crystal Nails, Slizzy McGee's and Super Buffet",data['asset_count'],priority=65)
        with closing(self.desk.connect()) as con,con:con.execute('INSERT OR IGNORE INTO price_pipeline_runs VALUES(?,?)',(run['id'],now()))
        self.ensure_worker()
        return {'scout':run,'truth':'Finding and asset preparation started; sending remains a separate action.'}
    def ensure_worker(self):
        with self.lock:
            with closing(self.desk.connect()) as con:
                if not con.execute('SELECT 1 FROM price_pipeline_runs LIMIT 1').fetchone():return
            if self.worker and self.worker.is_alive():return
            self.worker=threading.Thread(target=self.loop,name='price-email-preparation',daemon=True);self.worker.start()
    def loop(self):
        while not self.stop_event.is_set():
            try:self.tick();self.last_error=''
            except Exception as exc:self.last_error=str(exc)[:500]
            self.stop_event.wait(30)
    def tick(self):
        with self.lock:
            with self.desk.engine.store.lock:missions=list(self.desk.engine.store.state['missions'])
            self.revenue.snapshot(missions)
            with closing(self.desk.connect()) as con:ids=[r['id'] for r in con.execute('SELECT id FROM price_pipeline_runs')]
            scout_missions=set()
            for identity in ids:
                run=self.revenue.get_scout_run(identity)
                if run.get('mission_id'):scout_missions.add(run['mission_id'])
            prepared=[];blocked=[]
            for p in self.revenue.list():
                if p.get('source_scout_mission_id') not in scout_missions:continue
                if p.get('crm_stage') in {'NOT_A_FIT','CLIENT'}:continue
                if p['business_name'].strip().lower().replace('’',"'") in EXCLUDED:continue
                recipient=p.get('contact_email') or p.get('public_email') or ''
                if not recipient:blocked.append({'business':p['business_name'],'reason':'No public email; no address guessed'});continue
                try:
                    if not p.get('source_urls') or not p.get('verified_gaps'):raise ValueError('Missing source-backed prospect evidence')
                    payload=self.desk.material(p['id'],recipient)
                    row=self.desk.save_pending(payload,'Automatically assembled from scout evidence and mission QA. Recipient ownership and PDF visual presentation still require your review. Sources: '+', '.join(str(u) for u in p['source_urls'])[:1500])
                    prepared.append(row['id'])
                except (ValueError,KeyError,OSError) as exc:blocked.append({'business':p['business_name'],'reason':str(exc)})
            return {'prepared_email_ids':prepared,'blocked':blocked,'truth':'Pending review only; no emails sent.'}
    def snapshot(self):
        with closing(self.desk.connect()) as con:
            runs=[dict(r) for r in con.execute('SELECT * FROM price_pipeline_runs ORDER BY created_at DESC')]
            sends=[{k:r[k] for k in ('email_id','status','plan_hash','send_day')} for r in con.execute('SELECT * FROM price_send_plans')]
        return {'sender':SENDER,'runs':runs,'sends':sends,'worker_running':bool(self.worker and self.worker.is_alive()),'last_error':self.last_error,'connectors':self.broker.status()['connectors'],'truth':'SMTP_ACCEPTED is not proof of delivery, reply or payment.'}
    def action(self,payload,connector_id,alias):
        if payload['business_name'].strip().lower().replace('’',"'") in EXCLUDED:raise ValueError('Previously cancelled lead excluded from this campaign')
        cfg=self.broker.connectors.get(connector_id) or {}
        if cfg.get('kind')!='smtp_email' or not cfg.get('enabled'):raise ValueError('Select an enabled SMTP email connector')
        if str(cfg.get('from_address') or '').lower()!=SENDER.lower():raise ValueError('Sender must be '+SENDER)
        if cfg.get('security') not in {'starttls','ssl'}:raise ValueError('Encrypted SMTP is required')
        if not any(r['id']==connector_id and r['ready'] for r in self.broker.status()['connectors']):raise ValueError('Sender credential is missing; configure it locally')
        action=self.broker.normalize_action(payload['mission_id'],{'kind':'email.send','connector_id':connector_id,'recipient_alias':alias,'subject':payload['subject'],'body':payload['body'],'attachment_paths':['output/'+n for n in ASSETS]})
        if action['to_address'].lower()!=payload['to']:raise ValueError('Allowlisted recipient does not match the reviewed business')
        if [a['sha256'] for a in action['attachments']]!=[a['sha256'] for a in payload['attachments']]:raise ValueError('PDF changed while planning')
        binding={'action':action,'sender':SENDER,'transport':{k:cfg.get(k) for k in ('host','port','security','from_address','username_env','password_env')}}
        return binding
    def plan_send(self,data):
        if set(data)!={'id','connector_id','recipient_alias'}:raise ValueError('Invalid send-plan fields')
        with self.lock,closing(self.desk.connect()) as con,con:
            row=self.desk.row(con,data['id'])
            if row['status']!='APPROVED_FOR_HANDOFF':raise ValueError('Review and approve the email and PDFs first')
            payload=self.desk.validate(row);binding=self.action(payload,data['connector_id'],data['recipient_alias']);digest=sha(canonical(binding).encode())
            old=con.execute('SELECT * FROM price_send_plans WHERE email_id=?',(row['id'],)).fetchone()
            if old and old['status']!='PLANNED':raise ValueError('Send already attempted; reconcile its receipt before any further action')
            con.execute("INSERT OR REPLACE INTO price_send_plans(email_id,plan,plan_hash,prospect_id,status) VALUES(?,?,?,?,'PLANNED')",(row['id'],canonical(binding),digest,payload['prospect_id']))
            return {'id':row['id'],'plan_hash':digest,'sender':SENDER,'to':payload['to'],'status':'PLANNED','truth':'Not sent'}
    def send(self,data):
        if set(data)!={'id','expected_plan_hash','confirm'} or data['confirm']!='SEND THIS PRICE EMAIL NOW':raise ValueError('Explicit send confirmation required')
        with self.lock:
            with closing(self.desk.connect()) as con,con:
                con.execute('BEGIN IMMEDIATE');row=self.desk.row(con,data['id']);plan=con.execute('SELECT * FROM price_send_plans WHERE email_id=?',(row['id'],)).fetchone()
                if not plan or plan['status']!='PLANNED':raise ValueError('No unattempted send plan; duplicates and uncertain retries are blocked')
                if plan['plan_hash']!=data['expected_plan_hash'] or sha(plan['plan'].encode())!=plan['plan_hash']:raise ValueError('Send plan changed')
                if row['status']!='APPROVED_FOR_HANDOFF':raise ValueError('Email is not approved')
                payload=self.desk.validate(row);binding=json.loads(plan['plan']);action=binding['action']
                if self.action(payload,action['connector_id'],action['recipient_alias'])!=binding:raise ValueError('Sender, recipient, transport or assets changed; plan again')
                if con.execute("SELECT 1 FROM price_send_plans WHERE prospect_id=? AND status IN ('STARTED','SMTP_ACCEPTED','UNCERTAIN')",(payload['prospect_id'],)).fetchone():raise ValueError('This prospect already has an accepted or unresolved send')
                if con.execute("SELECT 1 FROM price_send_plans s JOIN price_outreach e ON e.id=s.email_id WHERE json_extract(e.payload,'$.to')=? AND s.status IN ('STARTED','SMTP_ACCEPTED','UNCERTAIN')",(payload['to'],)).fetchone():raise ValueError('This recipient already has an accepted or unresolved send')
                day=now();cutoff=(datetime.now(timezone.utc)-timedelta(hours=24)).isoformat()
                if con.execute("SELECT COUNT(*) FROM price_send_plans WHERE send_day>=? AND status!='PLANNED'",(cutoff,)).fetchone()[0]>=5:raise ValueError('Pilot limit of five attempts per 24 hours reached')
                con.execute("UPDATE price_send_plans SET status='STARTED',send_day=? WHERE email_id=?",(day,row['id']))
            try:
                receipt=self.broker.execute_action(payload['mission_id'],action)
                status={'SUCCEEDED':'SMTP_ACCEPTED','FAILED':'FAILED','UNCERTAIN':'UNCERTAIN'}.get(receipt.get('status'),'UNCERTAIN')
            except Exception as exc:receipt={'error':str(exc)[:1000]};status='UNCERTAIN'
            with closing(self.desk.connect()) as con,con:con.execute('UPDATE price_send_plans SET status=?,receipt=? WHERE email_id=?',(status,canonical(receipt),row['id']))
            return {'id':row['id'],'status':status,'receipt':receipt,'truth':'SMTP acceptance does not establish delivery. Failed/uncertain sends are never automatically retried.'}
