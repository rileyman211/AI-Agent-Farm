import tempfile
import unittest
from pathlib import Path

from engine.packs import WorkflowPackRegistry
from engine.providers import ProviderResult
from engine.readiness import RevenueLaunchDoctor, ReadinessError
from engine.state import StateStore

ROOT = Path(__file__).resolve().parents[1]


def state0():
    return {'version':'test','missions':[],'events':[],'agents':[],'runtime':{},'metrics':{},'event_seq':0}


class FakeProvider:
    name='starnet'; model='fake'
    def __init__(self, *, web=True, floor=True, async_runs=True, ok=True):
        self.web=web; self.floor=floor; self.async_runs=async_runs; self.ok=ok; self.calls=0
    def status(self):
        return {
            'ok': self.ok, 'provider': self.name, 'base_url':'http://127.0.0.1:8787',
            'floor_roles_ready': self.floor, 'missing_floor_roles': [] if self.floor else ['SHIPPING'],
            'async_runs': self.async_runs,
        }
    def generate(self, prompt, *, context=None):
        self.calls += 1
        tool='web_search' if self.web else 'shell.exec'
        return ProviderResult(
            text='{"ok":true,"checked":"public web","note":"probe"}',
            input_tokens=12, output_tokens=4,
            metadata={'provider':'starnet','model':'ORACLE','run_id':'probe-run-1','transport':'async_runs','tool_events':[
                {'event':'tool.started','tool':tool,'call_id':'c1'},
                {'event':'tool.completed','tool':tool,'call_id':'c1','error':False},
            ]},
        )


class FakeSimulation(FakeProvider):
    name='simulation'; model='SIM'
    def status(self):
        return {'ok':True,'provider':'simulation','floor_roles_ready':False,'missing_floor_roles':['ORACLE','VECTOR','FORGE','WATCHDOG','SHIPPING'],'async_runs':False}


class FakeAutomation:
    def __init__(self): self.schedules=[]
    def snapshot(self):
        return {'active':True,'max_concurrency':1,'jobs':[],'schedules':list(self.schedules)}


class FakeScoutPolicy: pass


class FakeRevenue:
    def __init__(self, automation, *, live=True):
        self.automation=automation; self.live_research=live; self.scout_policy=FakeScoutPolicy(); self.calls=0
    def schedule_scout(self, area, quantity, categories, auto_prepare_count, interval_hours, max_runs=None):
        self.calls += 1
        row={
            'id':f'sched-{self.calls}','name':f'Price Marketing Live Scout — {area}','pack_id':'price_marketing_scout',
            'enabled':True,'interval_minutes':interval_hours*60,'max_runs':max_runs,'run_count':0,
            'params':{'area':area,'quantity':str(quantity),'categories':categories,'auto_prepare_count':str(auto_prepare_count)},
        }
        self.automation.schedules.append(row)
        return row


class RevenueReadinessTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.root=Path(self.tmp.name); (self.root/'data').mkdir()
        self.store=StateStore(self.root/'data'/'state.json',state0)
        self.packs=WorkflowPackRegistry(ROOT/'config'/'workflow_packs.json')
        self.automation=FakeAutomation()
    def tearDown(self): self.tmp.cleanup()

    def doctor(self, provider=None, live=True):
        provider=provider or FakeProvider()
        return RevenueLaunchDoctor(self.root,provider,self.packs,self.automation,FakeRevenue(self.automation,live=live),self.store)

    def test_passive_checks_require_active_web_probe(self):
        d=self.doctor(); snap=d.snapshot()
        self.assertTrue(snap['ready_to_probe'])
        self.assertFalse(snap['ready_to_arm'])
        web=next(x for x in snap['checks'] if x['id']=='web_probe')
        self.assertFalse(web['ok'])
        self.assertEqual(d.provider.calls,0)

    def test_non_starnet_cannot_probe_or_arm(self):
        d=self.doctor(FakeSimulation(),live=False)
        snap=d.snapshot(); self.assertFalse(snap['ready_to_probe']); self.assertFalse(snap['ready_to_arm'])
        with self.assertRaises(ReadinessError): d.probe_web()
        with self.assertRaises(ReadinessError): d.arm_revenue()

    def test_probe_requires_real_web_tool_event(self):
        d=self.doctor(FakeProvider(web=False))
        with self.assertRaisesRegex(ReadinessError,'no successful web tool event'):
            d.probe_web()
        self.assertFalse(d.snapshot()['ready_to_arm'])

    def test_probe_passes_on_web_search_and_is_persisted(self):
        provider=FakeProvider(web=True)
        d=self.doctor(provider)
        snap=d.probe_web()
        self.assertTrue(snap['ready_to_arm'])
        self.assertIn('web_search',snap['web_probe']['tools'])
        self.assertEqual(snap['web_probe']['input_tokens'],12)
        d2=self.doctor(provider)
        self.assertTrue(d2.snapshot()['ready_to_arm'])
        self.assertEqual(provider.calls,1)

    def test_arm_is_guarded_and_duplicate_safe(self):
        d=self.doctor(); d.probe_web()
        first=d.arm_revenue(area='Pinellas County, FL',quantity=10,auto_prepare_count=3,interval_hours=24)
        self.assertTrue(first['ok']); self.assertFalse(first['profile']['reused_existing_schedule'])
        second=d.arm_revenue(area='Pinellas County, FL',quantity=10,auto_prepare_count=3,interval_hours=24)
        self.assertTrue(second['profile']['reused_existing_schedule'])
        self.assertEqual(len(self.automation.schedules),1)
        self.assertEqual(first['schedule']['id'],second['schedule']['id'])

    def test_missing_floor_role_blocks_probe(self):
        d=self.doctor(FakeProvider(floor=False))
        snap=d.snapshot(); self.assertFalse(snap['ready_to_probe'])
        self.assertFalse(next(x for x in snap['checks'] if x['id']=='floor_roles')['ok'])


if __name__=='__main__': unittest.main()