import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import threading
import os

from engine.artifacts import ArtifactStore
from engine.connectors import ExternalActionBroker
from engine.evidence import EvidenceLedger
from engine.memory import MemoryStore
from engine.permissions import CapabilityRegistry
from engine.providers import SimulationProvider, ProviderResult
from engine.recipes import ActionRecipeRegistry, RecipeError
from engine.runner import WorkflowEngine
from engine.state import StateStore, utcnow
from engine.workspace import WorkspaceManager
from engine.workflows import WorkflowRegistry

ROOT = Path(__file__).resolve().parents[1]


def default_state():
    return {'version':'0.10','booted_at':utcnow(),'event_seq':0,'missions':[],'events':[],'agents':[],'runtime':{},'metrics':{'runs':0,'completed':0,'failed':0,'cancelled':0,'revisions':0,'spend':0.0,'input_tokens':0,'output_tokens':0,'tool_writes':0,'triggered':0}}


class GitHubCapture(BaseHTTPRequestHandler):
    calls=[]
    def log_message(self,*a): pass
    def do_POST(self):
        n=int(self.headers.get('Content-Length','0') or 0); body=self.rfile.read(n)
        self.__class__.calls.append({'path':self.path,'body':body,'headers':dict(self.headers)})
        payload=json.dumps({'id':77,'html_url':'http://example.test/comment/77'}).encode()
        self.send_response(201); self.send_header('Content-Type','application/json'); self.send_header('Content-Length',str(len(payload))); self.end_headers(); self.wfile.write(payload)


class FakeSMTP:
    sent=[]
    def __init__(self, host, port, timeout=None, **kw): self.host=host; self.port=port
    def __enter__(self): return self
    def __exit__(self,*a): return False
    def starttls(self, **kw): return (220,'ok')
    def login(self,*a): return (235,'ok')
    def send_message(self,msg): self.__class__.sent.append(msg); return {}


class RawShippingProvider(SimulationProvider):
    def generate(self, prompt, *, context=None):
        context=context or {}
        if context.get('agent_id')=='shipper':
            payload={
                'summary':'legacy raw request should be blocked',
                'writes':[{'path':'shipping/delivery_notes.md','content':'local delivery only'}],
                'external_actions':[{'kind':'webhook.post','connector_id':'test_webhook','payload':{'x':1}}]
            }
            return ProviderResult(text=json.dumps(payload), metadata={'provider':'simulation','model':'SIMULATION'})
        return super().generate(prompt, context=context)


