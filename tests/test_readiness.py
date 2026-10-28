import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from engine.packs import WorkflowPackRegistry
from engine.permissions import CapabilityRegistry
from engine.policy_context import PolicyContext
from engine.providers import ProviderResult
from engine.readiness import RevenueLaunchDoctor, ReadinessError
from engine.state import StateStore
from engine.workflows import WorkflowRegistry
from tests.pack_fixture import enabled_pack_registry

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


class FakeOllama(FakeProvider):
    name='ollama'; model='qwen3:1.7b'
    def status(self):
        return {'ok':self.ok,'provider':'ollama','model':self.model}
    def generate(self, prompt, *, context=None):
        self.calls += 1
        raise AssertionError('direct Ollama readiness probe must test host web broker directly')


class FakeHostWeb:
    def __init__(self, *, enabled=True, results=True):
        self.web_enabled=enabled
        self.results=results
        self.calls=[]
    def execute(self, agent_id, mission_id, action):
        self.calls.append({'agent_id':agent_id,'mission_id':mission_id,'action':dict(action)})
        rows=[{'title':'OpenAI','url':'https://openai.com/'}] if self.results else []
        return {'tool':'web.search','ok':True,'query':action.get('query'),'results':rows}


class FakeAutomation:
    def __init__(self):
        self.schedules=[]
        self.engine = SimpleNamespace(
            workflows=WorkflowRegistry(ROOT/'config/workflows'),
            permissions=CapabilityRegistry(ROOT/'config/agents.json'),
            policy_context=PolicyContext(ROOT),
        )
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
        self.packs=enabled_pack_registry(ROOT/'config'/'workflow_packs.json', self.root/'workflow_packs.test.json', {'price_marketing_scout','price_marketing_prospect'})
        self.automation=FakeAutomation()
    def tearDown(self): self.tmp.cleanup()

    def doctor(self, provider=None, live=True, host_tools=None):
        provider=provider or FakeProvider()
        doctor = RevenueLaunchDoctor(
            self.root,provider,self.packs,self.automation,FakeRevenue(self.automation,live=live),
            self.store,host_tools=host_tools
        )
        # These tests isolate web/context/arming behavior. Actual engine-owned
        # worker acceptance and failure cases live in test_worker_verification.
        doctor._worker_execution_viability = lambda rows: {
            'ok': True, 'workers': [], 'detail': 'Explicit verified-worker fixture'}
        return doctor

    def test_passive_checks_require_active_web_probe(self):
        d=self.doctor(); snap=d.snapshot()
        self.assertTrue(snap['ready_to_probe'])
        self.assertFalse(snap['ready_to_arm'])
        web=next(x for x in snap['checks'] if x['id']=='web_probe')
        self.assertFalse(web['ok'])
        self.assertEqual(d.provider.calls,0)

    @patch.dict(os.environ, {'OLLAMA_NUM_CTX': '65536', 'OLLAMA_NUM_PREDICT': '4096',
                            'OLLAMA_MIN_OUTPUT_RESERVE': '1024', 'OLLAMA_CONTEXT_OVERHEAD': '256'})
    def test_direct_ollama_with_host_web_can_probe_and_arm_without_model_browse_claim(self):
        provider=FakeOllama()
        host=FakeHostWeb(enabled=True,results=True)
        d=self.doctor(provider,live=True,host_tools=host)
        before=d.snapshot()
        self.assertTrue(before['ready_to_probe'])
        self.assertFalse(before['ready_to_arm'])
        self.assertTrue(next(x for x in before['checks'] if x['id']=='host_web')['ok'])
        snap=d.probe_web()
        self.assertTrue(snap['ready_to_arm'])
        self.assertEqual(provider.calls,0)
        self.assertEqual(len(host.calls),1)
        self.assertEqual(host.calls[0]['action']['tool'],'web.search')
        self.assertEqual(snap['web_probe']['transport'],'ultron_host_web')
        self.assertEqual(snap['web_probe']['input_tokens'],0)
        self.assertIn('web.search',snap['web_probe']['tools'])

    def test_direct_ollama_without_host_web_is_blocked_before_probe(self):
        provider=FakeOllama()
        host=FakeHostWeb(enabled=False)
        d=self.doctor(provider,live=False,host_tools=host)
        snap=d.snapshot()
        self.assertFalse(snap['ready_to_probe'])
        self.assertFalse(next(x for x in snap['checks'] if x['id']=='host_web')['ok'])
        with self.assertRaises(ReadinessError):
            d.probe_web()

    @patch.dict(os.environ, {'OLLAMA_NUM_CTX': '65536', 'OLLAMA_NUM_PREDICT': '4096',
                            'OLLAMA_MIN_OUTPUT_RESERVE': '1024', 'OLLAMA_CONTEXT_OVERHEAD': '256'})
    def test_direct_ollama_probe_requires_nonempty_public_search_result(self):
        provider=FakeOllama()
        host=FakeHostWeb(enabled=True,results=False)
        d=self.doctor(provider,live=True,host_tools=host)
        with self.assertRaisesRegex(ReadinessError,'no usable public result'):
            d.probe_web()
        self.assertFalse(d.snapshot()['ready_to_arm'])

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
