"""Internal historical-research review. No lead creation, contact draft or send."""
from __future__ import annotations
from datetime import datetime, timezone
import json
import hashlib
from pathlib import Path
import re

from .price_marketing_discovery import _hash
from .price_marketing_enquiries import EnquiryError, EnquiryConflict, _text, _now
from .price_marketing_opportunities import _due, _today
from .price_marketing_qualification import load_proofs, PROOF_SOURCES, _integer
from .price_marketing_messages import QUESTIONS
from price_marketing_proof import _read, _pairs, _reject_constant

ROOT = Path(__file__).resolve().parents[1]
RESEARCH = 'business_setup/marketing/prospect-research.json'
DECISIONS = ('NEEDS_EVIDENCE','WEBSITE_HYPOTHESIS','AI_HYPOTHESIS','COMBINED_HYPOTHESIS','HOLD','DECLINED','EXCLUDED')
CONTACT = ('UNKNOWN','EXISTING_DRAFT_REPORTED','CONTACTED_REPORTED','DECLINED_REPORTED','OPTED_OUT_REPORTED')
SCHEMA = '''CREATE TABLE IF NOT EXISTS price_acquisition_reviews(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    research_id TEXT NOT NULL,
    revision INTEGER NOT NULL,
    binding_sha256 TEXT NOT NULL,
    source_json TEXT NOT NULL,
    proofs_json TEXT NOT NULL,
    assessment_json TEXT NOT NULL,
    owner TEXT NOT NULL,
    next_action TEXT NOT NULL,
    next_action_due_date TEXT NOT NULL,
    request_sha256 TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE(research_id,revision)
);'''
TRUTH = 'Internal research review only. Historical marketing observations are not AI/website buyer demand, inbound consent, qualified leads or current contact clearance. All outreach preparation and external actions remain blocked.'


def research(root):
    """One named bounded source; no URL fetch, legacy task execution or contact export."""
    root = Path(root).absolute()
    if root.resolve()!=root or not root.is_dir(): raise EnquiryError('Choose an ordinary research/package root.')
    try:
        raw = _read(root/RESEARCH); value = json.loads(raw, object_pairs_hook=_pairs, parse_constant=_reject_constant)
        rows = value['candidates']
        if (type(value.get('version')) is not int or value['version']!=1 or value.get('status')!='RESEARCH_ONLY_NOT_CONTACTED'
                or not isinstance(rows,list) or not 1<=len(rows)<=25 or type(value.get('candidate_count')) is not int
                or value['candidate_count']!=len(rows) or type(value.get('qualified_lead_count')) is not int or value['qualified_lead_count']!=0
                or not isinstance(value.get('external_actions'),dict) or set(value['external_actions'])!={'outreach_sent','forms_submitted','drafts_created_in_external_apps','schedules_created','crm_records_created_or_advanced'} or any(x is not False for x in value['external_actions'].values())): raise ValueError()
        result = {}; digest = hashlib.sha256(raw).hexdigest()
        for item in rows:
            key = item['research_id']; existing = item['existing_local_record']; stamp = item['checked_at_utc']
            if (not isinstance(key,str) or not re.fullmatch(r'[A-Z0-9][A-Z0-9-]{0,100}',key) or key in result
                    or not isinstance(existing,dict) or existing.get('new_lead') is not False
                    or not isinstance(stamp,str) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|\+00:00)',stamp)
                    or datetime.fromisoformat(stamp.replace('Z','+00:00'))>datetime.now(timezone.utc)): raise ValueError()
            result[key] = dict(research_id=key, business_name=_text(item['business_name'],'business_name',240,required=True),
                checked_at_utc=stamp, category=_text(item.get('category',''),'category',400,multiline=True),
                historical_status=_text(existing.get('historical_status','UNKNOWN'),'historical_status',100),
                historical_observation=_text(item.get('observed_possible_opening',{}).get('observation',''),'observation',2000,multiline=True),
                current_contact_clearance='UNKNOWN_NOT_RECONCILED', source_path=RESEARCH, research_sha256=digest,
                research_status='HISTORICAL_NOT_RECHECKED', new_lead=False)
        return result, digest
    except (OSError, ValueError, TypeError, KeyError, AttributeError, RecursionError):
        return {}, None


def assessment(value):
    fields={'decision','website_need','repeatable_task','buyer_interest','contact_state','exclusion_state','crm_reference','notes','proof_ids'}
    if not isinstance(value,dict) or set(value)!=fields: raise EnquiryError('Review fields are missing or unsupported; verified/contact/send flags are not accepted.')
    allowed={'decision':DECISIONS,'contact_state':CONTACT,'exclusion_state':('UNKNOWN','REPORTED_NONE','REPORTED_EXCLUDED')}
    allowed.update({k:('UNKNOWN','REPORTED_YES','REPORTED_NO') for k in ('website_need','repeatable_task','buyer_interest')})
    out={}
    for key,choices in allowed.items():
        if not isinstance(value[key],str) or value[key] not in choices: raise EnquiryError('Choose a supported '+key+'.')
        out[key]=value[key]
    out.update(crm_reference=_text(value['crm_reference'],'crm_reference',1000,multiline=True),notes=_text(value['notes'],'notes',1500,multiline=True))
    ids=value['proof_ids']
    if not isinstance(ids,list) or any(not isinstance(x,str) or x not in PROOF_SOURCES for x in ids) or len(set(ids))!=len(ids):
        raise EnquiryError('Choose distinct named local proof only.')
    out['proof_ids']=sorted(ids)
    if len(json.dumps(out,ensure_ascii=False).encode())>10000: raise EnquiryError('Keep internal review below 10,000 UTF-8 bytes.')
    return out


