import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

from engine.commander import CommanderBatchRouter, CommanderBatchError


class FakePacks:
    def __init__(self):
        self.rows = [
            {
                'id': 'money_opportunity_scout', 'label': 'Money Scout', 'enabled': True,
                'workflow_id': 'core_handoff', 'delivery_recipe_id': None,
                'parameters': [
                    {'name':'goal','required':True,'default':'Make $30'},
                    {'name':'assets','required':False,'default':'assets'},
                    {'name':'budget','required':False,'default':'$0'},
                    {'name':'horizon','required':False,'default':'24 hours'},
                ],
            },
            {
                'id': 'price_marketing_scout', 'label': 'PM Scout', 'enabled': True,
                'workflow_id': 'price_marketing_scout', 'delivery_recipe_id': None,
                'parameters': [
                    {'name':'area','required':True,'default':'Pinellas County, FL'},
                    {'name':'quantity','required':True,'default':'20'},
                    {'name':'categories','required':False,'default':'restaurants'},
                    {'name':'auto_prepare_count','required':True,'default':'5'},
                ],
            },
            {
                'id': 'active_cash_buyer_scout', 'label': 'Buyer Scout', 'enabled': True,
                'workflow_id': 'active_cash_buyer_scout', 'delivery_recipe_id': None,
                'parameters': [
                    {'name':'query','required':True,'default':'buyers'},
                    {'name':'buyer_types','required':False,'default':'small businesses'},
                    {'name':'quantity','required':True,'default':'20'},
                    {'name':'auto_prepare_count','required':True,'default':'3'},
                ],
            },
            {
                'id': 'content_affiliate_pilot', 'label': 'Content', 'enabled': True,
                'workflow_id': 'content_affiliate_pilot', 'delivery_recipe_id': None,
                'parameters': [
                    {'name':'topic','required':True,'default':'topic'},
                    {'name':'audience','required':False,'default':'owners'},
                    {'name':'content_id','required':True,'default':'C1'},
                    {'name':'cta_url','required':False,'default':'https://example.test'},
                    {'name':'evidence','required':False,'default':'none'},
                ],
            },
            {
                'id': 'passive_income_factory', 'label': 'Passive Factory', 'enabled': True,
                'workflow_id': 'passive_income_factory', 'delivery_recipe_id': None,
                'parameters': [
                    {'name':'goal','required':True,'default':'build passive catalog'},
                    {'name':'audience_hint','required':False,'default':'choose niche'},
                    {'name':'product_constraints','required':False,'default':'digital reusable'},
                    {'name':'distribution_constraints','required':False,'default':'no Etsy'},
                ],
            },
            {
                'id': 'digital_product_pilot', 'label': 'Product', 'enabled': True,
                'workflow_id': 'direct_digital_product', 'delivery_recipe_id': None,
                'parameters': [
                    {'name':'product_name','required':False,'default':'Product'},
                    {'name':'research_notes','required':True,'default':'research'},
                ],
            },
            {
                'id': 'verified_production', 'label': 'Verified', 'enabled': True,
                'workflow_id': 'core_handoff', 'delivery_recipe_id': None,
                'parameters': [
                    {'name':'subject','required':True,'default':'subject'},
                    {'name':'instructions','required':True,'default':'instructions'},
                ],
            },
            {
                'id': 'automation_handoff_pack', 'label': 'External', 'enabled': True,
                'workflow_id': 'core_handoff', 'delivery_recipe_id': 'automation_handoff',
                'parameters': [],
            },
        ]

    def list(self):
        return [dict(x) for x in self.rows]

    def compile(self, pack_id, params):
        pack = next(x for x in self.rows if x['id'] == pack_id)
        declared = {x['name']: x for x in pack['parameters']}
        unknown = set(params) - set(declared)
        if unknown:
            raise ValueError('unknown params')
        normalized = {}
        for name, spec in declared.items():
            value = params.get(name, spec.get('default',''))
            if spec.get('required') and not str(value).strip():
                raise ValueError('required')
            normalized[name] = str(value)
        return {'pack_label':pack['label'],'params':normalized,'title':pack['label']}


