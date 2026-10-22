import json
import os
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from engine.artifacts import ArtifactStore
from engine.connectors import ExternalActionBroker, ConnectorError
from engine.recipes import ActionRecipeRegistry, RecipeError
from engine.evidence import EvidenceLedger
from engine.memory import MemoryStore
from engine.permissions import CapabilityRegistry
from engine.providers import SimulationProvider
from engine.runner import WorkflowEngine
from engine.state import StateStore, utcnow
from engine.workspace import WorkspaceManager
from engine.workflows import WorkflowRegistry

ROOT = Path(__file__).resolve().parents[1]


class CaptureHandler(BaseHTTPRequestHandler):
    calls = []
    def log_message(self, *args): pass
    def do_POST(self):
        n = int(self.headers.get('Content-Length','0') or 0)
        body = self.rfile.read(n)
        self.__class__.calls.append({'path': self.path, 'body': body, 'headers': dict(self.headers)})
        if self.path == '/redirect':
            self.send_response(302); self.send_header('Location','/hook'); self.end_headers(); return
        payload = json.dumps({'ok': True, 'received': len(body)}).encode()
        self.send_response(200); self.send_header('Content-Type','application/json'); self.send_header('Content-Length',str(len(payload))); self.end_headers(); self.wfile.write(payload)


def default_state():
    return {'version':'0.10','booted_at':utcnow(),'event_seq':0,'missions':[],'events':[],'agents':[],'runtime':{},'metrics':{'runs':0,'completed':0,'failed':0,'cancelled':0,'revisions':0,'spend':0.0,'input_tokens':0,'output_tokens':0,'tool_writes':0,'triggered':0}}


class ConnectorTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.base = Path(self.tmp.name)
        CaptureHandler.calls = []
        self.server = ThreadingHTTPServer(('127.0.0.1',0), CaptureHandler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True); self.thread.start()
        self.url = f'http://127.0.0.1:{self.server.server_port}/hook'
        self.cfg = self.base/'connectors.json'
        self.cfg.write_text(json.dumps({'connectors':[{'id':'test_webhook','kind':'webhook','enabled':True,'url':self.url}]}))
        self.broker = ExternalActionBroker(self.cfg, self.base/'ledger.json')
        self.recipes_cfg = self.base/'action_recipes.json'
        self.recipes_cfg.write_text(json.dumps({'version':1,'recipes':[{
            'id':'test_webhook_recipe','label':'Test Webhook','enabled':True,'connector_id':'test_webhook','action_kind':'webhook.post',
            'fields':{'instruction':{'type':'string','required':True,'max_length':4000},'tags':{'type':'string_list','required':False,'max_items':8,'item_max_length':80}},
            'fixed':{'payload':{'test_recipe':True}}
        }]}))
        self.recipes = ActionRecipeRegistry(self.recipes_cfg)

    def tearDown(self):
        self.server.shutdown(); self.server.server_close(); self.tmp.cleanup()

    def test_fixed_destination_plan_and_exactly_once_success(self):
        plan = self.broker.plan('m1',[{'kind':'webhook.post','connector_id':'test_webhook','payload':{'hello':'world'},'url':'https://evil.invalid'}])
        self.assertEqual(plan['actions'][0]['destination'], self.url)
        first = self.broker.execute_plan('m1',plan)
        self.assertEqual(first[0]['status'],'SUCCEEDED'); self.assertEqual(len(CaptureHandler.calls),1)
        second = self.broker.execute_plan('m1',plan)
        self.assertTrue(second[0].get('duplicate_suppressed')); self.assertEqual(len(CaptureHandler.calls),1)
        self.assertEqual(CaptureHandler.calls[0]['headers'].get('Idempotency-Key'), plan['actions'][0]['action_id'])

    def test_github_issue_adapter_uses_allowlisted_repo_and_env_token(self):
        cfg2 = self.base/'github_connectors.json'
        cfg2.write_text(json.dumps({'connectors':[{'id':'gh','kind':'github_issue','enabled':True,'repository':'acme/widgets','token_env':'ULTRON_TEST_GITHUB_TOKEN','api_base':f'http://127.0.0.1:{self.server.server_port}'}]}))
        old=os.environ.get('ULTRON_TEST_GITHUB_TOKEN'); os.environ['ULTRON_TEST_GITHUB_TOKEN']='fake-test-token'
        try:
            broker=ExternalActionBroker(cfg2,self.base/'github_ledger.json')
            plan=broker.plan('gm1',[{'kind':'github.issue.create','connector_id':'gh','title':'ULTRON proof','body':'exact approved issue body','repository':'evil/override'}])
            self.assertEqual(plan['actions'][0]['repository'],'acme/widgets')
            result=broker.execute_plan('gm1',plan)
            self.assertEqual(result[0]['status'],'SUCCEEDED')
            self.assertEqual(CaptureHandler.calls[-1]['path'],'/repos/acme/widgets/issues')
            self.assertEqual(CaptureHandler.calls[-1]['headers'].get('Authorization'),'Bearer fake-test-token')
        finally:
            if old is None: os.environ.pop('ULTRON_TEST_GITHUB_TOKEN',None)
            else: os.environ['ULTRON_TEST_GITHUB_TOKEN']=old

    def test_webhook_redirect_is_not_followed(self):
        cfg2=self.base/'redirect_connectors.json'
        cfg2.write_text(json.dumps({'connectors':[{'id':'r','kind':'webhook','enabled':True,'url':f'http://127.0.0.1:{self.server.server_port}/redirect'}]}))
        broker=ExternalActionBroker(cfg2,self.base/'redirect_ledger.json')
        plan=broker.plan('r1',[{'kind':'webhook.post','connector_id':'r','payload':{'x':1}}])
        result=broker.execute_plan('r1',plan)
        self.assertEqual(result[0]['status'],'FAILED')
        self.assertEqual([c['path'] for c in CaptureHandler.calls],['/redirect'])

    def test_started_action_becomes_uncertain_after_restart_and_is_not_replayed(self):
        plan = self.broker.plan('m2',[{'kind':'webhook.post','connector_id':'test_webhook','payload':{'x':1}}])
        aid = plan['actions'][0]['action_id']
        ledger = json.loads((self.base/'ledger.json').read_text())
        ledger['actions'][aid]={'action_id':aid,'mission_id':'m2','status':'STARTED','kind':'webhook.post','connector_id':'test_webhook'}
        (self.base/'ledger.json').write_text(json.dumps(ledger))
        restarted = ExternalActionBroker(self.cfg, self.base/'ledger.json')
        with self.assertRaises(ConnectorError): restarted.execute_plan('m2', plan)
        self.assertEqual(len(CaptureHandler.calls),0)
        self.assertEqual(restarted.ledger_snapshot('m2')['actions'][0]['status'],'UNCERTAIN')

    def test_engine_requires_second_approval_then_executes_and_ships(self):
        store=StateStore(self.base/'data'/'state.json',default_state)
        perms=CapabilityRegistry(ROOT/'config'/'agents.json'); flows=WorkflowRegistry(ROOT/'config'/'workflows')
        artifacts=ArtifactStore(self.base/'runs',self.base/'outbox'); ws=WorkspaceManager(self.base/'runs',perms)
        memory=MemoryStore(self.base/'data'/'memory.sqlite3'); evidence=EvidenceLedger(ws)
        engine=WorkflowEngine(store,flows,perms,artifacts,ws,SimulationProvider(),'simulation',memory=memory,evidence=evidence,external_actions=self.broker,action_recipes=self.recipes)
        m=engine.create_mission('connector test','EXTERNAL_ACTION_TEST create a deliverable and propose the test webhook.','core_handoff','auto',delivery_recipe_id='test_webhook_recipe')
        end=time.time()+10
        while time.time()<end:
            cur=next(x for x in store.state['missions'] if x['id']==m['id'])
            if cur['status']=='AWAITING_APPROVAL': break
            time.sleep(.05)
        self.assertEqual(cur['status'],'AWAITING_APPROVAL')
        engine.approve(m['id'],note='artifact approved')
        end=time.time()+10
        while time.time()<end:
            cur=next(x for x in store.state['missions'] if x['id']==m['id'])
            if cur['status']=='AWAITING_ACTION_APPROVAL': break
            time.sleep(.05)
        self.assertEqual(cur['status'],'AWAITING_ACTION_APPROVAL')
        self.assertIsNone(cur['outbox_file']); self.assertEqual(len(CaptureHandler.calls),0)
        with self.assertRaises(RuntimeError): engine.approve_external_actions(m['id'],confirm='wrong')
        self.assertEqual(len(CaptureHandler.calls),0)
        done=engine.approve_external_actions(m['id'],note='execute exact webhook',confirm='EXECUTE EXTERNAL ACTIONS')
        self.assertEqual(done['status'],'COMPLETE'); self.assertEqual(len(CaptureHandler.calls),1)
        self.assertTrue(done['outbox_file']); self.assertEqual(done['external_action_receipts'][0]['status'],'SUCCEEDED')
        self.assertTrue((self.base/'runs'/m['id']/'workspace'/'meta'/'external_action_receipts.json').exists())

    def test_artifact_tamper_after_shipping_plan_invalidates_before_network_execution(self):
        store=StateStore(self.base/'data3'/'state.json',default_state)
        perms=CapabilityRegistry(ROOT/'config'/'agents.json'); flows=WorkflowRegistry(ROOT/'config'/'workflows')
        artifacts=ArtifactStore(self.base/'runs3',self.base/'outbox3'); ws=WorkspaceManager(self.base/'runs3',perms)
        engine=WorkflowEngine(store,flows,perms,artifacts,ws,SimulationProvider(),'simulation',memory=MemoryStore(self.base/'data3'/'memory.sqlite3'),evidence=EvidenceLedger(ws),external_actions=self.broker,action_recipes=self.recipes)
        m=engine.create_mission('tamper connector','EXTERNAL_ACTION_TEST prepare webhook.','core_handoff','auto',delivery_recipe_id='test_webhook_recipe')
        end=time.time()+10
        while time.time()<end:
            cur=next(x for x in store.state['missions'] if x['id']==m['id'])
            if cur['status']=='AWAITING_APPROVAL': break
            time.sleep(.05)
        engine.approve(m['id'])
        end=time.time()+10
        while time.time()<end:
            cur=next(x for x in store.state['missions'] if x['id']==m['id'])
            if cur['status']=='AWAITING_ACTION_APPROVAL': break
            time.sleep(.05)
        (self.base/'runs3'/m['id']/'workspace'/'output'/'deliverable.md').write_text('tampered after artifact approval')
        with self.assertRaises(RuntimeError): engine.approve_external_actions(m['id'],confirm='EXECUTE EXTERNAL ACTIONS')
        self.assertEqual(len(CaptureHandler.calls),0)
        cur=next(x for x in store.state['missions'] if x['id']==m['id'])
        self.assertEqual(cur['status'],'PAUSED'); self.assertEqual(cur['next_stage_id'],'qa'); self.assertEqual(cur['approval']['status'],'STALE')

    def test_action_review_can_be_acknowledged_without_retry_and_finalize_local_bundle(self):
        store=StateStore(self.base/'data4'/'state.json',default_state)
        perms=CapabilityRegistry(ROOT/'config'/'agents.json'); flows=WorkflowRegistry(ROOT/'config'/'workflows')
        artifacts=ArtifactStore(self.base/'runs4',self.base/'outbox4'); ws=WorkspaceManager(self.base/'runs4',perms)
        engine=WorkflowEngine(store,flows,perms,artifacts,ws,SimulationProvider(),'simulation',memory=MemoryStore(self.base/'data4'/'memory.sqlite3'),evidence=EvidenceLedger(ws),external_actions=self.broker,action_recipes=self.recipes)
        m=engine.create_mission('review connector','EXTERNAL_ACTION_TEST prepare webhook.','core_handoff','auto',delivery_recipe_id='test_webhook_recipe')
        end=time.time()+10
        while time.time()<end:
            cur=next(x for x in store.state['missions'] if x['id']==m['id'])
            if cur['status']=='AWAITING_APPROVAL': break
            time.sleep(.05)
        engine.approve(m['id'])
        end=time.time()+10
        while time.time()<end:
            cur=next(x for x in store.state['missions'] if x['id']==m['id'])
            if cur['status']=='AWAITING_ACTION_APPROVAL': break
            time.sleep(.05)
        cur['status']='ACTION_REVIEW'; cur['external_action_receipts']=[{'action_id':'x','status':'UNCERTAIN'}]; store.save()
        done=engine.reject_external_actions(m['id'],note='manually reconciled; do not retry')
        self.assertEqual(done['status'],'COMPLETE'); self.assertEqual(done['external_action_approval']['status'],'REVIEW_ACKNOWLEDGED_NO_RETRY'); self.assertEqual(len(CaptureHandler.calls),0)

    def test_commander_can_reject_external_delivery_and_keep_local_bundle(self):
        store=StateStore(self.base/'data2'/'state.json',default_state)
        perms=CapabilityRegistry(ROOT/'config'/'agents.json'); flows=WorkflowRegistry(ROOT/'config'/'workflows')
        artifacts=ArtifactStore(self.base/'runs2',self.base/'outbox2'); ws=WorkspaceManager(self.base/'runs2',perms)
        engine=WorkflowEngine(store,flows,perms,artifacts,ws,SimulationProvider(),'simulation',memory=MemoryStore(self.base/'data2'/'memory.sqlite3'),evidence=EvidenceLedger(ws),external_actions=self.broker,action_recipes=self.recipes)
        m=engine.create_mission('reject connector','EXTERNAL_ACTION_TEST local output is enough.','core_handoff','auto',delivery_recipe_id='test_webhook_recipe')
        end=time.time()+10
        while time.time()<end:
            cur=next(x for x in store.state['missions'] if x['id']==m['id'])
            if cur['status']=='AWAITING_APPROVAL': break
            time.sleep(.05)
        engine.approve(m['id'])
        end=time.time()+10
        while time.time()<end:
            cur=next(x for x in store.state['missions'] if x['id']==m['id'])
            if cur['status']=='AWAITING_ACTION_APPROVAL': break
            time.sleep(.05)
        done=engine.reject_external_actions(m['id'],note='do not send externally')
        self.assertEqual(done['status'],'COMPLETE'); self.assertEqual(len(CaptureHandler.calls),0); self.assertTrue(done['outbox_file'])


if __name__=='__main__': unittest.main()
