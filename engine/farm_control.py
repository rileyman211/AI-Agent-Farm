"""ULTRON v0.17 money-lane control plane.

The control plane does not fake completion. It combines host-derived subsystem state with
explicit operator-reported external checkpoints and emits one concrete next action per lane.
"""
from __future__ import annotations

import json
import re
import sqlite3
from .sqlite_utils import connect
import threading
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

from .digital_product import validate as validate_digital_product
from .external_evidence import ExternalEvidenceError


class FarmControlError(ValueError):
    pass


def _now(): return datetime.now(timezone.utc).isoformat()

CHECKPOINTS = {
    'github_repository_ready': ('GITHUB REPOSITORY READY', 'GitHub repository is available to the operator for remote CI/push.'),
    'etsy_seller_ready': ('ETSY SELLER READY', 'Etsy seller signup/identity/billing/2FA is complete.'),
    'content_channel_ready': ('CONTENT CHANNEL READY', 'At least one publication channel is available for manual publishing.'),
    'affiliate_program_ready': ('AFFILIATE PROGRAM READY', 'At least one affiliate program/account is available and its terms were reviewed.'),
}

class FarmControlPlane:
    def __init__(self, root, db_path, store, revenue, conversion, readiness, packs, marketplace=None, *, affiliate=None, content=None, publication=None, client_projects=None, client_delivery=None, revision_acceptance=None, evidence_vault=None, renewal_ledger=None, active_cash=None, buyer_scout=None):
        self.root=Path(root).resolve();self.path=Path(db_path);self.path.parent.mkdir(parents=True,exist_ok=True)
        self.store,self.revenue,self.conversion,self.readiness,self.packs,self.marketplace=store,revenue,conversion,readiness,packs,marketplace
        self.affiliate,self.content,self.publication=affiliate,content,publication
        self.client_projects,self.client_delivery,self.revision_acceptance=client_projects,client_delivery,revision_acceptance
        self.evidence_vault=evidence_vault
        self.renewal_ledger=renewal_ledger
        self.active_cash=active_cash
        self.buyer_scout=buyer_scout
        self.lock=threading.RLock()
        with closing(self.db()) as c,c:
            c.execute('''CREATE TABLE IF NOT EXISTS farm_checkpoints(
                key TEXT PRIMARY KEY, reference TEXT NOT NULL, note TEXT NOT NULL,
                reported_at TEXT NOT NULL, verified INTEGER NOT NULL DEFAULT 0)''')
            c.execute('''CREATE TABLE IF NOT EXISTS farm_checkpoint_audit(
                id INTEGER PRIMARY KEY AUTOINCREMENT,key TEXT NOT NULL,action TEXT NOT NULL,
                data TEXT NOT NULL,created_at TEXT NOT NULL)''')
            columns={r['name'] for r in c.execute('PRAGMA table_info(farm_checkpoints)')}
            if 'evidence_id' not in columns:
                c.execute('ALTER TABLE farm_checkpoints ADD COLUMN evidence_id TEXT')
    def db(self):
        c=connect(self.path);c.row_factory=sqlite3.Row;return c
    def _reference(self,key,value):
        value=str(value or '').strip()
        if not value or len(value)>500 or any(ord(ch)<32 for ch in value):raise FarmControlError('Checkpoint reference is required and must not contain credentials')
        if any(token in value.lower() for token in ('token=','api_key','apikey','password=','secret=')):raise FarmControlError('Do not store credentials or secrets in checkpoint references')
        if key in {'github_repository_ready','etsy_seller_ready'}:
            u=urlparse(value)
            allowed={'github.com'} if key=='github_repository_ready' else {'etsy.com','www.etsy.com'}
            if u.scheme!='https' or (u.hostname or '').lower().rstrip('.') not in allowed or u.username or u.password:
                raise FarmControlError('Use the public HTTPS account/repository URL without credentials')
        return value
    def record_checkpoint(self,data):
        required={'key','reference','note','confirm'}
        if not isinstance(data,dict) or set(data)!=required:raise FarmControlError('Invalid checkpoint fields')
        key=str(data['key'] or '')
        if key not in CHECKPOINTS:raise FarmControlError('Unknown farm checkpoint')
        exact,desc=CHECKPOINTS[key]
        if data['confirm']!=exact:raise FarmControlError(f'Checkpoint requires confirm="{exact}"')
        reference=self._reference(key,data['reference']);note=str(data['note'] or '').strip()
        if len(note)>2000:raise FarmControlError('Checkpoint note maximum 2000 characters')
        now=_now();record={'key':key,'reference':reference,'note':note,'reported_at':now,'verified':0,'evidence_id':None}
        with self.lock,closing(self.db()) as c,c:
            old=c.execute('SELECT * FROM farm_checkpoints WHERE key=?',(key,)).fetchone()
            if old:
                old=dict(old)
                if old['reference']==reference and old['note']==note:return self._public_checkpoint(old)
                raise FarmControlError('Checkpoint already exists; clear it before replacing the reference')
            c.execute('INSERT INTO farm_checkpoints(key,reference,note,reported_at,verified,evidence_id) VALUES(:key,:reference,:note,:reported_at,:verified,:evidence_id)',record)
            c.execute('INSERT INTO farm_checkpoint_audit(key,action,data,created_at) VALUES(?,?,?,?)',(key,'REPORTED',json.dumps({'reference':reference,'note':note,'verified':False}),now))
        return self._public_checkpoint(record)
    def attest_checkpoint(self,data):
        if not isinstance(data,dict) or set(data)!={'key','evidence_id','confirm'}:raise FarmControlError('Invalid evidence attestation fields')
        key=str(data['key'] or '')
        if key not in CHECKPOINTS:raise FarmControlError('Unknown farm checkpoint')
        if self.evidence_vault is None:raise FarmControlError('External evidence vault is unavailable')
        exact=f"ATTEST {CHECKPOINTS[key][0]} EVIDENCE"
        if data['confirm']!=exact:raise FarmControlError(f'Attestation requires confirm="{exact}"')
        evidence_id=str(data['evidence_id'] or '').strip()
        try: evidence=self.evidence_vault.verify(evidence_id)
        except ExternalEvidenceError as exc: raise FarmControlError(str(exc)) from exc
        if evidence.get('checkpoint_key')!=key:raise FarmControlError('Evidence belongs to a different checkpoint')
        if not (evidence.get('integrity') or {}).get('ok'):raise FarmControlError('Evidence integrity check failed')
        with self.lock,closing(self.db()) as c,c:
            row=c.execute('SELECT * FROM farm_checkpoints WHERE key=?',(key,)).fetchone()
            if not row:raise FarmControlError('Record the operator checkpoint before attesting its evidence')
        try: attested=self.evidence_vault.mark_attested(evidence_id)
        except ExternalEvidenceError as exc: raise FarmControlError(str(exc)) from exc
        now=_now()
        with self.lock,closing(self.db()) as c,c:
            c.execute('UPDATE farm_checkpoints SET verified=1,evidence_id=? WHERE key=?',(evidence_id,key))
            c.execute('INSERT INTO farm_checkpoint_audit(key,action,data,created_at) VALUES(?,?,?,?)',
                      (key,'EVIDENCE_ATTESTED',json.dumps({'evidence_id':evidence_id,'sha256':attested.get('sha256'),'verification_basis':'OPERATOR_ATTESTED_WITH_HASHED_EVIDENCE'}),now))
            row=c.execute('SELECT * FROM farm_checkpoints WHERE key=?',(key,)).fetchone()
        return self._public_checkpoint(dict(row))
    def clear_checkpoint(self,data):
        if not isinstance(data,dict) or set(data)!={'key','reason','confirm'}:raise FarmControlError('Invalid clear fields')
        key=str(data['key'] or '')
        if key not in CHECKPOINTS:raise FarmControlError('Unknown farm checkpoint')
        if data['confirm']!='CLEAR CHECKPOINT':raise FarmControlError('Clearing requires confirm="CLEAR CHECKPOINT"')
        reason=str(data['reason'] or '').strip()
        if not reason or len(reason)>1000:raise FarmControlError('Clear reason is required')
        with self.lock,closing(self.db()) as c,c:
            row=c.execute('SELECT * FROM farm_checkpoints WHERE key=?',(key,)).fetchone()
            if not row:raise FarmControlError('Checkpoint is not currently recorded')
            c.execute('DELETE FROM farm_checkpoints WHERE key=?',(key,))
            c.execute('INSERT INTO farm_checkpoint_audit(key,action,data,created_at) VALUES(?,?,?,?)',(key,'CLEARED',json.dumps({'reason':reason,'previous_reference':row['reference']}),_now()))
        return {'ok':True,'key':key}
    def _public_checkpoint(self,row):
        row=dict(row);row['verified']=bool(row['verified']);row['description']=CHECKPOINTS[row['key']][1]
        row.setdefault('evidence_id',None);row['verification_basis']='OPERATOR_ATTESTED_WITH_HASHED_EVIDENCE' if row['verified'] else 'OPERATOR_REPORTED_UNVERIFIED'
        row['evidence_integrity']=None;row['evidence_freshness']=None
        if row['verified']:
            if not row.get('evidence_id') or self.evidence_vault is None:
                row['verified']=False;row['verification_basis']='ATTESTATION_INCOMPLETE';row['evidence_integrity']=False
            else:
                try:
                    checked=self.evidence_vault.verify(row['evidence_id'])
                    ok=bool((checked.get('integrity') or {}).get('ok'))
                    freshness=checked.get('freshness') or {}
                    status=checked.get('status')
                except Exception:
                    ok=False;freshness={};status=None
                row['evidence_integrity']=ok;row['evidence_freshness']=freshness
                if not ok:
                    row['verified']=False;row['verification_basis']='EVIDENCE_INTEGRITY_FAILED'
                elif status!='OPERATOR_ATTESTED_WITH_EVIDENCE':
                    row['verified']=False;row['verification_basis']='ATTESTATION_INCOMPLETE'
                elif not bool(freshness.get('fresh')):
                    row['verified']=False;row['verification_basis']='EVIDENCE_ATTESTATION_STALE'
        return row
    def _checkpoints(self):
        with closing(self.db()) as c:
            rows={r['key']:self._public_checkpoint(dict(r)) for r in c.execute('SELECT * FROM farm_checkpoints')}
            audit=[dict(r) for r in c.execute('SELECT key,action,data,created_at FROM farm_checkpoint_audit ORDER BY id DESC LIMIT 100')]
        return rows,audit
    def _checkpoint_catalog(self, checkpoints):
        rows=[]
        for key,(confirm,description) in CHECKPOINTS.items():
            current=checkpoints.get(key)
            rows.append({
                'key':key,
                'description':description,
                'confirm':confirm,
                'recorded':bool(current),
                'reference':(current or {}).get('reference'),
                'reported_at':(current or {}).get('reported_at'),
                'verified':bool(current.get('verified')) if current else None,
                'evidence_id':(current or {}).get('evidence_id'),
                'evidence_integrity':(current or {}).get('evidence_integrity'),
                'evidence_freshness':(current or {}).get('evidence_freshness'),
                'verification_basis':(current or {}).get('verification_basis'),
                'attest_confirm':f"ATTEST {confirm} EVIDENCE",
            })
        return rows

    @staticmethod
    def _priority_queue(lanes, global_dependencies):
        rank={
            'BLOCKED_INTERNAL':10,
            'READY_TO_RUN':20,
            'READY_TO_PUBLISH':20,
            'ACTIVE':30,
            'WAITING_UPSTREAM':40,
            'BLOCKED_EXTERNAL_ACCOUNT':50,
            'BLOCKED_EXTERNAL_EVIDENCE':50,
            'BLOCKED_DEPENDENCY':55,
        }
        actions=[]
        for lane in lanes:
            state=str(lane.get('state') or 'UNKNOWN')
            blockers=list(lane.get('blockers') or [])
            external=state in {'BLOCKED_EXTERNAL_ACCOUNT','BLOCKED_EXTERNAL_EVIDENCE'} or any(('operator-reported' in str(x).lower() or 'operator-attested evidence' in str(x).lower()) for x in blockers)
            action_class='EXTERNAL_OPERATOR' if external else ('MONITOR' if state=='ACTIVE' else 'LOCAL_OPERATOR')
            lane_bias={
                'active_cash': 0,
                'price_marketing_fulfillment': 5,
                'direct_digital_product': 10,
                'digital_product_etsy': 12,
                'content_affiliate': 22,
                'price_marketing_acquisition': 70,
            }.get(lane.get('id'), 35)
            computed_priority=rank.get(state,90) + lane_bias
            if lane.get('id')=='price_marketing_fulfillment' and state=='WAITING_UPSTREAM':
                computed_priority=75
            actions.append({
                'id':f"lane:{lane['id']}",
                'lane_id':lane['id'],
                'state':state,
                'priority':computed_priority,
                'action_class':action_class,
                'operator_required':external,
                'title':lane['id'].replace('_',' ').title(),
                'instruction':lane.get('next_action') or 'Review lane state.',
                'blockers':blockers,
            })
        for dep in global_dependencies:
            actions.append({
                'id':f"global:{dep.get('id')}",
                'lane_id':None,
                'state':'OPTIONAL_EXTERNAL_DEPENDENCY',
                'priority':90,
                'action_class':'OPTIONAL_EXTERNAL',
                'operator_required':True,
                'title':str(dep.get('id') or '').replace('_',' ').title(),
                'instruction':dep.get('action') or 'Resolve external dependency.',
                'blockers':[],
                'blocking_local_operation':bool(dep.get('blocking_local_operation')),
            })
        actions.sort(key=lambda x:(int(x.get('priority',99)),x.get('id','')))
        return actions

    def snapshot(self):
        checkpoints,audit=self._checkpoints()
        renewal={'tasks':[],'open_count':0,'completed_count':0}
        if self.renewal_ledger is not None and self.evidence_vault is not None:
            self.renewal_ledger.sync(checkpoints,self.evidence_vault)
            renewal=self.renewal_ledger.snapshot()
        with self.store.lock: missions=json.loads(json.dumps(self.store.state.get('missions',[])))
        readiness=self.readiness.snapshot()
        revenue=self.revenue.snapshot(missions)
        conversion=self.conversion.snapshot()
        try:
            buyer=self.root/'digital_product_launch/BUYER_DOWNLOAD.zip';digital_check=validate_digital_product(buyer) if buyer.is_file() else {'structural_check_passed':False,'errors':['buyer package missing']}
        except Exception as exc:digital_check={'structural_check_passed':False,'errors':[str(exc)]}
        market=self.marketplace.snapshot() if self.marketplace is not None else {'listings':[],'sales':[],'observed':{}}
        affiliate=self.affiliate.snapshot() if self.affiliate is not None else {'offers':[],'commissions':[],'observed':{}}
        content=self.content.snapshot() if self.content is not None else {'topics':[],'results':[]}
        publication=self.publication.snapshot() if self.publication is not None else {'publications':[]}
        projects=self.client_projects.snapshot() if self.client_projects is not None else {'projects':[]}
        delivery=self.client_delivery.snapshot() if self.client_delivery is not None else {'packets':[]}
        revisions=self.revision_acceptance.snapshot() if self.revision_acceptance is not None else {'candidates':[]}
        cash=self.active_cash.snapshot() if self.active_cash is not None else {'recommended_actions':[], 'summary':{}, 'offers':[]}
        buyer_scout=self.buyer_scout.snapshot() if self.buyer_scout is not None else {'summary':{},'runs':[],'qualified':[],'schedules':[],'live_research':False}
        pack_ids={p.get('id'):p for p in self.packs.list()}
        prospects=revenue.get('prospects') or []
        cases=conversion.get('cases') or []
        acquisition_active=bool(prospects)
        if readiness.get('ready_to_arm'):
            acquisition_state='ACTIVE' if acquisition_active else 'READY_TO_RUN'
            acquisition_next='Run/continue the live Price Marketing scout and move verified prospects into the review inbox.'
            acquisition_blockers=[]
        else:
            acquisition_state='BLOCKED_DEPENDENCY';acquisition_next=readiness.get('recommendation') or 'Fix Price Marketing live-readiness checks.'
            acquisition_blockers=[x['label'] for x in readiness.get('checks',[]) if x.get('required') and not x.get('ok')]
        fulfillment_active=[c for c in cases if str(c.get('status','')).startswith('FULFILLMENT')]
        if fulfillment_active:
            fulfillment_state='ACTIVE';fulfillment_next='Continue current client fulfillment through QA and Commander approval.'
        elif any(c.get('onboarding_completed_at') and c.get('payment_received_at') for c in cases):
            fulfillment_state='READY_TO_RUN';fulfillment_next='Launch fulfillment for the paid/onboarded client case.'
        elif cases:
            fulfillment_state='WAITING_UPSTREAM';fulfillment_next='Advance the closest conversion case through signed agreement, payment and onboarding.'
        else:
            fulfillment_state='WAITING_UPSTREAM';fulfillment_next='No paid/onboarded client work is waiting. Keep fulfillment capacity available while higher-priority cash lanes run.'
        listings=market.get('listings') or [];sales=market.get('sales') or []
        if sales:
            digital_state='ACTIVE';digital_next='Continue observing listing performance and record only actual sales/refunds.';digital_blockers=[]
        elif any(x.get('state')=='PUBLISHED_REPORTED' for x in listings):
            digital_state='ACTIVE';digital_next='Monitor the published listing and record an observed sale only when one actually occurs.';digital_blockers=[]
        elif not digital_check.get('structural_check_passed'):
            digital_state='BLOCKED_INTERNAL';digital_next='Repair the buyer package until structural preflight passes.';digital_blockers=digital_check.get('errors') or []
        elif not bool((checkpoints.get('etsy_seller_ready') or {}).get('verified')):
            if 'etsy_seller_ready' in checkpoints:
                etsy_cp=checkpoints.get('etsy_seller_ready') or {}
                if etsy_cp.get('verification_basis')=='EVIDENCE_ATTESTATION_STALE':
                    digital_state='BLOCKED_EXTERNAL_EVIDENCE';digital_next='Re-attest current Etsy readiness evidence; the prior attestation exceeded the 30-day freshness window.';digital_blockers=['Etsy seller evidence attestation is stale and must be refreshed']
                else:
                    digital_state='BLOCKED_EXTERNAL_EVIDENCE';digital_next='Import real Etsy setup evidence and explicitly attest it before launch.';digital_blockers=['Etsy seller checkpoint is operator-reported but lacks intact operator-attested evidence']
            else:
                digital_state='BLOCKED_EXTERNAL_ACCOUNT';digital_next='Complete Etsy seller setup/verification, record the checkpoint, then attach and attest evidence.';digital_blockers=['Etsy seller account not operator-reported ready']
        else:
            digital_state='READY_TO_PUBLISH';digital_next='Prepare and manually publish the Etsy listing, then record the public listing URL in the marketplace desk.';digital_blockers=[]
        content_pack=pack_ids.get('content_affiliate_pilot');content_internal=bool(content_pack and content_pack.get('enabled'))
        missing=[]
        if 'content_channel_ready' not in checkpoints:missing.append('Publication channel not operator-reported ready')
        elif not bool((checkpoints.get('content_channel_ready') or {}).get('verified')):
            basis=(checkpoints.get('content_channel_ready') or {}).get('verification_basis')
            missing.append('Publication channel evidence attestation is stale' if basis=='EVIDENCE_ATTESTATION_STALE' else 'Publication channel lacks intact operator-attested evidence')
        if 'affiliate_program_ready' not in checkpoints:missing.append('Affiliate program not operator-reported ready')
        elif not bool((checkpoints.get('affiliate_program_ready') or {}).get('verified')):
            basis=(checkpoints.get('affiliate_program_ready') or {}).get('verification_basis')
            missing.append('Affiliate program evidence attestation is stale' if basis=='EVIDENCE_ATTESTATION_STALE' else 'Affiliate program lacks intact operator-attested evidence')
        if not content_internal:missing.append('content_affiliate_pilot pack missing/disabled')
        affiliate_offers=affiliate.get('offers') or []; commissions=affiliate.get('commissions') or []
        publications=publication.get('publications') or publication.get('items') or []
        if commissions or publications:
            content_state='ACTIVE';content_next='Continue publication/measurement and record only observed affiliate commissions, reversals and inquiries.';content_blockers=[]
        elif missing:
            if any('pack missing/disabled' in str(x).lower() for x in missing):
                content_state='BLOCKED_DEPENDENCY';content_next='Enable the local content/affiliate workflow pack, then resolve any external gates.'
            elif any('not operator-reported ready' in str(x).lower() for x in missing):
                content_state='BLOCKED_EXTERNAL_ACCOUNT';content_next='Complete/report the missing publication-channel or affiliate-program setup, then attach evidence.'
            else:
                content_state='BLOCKED_EXTERNAL_EVIDENCE';content_next='Import and attest the missing external evidence.'
            content_blockers=missing
        else:
            content_state='READY_TO_RUN';content_next='Run approved content production, prepare manual publication, attach a reviewed affiliate offer, and record observed commissions only.';content_blockers=[]
        cash_actions=cash.get('recommended_actions') or []
        cash_summary=cash.get('summary') or {}
        scout_summary=buyer_scout.get('summary') or {}
        scout_active=any(str(x.get('state') or '') in {'QUEUED','STARTING','RUNNING','WAITING_HUMAN'} for x in buyer_scout.get('runs') or [])
        if cash_summary.get('open_opportunities'):
            cash_state='ACTIVE'
            cash_next=(cash_actions[0].get('action') if cash_actions else 'Advance the highest-ranked verified non-Price cash opportunity.')
            cash_blockers=[]
        elif scout_active:
            cash_state='ACTIVE';cash_next='Continue the Active Cash buyer scout; verified buyers will be imported and top candidates will receive local sales-pack preparation automatically.';cash_blockers=[]
        elif buyer_scout.get('live_research'):
            cash_state='READY_TO_RUN';cash_next='Start or schedule the autonomous Active Cash buyer scout, then let the host import only evidence-verified non-Price buyers.';cash_blockers=[]
        elif cash_actions:
            cash_state='READY_TO_RUN';cash_next=(cash_actions[0].get('action') or 'Prepare the highest-ranked non-Price active-cash offer locally.');cash_blockers=['Live buyer scouting requires StarNet/live research mode']
        else:
            cash_state='BLOCKED_INTERNAL';cash_next='Restore the Active Cash offer registry/workflow packs.';cash_blockers=['No active-cash offers/actions available']
        lanes=[
            {'id':'active_cash','state':cash_state,'next_action':cash_next,'blockers':cash_blockers,'evidence':{'open_opportunities':cash_summary.get('open_opportunities',0),'payment_reported_total':cash_summary.get('payment_reported_total',0),'non_price_offers_enabled':cash_summary.get('non_price_offers_enabled',0),'buyer_scout_qualified':scout_summary.get('qualified',0),'buyer_scout_auto_prepared':scout_summary.get('auto_prepared',0),'buyer_scout_schedules':scout_summary.get('active_schedules',0)}},
            {'id':'price_marketing_acquisition','state':acquisition_state,'next_action':acquisition_next,'blockers':acquisition_blockers,'evidence':{'prospects':len(prospects),'ready_to_arm':bool(readiness.get('ready_to_arm'))}},
            {'id':'price_marketing_fulfillment','state':fulfillment_state,'next_action':fulfillment_next,'blockers':[],'evidence':{'conversion_cases':len(cases),'active_fulfillment_cases':len(fulfillment_active),'cash_collected_recorded':conversion.get('cash_collected_recorded',0),'client_projects':len(projects.get('projects') or []),'client_delivery_packets':len(delivery.get('packets') or [])}},
            {'id':'digital_product_etsy','state':digital_state,'next_action':digital_next,'blockers':digital_blockers,'evidence':{'structural_package_pass':bool(digital_check.get('structural_check_passed')),'reported_listings':len(listings),'observed_sales':len(sales)}},
            {'id':'content_affiliate','state':content_state,'next_action':content_next,'blockers':content_blockers,'evidence':{'workflow_pack_enabled':content_internal,'affiliate_offers':len(affiliate_offers),'observed_commissions':len(commissions),'reported_publications':len(publications),'observed_net_paid_after_reversals':affiliate.get('observed',{}).get('net_paid_after_reversals',0)}},
        ]
        focus_profile={}
        try:
            focus_path=self.root/'config/life_science_prospecting.json'
            if focus_path.is_file():
                focus_profile=json.loads(focus_path.read_text(encoding='utf-8'))
        except Exception:
            focus_profile={}
        first_cash_bridge={}
        try:
            bridge_path=self.root/'config/first_cash_bridge.json'
            if bridge_path.is_file():
                first_cash_bridge=json.loads(bridge_path.read_text(encoding='utf-8'))
        except Exception:
            first_cash_bridge={}

        if first_cash_bridge.get('enabled'):
            passive_pack=pack_ids.get('passive_income_factory') or {}
            passive_missions=[]
            for mission in missions:
                wf_pack=mission.get('workflow_pack') or {}
                if str(wf_pack.get('pack_id') or '')=='passive_income_factory' or str(mission.get('workflow_id') or '')=='passive_income_factory':
                    passive_missions.append(mission)
            passive_statuses={str(x.get('status') or '').upper() for x in passive_missions}
            if not passive_pack.get('enabled'):
                direct_state='BLOCKED_INTERNAL'
                direct_next='Restore/enable the passive_income_factory workflow pack; do not substitute Etsy or a paid marketplace.'
                direct_blockers=['passive_income_factory pack missing/disabled']
            elif passive_statuses & {'RUNNING','STARTING','QUEUED','RESEARCHING','BUILDING','REVISING'}:
                direct_state='ACTIVE'
                direct_next='Continue the evidence-backed direct-product factory; keep it behind active-cash priority and use only zero-upfront distribution.'
                direct_blockers=[]
            elif passive_statuses & {'AWAITING_APPROVAL','WAITING_HUMAN','PAUSED'}:
                direct_state='WAITING_UPSTREAM'
                direct_next='Preserve the prepared direct-product work at its human gate and continue other autonomous First Cash Bridge work.'
                direct_blockers=['Human approval/gate pending on a direct-product mission']
            else:
                direct_state='READY_TO_RUN'
                direct_next='Run the 30% direct-product lane: one evidence-backed buyer problem, buyer-ready product/bundle, owned checkout prep, free distribution, and purchase-to-delivery QA.'
                direct_blockers=[]
            direct_lane={
                'id':'direct_digital_product',
                'state':direct_state,
                'next_action':direct_next,
                'blockers':direct_blockers,
                'allocation_percent':30,
                'evidence':{'passive_factory_enabled':bool(passive_pack.get('enabled')),'passive_factory_missions':len(passive_missions)},
            }
            cash_lane=next((x for x in lanes if x.get('id')=='active_cash'),None)
            content_lane=next((x for x in lanes if x.get('id')=='content_affiliate'),None)
            lanes=[x for x in (cash_lane,direct_lane,content_lane) if x]
            if cash_lane:
                cash_lane['focus_mode']='FIRST_CASH_BRIDGE_60'
                cash_lane['allocation_percent']=60
                cash_lane['preferred_vertical']='life_science_b2b_when_source_backed_intent_is_stronger'
            if content_lane:
                content_lane['focus_mode']='FIRST_CASH_BRIDGE_10'
                content_lane['allocation_percent']=10
        elif str(focus_profile.get('mode') or '').upper()=='LIFE_SCIENCE_ONLY':
            lanes=[x for x in lanes if x.get('id')=='active_cash']
            if lanes:
                lanes[0]['focus_mode']='LIFE_SCIENCE_ONLY'
                if scout_active:
                    lanes[0]['next_action']='Continue the zero-upfront Buyer Scout; import only fresh source-verified current buyer intent with a free professional contact/application path, then prepare truthful buyer-specific application and proof material locally for human approval.'
                elif cash_summary.get('open_opportunities'):
                    lanes[0]['next_action']='Advance the highest-ranked enabled life-science B2B opportunity and keep all external outreach behind the human approval gate.'
                else:
                    lanes[0]['next_action']='Start the life-science B2B Buyer Scout and build a source-backed decision-maker pipeline.'
        global_dependencies=[]
        if not bool((checkpoints.get('github_repository_ready') or {}).get('verified')):global_dependencies.append({'id':'github_repository_ready','blocking_local_operation':False,'action':'Grant/record a GitHub repository and attach intact operator-attested evidence when you want remote CI and versioned deployment.'})
        priority_queue=self._priority_queue(lanes,global_dependencies)
        for task in renewal.get('tasks',[]):
            if task.get('status')!='OPEN':
                continue
            key=task.get('checkpoint_key')
            priority_queue.append({
                'id':f"renewal:{task.get('id')}",
                'lane_id':None,
                'state':'EVIDENCE_RENEWAL_DUE',
                'priority':45 if task.get('reason')=='EVIDENCE_REVIEW_DUE' else 15,
                'action_class':'EXTERNAL_OPERATOR',
                'operator_required':True,
                'title':str(key or '').replace('_',' ').title()+' Evidence Renewal',
                'instruction':'Collect new current evidence, import it, then explicitly attest the new evidence record.',
                'blockers':[task.get('reason')],
                'checkpoint_key':key,
                'prior_evidence_id':task.get('prior_evidence_id'),
            })
        priority_queue.sort(key=lambda x:(int(x.get('priority',99)),x.get('id','')))
        return {'version':'0.50','lanes':lanes,'checkpoints':checkpoints,'checkpoint_catalog':self._checkpoint_catalog(checkpoints),'checkpoint_audit':audit,'global_dependencies':global_dependencies,
                'priority_queue':priority_queue,'next_operator_action':priority_queue[0] if priority_queue else None,
                'summary':{'ready_or_active':sum(x['state'] in {'READY_TO_RUN','READY_TO_PUBLISH','ACTIVE'} for x in lanes),'total_lanes':len(lanes),'operator_required_actions':sum(bool(x.get('operator_required')) for x in priority_queue)},
                'integration':{'revision_candidates':len(revisions.get('candidates') or []),'client_delivery_packets':len(delivery.get('packets') or []),'affiliate_offers':len(affiliate_offers),'publication_records':len(publications),'active_cash_open':cash_summary.get('open_opportunities',0),'buyer_scout_qualified':scout_summary.get('qualified',0),'buyer_scout_auto_prepared':scout_summary.get('auto_prepared',0)},
                'evidence_renewal':renewal,
                'first_cash_bridge':first_cash_bridge,
                'priority_policy':('FIRST_CASH_BRIDGE_60_30_10_UNTIL_M6; Active cash is dominant; direct product remains second; content/affiliate remains capped; Price Marketing acquisition, Etsy fees, paid Connects and paid channels are intentionally deprioritized.' if first_cash_bridge.get('enabled') else 'NON_PRICE_ACTIVE_CASH_FIRST; Price Marketing acquisition is intentionally deprioritized.'),
                'truth_boundary':'Live lane state uses host ledgers plus explicit operator checkpoints. External-account gates require intact hashed evidence plus a separate operator attestation no more than 30 days old; ULTRON still does not independently verify external facts or outcomes.'}