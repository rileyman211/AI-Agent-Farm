"""Served routes using the actual patched Handler and synthetic business/SMTP.
Does not import or launch the incomplete full runtime.
"""
import ast
import json
import threading
import unittest
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse,parse_qs
from urllib.request import Request,urlopen
from urllib.error import HTTPError
from unittest.mock import patch
import test_price_pipeline as fixtures
from install_price_outreach import patched
try:
    from engine.httpauth import is_allowed_host,is_allowed_origin,token_ok
except ModuleNotFoundError as exc:
    if exc.name!='engine.httpauth':raise
    is_allowed_host=is_allowed_origin=token_ok=None

@unittest.skipUnless((Path(__file__).resolve().parents[1]/'runtime.py').exists() and token_ok is not None and fixtures.ExternalActionBroker is not None,'HTTP Handler checks require existing ULTRON runtime, auth and broker source')
class HttpTests(unittest.TestCase):
    def setUp(self):
        self.fixture=fixtures.PipelineTests();self.fixture.setUp();self.addCleanup(self.fixture.doCleanups)
        source=patched((Path(__file__).resolve().parents[1]/'runtime.py').read_text())
        handler=next(n for n in ast.parse(source).body if isinstance(n,ast.ClassDef) and n.name=='Handler')
        self.fixture.fixture.revenue.snapshot=lambda missions:{}
        scope=dict(SimpleHTTPRequestHandler=SimpleHTTPRequestHandler,json=json,urlparse=urlparse,parse_qs=parse_qs,is_allowed_host=is_allowed_host,is_allowed_origin=is_allowed_origin,token_ok=token_ok,API_TOKEN='synthetic-local-token',FRONTEND=Path(__file__).resolve().parents[1]/'frontend',price_outreach=self.fixture.desk,price_pipeline=self.fixture.pipeline,revenue=self.fixture.fixture.revenue,store=self.fixture.fixture.engine.store)
        exec(compile(ast.Module(body=[handler],type_ignores=[]),'actual-patched-handler','exec'),scope)
        scope['Handler'].log_message=lambda *args:None
        self.server=ThreadingHTTPServer(('127.0.0.1',0),scope['Handler']);scope['PORT']=self.server.server_port
        self.thread=threading.Thread(target=self.server.serve_forever,daemon=True);self.thread.start();self.addCleanup(self.server.server_close);self.addCleanup(self.server.shutdown)
    def call(self,path,data=None,expected=200,auth=True,origin=None):
        headers={'X-ULTRON-Token':'synthetic-local-token'} if auth else {}
        if origin:headers['Origin']=origin
        if data is not None:headers['Content-Type']='application/json'
        req=Request(f'http://127.0.0.1:{self.server.server_port}'+path,headers=headers,data=json.dumps(data).encode() if data is not None else None)
        try:
            with urlopen(req,timeout=3) as r:status,body=r.status,r.read()
        except HTTPError as r:status,body=r.code,r.read()
        self.assertEqual(status,expected,body)
        return json.loads(body) if body.startswith(b'{') else body
    def test_guards_and_served_frontend(self):
        self.call('/api/price-outreach/pipeline',expected=403,auth=False)
        self.call('/api/price-outreach/send',{},expected=403,auth=False)
        self.call('/api/price-outreach/tick',{},expected=403,origin='https://evil.example')
        self.assertIn(b'price-outreach.js',self.call('/price-outreach.html'))
        self.assertEqual(self.call('/api/price-outreach/pipeline')['sender'],'Pricemarketing727@gmail.com')
    def test_actual_routes_prepare_approve_plan_and_mock_send(self):
        row=self.call('/api/price-outreach/prepare',self.fixture.fixture.request)
        self.call('/api/price-outreach/export?id='+str(row['id']),expected=400)
        self.call('/api/price-outreach/approve',{'id':row['id'],'expected_sha256':row['sha256'],'confirm':'APPROVE OUTREACH HANDOFF'})
        self.assertIn(b'application/pdf',self.call('/api/price-outreach/export?id='+str(row['id'])))
        plan=self.call('/api/price-outreach/plan-send',{'id':row['id'],'connector_id':'price_marketing_email','recipient_alias':'cafe'})
        data={'id':row['id'],'expected_plan_hash':plan['plan_hash'],'confirm':'SEND THIS PRICE EMAIL NOW'}
        with patch.object(self.fixture.broker,'_execute_email',return_value={'synthetic_receipt':True}) as network:
            self.assertEqual(self.call('/api/price-outreach/send',data)['status'],'SMTP_ACCEPTED')
            self.call('/api/price-outreach/send',data,expected=400);self.assertEqual(network.call_count,1)
        self.assertEqual(self.call('/api/price-outreach/pipeline')['sends'][0]['status'],'SMTP_ACCEPTED')
