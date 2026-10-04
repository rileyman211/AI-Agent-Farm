"""Prepare local publication copies from an approved, hash-checked outbox.
Records manually reported URLs; makes no outbound requests.
"""
import base64
import hashlib
import html
import io
import csv
import uuid
import json
import sqlite3
from .sqlite_utils import connect
import threading
import zipfile
from contextlib import closing
from datetime import datetime,timezone
from pathlib import Path
from urllib.parse import urlparse

REQUIRED=['output/guide.md','output/social_post_1.md','output/social_post_2.md','output/tracking_plan.md','output/publishing_checklist.md']

def digest(data):return hashlib.sha256(data).hexdigest()

def public_copy(text):
    # Keep substantive sources/citations, but remove the internal provenance marker.
    return '\n'.join(l for l in text.splitlines() if not l.strip().startswith('PROVENANCE:')).strip()+'\n'

class PublicationDesk:
    def __init__(self,path,outbox,drafts,store):
        self.path=Path(path);self.path.parent.mkdir(parents=True,exist_ok=True)
        self.outbox=Path(outbox).resolve();self.drafts=Path(drafts);self.drafts.mkdir(parents=True,exist_ok=True)
        self.store=store;self.lock=threading.RLock()
        with closing(self.db()) as c,c:
            c.execute('CREATE TABLE IF NOT EXISTS publication_results(id TEXT PRIMARY KEY, publication_id INTEGER NOT NULL, start_at TEXT NOT NULL, end_at TEXT NOT NULL, revision INTEGER NOT NULL, data TEXT NOT NULL)')
            c.execute('CREATE TABLE IF NOT EXISTS publication_results_audit(id INTEGER PRIMARY KEY, result_id TEXT, previous TEXT, updated TEXT, reason TEXT, timestamp TEXT)')
            c.execute('CREATE TABLE IF NOT EXISTS publication_bundles(mission_id TEXT PRIMARY KEY, data TEXT NOT NULL)')
            c.execute('CREATE TABLE IF NOT EXISTS publication_calendar(id TEXT PRIMARY KEY, mission_id TEXT NOT NULL, channel TEXT NOT NULL, piece TEXT NOT NULL, planned_at TEXT NOT NULL, state TEXT NOT NULL, revision INTEGER NOT NULL, reported_url TEXT, UNIQUE(mission_id,channel,piece,planned_at))')
            c.execute('CREATE TABLE IF NOT EXISTS calendar_audit(id INTEGER PRIMARY KEY, plan_id TEXT, action TEXT, previous TEXT, updated TEXT, reason TEXT, timestamp TEXT)')
            c.execute('CREATE TABLE IF NOT EXISTS reported_publications(id INTEGER PRIMARY KEY, mission_id TEXT, channel TEXT, url TEXT, reported_at TEXT, UNIQUE(mission_id,channel,url))')
    def db(self):
        c=connect(self.path);c.row_factory=sqlite3.Row;return c
    def snapshot(self,now=None):
        with self.lock,closing(self.db()) as c:
            moment=now or datetime.now(timezone.utc)
            calendar=[dict(r) for r in c.execute('SELECT * FROM publication_calendar ORDER BY planned_at,id')]
            for r in calendar:r['display_state']='DUE' if r['state']=='PLANNED' and datetime.fromisoformat(r['planned_at'])<=moment else r['state']
            audit=[dict(r) for r in c.execute('SELECT plan_id,action,reason,timestamp FROM calendar_audit ORDER BY id DESC LIMIT 100')]
            return {'results':[json.loads(r['data']) for r in c.execute('SELECT data FROM publication_results ORDER BY start_at,id')],'results_audit':[dict(r) for r in c.execute('SELECT result_id,reason,timestamp FROM publication_results_audit ORDER BY id DESC LIMIT 100')],'calendar':calendar,'calendar_audit':audit,'due_count':sum(r['display_state']=='DUE' for r in calendar),'bundles':[json.loads(r['data']) for r in c.execute('SELECT data FROM publication_bundles')],'reported_publications':[dict(r) for r in c.execute('SELECT * FROM reported_publications ORDER BY id DESC')],'note':'URLs are manually reported, not independently verified. Dates are local plans; nothing posts automatically. URLs are not independently verified.'}
    def prepare(self,mission_id):
        with self.lock:
            with self.store.lock:
                mission=next((json.loads(json.dumps(m)) for m in self.store.state.get('missions',[]) if m['id']==mission_id),None)
            if not mission or mission.get('workflow_id')!='content_affiliate_pilot' or mission.get('status')!='COMPLETE':raise ValueError('A completed content mission is required')
            approval=mission.get('approval') or {}
            if approval.get('status')!='APPROVED' or (mission.get('host_quality') or {}).get('decision')!='PASS':raise ValueError('Approved content with host QA PASS is required')
            if not mission_id.replace('-','').isalnum() or len(mission_id)>100:raise ValueError('Invalid mission ID')
            name=mission.get('outbox_file')
            if not isinstance(name,str) or Path(name).name!=name:raise ValueError('Invalid outbox reference')
            source=(self.outbox/name).resolve()
            if source.parent!=self.outbox or source.stat().st_size>10*1024*1024:raise ValueError('Invalid or oversized source bundle')
            raw=source.read_bytes();source_hash=digest(raw)
            expected={r['path']:r for r in approval.get('snapshot',{}).get('outputs',[])}
            with zipfile.ZipFile(io.BytesIO(raw)) as z:
                names=z.namelist()
                if len(names)!=len(set(names)):raise ValueError('Duplicate source ZIP entries')
                if any(z.getinfo(n).file_size>2*1024*1024 for n in names):raise ValueError('Oversized ZIP entry')
                for path in REQUIRED:
                    if path not in expected or path not in names:raise ValueError('Missing approved content output: '+path)
                texts={}
                for path,row in expected.items():
                    data=z.read(path)
                    if digest(data)!=row['sha256'] or len(data)!=row['size']:raise ValueError('Approved output changed: '+path)
                    if path in REQUIRED:texts[path]=data.decode('utf-8')
            simulation=any(s.get('provider')=='simulation' for s in mission.get('steps',[])) or any('Simulation fixture' in text for text in texts.values())
            with closing(self.db()) as c:
                existing=c.execute('SELECT data FROM publication_bundles WHERE mission_id=?',(mission_id,)).fetchone()
            if existing:
                prior=json.loads(existing['data'])
                if prior['source_sha256']!=source_hash:raise ValueError('Source bundle changed since preparation')
                self.download(mission_id)
                return prior
            public_files={}
            for key,new_name in [('output/guide.md','article.md'),('output/social_post_1.md','social_post_1.txt'),('output/social_post_2.md','social_post_2.txt')]:
                text=public_copy(texts[key]);text=('REVIEW ONLY - SIMULATION EXAMPLE\n\n'+text) if simulation else text
                public_files[new_name]=text.encode()
            article=public_files['article.md'].decode()
            public_files['article_preview.html']=('<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>Content review</title><style>body{max-width:760px;margin:48px auto;padding:20px;font:17px/1.6 system-ui;color:#0f172a;background:#f8fafc}pre{white-space:pre-wrap;font:inherit}</style></head><body><h1>Article review</h1><pre>'+html.escape(article)+'</pre></body></html>').encode()
            public_files['tracking_plan.md']=texts['output/tracking_plan.md'].encode()
            public_files['publishing_checklist.md']=texts['output/publishing_checklist.md'].encode()
            public_files['README.txt']=('LOCAL PUBLICATION PREPARATION ONLY\n'+('SIMULATION - DO NOT PUBLISH\n' if simulation else 'Review adapted copy before posting.\n')+'Article and captions preserve cited sources. Internal provenance markers are removed from public copies; originals remain in the approved source ZIP.\nHTML preview displays Markdown as escaped text; it is not a deployed website or CMS import.\nNo account, API key, automatic posting or revenue is configured. Report the actual public URL after manually publishing.\n').encode()
            manifest={'mission_id':mission_id,'source_sha256':source_hash,'publishable':not simulation,'files':{name:digest(data) for name,data in public_files.items()}}
            public_files['publication_manifest.json']=json.dumps(manifest,indent=2).encode()
            buf=io.BytesIO()
            with zipfile.ZipFile(buf,'w',zipfile.ZIP_DEFLATED) as z:
                for name,data in public_files.items():z.writestr(name,data)
            filename=mission_id+'_publication.zip';data=buf.getvalue();(self.drafts/filename).write_bytes(data)
            result={'mission_id':mission_id,'title':mission.get('title'),'filename':filename,'sha256':digest(data),'source_sha256':source_hash,'publishable':not simulation,'state':'STAGED_NOT_PUBLISHED','created_at':datetime.now(timezone.utc).isoformat()}
            with closing(self.db()) as c,c:c.execute('INSERT INTO publication_bundles VALUES(?,?)',(mission_id,json.dumps(result)))
            return result
    def download(self,mission_id):
        with self.lock,closing(self.db()) as c:
            row=c.execute('SELECT data FROM publication_bundles WHERE mission_id=?',(mission_id,)).fetchone()
            if not row:raise ValueError('No prepared bundle')
            record=json.loads(row['data']);data=(self.drafts/record['filename']).read_bytes()
            if digest(data)!=record['sha256']:raise ValueError('Prepared bundle changed; download blocked')
            return {'filename':record['filename'],'base64':base64.b64encode(data).decode()}
    def report(self,data):
        mid=str(data.get('mission_id') or '');channel=str(data.get('channel') or '').strip();url=str(data.get('url') or '').strip()
        if data.get('confirmed_manual_publication') is not True:raise ValueError('Confirm that you manually published this content')
        if not channel or len(channel)>80 or len(url)>2000:raise ValueError('Valid channel and URL are required')
        u=urlparse(url)
        if u.scheme!='https' or not u.hostname or u.username or u.password:raise ValueError('Use a public HTTPS publication URL without credentials')
        with self.lock,closing(self.db()) as c,c:
            row=c.execute('SELECT data FROM publication_bundles WHERE mission_id=?',(mid,)).fetchone()
            if not row or not json.loads(row['data'])['publishable']:raise ValueError('A nonsimulation prepared bundle is required')
            self.download(mid)
            plan=None
            if data.get('calendar_id'):
                plan=c.execute('SELECT * FROM publication_calendar WHERE id=?',(str(data['calendar_id']),)).fetchone()
                if not plan or plan['mission_id']!=mid or plan['channel']!=channel or plan['state'] not in ('PLANNED','PUBLICATION_REPORTED'):raise ValueError('Publication does not match an active calendar item')
                if plan['state']=='PUBLICATION_REPORTED' and plan['reported_url']!=url:raise ValueError('Calendar item already reported with another URL')
            c.execute('INSERT OR IGNORE INTO reported_publications(mission_id,channel,url,reported_at) VALUES(?,?,?,?)',(mid,channel,url,datetime.now(timezone.utc).isoformat()))
            if plan and plan['state']=='PLANNED':
                updated=dict(plan);updated.update(state='PUBLICATION_REPORTED',reported_url=url,revision=plan['revision']+1)
                c.execute("UPDATE publication_calendar SET state='PUBLICATION_REPORTED',reported_url=?,revision=revision+1 WHERE id=?",(url,plan['id']))
                self._calendar_audit(c,plan['id'],'REPORT',dict(plan),updated,'Manually confirmed publication')
        return {'mission_id':mid,'channel':channel,'url':url,'state':'PUBLICATION_REPORTED','verified_live':False}

    @staticmethod
    def _aware_date(value):
        try: date=datetime.fromisoformat(str(value).replace('Z','+00:00'))
        except (TypeError,ValueError):raise ValueError('Use an ISO date and time with a timezone offset')
        if date.tzinfo is None or date.utcoffset() is None:raise ValueError('Timezone offset is required')
        return date.astimezone(timezone.utc).isoformat()
    @staticmethod
    def _calendar_audit(c,plan_id,action,previous,updated,reason):
        c.execute('INSERT INTO calendar_audit(plan_id,action,previous,updated,reason,timestamp) VALUES(?,?,?,?,?,?)',(plan_id,action,json.dumps(previous),json.dumps(updated),reason,datetime.now(timezone.utc).isoformat()))
    def plan(self,data):
        mid=str(data.get('mission_id') or '');channel=str(data.get('channel') or '').strip();piece=str(data.get('piece') or '')
        if not channel or len(channel)>80 or piece not in ('article','social_post_1','social_post_2'):raise ValueError('Choose a channel and article or social post')
        planned_at=self._aware_date(data.get('planned_at'))
        with self.lock,closing(self.db()) as c,c:
            bundle=c.execute('SELECT data FROM publication_bundles WHERE mission_id=?',(mid,)).fetchone()
            if not bundle or not json.loads(bundle['data'])['publishable']:raise ValueError('Prepare nonsimulation approved content before planning a publication')
            self.download(mid)
            previous=c.execute('SELECT * FROM publication_calendar WHERE mission_id=? AND channel=? AND piece=? AND planned_at=?',(mid,channel,piece,planned_at)).fetchone()
            if previous:return dict(previous)
            result={'id':uuid.uuid4().hex,'mission_id':mid,'channel':channel,'piece':piece,'planned_at':planned_at,'state':'PLANNED','revision':1,'reported_url':None}
            c.execute('INSERT INTO publication_calendar VALUES(?,?,?,?,?,?,?,?)',tuple(result.values()))
            self._calendar_audit(c,result['id'],'PLAN',None,result,'Initial publication plan')
        return result
    def revise_plan(self,data):
        action=data.get('action');reason=data.get('reason');expected=data.get('expected_revision')
        if action not in ('RESCHEDULE','CANCEL') or not isinstance(reason,str) or not reason.strip() or len(reason)>1000:raise ValueError('Choose RESCHEDULE or CANCEL and supply a reason')
        planned_at=self._aware_date(data.get('planned_at')) if action=='RESCHEDULE' else None
        with self.lock,closing(self.db()) as c,c:
            c.execute('BEGIN IMMEDIATE')
            row=c.execute('SELECT * FROM publication_calendar WHERE id=?',(str(data.get('id') or ''),)).fetchone()
            if not row or row['state']!='PLANNED':raise ValueError('Only a planned calendar item can be changed')
            if isinstance(expected,bool) or not isinstance(expected,int) or expected!=row['revision']:raise ValueError('Stale revision; reload the calendar')
            updated=dict(row);updated['revision']+=1
            if action=='CANCEL':updated['state']='CANCELLED'
            else:updated['planned_at']=planned_at
            try:c.execute('UPDATE publication_calendar SET state=?,planned_at=?,revision=? WHERE id=?',(updated['state'],updated['planned_at'],updated['revision'],row['id']))
            except sqlite3.IntegrityError:raise ValueError('Another item already has this date, channel and piece')
            self._calendar_audit(c,row['id'],action,dict(row),updated,reason.strip())
        return updated
    def calendar_csv(self):
        rows=self.snapshot()['calendar'];out=io.StringIO(newline='')
        fields=['id','mission_id','channel','piece','planned_at','display_state','revision','reported_url']
        writer=csv.DictWriter(out,fieldnames=fields);writer.writeheader()
        for r in rows:
            values={}
            for f in fields:
                v=r.get(f)
                if isinstance(v,str) and (v.lstrip().startswith(('=','+','-','@')) or v.startswith(('\t','\r','\n'))):v="'"+v
                values[f]=v
            writer.writerow(values)
        return out.getvalue()

    def record_results(self,data):
        """Manually observed interval totals. Never combine overlapping snapshots."""
        start=self._aware_date(data.get('start_at'));end=self._aware_date(data.get('end_at'))
        if datetime.fromisoformat(start)>=datetime.fromisoformat(end):raise ValueError('End must be after start; end is exclusive')
        if datetime.fromisoformat(end)>datetime.now(timezone.utc):raise ValueError('Results cannot include a future period')
        evidence=data.get('evidence');reason=data.get('reason')
        if not isinstance(evidence,str) or not evidence.strip() or len(evidence)>2000:raise ValueError('Describe the measurement source')
        if data.get('confirmed_observed') is not True:raise ValueError('Confirm these are observed measurements')
        metrics={}
        for name in ('visits','clicks','audit_inquiries'):
            value=data.get(name)
            if value in (None,''):metrics[name]=None;continue
            if isinstance(value,bool):raise ValueError('Counts must be whole nonnegative numbers')
            if isinstance(value,str) and value.isascii() and value.isdigit():value=int(value)
            if not isinstance(value,int) or value<0 or value>10**12:raise ValueError('Counts must be whole nonnegative numbers')
            metrics[name]=value
        pub=data.get('publication_id')
        if isinstance(pub,str) and pub.isascii() and pub.isdigit():pub=int(pub)
        if isinstance(pub,bool) or not isinstance(pub,int):raise ValueError('Select a reported publication')
        with self.lock,closing(self.db()) as c,c:
            c.execute('BEGIN IMMEDIATE')
            publication=c.execute('SELECT * FROM reported_publications WHERE id=?',(pub,)).fetchone()
            if not publication:raise ValueError('Select a reported publication')
            previous=None;rid=data.get('id') or uuid.uuid4().hex;revision=1
            if data.get('id'):
                row=c.execute('SELECT * FROM publication_results WHERE id=?',(rid,)).fetchone()
                if not row or row['publication_id']!=pub:raise ValueError('Result does not match publication')
                expected=data.get('expected_revision')
                if isinstance(expected,bool) or not isinstance(expected,int) or expected!=row['revision']:raise ValueError('Stale revision; reload results')
                if not isinstance(reason,str) or not reason.strip() or len(reason)>1000:raise ValueError('Supply a correction reason')
                previous=json.loads(row['data']);revision=row['revision']+1
            if c.execute('SELECT 1 FROM publication_results WHERE publication_id=? AND id!=? AND start_at<? AND end_at>?',(pub,rid,end,start)).fetchone():raise ValueError('Overlapping period; correct the existing result instead')
            visits=metrics['visits'];inquiries=metrics['audit_inquiries']
            result=dict(id=rid,publication_id=pub,channel=publication['channel'],url=publication['url'],start_at=start,end_at=end,revision=revision,**metrics,evidence=evidence.strip(),verified=False,inquiry_rate_percent=round(inquiries/visits*100,2) if visits and inquiries is not None else None)
            c.execute('INSERT OR REPLACE INTO publication_results VALUES(?,?,?,?,?,?)',(rid,pub,start,end,revision,json.dumps(result)))
            c.execute('INSERT INTO publication_results_audit(result_id,previous,updated,reason,timestamp) VALUES(?,?,?,?,?)',(rid,json.dumps(previous),json.dumps(result),reason.strip() if previous else 'Initial observed measurement',datetime.now(timezone.utc).isoformat()))
        return result

    def results_csv(self):
        fields=['id','publication_id','channel','url','start_at','end_at','revision','visits','clicks','audit_inquiries','inquiry_rate_percent','evidence','verified']
        out=io.StringIO(newline='');writer=csv.DictWriter(out,fieldnames=fields);writer.writeheader()
        for row in self.snapshot()['results']:
            values={f:row.get(f) for f in fields}
            for f,v in values.items():
                if isinstance(v,str) and (v.lstrip().startswith(('=','+','-','@')) or v.startswith(('\t','\r','\n'))):values[f]="'"+v
            writer.writerow(values)
        return out.getvalue()