class FakeAutomation:
    def __init__(self):
        self.jobs=[]

    def enqueue(self, pack_id, params, inputs, priority=50):
        row={'id':f'job-{len(self.jobs)+1}','pack_id':pack_id,'state':'QUEUED','mission_id':None,'error':None}
        self.jobs.append(row)
        return row

    def snapshot(self, **kwargs):
        return {'jobs':list(self.jobs),'events':[],'counts':{'QUEUED':len(self.jobs)}}


class FakeProvider:
    name='simulation'


class ExplodingProvider:
    name='starnet'

    def generate(self, *args, **kwargs):
        raise AssertionError('deterministic Commander mode must not call the provider')



class OversizedScoutProvider:
    name='starnet'

    def generate(self, *args, **kwargs):
        class Result:
            text = '''{
              "summary":"oversized scout test",
              "jobs":[
                {
                  "pack_id":"price_marketing_scout",
                  "priority":90,
                  "params":{"area":"Pinellas County, FL","quantity":"30","categories":"restaurants","auto_prepare_count":"20"},
                  "reason":"test"
                },
                {
                  "pack_id":"active_cash_buyer_scout",
                  "priority":85,
                  "params":{"query":"buyers","buyer_types":"agencies","quantity":"50","auto_prepare_count":"15"},
                  "reason":"test"
                }
              ]
            }'''
        return Result()


class FakeStore:
    def __init__(self):
        self.events=[]

    def event(self, kind, message, **kwargs):
        self.events.append((kind,message))


