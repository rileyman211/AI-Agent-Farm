import json
import tempfile
import unittest
from pathlib import Path

from engine.power import PowerBroker
from engine.hosttools import HostToolBroker, HostToolError
from engine.artifacts import ArtifactStore
from engine.permissions import CapabilityRegistry
from engine.providers import SimulationProvider
from engine.runner import WorkflowEngine
from engine.state import StateStore, utcnow
from engine.workspace import WorkspaceManager
from engine.workflows import WorkflowRegistry
from engine.memory import MemoryStore
from engine.evidence import EvidenceLedger

ROOT = Path(__file__).resolve().parents[1]


def default_state():
    return {'version':'0.8','booted_at':utcnow(),'event_seq':0,'missions':[],'events':[],'agents':[],'runtime':{},'metrics':{'runs':0,'completed':0,'failed':0,'cancelled':0,'revisions':0,'spend':0.0,'input_tokens':0,'output_tokens':0,'tool_writes':0,'triggered':0}}


class PowerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.power = PowerBroker(self.base/'data'/'power_grants.json')
        self.runs = self.base/'runs'
        self.host = HostToolBroker(self.base, self.runs, self.power)
        (self.runs/'m1'/'workspace').mkdir(parents=True)
        (self.runs/'m2'/'workspace').mkdir(parents=True)

    def tearDown(self):
        self.tmp.cleanup()

    def test_next_stage_grant_expires_and_does_not_cross_agents_or_missions(self):
        g = self.power.grant('forge','ELEVATED','m1',scope='NEXT_STAGE')
        self.assertEqual(self.power.effective('forge','m1')['tier'],'ELEVATED')
        self.assertEqual(self.power.effective('oracle','m1')['tier'],'NORMAL')
        self.assertEqual(self.power.effective('forge','m2')['tier'],'NORMAL')
        self.power.consume_stage('forge','m1')
        self.assertEqual(self.power.effective('forge','m1')['tier'],'NORMAL')

    def test_power_grant_survives_restart_only_for_bound_mission(self):
        self.power.grant('forge','FULL_POWER','m1',scope='MISSION',reason='test')
        reopened = PowerBroker(self.base/'data'/'power_grants.json')
        self.assertEqual(reopened.effective('forge','m1')['tier'],'FULL_POWER')
        self.assertEqual(reopened.effective('forge','m2')['tier'],'NORMAL')
        reopened.expire_mission('m1')
        self.assertEqual(reopened.effective('forge','m1')['tier'],'NORMAL')

    def test_normal_denies_host_tools_elevated_executes_only_in_workspace(self):
        with self.assertRaises(HostToolError):
            self.host.execute('forge','m1',{'tool':'shell.exec','command':'python -c "print(1)"','cwd':'workspace:'})
        self.power.grant('forge','ELEVATED','m1',scope='MISSION')
        ok = self.host.execute('forge','m1',{'tool':'shell.exec','command':'python -c "print(\'POWER_OK\')"','cwd':'workspace:'})
        self.assertTrue(ok['ok']); self.assertIn('POWER_OK',ok['stdout'])
        outside = self.base.parent/'ultron-power-outside-test.txt'
        outside.write_text('outside',encoding='utf-8')
        try:
            with self.assertRaises(HostToolError):
                self.host.execute('forge','m1',{'tool':'fs.read','path':str(outside)})
        finally:
            outside.unlink(missing_ok=True)

    def test_full_power_reaches_local_file_but_external_command_hardline_remains(self):
        outside = self.base.parent/'ultron-power-full-test.txt'
        outside.write_text('FULL_LOCAL_READ_OK',encoding='utf-8')
        try:
            self.power.grant('forge','FULL_POWER','m1',scope='MISSION')
            row = self.host.execute('forge','m1',{'tool':'fs.read','path':str(outside)})
            self.assertTrue(row['ok']); self.assertIn('FULL_LOCAL_READ_OK',row['content'])
            with self.assertRaises(HostToolError):
                self.host.execute('forge','m1',{'tool':'shell.exec','command':'curl https://example.com','cwd':'workspace:'})
        finally:
            outside.unlink(missing_ok=True)

    def test_engine_elevated_forge_performs_real_host_probe_and_consumes_once_grant(self):
        store = StateStore(self.base/'data2'/'state.json', default_state)
        perms = CapabilityRegistry(ROOT/'config'/'agents.json')
        flows = WorkflowRegistry(ROOT/'config'/'workflows')
        artifacts = ArtifactStore(self.base/'runs2', self.base/'outbox')
        workspace = WorkspaceManager(self.base/'runs2', perms)
        memory = MemoryStore(self.base/'data2'/'memory.sqlite3')
        evidence = EvidenceLedger(workspace)
        power = PowerBroker(self.base/'data2'/'power_grants.json')
        host = HostToolBroker(self.base, self.base/'runs2', power)
        engine = WorkflowEngine(store, flows, perms, artifacts, workspace, SimulationProvider(), 'simulation', memory=memory, evidence=evidence, power=power, host_tools=host)
        mission = engine.create_mission('power probe','Exercise a real host tool under a temporary grant.','core_handoff','manual')
        engine.step(mission['id'])  # oracle
        engine.step(mission['id'])  # vector
        power.grant('forge','ELEVATED',mission['id'],scope='NEXT_STAGE')
        result = engine.step(mission['id'])
        self.assertFalse(result['terminal'])
        m = next(x for x in store.state['missions'] if x['id']==mission['id'])
        forge = m['steps'][-1]
        self.assertEqual(forge['power_tier'],'ELEVATED')
        self.assertTrue(any(x.get('tool')=='shell.exec' and x.get('ok') for x in forge.get('host_tool_results',[])))
        self.assertTrue(any('ULTRON_POWER_PROBE_OK' in x.get('stdout','') for x in forge.get('host_tool_results',[])))
        self.assertEqual(power.effective('forge',mission['id'])['tier'],'NORMAL')
        self.assertGreaterEqual(store.state['metrics']['host_tool_execs'],1)


if __name__ == '__main__':
    unittest.main()