class AcquisitionStore:
    def __init__(self, store, root=ROOT):
        self.store=store;self.root=Path(root).absolute();research(self.root)
        with store._db() as db: db.executescript(SCHEMA)

    def _sources(self):
        sources,source_hash=research(self.root);proofs,proof_hash=load_proofs(self.root)
        return sources,proofs,_hash(dict(research=source_hash,proofs=proof_hash))

    def _record(self,row,current,sources):
        result=dict(row);result.pop('request_sha256')
        for name in ('source','proofs','assessment'): result[name]=json.loads(result.pop(name+'_json'))
        a=result['assessment']
        held=a['decision'] in {'HOLD','DECLINED','EXCLUDED'} or a['contact_state'] in {'DECLINED_REPORTED','OPTED_OUT_REPORTED'} or a['exclusion_state']=='REPORTED_EXCLUDED' or a['buyer_interest']=='REPORTED_NO'
        result.update(stale=row['binding_sha256']!=current or row['research_id'] not in sources,
            status='HELD_INTERNAL_REVIEW' if held else 'RESEARCH_REVIEW_UNVERIFIED',
            can_prepare_outreach=False,can_send=False,qualified_lead=False,buyer_verified=False,price_approved=False,
            external_actions=0,truth_boundary=TRUTH)
        return result

    def queue(self):
        sources,proofs,binding=self._sources()
        with self.store._db() as db:
            ids=[r[0] for r in db.execute('SELECT DISTINCT research_id FROM price_acquisition_reviews ORDER BY research_id LIMIT 100')]
        return dict(candidates=list(sources.values()),saved_research_ids=ids,source_available=bool(sources),binding_sha256=binding,
            proofs=proofs,questions=[dict(id=k,text=QUESTIONS[k]) for k in ('website','workflow','owner','systems','permissions','baseline')],truth_boundary=TRUTH)

    def bundle(self,research_id):
        if not isinstance(research_id,str) or not re.fullmatch(r'[A-Z0-9][A-Z0-9-]{0,100}',research_id): raise EnquiryError('Choose a named research identity.')
        sources,proofs,binding=self._sources()
        with self.store._db() as db:
            rows=db.execute('SELECT * FROM price_acquisition_reviews WHERE research_id=? ORDER BY revision DESC LIMIT 100',(research_id,)).fetchall()
        if research_id not in sources and not rows: raise EnquiryError('Research identity not found.')
        return dict(research_id=research_id,source=sources.get(research_id),binding_sha256=binding,proofs=proofs,
            latest=self._record(rows[0],binding,sources) if rows else None,
            history=[self._record(r,binding,sources) for r in rows],source_available=research_id in sources,truth_boundary=TRUTH)

    def save(self,research_id,*,expected_revision,expected_binding_sha256,owner,next_action,next_action_due_date,review):
        if not isinstance(research_id,str) or not re.fullmatch(r'[A-Z0-9][A-Z0-9-]{0,100}',research_id): raise EnquiryError('Choose a named research identity.')
        expected_revision=_integer(expected_revision,'expected_revision')
        if not isinstance(expected_binding_sha256,str) or not re.fullmatch(r'[0-9a-f]{64}',expected_binding_sha256): raise EnquiryError('Identify current research and proof before saving.')
        owner=_text(owner,'owner',240,required=True);next_action=_text(next_action,'next_action',1000,required=True,multiline=True)
        due=_due(next_action_due_date)
        clean=assessment(review)
        digest=_hash(dict(research_id=research_id,expected_revision=expected_revision,expected_binding_sha256=expected_binding_sha256,owner=owner,next_action=next_action,next_action_due_date=due,review=clean))
        sources,proofs,binding=self._sources()
        with self.store._db() as db:
            db.execute('BEGIN IMMEDIATE')
            prior=db.execute('SELECT * FROM price_acquisition_reviews WHERE research_id=? AND revision=?',(research_id,expected_revision+1)).fetchone()
            if prior:
                if prior['request_sha256']!=digest: raise EnquiryConflict('That research review revision has different content. Reload saved reviews.')
                return dict(duplicate=True,record=self._record(prior,binding,sources))
            if due<_today().isoformat(): raise EnquiryError('Choose today or a future next-action date (New York).')
            if research_id not in sources or binding!=expected_binding_sha256: raise EnquiryConflict('Research or proof is unavailable/changed. Reload before saving.')
            latest=db.execute('SELECT max(revision) FROM price_acquisition_reviews WHERE research_id=?',(research_id,)).fetchone()[0] or 0
            if latest!=expected_revision: raise EnquiryConflict('Research review changed. Reload saved reviews.')
            selected=[p for p in proofs if p['id'] in clean['proof_ids']]
            if any(p['status']!='AVAILABLE_LOCAL_RECORD' for p in selected): raise EnquiryError('A selected proof is unavailable. Review current evidence.')
            cursor=db.execute('INSERT INTO price_acquisition_reviews(research_id,revision,binding_sha256,source_json,proofs_json,assessment_json,owner,next_action,next_action_due_date,request_sha256,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)',
                (research_id,latest+1,binding,json.dumps(sources[research_id]),json.dumps(selected),json.dumps(clean),owner,next_action,due,digest,_now()))
            row=db.execute('SELECT * FROM price_acquisition_reviews WHERE id=?',(cursor.lastrowid,)).fetchone()
            return dict(duplicate=False,record=self._record(row,binding,sources))