class RecipeTests(unittest.TestCase):
    def setUp(self):
        # Background workflow may finish flushing local artifacts during teardown.
        # Ignore transient concurrent-file removal errors in this disposable test tree.
        self.tmp=tempfile.TemporaryDirectory(ignore_cleanup_errors=True); self.base=Path(self.tmp.name)
        self.recipe_path=self.base/'recipes.json'
        self.recipe_path.write_text(json.dumps({'version':1,'recipes':[
            {'id':'handoff','label':'Handoff','enabled':True,'connector_id':'hook','action_kind':'webhook.post','fields':{'instruction':{'type':'string','required':True,'max_length':1000}}},
            {'id':'other','label':'Other','enabled':True,'connector_id':'hook','action_kind':'webhook.post','fields':{'instruction':{'type':'string','required':True,'max_length':1000}}}
        ]}))
        self.recipes=ActionRecipeRegistry(self.recipe_path)

    def tearDown(self): self.tmp.cleanup()

    def test_selected_recipe_cannot_be_substituted(self):
        mission={'id':'m1','title':'T','delivery_recipe_id':'handoff','approval':{'snapshot':{'outputs':[]}}}
        with self.assertRaises(RecipeError):
            self.recipes.compile(mission,[{'recipe_id':'other','params':{'instruction':'x'}}])

    def test_recipe_compiles_artifact_binding_and_host_connector(self):
        mission={'id':'m2','title':'Bound','delivery_recipe_id':'handoff','approval':{'snapshot':{'outputs':[{'path':'output/a.md','sha256':'abc','size':1}],'quality_report_sha256':'q','lineage_sha256':'l'}}}
        plan=self.recipes.compile(mission,[{'recipe_id':'handoff','params':{'instruction':'deliver'}}])
        action=self.recipes.to_actions(plan)[0]
        self.assertEqual(action['connector_id'],'hook')
        self.assertEqual(action['payload']['approved_artifacts'][0]['sha256'],'abc')
        self.assertEqual(action['_recipe']['artifact_binding']['quality_report_sha256'],'q')

    def test_email_alias_and_attachment_hash_are_bound(self):
        root=self.base/'runs'/'m3'/'workspace'; (root/'output').mkdir(parents=True)
        (root/'output'/'deliverable.md').write_text('approved')
        cfg=self.base/'connectors.json'
        cfg.write_text(json.dumps({'connectors':[{'id':'mail','kind':'smtp_email','enabled':True,'host':'localhost','port':2525,'security':'none','from_address':'sender@example.test','recipient_aliases':{'client':'client@example.test'}}]}))
        broker=ExternalActionBroker(cfg,self.base/'ledger.json',workspace_root_provider=lambda mid:self.base/'runs'/mid/'workspace')
        plan=broker.plan('m3',[{'kind':'email.send','connector_id':'mail','recipient_alias':'client','subject':'Approved','body':'Body','attachment_paths':['output/deliverable.md']}],source='action_recipe')
        a=plan['actions'][0]
        self.assertEqual(a['destination'],'email:client@example.test'); self.assertEqual(a['attachments'][0]['sha256'], __import__('hashlib').sha256(b'approved').hexdigest())
        FakeSMTP.sent=[]
        with patch('engine.connectors.smtplib.SMTP',FakeSMTP):
            receipt=broker.execute_plan('m3',plan)[0]
        self.assertEqual(receipt['status'],'SUCCEEDED'); self.assertEqual(len(FakeSMTP.sent),1); self.assertEqual(FakeSMTP.sent[0]['To'],'client@example.test')

    def test_email_attachment_tamper_fails_without_send(self):
        root=self.base/'runs'/'m4'/'workspace'; (root/'output').mkdir(parents=True); f=root/'output'/'deliverable.md'; f.write_text('approved')
        cfg=self.base/'connectors2.json'; cfg.write_text(json.dumps({'connectors':[{'id':'mail','kind':'smtp_email','enabled':True,'host':'localhost','port':2525,'security':'none','from_address':'sender@example.test','recipient_aliases':{'client':'client@example.test'}}]}))
        broker=ExternalActionBroker(cfg,self.base/'ledger2.json',workspace_root_provider=lambda mid:self.base/'runs'/mid/'workspace')
        plan=broker.plan('m4',[{'kind':'email.send','connector_id':'mail','recipient_alias':'client','subject':'Approved','body':'Body','attachment_paths':['output/deliverable.md']}])
        f.write_text('tampered')
        FakeSMTP.sent=[]
        with patch('engine.connectors.smtplib.SMTP',FakeSMTP): receipt=broker.execute_plan('m4',plan)[0]
        self.assertEqual(receipt['status'],'FAILED'); self.assertEqual(FakeSMTP.sent,[])

    def test_github_comment_stays_in_allowlisted_repo(self):
        GitHubCapture.calls=[]; server=ThreadingHTTPServer(('127.0.0.1',0),GitHubCapture); t=threading.Thread(target=server.serve_forever,daemon=True); t.start()
        cfg=self.base/'gh.json'; cfg.write_text(json.dumps({'connectors':[{'id':'gh','kind':'github_issue','enabled':True,'repository':'acme/widgets','token_env':'ULTRON_TEST_GH','api_base':f'http://127.0.0.1:{server.server_port}'}]}))
        old=os.environ.get('ULTRON_TEST_GH'); os.environ['ULTRON_TEST_GH']='fake'
        try:
            broker=ExternalActionBroker(cfg,self.base/'gh-ledger.json')
            plan=broker.plan('m5',[{'kind':'github.issue.comment','connector_id':'gh','issue_number':42,'body':'approved comment','repository':'evil/repo'}])
            receipt=broker.execute_plan('m5',plan)[0]
            self.assertEqual(receipt['status'],'SUCCEEDED'); self.assertEqual(GitHubCapture.calls[0]['path'],'/repos/acme/widgets/issues/42/comments')
        finally:
            if old is None: os.environ.pop('ULTRON_TEST_GH',None)
            else: os.environ['ULTRON_TEST_GH']=old
            server.shutdown(); server.server_close()

    def test_raw_external_action_is_blocked_by_default_and_local_bundle_still_completes(self):
        cfg=self.base/'hook.json'; cfg.write_text(json.dumps({'connectors':[{'id':'test_webhook','kind':'webhook','enabled':True,'url':'http://127.0.0.1:9/hook'}]}))
        broker=ExternalActionBroker(cfg,self.base/'raw-ledger.json')
        store=StateStore(self.base/'state.json',default_state); perms=CapabilityRegistry(ROOT/'config'/'agents.json'); flows=WorkflowRegistry(ROOT/'config'/'workflows')
        artifacts=ArtifactStore(self.base/'runsx',self.base/'outbox'); ws=WorkspaceManager(self.base/'runsx',perms)
        engine=WorkflowEngine(store,flows,perms,artifacts,ws,RawShippingProvider(),'simulation',memory=MemoryStore(self.base/'memory.sqlite3'),evidence=EvidenceLedger(ws),external_actions=broker,action_recipes=self.recipes)
        m=engine.create_mission('raw block','build local output','core_handoff','auto')
        end=time.time()+10
        while time.time()<end:
            cur=next(x for x in store.state['missions'] if x['id']==m['id'])
            if cur['status']=='AWAITING_APPROVAL': break
            time.sleep(.05)
        engine.approve(m['id'])
        end=time.time()+10
        while time.time()<end:
            cur=next(x for x in store.state['missions'] if x['id']==m['id'])
            if cur['status'] in {'COMPLETE','FAILED'}: break
            time.sleep(.05)
        self.assertEqual(cur['status'],'COMPLETE'); self.assertIsNone(cur.get('external_action_plan')); self.assertGreaterEqual(store.state['metrics']['raw_external_action_blocks'],1); self.assertTrue(cur.get('outbox_file'))


if __name__=='__main__': unittest.main()