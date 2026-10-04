"""Explicit inventory of prepared samples. Never browse client records by path."""
from pathlib import Path
import hashlib
import sqlite3
from .sqlite_utils import connect
from datetime import datetime, timezone

CATALOG = [
 ('benchmark-a','Client benchmark','Asset A: service and scenario','benchmarks/lunch_studio/Asset_A_Service_and_Scenario.pdf','Fictional assumptions; not a forecast.'),
 ('benchmark-b','Client benchmark','Asset B: lunch promotion','benchmarks/lunch_studio/Asset_B_Lunch_Media_Concept.pdf','Fictional typography concept; no working ordering link.'),
 ('benchmark-c','Client benchmark','Asset C: owner pitch','benchmarks/lunch_studio/Asset_C_Personalized_Pitch.pdf','Fictional client details.'),
 ('benchmark-audit','Client benchmark','Audit and launch review','benchmarks/lunch_studio/Audit_and_Launch_Review.pdf','Fictional review checklist; no live business research.'),
 ('benchmark-page','Client benchmark','Landing-page source','benchmarks/lunch_studio/index.html','Local HTML draft; no form or payments. Download and inspect locally.'),
 ('content-guide','Content','Direct-order guide','content_pilot/first_batch/PM_C001_Direct_Order_Guide.pdf','Prepared draft; recheck dated platform guidance before publishing.'),
 ('content-post-1','Content','First caption','content_pilot/first_batch/PM_C001_Social_Post_1.pdf','Prepared draft; not published.'),
 ('content-post-2','Content','Second caption','content_pilot/first_batch/PM_C001_Social_Post_2.pdf','Prepared draft; not published.'),
 ('content-batch-two','Content','Three new content captions','pilot_preparation/02_Content_Batch_Two.pdf','Editorial review required; not published.'),
 ('acquisition-pilot','Operations','Acquisition scripts','pilot_preparation/01_Acquisition_Pilot.pdf','Fill verified prospect details before using.'),
 ('onboarding','Operations','Client onboarding and QA','pilot_preparation/04_Client_Onboarding_and_QA.pdf','Checklist; not an agreement or payment record.'),
 ('etsy-validation','Digital products','Product validation pilot','pilot_preparation/03_Etsy_Validation_Pilot.pdf','Demand and proposed price unvalidated.'),
 ('etsy-buyer','Digital products','Five-template buyer download','digital_products/corporate_lunch_listing/BUYER_DOWNLOAD.zip','Editable SVG sources and samples. Not Canva templates; no active QR or photos.'),
 ('etsy-listing','Digital products','Listing copy','digital_products/corporate_lunch_listing/LISTING_COPY.txt','Draft, not published. Price and demand unvalidated.'),
] + [('etsy-'+name,'Digital products',name.replace('_',' ').title()+' sample','digital_products/product_kit/'+name+'.pdf','Sample business details; replace before use.') for name in ('catering_menu','office_lunch_flyer','order_sign','social_post','social_story')]

