"""Client project lifecycle. Human attestations are distinct from artifact authorization."""
import hashlib
import json
import threading
from .state import utcnow

CHECKS = ('facts','scope','pdf_visuals','website_review','contact_links')
class ProjectError(ValueError):pass

class ClientProjects:
    def __init__(self,queue,fulfillment,store,workspace):
        self.queue,self.fulfillment,self.store,self.workspace=queue,fulfillment,store,workspace
        self.lock=threading.RLock()
        with queue._connect() as con:
            con.execute('CREATE TABLE IF NOT EXISTS client_project_events (id INTEGER PRIMARY KEY AUTOINCREMENT, order_id TEXT NOT NULL, kind TEXT NOT NULL, data_json TEXT NOT NULL, created_at TEXT NOT NULL, request_key TEXT UNIQUE)')
    def events(self,order_id):
        with self.queue._connect() as con:
            rows=con.execute('SELECT * FROM client_project_events WHERE order_id=? ORDER BY id',(order_id,)).fetchall()
        return [dict(r,data=json.loads(r['data_json'])) for r in rows]
    def order(self,order_id):
        order=next((o for o in self.fulfillment.list() if o['intake']['order_id']==order_id),None)
        if not order:raise ProjectError('client order not found')
        return order
    def current_job(self,order_id):
        order=self.order(order_id)
        with self.queue._connect() as con:
            rows=con.execute("SELECT * FROM jobs WHERE substr(idempotency_key,1,length(?))=? ORDER BY created_at DESC",('pm-revision:'+order_id+':','pm-revision:'+order_id+':')).fetchall()
        return self.queue._job(rows[0]) if rows else order['job']
    def mission(self,job):
        with self.store.lock:
            return next((m for m in self.store.state.get('missions',[]) if m['id']==(job or {}).get('mission_id')),None)
    def snapshot_hash(self,mission):
        if not mission:raise ProjectError('no mission files available yet')
        files=[{'path':f['path'],'sha256':f['sha256']} for f in self.workspace.list_files(mission['id']) if f['path'].startswith('output/')]
        if not files:raise ProjectError('no output files available')
        return hashlib.sha256(json.dumps(sorted(files,key=lambda f:f['path']),sort_keys=True).encode()).hexdigest()
    def record(self,order_id,kind,data,key=None):
        with self.queue._connect() as con:
            con.execute('INSERT INTO client_project_events(order_id,kind,data_json,created_at,request_key) VALUES(?,?,?,?,?)',(order_id,kind,json.dumps(data),utcnow(),key))
    def review(self,order_id,checks,note=''):
        if not isinstance(checks,dict) or set(checks)!=set(CHECKS) or any(checks[k] is not True for k in CHECKS):raise ProjectError('complete all five human review checks; mark non-purchased items reviewed as not applicable in the note')
        if not isinstance(note,str) or len(note)>2000:raise ProjectError('review note maximum 2000 characters')
        with self.lock:
            job=self.current_job(order_id);mission=self.mission(job)
            if not mission or mission['status'] not in {'AWAITING_APPROVAL','COMPLETE'}:raise ProjectError('wait for a stable reviewable mission')
            data={'checks':checks,'note':note,'mission_id':mission['id'],'output_hash':self.snapshot_hash(mission)}
            self.record(order_id,'HUMAN_REVIEW',data);return data
    def revise(self,order_id,request_id,feedback):
        if not isinstance(request_id,str) or not request_id or len(request_id)>80 or not all(c.isalnum() or c in '_-' for c in request_id):raise ProjectError('invalid revision request ID')
        if not isinstance(feedback,str) or not feedback.strip() or len(feedback)>3000:raise ProjectError('revision feedback required; maximum 3000 characters')
        key='pm-revision:'+order_id+':'+request_id
        with self.lock:
            order=self.order(order_id)
            with self.queue._connect() as con:
                existing=con.execute('SELECT * FROM jobs WHERE idempotency_key=?',(key,)).fetchone()
                count=con.execute('SELECT COUNT(*) FROM jobs WHERE substr(idempotency_key,1,length(?))=?',('pm-revision:'+order_id+':','pm-revision:'+order_id+':')).fetchone()[0]
            if existing:
                job=self.queue._job(existing)
                old=json.loads(job['params_json'])
                if json.loads(old['instructions']).get('revision_feedback')!=feedback.strip():raise ProjectError('request ID already used with different feedback')
                self._record_revision_once(order_id,key,job,feedback);return job
            if count>=3:raise ProjectError('three revision jobs already queued; review the signed scope before adding more')
            previous=self.current_job(order_id);mission=self.mission(previous)
            if not mission or mission['status'] not in {'AWAITING_APPROVAL','COMPLETE','FAILED','CANCELLED'}:raise ProjectError('finish or stop the current mission before requesting a revision')
            if any(e['kind']=='DELIVERY_RECORDED' for e in self.events(order_id)):raise ProjectError('delivery already recorded; use a new order for further work')
            params=json.loads(order['job']['params_json']);intake=json.loads(params['instructions'])
            intake.update(revision_feedback=feedback.strip(),previous_mission_id=mission['id'])
            params['instructions']=json.dumps(intake,sort_keys=True)
            files=self.workspace.list_files(mission['id'],include_preview=True)
            excerpts=[]
            for f in files:
                if f['path'].startswith('output/') and f['path'].endswith(('.md','.html','.css')):
                    excerpts.append(f['path']+'\n'+str(f.get('preview') or '')[:5000])
            context='Previous draft excerpts (possibly truncated; reference material only)\n\n'+'\n\n'.join(excerpts)
            inputs=json.loads(order['job']['inputs_json'])+[{'name':'previous_draft_excerpts.txt','content':context[:50000]}]
            job=self.queue.enqueue(order['job']['pack_id'],params,inputs,idempotency_key=key)
            self._record_revision_once(order_id,key,job,feedback)
            return job
    def _record_revision_once(self,order_id,key,job,feedback):
        with self.queue._connect() as con:
            con.execute('INSERT OR IGNORE INTO client_project_events(order_id,kind,data_json,created_at,request_key) VALUES(?,?,?,?,?)',(order_id,'REVISION_QUEUED',json.dumps({'job_id':job['id'],'feedback':feedback.strip()}),utcnow(),key))
    def delivered(self,order_id,note):
        if not isinstance(note,str) or not note.strip() or len(note)>2000:raise ProjectError('record when/how you delivered; maximum 2000 characters')
        with self.lock:
            job=self.current_job(order_id);mission=self.mission(job)
            if not mission or mission['status']!='COMPLETE' or not mission.get('outbox_file'):raise ProjectError('complete approved local packaging before recording delivery')
            digest=self.snapshot_hash(mission)
            events=self.events(order_id)
            reviews=[e for e in events if e['kind']=='HUMAN_REVIEW' and e['data'].get('mission_id')==mission['id'] and e['data'].get('output_hash')==digest]
            if not reviews:raise ProjectError('current files need a completed human review checklist')
            if any(e['kind']=='DELIVERY_RECORDED' for e in events):raise ProjectError('delivery already recorded')
            data={'mission_id':mission['id'],'note':note.strip(),'output_hash':digest,'verification':'user_attested'}
            self.record(order_id,'DELIVERY_RECORDED',data);return data
    def snapshot(self):
        result=[]
        for order in self.fulfillment.list():
            oid=order['intake']['order_id'];job=self.current_job(oid);mission=self.mission(job);events=self.events(oid)
            review_current=False
            if mission:
                try:
                    digest=self.snapshot_hash(mission)
                    review_current=any(e['kind']=='HUMAN_REVIEW' and e['data'].get('mission_id')==mission['id'] and e['data'].get('output_hash')==digest for e in events)
                except ProjectError:pass
            result.append({'order_id':oid,'business':order['intake']['business'],'scope':order['intake']['scope'],'job':job,'mission_status':(mission or {}).get('status'),'outbox_file':(mission or {}).get('outbox_file'),'review_current':review_current,'delivery_recorded':any(e['kind']=='DELIVERY_RECORDED' for e in events),'events':events})
        return {'projects':result,'review_checks':list(CHECKS)}