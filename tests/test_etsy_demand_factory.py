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
        self.base = Path(base)

    def root(self, mission_id):
        p = self.base / 'runs' / mission_id / 'workspace'
        p.mkdir(parents=True, exist_ok=True)
        return p


class FakeEngine:
    def __init__(self, store):
        self.store = store
        self.workspace = FakeWorkspace(store.path.parent)
        self.swarm = None

    def create_mission(self, title, brief, workflow_id='core_handoff', run_mode='auto', inputs=None,
                       trigger=None, token_budget=None, stage_token_limit=None, delivery_recipe_id=None,
                       workflow_pack=None, queue_job_id=None):
        mid = f'm{len(self.store.state["missions"]) + 1}'
        mission = {
            'id': mid,
            'title': title,
            'brief': brief,
            'workflow_id': workflow_id,
            'run_mode': run_mode,
            'status': 'RUNNING',
            'trigger': trigger or {},
            'error': None,
            'workflow_pack': workflow_pack or {},
            'queue_job_id': queue_job_id,
        }
        with self.store.lock:
            self.store.state['missions'].insert(0, mission)
            self.store.save()
        return mission

    def start_auto(self, mission_id):
        return None

    def cancel(self, mission_id):
        return None


class EtsyDemandFactoryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.store = StateStore(base / 'state.json', default_state)
        self.packs = WorkflowPackRegistry(ROOT / 'config' / 'workflow_packs.json')
        self.engine = FakeEngine(self.store)
        self.q = AutomationQueue(
            base / 'automation.sqlite3',
            self.packs,
            self.engine,
            self.store,
            max_concurrency=1,
        )
        self.base = base

    def tearDown(self):
        self.q.stop()
        self.tmp.cleanup()

    def _completed_monitor(self, candidates, recommendation=None, mission_id='etsy-monitor-1'):
        mission = {
            'id': mission_id,
            'status': 'COMPLETE',
            'workflow_pack': {'pack_id': 'etsy_demand_monitor'},
            'steps': [],
        }
        with self.store.lock:
            self.store.state['missions'].insert(0, mission)
            self.store.save()
        root = self.engine.workspace.root(mission_id)
        (root / 'output').mkdir(parents=True, exist_ok=True)
        (root / 'output' / 'etsy_demand_rankings.json').write_text(
            json.dumps({
                'checked_at': '2026-10-08T22:00:00-04:00',
                'candidates': candidates,
                'recommendation': recommendation or {},
            }),
            encoding='utf-8',
        )
        return mission

    def _candidate(self, candidate_id='pool_service_social_kit', score=91, decision='BUILD_NOW', sources=None):
        return {
            'candidate_id': candidate_id,
            'product_name': 'Pool Service Social Content Kit',
            'niche': 'pool service',
            'score_0_100': score,
            'decision': decision,
            'evidence_urls': sources or [
                'https://www.etsy.com/market/pool_service_social_media_templates',
                'https://www.etsy.com/market/pool_service_templates',
            ],
            'evidence_summary': 'Public Etsy pages show visible buyer-review activity in a narrow niche.',
            'visible_competition': 'narrow relative to broad social template categories',
            'visible_price_band': '$4-$25 visible public offers',
            'build_formats': ['SVG','PNG','CSV','PDF','ZIP'],
            'differentiation': 'seasonal maintenance, booking CTAs, and service education',
            'target_price_usd': 14.99,
            'build_brief': 'Build original service reminder and seasonal promo layouts with captions.',
        }

    def test_monitor_and_factory_packs_compile(self):
        scout = self.packs.compile('etsy_demand_monitor', {})
        self.assertEqual(scout['workflow_id'], 'etsy_demand_monitor')
        factory = self.packs.compile('etsy_product_factory', {
            'candidate_id':'pool_service_social_kit',
            'product_name':'Pool Service Kit',
            'niche':'pool service',
            'score':'91',
            'target_price':'14.99',
            'build_formats':'SVG, PNG, CSV, PDF, ZIP',
            'evidence':'SOURCE: https://www.etsy.com/market/pool_service_templates',
            'build_brief':'Build an original product.',
        })
        self.assertEqual(factory['workflow_id'], 'etsy_production')
        self.assertIn('Stop at human approval', factory['brief'])

    def test_completed_monitor_queues_one_high_score_unbuilt_product(self):
        mission = self._completed_monitor(
            [self._candidate()],
            {'top_candidate_id':'pool_service_social_kit','why_now':'strong narrow demand signal'},
        )
        job = self.q._queue_etsy_product_followup(mission['id'])
        self.assertIsNotNone(job)
        self.assertEqual(job['pack_id'], 'etsy_product_factory')
        params = json.loads(job['params_json'])
        self.assertEqual(params['candidate_id'], 'pool_service_social_kit')
        self.assertEqual(params['target_price'], '14.99')
        self.assertIn('DEMAND SIGNALS ONLY; NOT SALES COUNTS', params['evidence'])
        self.assertEqual(job['idempotency_key'], 'etsy-product-factory:pool_service_social_kit')

    def test_demand_history_tracks_latest_score_delta_and_used_state(self):
        first = self._completed_monitor(
            [self._candidate(score=82)],
            mission_id='etsy-monitor-history-1',
        )
        self.q._queue_etsy_product_followup(first['id'])
        second_candidate = self._candidate(score=91)
        second_candidate['decision'] = 'BUILD_NEXT'
        second = self._completed_monitor(
            [second_candidate],
            mission_id='etsy-monitor-history-2',
        )
        self.q._queue_etsy_product_followup(second['id'])
        snap = self.q.etsy_demand_snapshot(limit=20)
        row = next(x for x in snap['candidates'] if x['candidate_id'] == 'pool_service_social_kit')
        self.assertEqual(row['score'], 91.0)
        self.assertEqual(row['score_delta'], 9.0)
        self.assertTrue(row['already_queued_or_built'])
        self.assertEqual(len(row['evidence_urls']), 2)
        self.assertIn('not sales counts', snap['truth_boundary'])

    def test_duplicate_candidate_is_not_queued_twice(self):
        mission = self._completed_monitor([self._candidate()])
        first = self.q._queue_etsy_product_followup(mission['id'])
        second = self.q._queue_etsy_product_followup(mission['id'])
        self.assertIsNotNone(first)
        self.assertIsNone(second)
        jobs = [x for x in self.q.snapshot()['jobs'] if x['pack_id'] == 'etsy_product_factory']
        self.assertEqual(len(jobs), 1)

    def test_weak_or_single_source_candidate_does_not_build(self):
        mission = self._completed_monitor([
            self._candidate(score=69),
            self._candidate(
                candidate_id='single-source',
                score=95,
                sources=['https://www.etsy.com/market/example'],
            ),
        ])
        self.assertIsNone(self.q._queue_etsy_product_followup(mission['id']))
        self.assertFalse(any(x['pack_id'] == 'etsy_product_factory' for x in self.q.snapshot()['jobs']))

    def test_factory_stops_at_two_open_products(self):
        for i in range(2):
            self.q.enqueue('etsy_product_factory', {
                'candidate_id': f'existing-{i}',
                'product_name': f'Existing {i}',
                'niche': 'test',
                'score':'90',
                'target_price':'14.99',
                'build_formats':'SVG, PNG, CSV, PDF, ZIP',
                'evidence':'SOURCE: https://www.etsy.com/market/a\nSOURCE: https://www.etsy.com/market/b',
                'build_brief':'existing',
            }, idempotency_key=f'etsy-product-factory:existing-{i}')
        mission = self._completed_monitor([self._candidate()])
        self.assertIsNone(self.q._queue_etsy_product_followup(mission['id']))
        jobs = [x for x in self.q.snapshot()['jobs'] if x['pack_id'] == 'etsy_product_factory']
        self.assertEqual(len(jobs), 2)

    def test_runtime_arms_monitor_and_exposes_status_endpoint(self):
        runtime = (ROOT / 'runtime.py').read_text(encoding='utf-8')
        self.assertIn('_ensure_etsy_demand_lane()', runtime)
        self.assertIn("'Etsy Demand Scout — continuous'", runtime)
        self.assertIn("idempotency_key='etsy-demand-bootstrap:v1'", runtime)
        self.assertIn("'/api/etsy-demand-monitor'", runtime)
        self.assertIn("'etsy_continuous_demand_factory': True", runtime)

    def test_dashboard_exposes_monitor_and_factory_boundaries(self):
        app = (ROOT / 'frontend' / 'app.js').read_text(encoding='utf-8')
        self.assertIn('ETSY DEMAND + PRODUCTION FACTORY', app)
        self.assertIn('DEMAND MONITOR:', app)
        self.assertIn('AUTO-BUILD PER SCOUT: 1', app)
        self.assertIn('MAX OPEN PREPARING: 2', app)
        self.assertIn('PUBLISH / FEES: HUMAN ONLY', app)
        self.assertIn('DEMAND SCOREBOARD', app)
        self.assertIn('Score changes compare the latest public-evidence scout', app)

    def test_swarm_routes_etsy_lane_as_passive_products(self):
        swarm = json.loads((ROOT / 'config' / 'swarm.json').read_text(encoding='utf-8'))
        passive = next(x for x in swarm['money_lanes'] if x['id'] == 'passive_products')
        self.assertIn('etsy_demand_monitor', passive['pack_ids'])
        self.assertIn('etsy_product_factory', passive['pack_ids'])
        lanes = {x['id']: x for x in swarm['pools']}
        self.assertIn('etsy_demand_monitor', lanes['passive_research']['workflow_ids'])
        self.assertIn('etsy_production', lanes['passive_build']['workflow_ids'])

    def test_workflow_policy_requires_public_evidence_and_no_auto_publish(self):
        workflow = json.loads((ROOT / 'config' / 'workflows' / 'etsy_demand_monitor.json').read_text(encoding='utf-8'))
        self.assertFalse(workflow['require_approval'])
        text = json.dumps(workflow)
        self.assertIn('at least two distinct URLs', text)
        self.assertIn('Review counts and badges are demand signals, NEVER sales counts', text)
        policy = json.loads((ROOT / 'config' / 'etsy_demand_monitor.json').read_text(encoding='utf-8'))
        rules = ' '.join(policy['production_rules']).lower()
        self.assertIn('never auto-publish', rules)
        self.assertEqual(policy['monitor']['max_auto_builds_per_monitor_run'], 1)
        self.assertEqual(policy['monitor']['max_products_preparing'], 2)


if __name__ == '__main__':
    unittest.main()
