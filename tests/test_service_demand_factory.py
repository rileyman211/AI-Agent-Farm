import json
import tempfile
import unittest
from pathlib import Path

from engine.packs import WorkflowPackRegistry
from engine.queueing import AutomationQueue
from engine.state import StateStore

ROOT = Path(__file__).resolve().parents[1]

def default_state():
    return {'version':'test','missions':[],'events':[],'agents':[],'metrics':{},'event_seq':0,'runtime':{}}

class FakeWorkspace:
    def __init__(self, base):
        self.base=Path(base)
    def root(self, mission_id):
        p=self.base/'runs'/mission_id/'workspace'
        p.mkdir(parents=True,exist_ok=True)
        return p

class FakeEngine:
    def __init__(self,store):
        self.store=store
        self.workspace=FakeWorkspace(store.path.parent)
        self.swarm=None
    def create_mission(self,title,brief,workflow_id='core_handoff',run_mode='auto',inputs=None,trigger=None,token_budget=None,stage_token_limit=None,delivery_recipe_id=None,workflow_pack=None,queue_job_id=None):
        mid=f'm{len(self.store.state["missions"])+1}'
        m={'id':mid,'title':title,'brief':brief,'workflow_id':workflow_id,'run_mode':run_mode,'status':'RUNNING','trigger':trigger or {},'error':None,'workflow_pack':workflow_pack or {},'queue_job_id':queue_job_id}
        with self.store.lock:
            self.store.state['missions'].insert(0,m); self.store.save()
        return m
    def start_auto(self,mission_id): return None
    def cancel(self,mission_id): return None

class ServiceDemandFactoryTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        base=Path(self.tmp.name)
        self.store=StateStore(base/'state.json',default_state)
        self.packs=WorkflowPackRegistry(ROOT/'config'/'workflow_packs.json')
        self.engine=FakeEngine(self.store)
        self.q=AutomationQueue(base/'automation.sqlite3',self.packs,self.engine,self.store,max_concurrency=1)
    def tearDown(self):
        self.q.stop(); self.tmp.cleanup()

    def candidate(self,sid='local_seo_gbp_audit',score=88,decision='OPTIMIZE_NOW'):
        return {
            'service_id':sid,
            'service_name':'Local SEO + Google Business Profile Audit',
            'score_0_100':score,
            'decision':decision,
            'evidence_urls':[
                'https://www.fiverr.com/categories/online-marketing/local-seo-services',
                'https://www.fiverr.com/categories/online-marketing/local-seo-services/google-my-business'
            ],
            'evidence_summary':'Public category and comparable-service evidence shows active supply and buyer-review activity.',
            'visible_competition':'high',
            'visible_price_band':'$30-$300+',
            'current_price_usd':100,
            'premium_price_usd':299,
            'channels':['Fiverr','direct/Price Marketing'],
            'differentiation':'one-location evidence-backed audit with bounded fixes',
            'optimization_brief':'Sharpen title, buyer requirements, sample audit and FAQ without expanding scope.'
        }

    def completed_monitor(self,candidates,mission_id='service-monitor-1'):
        m={'id':mission_id,'status':'COMPLETE','workflow_pack':{'pack_id':'service_demand_monitor'},'steps':[]}
        with self.store.lock:
            self.store.state['missions'].insert(0,m); self.store.save()
        root=self.engine.workspace.root(mission_id)
        (root/'output').mkdir(parents=True,exist_ok=True)
        (root/'output'/'service_demand_rankings.json').write_text(json.dumps({
            'checked_at':'2026-10-08T23:30:00-04:00',
            'candidates':candidates,
            'recommendation':{'top_service_id':candidates[0]['service_id'],'why_now':'best current fit'} if candidates else {}
        }),encoding='utf-8')
        return m

    def test_packs_compile(self):
        self.assertEqual(self.packs.compile('service_demand_monitor',{})['workflow_id'],'service_demand_monitor')
        x=self.packs.compile('service_offer_factory',{
            'service_id':'local_seo_gbp_audit','service_name':'Local SEO Audit',
            'current_price':'100','premium_price':'299','channels':'Fiverr, direct',
            'score':'88','evidence':'SOURCE: https://example.com/a\nSOURCE: https://example.com/b',
            'optimization_brief':'tighten scope','hard_limits':'- no guarantees'
        })
        self.assertEqual(x['workflow_id'],'service_offer_factory')
        self.assertIn('No publishing',x['brief'])

    def test_monitor_queues_one_offer_build(self):
        m=self.completed_monitor([self.candidate()])
        j=self.q._queue_service_offer_followup(m['id'])
        self.assertIsNotNone(j)
        self.assertEqual(j['pack_id'],'service_offer_factory')
        p=json.loads(j['params_json'])
        self.assertEqual(p['service_id'],'local_seo_gbp_audit')
        self.assertEqual(p['current_price'],'100')
        self.assertIn('NOT SALES OR CONVERSION COUNTS',p['evidence'])

    def test_all_five_services_are_configured(self):
        cfg=json.loads((ROOT/'config'/'service_demand_monitor.json').read_text(encoding='utf-8'))
        ids={x['id'] for x in cfg['services']}
        self.assertEqual(ids,{
            'local_seo_gbp_audit','local_promo_copy','quick_marketing_audit',
            'same_day_promo_pack','ai_workflow_audit_microservice'
        })
        self.assertEqual(cfg['monitor']['max_auto_builds_per_monitor_run'],1)
        self.assertEqual(cfg['monitor']['max_offer_builds_preparing'],2)

    def test_history_tracks_delta_and_prepared_state(self):
        a=self.completed_monitor([self.candidate(score=78)],'service-history-1')
        self.q._queue_service_offer_followup(a['id'])
        b=self.completed_monitor([self.candidate(score=90)],'service-history-2')
        self.q._queue_service_offer_followup(b['id'])
        snap=self.q.service_demand_snapshot(limit=20)
        row=next(x for x in snap['services'] if x['service_id']=='local_seo_gbp_audit')
        self.assertEqual(row['score_delta'],12.0)
        self.assertTrue(row['prepared_before'])

    def test_small_score_change_does_not_duplicate_preparation(self):
        a=self.completed_monitor([self.candidate(score=82)],'service-delta-1')
        first=self.q._queue_service_offer_followup(a['id'])
        self.assertIsNotNone(first)
        b=self.completed_monitor([self.candidate(score=87)],'service-delta-2')
        second=self.q._queue_service_offer_followup(b['id'])
        self.assertIsNone(second)
        jobs=[x for x in self.q.snapshot()['jobs'] if x['pack_id']=='service_offer_factory']
        self.assertEqual(len(jobs),1)

    def test_runtime_arms_schedule_and_endpoint(self):
        text=(ROOT/'runtime.py').read_text(encoding='utf-8')
        self.assertIn('_ensure_service_demand_lane()',text)
        self.assertIn("'Five-Service Demand Monitor — continuous'",text)
        self.assertIn("idempotency_key='service-demand-bootstrap:v1'",text)
        self.assertIn("'/api/service-demand-monitor'",text)
        self.assertIn("'five_service_continuous_demand_factory': True",text)

    def test_swarm_routes_service_factory(self):
        cfg=json.loads((ROOT/'config'/'swarm.json').read_text(encoding='utf-8'))
        passive=next(x for x in cfg['money_lanes'] if x['id']=='passive_products')
        self.assertIn('service_demand_monitor',passive['pack_ids'])
        self.assertIn('service_offer_factory',passive['pack_ids'])
        pools={x['id']:x for x in cfg['pools']}
        self.assertIn('service_demand_monitor',pools['passive_research']['workflow_ids'])
        self.assertIn('service_offer_factory',pools['passive_build']['workflow_ids'])

if __name__=='__main__':
    unittest.main()