class ReviewResources:
 def __init__(self,root,review_db=None):
  self.root=Path(root).resolve();self.entries={e[0]:e for e in CATALOG}
  self.review_db=Path(review_db) if review_db else None
  if self.review_db:
   self.review_db.parent.mkdir(parents=True,exist_ok=True)
   with self.connect() as con:
    con.execute('CREATE TABLE IF NOT EXISTS resource_reviews (id INTEGER PRIMARY KEY, resource_id TEXT NOT NULL, status TEXT NOT NULL, notes TEXT NOT NULL, sha256 TEXT NOT NULL, reviewed_at TEXT NOT NULL)')
    con.execute('CREATE TABLE IF NOT EXISTS resource_revision_tasks (review_id INTEGER PRIMARY KEY, status TEXT NOT NULL, notes TEXT NOT NULL, updated_at TEXT NOT NULL)')
 def connect(self):
  con=connect(self.review_db,timeout=5);con.row_factory=sqlite3.Row;return con
 def digest(self,path):return hashlib.sha256(path.read_bytes()).hexdigest()
 def latest_reviews(self):
  if not self.review_db:return {}
  with self.connect() as con:
   rows=con.execute('SELECT * FROM resource_reviews WHERE id IN (SELECT MAX(id) FROM resource_reviews GROUP BY resource_id)').fetchall()
  return {row['resource_id']:dict(row) for row in rows}
 def save_review(self,data):
  if not self.review_db:raise ValueError('Review storage is not configured')
  if not isinstance(data,dict) or set(data)!={'resource_id','status','notes','expected_sha256'}:raise ValueError('Invalid review fields')
  rid=data['resource_id'];status=data['status'];notes=data['notes'];expected=data['expected_sha256']
  if not isinstance(rid,str) or rid not in self.entries:raise ValueError('Unknown resource')
  if status not in ('UNREVIEWED','NEEDS_REVISION','READY_INTERNAL'):raise ValueError('Invalid review status')
  if not isinstance(notes,str) or len(notes)>2000:raise ValueError('Review notes must be text up to 2000 characters')
  if status=='NEEDS_REVISION' and not notes.strip():raise ValueError('Describe the required revision')
  path=self.resolve(rid);digest=self.digest(path)
  if expected!=digest:raise ValueError('File changed since this page loaded; reload and review the current file')
  with self.connect() as con:
   con.execute('INSERT INTO resource_reviews(resource_id,status,notes,sha256,reviewed_at) VALUES(?,?,?,?,?)',(rid,status,notes.strip(),digest,datetime.now(timezone.utc).isoformat()))
  return {'ok':True,'review':self.latest_reviews()[rid],'note':'Internal review only; no publishing, sending or client approval.'}
 def resolve(self,resource_id):
  if resource_id not in self.entries:raise KeyError('Unknown resource')
  relative=self.entries[resource_id][3];path=(self.root/relative).resolve()
  if not path.is_relative_to(self.root):raise ValueError('Resource outside workspace')
  if not path.is_file():raise FileNotFoundError('Prepared resource is unavailable in this build')
  return path
 def snapshot(self):
  items=[];reviews=self.latest_reviews()
  for rid,group,title,relative,note in CATALOG:
   try:path=self.resolve(rid);available=True;size=path.stat().st_size;digest=self.digest(path)
   except (OSError,ValueError):available=False;size=0;digest=None
   review=reviews.get(rid)
   effective='UNREVIEWED' if not review else (review['status'] if available and review['sha256']==digest else 'REVIEW_REQUIRED')
   items.append({'sha256':digest,'review':review,'review_status':effective,'id':rid,'group':group,'title':title,'note':note,'available':available,'bytes':size,'filename':Path(relative).name,'kind':Path(relative).suffix[1:]})
  return {'items':items,'note':'Prepared local reference files only. Availability is not publication or client approval.'}

 def revisions(self):
  """One actionable task per current revision request; never approval by task state."""
  tasks={}
  if self.review_db:
   with self.connect() as con:
    tasks={row['review_id']:dict(row) for row in con.execute('SELECT * FROM resource_revision_tasks')}
  items=[]
  for item in self.snapshot()['items']:
   review=item['review']
   if not review or review['status']!='NEEDS_REVISION':continue
   task=tasks.get(review['id'],{})
   state=('BLOCKED_MISSING' if not item['available'] else 'AWAITING_REVIEW' if item['sha256']!=review['sha256'] else task.get('status','OPEN'))
   items.append({'resource_id':item['id'],'review_id':review['id'],'title':item['title'],'group':item['group'],
    'requested_changes':review['notes'],'requested_at':review['reviewed_at'],'reviewed_sha256':review['sha256'],
    'current_sha256':item['sha256'],'status':state,'work_notes':task.get('notes',''),'updated_at':task.get('updated_at'),
    'available':item['available']})
  items.sort(key=lambda item:(item['requested_at'],item['resource_id']))
  return {'items':items,'counts':{state:sum(i['status']==state for i in items) for state in ('OPEN','IN_PROGRESS','AWAITING_REVIEW','BLOCKED_MISSING')},
   'note':'File changes require another internal review. Worklist status never approves or publishes files.'}
 def update_revision(self,data):
  if not self.review_db:raise ValueError('Review storage is not configured')
  if not isinstance(data,dict) or set(data)!={'resource_id','review_id','expected_sha256','status','notes'}:raise ValueError('Invalid revision fields')
  rid=data['resource_id'];review_id=data['review_id'];status=data['status'];notes=data['notes']
  if not isinstance(rid,str) or rid not in self.entries:raise ValueError('Unknown resource')
  if type(review_id) is not int or review_id<1:raise ValueError('Invalid revision request')
  if not isinstance(status,str) or status not in ('OPEN','IN_PROGRESS'):raise ValueError('Invalid task status')
  if not isinstance(notes,str) or len(notes)>2000:raise ValueError('Work notes must be text up to 2000 characters')
  digest=self.digest(self.resolve(rid))
  if digest!=data['expected_sha256']:raise ValueError('File changed; reload the worklist')
  with self.connect() as con:
   con.execute('BEGIN IMMEDIATE')
   review=con.execute('SELECT * FROM resource_reviews WHERE resource_id=? ORDER BY id DESC LIMIT 1',(rid,)).fetchone()
   if not review or review['id']!=review_id or review['status']!='NEEDS_REVISION':raise ValueError('Revision request changed; reload the worklist')
   if review['sha256']!=digest:raise ValueError('Revised file needs review on the shelf')
   con.execute('INSERT INTO resource_revision_tasks(review_id,status,notes,updated_at) VALUES(?,?,?,?) ON CONFLICT(review_id) DO UPDATE SET status=excluded.status,notes=excluded.notes,updated_at=excluded.updated_at',
    (review_id,status,notes.strip(),datetime.now(timezone.utc).isoformat()))
  return {'ok':True,'note':'Task updated; file review remains required.'}