class CommanderBatchTests(unittest.TestCase):
    def make(self):
        td=tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        return CommanderBatchRouter(Path(td.name)/'commander.json',FakePacks(),FakeAutomation(),FakeProvider(),FakeStore())

    def test_one_prompt_fans_out_multiple_safe_pools(self):
        router=self.make()
        plan=router.plan('Work overnight on cash buyers, Price Marketing prospects, content affiliate groundwork, and a digital product.')
        ids={x['pack_id'] for x in plan['jobs']}
        self.assertIn('price_marketing_scout',ids)
        self.assertIn('active_cash_buyer_scout',ids)
        self.assertIn('content_affiliate_pilot',ids)
        self.assertIn('digital_product_pilot',ids)
        self.assertNotIn('automation_handoff_pack',ids)
        self.assertEqual(plan['mode'],'build_only')

    def test_run_queues_all_planned_jobs_and_persists_status(self):
        router=self.make()
        out=router.run('Prepare cash buyers and content tonight.')
        self.assertTrue(out['ok'])
        self.assertGreaterEqual(len(out['jobs']),2)
        snap=router.snapshot()
        self.assertEqual(len(snap['runs']),1)
        self.assertTrue(all(x['state']=='QUEUED' for x in snap['runs'][0]['jobs']))

    def test_live_money_mode_adds_money_scout(self):
        router=self.make()
        plan=router.plan('Find ways to make at least $30 tonight with affiliates, direct sales and buyer work.', mode='live_money')
        ids=[x['pack_id'] for x in plan['jobs']]
        self.assertEqual(plan['mode'],'live_money')
        self.assertIn('money_opportunity_scout',ids)
        self.assertIn('active_cash_buyer_scout',ids)
        self.assertIn('content_affiliate_pilot',ids)

    def test_exact_tonight_cash_prompt_stays_two_jobs(self):
        router=self.make()
        prompt=(
            'MAKE MONEY TONIGHT. Find up to 8 current verified buyers who are actively asking for digital work I can fulfill tonight or within 24 hours, '
            'excluding Price Marketing and Etsy. Prefer posts from the last 72 hours and normally reject anything older than 14 days unless clearly still open. '
            'Require a real public application/contact path. Prioritize lead research, presentations/documents, copy, landing pages, audits, simple graphics, '
            'sales collateral, research, and similar fast-turn work. Prepare every verified opportunity you find: personalized application/message, scope, '
            'suggested price, proof/sample when useful, fulfillment plan, and exact next action. Do not stop after the top few. Do not spend money, create accounts, fake demand, or claim payment.'
        )
        plan=router.plan(prompt, mode='live_money')
        ids=[x['pack_id'] for x in plan['jobs']]
        self.assertEqual(ids, ['active_cash_buyer_scout', 'money_opportunity_scout'])
        self.assertEqual(plan['jobs'][0]['params']['quantity'], '5')
        self.assertEqual(plan['jobs'][0]['params']['auto_prepare_count'], '3')

    def test_tonight_cash_urgency_overrides_passive_income_flywheel(self):
        router=self.make()
        plan=router.plan(
            'Make money tonight. Also keep building passive income systems, but tonight cash comes first. Excluding Price Marketing and Etsy.',
            mode='live_money',
        )
        ids=[x['pack_id'] for x in plan['jobs']]
        self.assertEqual(ids, ['active_cash_buyer_scout', 'money_opportunity_scout'])
        self.assertEqual(plan['jobs'][0]['priority'], 100)
        self.assertEqual(plan['jobs'][0]['params']['auto_prepare_count'], '3')
        self.assertIn('DIRECT EMPLOYER ONLY', plan['jobs'][0]['params']['query'])
        self.assertEqual(plan['jobs'][1]['params']['horizon'], 'Tonight first; next 24 hours second')

    def test_first_cash_bridge_uses_today_cash_two_lane_plan(self):
        router=self.make()
        plan=router.plan(
            'ULTRON FIRST-CASH BRIDGE MODE. Generate the first verified payment. Use 60/25/15 allocation, exclude Price Marketing and Etsy.',
            mode='live_money',
        )
        ids=[x['pack_id'] for x in plan['jobs']]
        self.assertEqual(ids, ['active_cash_buyer_scout', 'content_affiliate_pilot'])
        self.assertEqual([x['priority'] for x in plan['jobs']], [100, 90])
        self.assertEqual(plan['jobs'][0]['params']['auto_prepare_count'], '3')
        self.assertIn('TODAY CASH', plan['jobs'][0]['params']['query'])
        self.assertIn('short-cycle', plan['jobs'][0]['reason'])
        self.assertIn('$29', plan['jobs'][1]['params']['topic'])
        self.assertIn('cNi6oIbOA2ch7hh4m54F20c', plan['jobs'][1]['params']['cta_url'])
        self.assertNotIn('digital_product_pilot', ids)
        self.assertNotIn('price_marketing_scout', ids)
        self.assertNotIn('money_opportunity_scout', ids)

    def test_passive_income_prompt_prioritizes_reusable_product_flywheel(self):
        router=self.make()
        plan=router.plan(
            'Build passive income systems: build once, sell repeatedly with digital products and a traffic flywheel, excluding Price Marketing and excluding Etsy.',
            mode='live_money',
        )
        ids=[x['pack_id'] for x in plan['jobs']]
        self.assertEqual(ids, ['passive_income_factory'])
        self.assertNotIn('money_opportunity_scout', ids)
        self.assertNotIn('digital_product_pilot', ids)
        self.assertNotIn('content_affiliate_pilot', ids)
        self.assertNotIn('active_cash_buyer_scout', ids)
        self.assertEqual(plan['jobs'][0]['priority'], 100)


    def test_live_money_prioritizes_fresh_buyer_intent(self):
        router=self.make()
        plan=router.plan('Make money now with current buyers.', mode='live_money')
        self.assertEqual(plan['jobs'][0]['pack_id'], 'active_cash_buyer_scout')
        self.assertEqual(plan['jobs'][0]['priority'], 100)
        query=plan['jobs'][0]['params']['query'].lower()
        self.assertIn('direct employer only', query)
        self.assertIn('free application url', query)
        self.assertEqual(plan['jobs'][0]['params']['auto_prepare_count'], '3')

    def test_commander_clamps_oversized_scout_jobs_to_reliable_batch(self):
        td=tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        router=CommanderBatchRouter(
            Path(td.name)/'commander.json', FakePacks(), FakeAutomation(), OversizedScoutProvider(), FakeStore()
        )
        plan=router.plan('Find current buyers and local prospects.', mode='live_money')
        scouts={x['pack_id']:x for x in plan['jobs'] if x['pack_id'] in {'price_marketing_scout','active_cash_buyer_scout'}}
        self.assertEqual(scouts['price_marketing_scout']['params']['quantity'],'8')
        self.assertEqual(scouts['price_marketing_scout']['params']['auto_prepare_count'],'8')
        self.assertEqual(scouts['active_cash_buyer_scout']['params']['quantity'],'5')
        self.assertEqual(scouts['active_cash_buyer_scout']['params']['auto_prepare_count'],'3')

    def test_deterministic_commander_scout_defaults_are_bounded(self):
        router=self.make()
        plan=router.plan('Find cash buyers and Price Marketing prospects tonight.', mode='live_money')
        scouts=[x for x in plan['jobs'] if x['pack_id'] in {'price_marketing_scout','active_cash_buyer_scout'}]
        self.assertTrue(scouts)
        self.assertTrue(all(int(x['params']['quantity']) <= 8 for x in scouts))
        active=[x for x in scouts if x['pack_id']=='active_cash_buyer_scout']
        self.assertTrue(all(int(x['params']['quantity']) <= 5 for x in active))
        self.assertTrue(all(int(x['params']['auto_prepare_count']) <= 3 for x in active))
        self.assertTrue(all(int(x['params']['auto_prepare_count']) <= int(x['params']['quantity']) for x in scouts))

    def test_local_deterministic_mode_skips_starnet_planner_call(self):
        td=tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        router=CommanderBatchRouter(
            Path(td.name)/'commander.json', FakePacks(), FakeAutomation(), ExplodingProvider(), FakeStore()
        )
        with patch.dict('os.environ', {'ULTRON_COMMANDER_DETERMINISTIC':'1'}, clear=False):
            plan=router.plan('Find cash buyers and Price Marketing prospects tonight.', mode='live_money')
        ids={x['pack_id'] for x in plan['jobs']}
        self.assertIn('money_opportunity_scout', ids)
        self.assertIn('active_cash_buyer_scout', ids)

    def test_non_price_non_etsy_prompt_honors_exclusions(self):
        router=self.make()
        plan=router.plan(
            'Build content, affiliate and digital products, excluding Price Marketing prospecting/services and excluding Etsy. Do not use Etsy or prioritize Price Marketing.',
            mode='live_money',
        )
        ids={x['pack_id'] for x in plan['jobs']}
        self.assertNotIn('price_marketing_scout', ids)
        self.assertIn('active_cash_buyer_scout', ids)
        self.assertIn('money_opportunity_scout', ids)
        self.assertIn('content_affiliate_pilot', ids)
        self.assertIn('digital_product_pilot', ids)

    def test_short_prompt_is_rejected(self):
        router=self.make()
        with self.assertRaises(CommanderBatchError):
            router.plan('x')

    def test_invalid_mode_is_rejected(self):
        router=self.make()
        with self.assertRaises(CommanderBatchError):
            router.plan('Do useful work', mode='anything_goes')

    def test_external_recipe_pack_is_never_exposed(self):
        router=self.make()
        self.assertNotIn('automation_handoff_pack',router.snapshot()['safe_packs'])


if __name__ == '__main__':
    unittest.main()