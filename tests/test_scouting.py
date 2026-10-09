import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from engine.packs import WorkflowPackRegistry
from engine.queueing import AutomationQueue
from engine.revenue import PriceMarketingRevenueOS
from engine.scouting import ProspectFinderPolicy
from engine.state import StateStore
from tests.pack_fixture import enabled_pack_registry

ROOT = Path(__file__).resolve().parents[1]


def state0():
    return {'version':'test','missions':[],'events':[],'agents':[],'runtime':{},'metrics':{},'event_seq':0}


class FakeEngine:
    def __init__(self, store): self.store=store; self.n=0
    def create_mission(self, title, brief, workflow_id='core_handoff', run_mode='auto', inputs=None, trigger=None, token_budget=None, stage_token_limit=None, delivery_recipe_id=None, workflow_pack=None, queue_job_id=None):
        self.n += 1
        m={'id':f'm{self.n}','title':title,'brief':brief,'workflow_id':workflow_id,'run_mode':run_mode,'status':'RUNNING','trigger':trigger or {},'workflow_pack':workflow_pack or {},'queue_job_id':queue_job_id,'error':None}
        with self.store.lock: self.store.state['missions'].insert(0,m); self.store.save()
        return m
    def cancel(self, mission_id): return None


class ScoutPolicyTests(unittest.TestCase):
    def setUp(self): self.policy=ProspectFinderPolicy(ROOT/'config'/'prospect_finder.json')

    def candidate(self, **over):
        c={
            'business_name':'Example Local Deli','location':'123 Central Ave, St. Petersburg, FL','category':'deli','status':'active',
            'chain_or_franchise':False,'polished_full_package':False,'established_enough_to_pay':True,
            'website':'dated official website','google_profile':{'rating':4.6,'review_count':82},
            'verified_strengths':['Strong local reputation'],'verified_marketing_gaps':['No clear catering inquiry path'],
            'why_price_marketing_fits':'Good business with a conversion gap','best_first_project':'Office catering landing page',
            'spec_asset':'Office lunch / group-order flyer','pitch_angle':'Lead with office catering',
            'component_scores':{'website_conversion':2,'branding_visual':0,'google_local_discovery':1,'reviews_reputation_visibility':1,'photography_media':0,'direct_revenue_opportunity':2},
            'sources':[{'url':'https://example.com','claim':'official site'}],
            'second_pass':{'final_verdict':'keep','checks':['searched for hidden ordering']},
            'contact_information':{'phone':'727-555-0000','website':'https://example.com'},
            'route_group':'Central St. Pete'
        }
        c.update(over); return c

    def test_score_is_bounded_and_unknown_does_not_count(self):
        c=self.candidate(component_scores={'website_conversion':99,'branding_visual':'unknown','google_local_discovery':9,'reviews_reputation_visibility':5,'photography_media':5,'direct_revenue_opportunity':9})
        n=self.policy.normalize_candidate(c)
        self.assertEqual(n['marketing_need_score'],8.0)
        self.assertEqual(n['component_scores']['branding_visual'],0)
        self.assertLessEqual(n['marketing_need_score'],10)

    def test_strong_lead_requires_second_pass(self):
        c=self.candidate(second_pass={})
        n=self.policy.normalize_candidate(c)
        self.assertEqual(n['classification'],'Possibility')
        self.assertTrue(any('second research pass' in x for x in n['host_notes']))

    def test_chain_and_polished_false_positive_are_skips(self):
        self.assertEqual(self.policy.normalize_candidate(self.candidate(chain_or_franchise=True))['classification'],'Skip')
        self.assertEqual(self.policy.normalize_candidate(self.candidate(polished_full_package=True))['classification'],'Skip')

    def test_supported_conversion_pair_requires_fit_evidence(self):
        n=self.policy.normalize_candidate(self.candidate(
            conversion_segment='restaurant_catering',
            conversion_offer_id='same_day_promo_pack_49',
            conversion_fit_evidence='Official site shows catering but no clear inquiry CTA.',
        ))
        self.assertEqual(n['conversion_learning_status'],'SUPPORTED')
        self.assertEqual(n['conversion_segment'],'restaurant_catering')
        self.assertEqual(n['conversion_offer_id'],'same_day_promo_pack_49')

    def test_invalid_conversion_pair_is_forced_to_exploration(self):
        n=self.policy.normalize_candidate(self.candidate(
            conversion_segment='restaurant_catering',
            conversion_offer_id='quick_marketing_audit_35',
            conversion_fit_evidence='Claimed mismatch.',
        ))
        self.assertEqual(n['conversion_learning_status'],'INVALID_PAIR_EXPLORATION_ONLY')
        self.assertEqual(n['conversion_segment'],'')
        self.assertEqual(n['conversion_offer_id'],'')
        self.assertTrue(any('exploration only' in x for x in n['host_notes']))

    def test_shortlist_reclassifies_agent_bucket(self):
        bad=self.candidate(business_name='Polished Place',polished_full_package=True)
        good=self.candidate(business_name='Good Gap')
        out=self.policy.validate_shortlist({'strong_leads':[bad,good],'possibilities':[],'skips':[],'route_groups':[]})
        self.assertEqual([x['business_name'] for x in out['strong_leads']],['Good Gap'])
        self.assertEqual([x['business_name'] for x in out['skips']],['Polished Place'])


class ScoutRevenueImportTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.base=Path(self.tmp.name)
        self.store=StateStore(self.base/'data'/'state.json', state0)
        self.packs=enabled_pack_registry(ROOT/'config'/'workflow_packs.json', self.base/'workflow_packs.test.json', {'price_marketing_scout','price_marketing_prospect'})
        self.queue=AutomationQueue(self.base/'data'/'automation.sqlite3', self.packs, FakeEngine(self.store), self.store, tick_seconds=.05)
        self.rev=PriceMarketingRevenueOS(self.base/'data'/'price_marketing.sqlite3',ROOT/'config'/'price_marketing.json',self.queue,self.store,
                                         scout_config_path=ROOT/'config'/'prospect_finder.json',runs_dir=self.base/'runs',live_research=True)
        self.policy=self.rev.scout_policy
    def tearDown(self): self.queue.stop(); self.tmp.cleanup()

    def fixture_candidate(self, name='Fixture Auto Shop', score=7):
        return {
            'business_name':name,'location':'500 34th St N, St. Petersburg, FL','city':'St. Petersburg, FL','category':'independent auto repair','status':'active',
            'chain_or_franchise':False,'polished_full_package':False,'established_enough_to_pay':True,'major_sellable_gap':True,
            'website':'weak official website','google_profile':{'rating':4.5,'review_count':80},
            'verified_strengths':['Established operation','Good service reputation'],'verified_marketing_gaps':['Phone-only appointments','No after-hours lead capture'],
            'why_price_marketing_fits':'Strong service business with a clear lead-capture gap','best_first_project':'Appointment + diagnostic intake landing page',
            'spec_asset':'Appointment / diagnostic intake advertisement','pitch_angle':'Lead with after-hours lead capture',
            'component_scores':{'website_conversion':2,'branding_visual':1,'google_local_discovery':1,'reviews_reputation_visibility':1,'photography_media':0,'direct_revenue_opportunity':2},
            'sources':[{'url':'https://example.com/official','claim':'official website'},{'url':'https://maps.example/test','claim':'Google profile'}],
            'second_pass':{'final_verdict':'keep','search_for_other_official_website':'none found','check_hidden_ordering_booking':'none found'},
            'contact_information':{'phone':'727-555-0101','website':'https://example.com/official'},'route_group':'Central St. Pete'
        }

    def test_import_can_auto_prepare_top_strong_lead(self):
        mid='scout-auto'; out=self.base/'runs'/mid/'workspace'/'output'; out.mkdir(parents=True)
        high=self.fixture_candidate('High Need Auto Shop'); high['component_scores']['branding_visual']=2
        low=self.fixture_candidate('Lower Need Auto Shop'); low['component_scores']={'website_conversion':2,'branding_visual':0,'google_local_discovery':1,'reviews_reputation_visibility':0,'photography_media':0,'direct_revenue_opportunity':2}
        (out/'prospect_shortlist.json').write_text(json.dumps({'strong_leads':[low,high],'possibilities':[],'skips':[],'route_groups':[]}))
        with self.rev._connect() as con:
            con.execute("INSERT INTO scout_runs(id,job_id,area,requested_count,auto_prepare_count,state,created_at,updated_at) VALUES('sauto','jauto','St. Petersburg, FL',10,1,'WAITING_HUMAN','x','x')")
        r=self.rev.import_scout_mission({'id':'sauto','auto_prepare_count':1},mid)
        self.assertEqual(len(r['prepared_job_ids']),1)
        prospects={p['business_name']:p for p in self.rev.list()}
        self.assertIsNotNone(prospects['High Need Auto Shop']['automation_job_id'])
        self.assertIsNone(prospects['Lower Need Auto Shop']['automation_job_id'])

    def test_full_conversion_review_backlog_blocks_new_scout(self):
        self.rev.set_conversion_learning_provider(lambda: {
            'next_batch': {'status':'PAUSED_REVIEW_BACKLOG','max_new_drafts':0},
            'adaptive_ranking': {'exploration_share':0.25},
        })
        with self.assertRaisesRegex(Exception,'review backlog is full'):
            self.rev.start_scout('Pinellas Park, FL',12,'restaurants',3)

    def test_import_full_backlog_creates_no_auto_prep_or_asset_request(self):
        self.rev.set_conversion_learning_provider(lambda: {
            'next_batch': {'status':'PAUSED_REVIEW_BACKLOG','max_new_drafts':0},
            'priority_segments': [],
            'priority_offers': [],
            'suppressed_segments': [],
            'adaptive_ranking': {'exploration_share':0.25},
        })
        mid='scout-backlog'; out=self.base/'runs'/mid/'workspace'/'output'; out.mkdir(parents=True)
        cand=self.fixture_candidate('Blocked By Review Backlog')
        cand.update({
            'conversion_segment':'local_presence_cleanup',
            'conversion_offer_id':'quick_marketing_audit_35',
            'conversion_fit_evidence':'Sourced Google/local-presence gap.',
        })
        (out/'prospect_shortlist.json').write_text(json.dumps({'strong_leads':[cand],'possibilities':[],'skips':[],'route_groups':[]}))
        with self.rev._connect() as con:
            con.execute("INSERT INTO scout_runs(id,job_id,area,requested_count,auto_prepare_count,state,created_at,updated_at) VALUES('sback','jback','St. Petersburg, FL',10,3,'WAITING_HUMAN','x','x')")
        r=self.rev.import_scout_mission({'id':'sback','auto_prepare_count':3},mid)
        self.assertEqual(r['prepared_job_ids'],[])
        self.assertEqual(r['selection_plan']['effective_auto_prepare_count'],0)
        self.assertEqual(r['asset_handoff']['status'],'PAUSED_BY_CONVERSION_BACKLOG')
        self.assertFalse((self.base/'data'/'price_asset_handoff'/'requests').exists())

    def test_conversion_selector_reserves_exploration_slot(self):
        self.rev.set_conversion_learning_provider(lambda: {
            'next_batch': {'status':'ROOM_FOR_BOUNDED_TOP_UP','max_new_drafts':4},
            'priority_segments': ['local_presence_cleanup'],
            'priority_offers': ['quick_marketing_audit_35'],
            'suppressed_segments': [],
            'adaptive_ranking': {
                'exploration_share':0.25,
                'qualified_segment_bonus':4,
                'qualified_offer_bonus':2,
                'suppressed_segment_penalty':4,
            },
        })
        mid='scout-mix'; out=self.base/'runs'/mid/'workspace'/'output'; out.mkdir(parents=True)
        rows=[]
        for i in range(3):
            c=self.fixture_candidate(f'Exploit {i}')
            c.update({
                'conversion_segment':'local_presence_cleanup',
                'conversion_offer_id':'quick_marketing_audit_35',
                'conversion_fit_evidence':'Sourced local-presence cleanup gap.',
            })
            rows.append(c)
        rows.append(self.fixture_candidate('Explore Control'))
        (out/'prospect_shortlist.json').write_text(json.dumps({'strong_leads':rows,'possibilities':[],'skips':[],'route_groups':[]}))
        with self.rev._connect() as con:
            con.execute("INSERT INTO scout_runs(id,job_id,area,requested_count,auto_prepare_count,state,created_at,updated_at) VALUES('smix','jmix','St. Petersburg, FL',10,4,'WAITING_HUMAN','x','x')")
        r=self.rev.import_scout_mission({'id':'smix','auto_prepare_count':4},mid)
        plan=r['selection_plan']
        self.assertEqual(plan['mode'],'OUTCOME_INFORMED_WITH_EXPLORATION')
        self.assertEqual(plan['exploit_slots'],3)
        self.assertEqual(plan['exploration_slots'],1)
        self.assertEqual(len(r['prepared_job_ids']),4)
        self.assertEqual(len(r['asset_handoff']['staged']),4)

    def room_learning(self, capacity=2, backlog=5):
        return {
            'next_batch': {
                'status':'ROOM_FOR_BOUNDED_TOP_UP',
                'max_new_drafts':capacity,
                'unapproved_review_backlog':backlog,
                'backlog_cap':7,
            },
            'priority_segments': [],
            'priority_offers': [],
            'suppressed_segments': [],
            'adaptive_ranking': {
                'exploration_share':0.25,
                'qualified_segment_bonus':4,
                'qualified_offer_bonus':2,
                'suppressed_segment_penalty':4,
            },
        }

    def test_autonomous_refill_pauses_at_full_review_backlog(self):
        self.rev.set_conversion_learning_provider(lambda: {
            'next_batch': {
                'status':'PAUSED_REVIEW_BACKLOG',
                'max_new_drafts':0,
                'unapproved_review_backlog':7,
                'backlog_cap':7,
            },
            'adaptive_ranking': {'exploration_share':0.25},
        })
        result=self.rev.autonomous_refill_tick()
        self.assertEqual(result['state']['last_status'],'PAUSED_REVIEW_BACKLOG')
        self.assertEqual(result['open_scouts'],[])
        jobs=self.queue.snapshot()['jobs']
        self.assertFalse(any(j.get('pack_id')=='price_marketing_scout' for j in jobs))

    def test_autonomous_refill_reuses_existing_strong_lead_once(self):
        self.rev.set_conversion_learning_provider(lambda: self.room_learning(capacity=1,backlog=6))
        p=self.rev.add_prospect({
            'business_name':'Existing Verified Lead',
            'website_status':'dated',
            'city':'St. Petersburg, FL',
        })
        with self.rev._connect() as con:
            con.execute(
                "UPDATE prospects SET lead_classification='Strong Lead',marketing_need_score=8,scout_fingerprint='existing-fp' WHERE id=?",
                (p['id'],),
            )
        first=self.rev.autonomous_refill_tick()
        self.assertEqual(first['state']['last_status'],'PREPARED_EXISTING')
        prepared=self.rev.get(p['id'])
        self.assertIsNotNone(prepared['automation_job_id'])
        second=self.rev.autonomous_refill_tick()
        self.assertEqual(second['state']['last_status'],'NO_CHANGE_ALREADY_ACTED')
        jobs=[j for j in self.queue.snapshot()['jobs'] if j.get('pack_id')=='price_marketing_prospect']
        self.assertEqual(len(jobs),1)

    def test_autonomous_refill_reuses_imported_source_and_stages_asset_request(self):
        self.rev.set_conversion_learning_provider(lambda: self.room_learning(capacity=1,backlog=6))
        mid='scout-refill-source'; out=self.base/'runs'/mid/'workspace'/'output'; out.mkdir(parents=True)
        cand=self.fixture_candidate('Reusable Source Lead')
        (out/'prospect_shortlist.json').write_text(json.dumps({
            'strong_leads':[cand],'possibilities':[],'skips':[],'route_groups':[]
        }))
        with self.rev._connect() as con:
            con.execute("INSERT INTO scout_runs(id,job_id,area,requested_count,auto_prepare_count,state,created_at,updated_at) VALUES('srefill','jrefill','St. Petersburg, FL',10,0,'WAITING_HUMAN','2026-10-08T00:00:00Z','2026-10-08T00:00:00Z')")
        imported=self.rev.import_scout_mission({'id':'srefill','auto_prepare_count':0},mid)
        self.assertEqual(imported['prepared_job_ids'],[])
        result=self.rev.autonomous_refill_tick()
        self.assertEqual(result['state']['last_status'],'PREPARED_EXISTING')
        requests=self.base/'data'/'price_asset_handoff'/'requests'
        self.assertTrue(requests.is_dir())
        self.assertEqual(len(list(requests.glob('*.json'))),1)

    def test_autonomous_refill_starts_only_one_fresh_scout_for_unchanged_state(self):
        self.rev.set_conversion_learning_provider(lambda: self.room_learning(capacity=2,backlog=5))
        first=self.rev.autonomous_refill_tick()
        self.assertEqual(first['state']['last_status'],'STARTED_FRESH_SCOUT')
        self.assertEqual(len(first['open_scouts']),1)
        second=self.rev.autonomous_refill_tick()
        self.assertEqual(second['state']['last_status'],'NO_CHANGE_ALREADY_ACTED')
        jobs=[j for j in self.queue.snapshot()['jobs'] if j.get('pack_id')=='price_marketing_scout']
        self.assertEqual(len(jobs),1)

    def test_autonomous_refill_error_cooldown_survives_hold_ticks(self):
        self.rev.set_conversion_learning_provider(lambda: self.room_learning(capacity=2,backlog=5))
        seeded=self.rev._write_refill_state(
            'ERROR',
            'synthetic transient refill failure',
            detail={'error':'synthetic'},
            touch_action=True,
        )
        self.assertTrue(seeded['state']['last_error_at'])
        first=self.rev.autonomous_refill_tick()
        self.assertEqual(first['state']['last_status'],'HOLD_ERROR_RETRY_COOLDOWN')
        error_at=first['state']['last_error_at']
        second=self.rev.autonomous_refill_tick()
        self.assertEqual(second['state']['last_status'],'HOLD_ERROR_RETRY_COOLDOWN')
        self.assertEqual(second['state']['last_error_at'],error_at)
        jobs=[j for j in self.queue.snapshot()['jobs'] if j.get('pack_id')=='price_marketing_scout']
        self.assertEqual(jobs,[])

    def test_autonomous_refill_respects_recent_fresh_scout_cooldown(self):
        self.rev.set_conversion_learning_provider(lambda: self.room_learning(capacity=2,backlog=5))
        now=datetime.now(timezone.utc).isoformat().replace('+00:00','Z')
        with self.rev._connect() as con:
            con.execute(
                "INSERT INTO scout_runs(id,job_id,area,requested_count,auto_prepare_count,state,imported_at,created_at,updated_at) VALUES('recent','recent-job','St. Petersburg, FL',10,0,'FAILED','done',?,?)",
                (now,now),
            )
        result=self.rev.autonomous_refill_tick()
        self.assertEqual(result['state']['last_status'],'HOLD_FRESH_SCOUT_COOLDOWN')
        jobs=[j for j in self.queue.snapshot()['jobs'] if j.get('pack_id')=='price_marketing_scout']
        self.assertEqual(jobs,[])

    def test_live_scout_enqueues_correct_pack(self):
        row=self.rev.start_scout('Pinellas Park, FL',12,'auto repair',0)
        job=self.queue.get_job(row['job_id'])
        self.assertEqual(job['pack_id'],'price_marketing_scout')
        params=json.loads(job['params_json'])
        self.assertEqual(params['area'],'Pinellas Park, FL')
        self.assertEqual(params['quantity'],'12')

    def test_scheduled_scout_uses_skip_if_open(self):
        sched=self.rev.schedule_scout('St. Petersburg, FL',15,'restaurants',3,interval_hours=24,max_runs=10)
        self.assertEqual(sched['pack_id'],'price_marketing_scout')
        self.assertEqual(sched['overlap_policy'],'SKIP_IF_OPEN')
        self.assertEqual(sched['interval_minutes'],1440)
        self.assertEqual(sched['max_runs'],10)

    def test_non_live_mode_refuses_fake_scout(self):
        rev=PriceMarketingRevenueOS(self.base/'data'/'other.sqlite3',ROOT/'config'/'price_marketing.json',self.queue,self.store,
                                    scout_config_path=ROOT/'config'/'prospect_finder.json',runs_dir=self.base/'runs',live_research=False)
        with self.assertRaisesRegex(Exception,'evidence-capable live research path'):
            rev.start_scout('St. Petersburg, FL',5,'restaurants',0)

    def test_import_verified_shortlist_and_merge_duplicate(self):
        mid='scout-m1'; out=self.base/'runs'/mid/'workspace'/'output'; out.mkdir(parents=True)
        cand=self.fixture_candidate()
        (out/'prospect_shortlist.json').write_text(json.dumps({'strong_leads':[cand],'possibilities':[],'skips':[],'route_groups':[{'name':'Central St. Pete'}]}))
        scout={'id':'s1','auto_prepare_count':0}
        with self.rev._connect() as con:
            con.execute("INSERT INTO scout_runs(id,job_id,area,requested_count,auto_prepare_count,state,created_at,updated_at) VALUES('s1','j1','St. Petersburg, FL',10,0,'WAITING_HUMAN','x','x')")
        r=self.rev.import_scout_mission(scout,mid)
        self.assertEqual(r['counts']['strong_leads'],1)
        prospects=self.rev.list(); self.assertEqual(len(prospects),1)
        p=prospects[0]
        self.assertEqual(p['lead_classification'],'Strong Lead')
        self.assertEqual(p['marketing_need_score'],7)
        self.assertEqual(p['first_project'],'Appointment + diagnostic intake landing page')
        # Same evidence imports into the same CRM prospect, not a duplicate.
        with self.rev._connect() as con:
            con.execute("UPDATE scout_runs SET imported_at=NULL,state='WAITING_HUMAN' WHERE id='s1'")
        self.rev.import_scout_mission(scout,mid)
        self.assertEqual(len(self.rev.list()),1)


if __name__=='__main__': unittest.main()