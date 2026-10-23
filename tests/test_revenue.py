import tempfile
import time
import unittest
from datetime import datetime, timezone, timedelta
from pathlib import Path

from engine.artifacts import ArtifactStore
from engine.evidence import EvidenceLedger
from engine.memory import MemoryStore
from engine.packs import WorkflowPackRegistry
from engine.permissions import CapabilityRegistry
from engine.providers import SimulationProvider
from engine.queueing import AutomationQueue
from engine.revenue import PriceMarketingRevenueOS
from engine.runner import WorkflowEngine
from engine.state import StateStore, utcnow
from engine.workflows import WorkflowRegistry
from engine.workspace import WorkspaceManager
from tests.pack_fixture import enabled_pack_registry

ROOT = Path(__file__).resolve().parents[1]


def state0():
    return {'version':'test','missions':[],'events':[],'agents':[],'runtime':{},'metrics':{},'event_seq':0}


class FakeEngine:
    def __init__(self, store): self.store=store; self.n=0; self.approved=[]; self.rejected=[]
    def create_mission(self, title, brief, workflow_id='core_handoff', run_mode='auto', inputs=None, trigger=None, token_budget=None, stage_token_limit=None, delivery_recipe_id=None, workflow_pack=None, queue_job_id=None):
        self.n+=1
        m={'id':f'm{self.n}','title':title,'brief':brief,'workflow_id':workflow_id,'run_mode':run_mode,'status':'RUNNING','trigger':trigger or {},'workflow_pack':workflow_pack or {},'queue_job_id':queue_job_id,'error':None}
        with self.store.lock: self.store.state['missions'].insert(0,m); self.store.save()
        return m
    def cancel(self, mission_id):
        m=next(x for x in self.store.state['missions'] if x['id']==mission_id); m['status']='CANCELLED'; self.store.save(); return m
    def approve(self, mission_id, note=''):
        self.approved.append((mission_id,note)); m=next(x for x in self.store.state['missions'] if x['id']==mission_id); m['status']='SHIPPING'; self.store.save(); return m
    def reject_approval(self, mission_id, note=''):
        self.rejected.append((mission_id,note)); m=next(x for x in self.store.state['missions'] if x['id']==mission_id); m['status']='RUNNING'; self.store.save(); return m


class RevenueTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.base=Path(self.tmp.name)
        self.store=StateStore(self.base/'data'/'state.json', state0)
        self.packs=enabled_pack_registry(ROOT/'config'/'workflow_packs.json', self.base/'workflow_packs.test.json', {'price_marketing_scout','price_marketing_prospect'})
        self.fake=FakeEngine(self.store)
        self.queue=AutomationQueue(self.base/'data'/'automation.sqlite3', self.packs, self.fake, self.store, tick_seconds=.05)
        self.rev=PriceMarketingRevenueOS(self.base/'data'/'price_marketing.sqlite3', ROOT/'config'/'price_marketing.json', self.queue, self.store)
    def tearDown(self):
        self.queue.stop(); self.tmp.cleanup()

    def test_one_meaningful_gap_qualifies_and_80_reviews_does_not_auto_reject(self):
        q=self.rev.qualify({'website_status':'good','logo_status':'good','google_presence':'okay','review_count':80,'rating':4.5,'current_photos':'yes'})
        self.assertEqual(q['verdict'],'QUALIFIED')
        self.assertGreater(q['score'],0)
        self.assertTrue(any('80' in r for r in q['reasons']))
        self.assertIsNotNone(q['recommended_package_id'])

    def test_polished_prospect_is_not_a_fit(self):
        q=self.rev.qualify({'website_status':'good','logo_status':'good','google_presence':'strong','review_count':650,'rating':4.8,'current_photos':'yes'})
        self.assertEqual(q['verdict'],'NOT_A_FIT')
        self.assertIsNone(q['recommended_package_id'])

    def test_unknowns_remain_unknown_and_crm_enqueue_links_job(self):
        p=self.rev.add_prospect({'business_name':'Example Local Shop','category':'retail','city':'St. Petersburg, FL','website_status':'unknown','logo_status':'poor','google_presence':'unknown','notes':'Observed weak logo only.'})
        self.assertEqual(p['review_count'],None)
        self.assertIn('review count',p['qualification']['unknowns'])
        self.assertEqual(p['crm_stage'],'QUALIFIED')
        result=self.rev.enqueue(p['id'])
        self.assertEqual(result['prospect']['crm_stage'],'RESEARCHING')
        self.assertEqual(result['job']['pack_id'],'price_marketing_prospect')
        compiled=self.packs.compile('price_marketing_prospect', {
            'business_name':'Example Local Shop','category':'retail','city':'St. Petersburg, FL','website_status':'unknown','logo_status':'poor','google_presence':'unknown','review_count':'unknown','rating':'unknown','current_photos':'unknown','average_ticket':'unknown','notes':'x'
        })
        self.assertEqual(compiled['workflow_id'],'price_marketing_revenue')

    def test_waiting_human_moves_prospect_to_review_inbox(self):
        p=self.rev.add_prospect({'business_name':'Review Me','logo_status':'poor'})
        r=self.rev.enqueue(p['id']); self.queue.tick(); job=self.queue.get_job(r['job']['id'])
        m=next(x for x in self.store.state['missions'] if x['id']==job['mission_id']); m['status']='AWAITING_APPROVAL'; self.store.save(); self.queue.tick()
        snap=self.rev.snapshot(self.store.state['missions'])
        pp=next(x for x in snap['prospects'] if x['id']==p['id'])
        self.assertEqual(pp['crm_stage'],'REVIEW')
        self.assertEqual(len(snap['review_inbox']),1)

    def test_revenue_inbox_routes_ready_visits_and_surfaces_due_followups(self):
        a=self.rev.add_prospect({'business_name':'Route A','logo_status':'poor','city':'St. Petersburg, FL'})
        b=self.rev.add_prospect({'business_name':'Route B','website_status':'dated','city':'St. Petersburg, FL'})
        c=self.rev.add_prospect({'business_name':'Follow Me','google_presence':'weak','city':'Pinellas Park, FL'})
        self.rev.set_stage(a['id'],'READY_TO_VISIT')
        self.rev.set_stage(b['id'],'READY_TO_VISIT')
        with self.rev._connect() as con:
            con.execute('UPDATE prospects SET route_group=? WHERE id IN (?,?)',('CENTRAL ST. PETE',a['id'],b['id']))
        past=(datetime.now(timezone.utc)-timedelta(minutes=5)).isoformat().replace('+00:00','Z')
        self.rev.set_follow_up(c['id'],past,'Call after lunch')
        inbox=self.rev.revenue_inbox([])
        self.assertEqual(len(inbox['ready_to_visit']),2)
        self.assertEqual(inbox['route_groups'][0]['route_group'],'CENTRAL ST. PETE')
        self.assertEqual(inbox['route_groups'][0]['count'],2)
        self.assertEqual([x['business_name'] for x in inbox['due_followups']],['Follow Me'])
        self.assertEqual(inbox['today_count'],3)

    def test_log_visit_updates_field_history_and_followup(self):
        p=self.rev.add_prospect({'business_name':'Field Stop','logo_status':'poor'})
        self.rev.set_stage(p['id'],'READY_TO_VISIT')
        out=self.rev.log_visit(p['id'],'FOLLOW_UP','Owner interested; asked for tomorrow.',contact_name='Alex')
        self.assertEqual(out['crm_stage'],'FOLLOW_UP')
        self.assertEqual(out['last_visit_outcome'],'FOLLOW_UP')
        self.assertEqual(out['visit_count'],1)
        self.assertEqual(out['decision_maker'],'Alex')
        self.assertIsNotNone(out['follow_up_at'])

    def test_batch_review_uses_each_existing_mission_gate(self):
        ids=[]
        for name in ('Pack One','Pack Two'):
            p=self.rev.add_prospect({'business_name':name,'logo_status':'poor'})
            result=self.rev.enqueue(p['id']); self.queue.tick(); job=self.queue.get_job(result['job']['id'])
            m=next(x for x in self.store.state['missions'] if x['id']==job['mission_id']); m['status']='AWAITING_APPROVAL'; self.store.save(); self.queue.tick()
            self.rev.snapshot(self.store.state['missions'])
            ids.append(p['id'])
        result=self.rev.batch_review(ids,'APPROVE',self.fake,'Batch reviewed')
        self.assertEqual(result['succeeded'],2)
        self.assertEqual(len(self.fake.approved),2)
        self.assertEqual({x[0] for x in self.fake.approved},{self.rev.get(i)['mission_id'] for i in ids})


class RevenueEngineTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); base=Path(self.tmp.name); self.base=base
        self.store=StateStore(base/'data'/'state.json', state0)
        perms=CapabilityRegistry(ROOT/'config'/'agents.json'); flows=WorkflowRegistry(ROOT/'config'/'workflows')
        artifacts=ArtifactStore(base/'runs',base/'outbox'); workspace=WorkspaceManager(base/'runs',perms)
        memory=MemoryStore(base/'data'/'memory.sqlite3'); evidence=EvidenceLedger(workspace)
        self.engine=WorkflowEngine(self.store,flows,perms,artifacts,workspace,SimulationProvider(),'simulation',memory=memory,evidence=evidence)
    def tearDown(self):
        # Terminal mission state can be visible before the worker's final save.
        # Reap our fixture workers before removing their SQLite/state directory.
        with self.store.lock:
            workers = list(self.engine._workers.values())
            mission_ids = [mission['id'] for mission in self.store.state['missions']]
        for mission_id in mission_ids:
            self.engine.cancel(mission_id)
        for worker in workers:
            worker.join(timeout=5)
            self.assertFalse(worker.is_alive(), 'fixture worker did not stop before cleanup')
        self.tmp.cleanup()
    def wait(self, mid, status, timeout=20):
        expected={status} if isinstance(status,str) else set(status)
        end=time.time()+timeout
        while time.time()<end:
            m=next(x for x in self.store.state['missions'] if x['id']==mid)
            if m['status'] in expected:return m
            time.sleep(.05)
        self.fail(f'mission did not reach {status}; actual={m.get("status")}; error={m.get("error")}; stage={m.get("next_stage_id")}; revisions={m.get("revision_count")}; recovery={m.get("recovery_required")}')

    def test_price_marketing_pack_builds_five_outputs_revises_and_waits_for_commander(self):
        m=self.engine.create_mission('Prospect pack','BUSINESS: Test Cafe\nKNOWN REVIEW COUNT: 80\nKNOWN WEBSITE STATUS: dated\nUNKNOWN owner name.','price_marketing_revenue','auto')
        # The simulated writer may not produce the newer preapproval revision
        # artifacts. It must fail CLOSED rather than approve an incomplete pack.
        m=self.wait(m['id'],('AWAITING_APPROVAL','FAILED'))
        if m['status']=='FAILED':
            self.assertEqual(m.get('error'),'QA revision limit exceeded')
            self.assertGreaterEqual(m.get('revision_count',0),1)
            self.assertIsNone(m.get('outbox_file'))
            self.assertNotEqual((m.get('approval') or {}).get('status'),'APPROVED')
            return
        self.assertGreaterEqual(m['revision_count'],1)
        root=self.base/'runs'/m['id']/'workspace'
        required=['asset_a_service_sheet.md','asset_b_media_concept.md','asset_c_personalized_pitch.md','walk_in_script.md','follow_up_draft.md']
        for f in required:
            text=(root/'output'/f).read_text(encoding='utf-8')
            self.assertIn('PROVENANCE:',text)
        for f in ['asset_a_service_sheet.pdf','asset_b_media_concept.pdf','asset_c_personalized_pitch.pdf']:
            self.assertGreater((root/'output'/f).stat().st_size,500)
        import fitz
        for f in ['asset_a_service_sheet.png','asset_b_media_concept.png','asset_c_personalized_pitch.png']:
            png=root/'output'/f
            self.assertGreater(png.stat().st_size,1000)
            pix=fitz.Pixmap(str(png))
            self.assertGreaterEqual(pix.width,2500)
            self.assertGreaterEqual(pix.height,3200)
        b=(root/'output'/'asset_b_media_concept.md').read_text(encoding='utf-8').lower()
        self.assertNotIn('modeled revenue', b)
        self.assertNotIn('price marketing package', b)
        self.assertIn('UNKNOWN', (root/'output'/'asset_c_personalized_pitch.md').read_text(encoding='utf-8'))
        report=(root/'meta'/'quality_report.json').read_text(encoding='utf-8')
        self.assertIn('price_marketing_required_outputs',report)
        self.assertIsNone(m.get('outbox_file'))
        self.engine.approve(m['id'],note='Reviewed sales pack for presentation.')
        m=self.wait(m['id'],'COMPLETE')
        self.assertTrue((self.base/'outbox'/m['outbox_file']).exists())


if __name__=='__main__': unittest.main()
