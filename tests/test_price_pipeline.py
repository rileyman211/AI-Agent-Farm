import json
import os
import unittest
from contextlib import closing
from unittest.mock import patch
import test_price_outreach as outreach_tests
from engine.price_pipeline import PricePipeline, SENDER
try:
    from engine.connectors import ExternalActionBroker
except ModuleNotFoundError as exc:
    if exc.name!='engine.connectors':raise
    ExternalActionBroker=None

@unittest.skipUnless(ExternalActionBroker is not None,'Dispatch tests require the existing ULTRON connector broker')
class PipelineTests(unittest.TestCase):
    def setUp(self):
        self.fixture=outreach_tests.OutreachTests();self.fixture.setUp();self.addCleanup(self.fixture.tearDown)
        self.desk=self.fixture.desk;self.root=self.fixture.root
        cfg={'connectors':[{'id':'price_marketing_email','kind':'smtp_email','enabled':True,'host':'smtp.example.test','port':587,'security':'starttls','from_address':SENDER,'password_env':'PRICE_TEST_SECRET','recipient_aliases':{'cafe':'cafe@example.org'}}]}
        path=self.root/'connectors.json';path.write_text(json.dumps(cfg))
        self.broker=ExternalActionBroker(path,self.root/'ledger.json',workspace_root_provider=lambda mid:self.root/'runs'/mid/'workspace')
        self.env=patch.dict(os.environ,{'PRICE_TEST_SECRET':'synthetic-test-only'});self.env.start();self.addCleanup(self.env.stop)
        self.pipeline=PricePipeline(self.desk,self.broker)
    def plan(self):
        row=self.fixture.prepare();self.fixture.approve(row)
        return self.pipeline.plan_send({'id':row['id'],'connector_id':'price_marketing_email','recipient_alias':'cafe'})
    def send(self,plan):
        return self.pipeline.send({'id':plan['id'],'expected_plan_hash':plan['plan_hash'],'confirm':'SEND THIS PRICE EMAIL NOW'})
    def test_exact_plan_acceptance_and_duplicate_block(self):
        plan=self.plan();self.assertEqual(plan['sender'],SENDER)
        with patch.object(self.broker,'_execute_email',return_value={'smtp_accepted':True}) as network:
            result=self.send(plan);self.assertEqual(result['status'],'SMTP_ACCEPTED')
            self.assertEqual(self.desk.snapshot()['items'][0]['truth'],'SMTP_ACCEPTED')
            action=network.call_args.args[1];self.assertEqual(action['body'],self.desk.material('p1','cafe@example.org')['body'])
            with self.assertRaises(ValueError):self.send(plan)
            self.assertEqual(network.call_count,1)
    def test_requires_approval_credentials_sender_and_recipient(self):
        row=self.fixture.prepare()
        req={'id':row['id'],'connector_id':'price_marketing_email','recipient_alias':'cafe'}
        with self.assertRaises(ValueError):self.pipeline.plan_send(req)
        self.fixture.approve(row)
        for field,value in [('from_address','wrong@example.org'),('security','none')]:
            cfg=self.broker.connectors['price_marketing_email'];old=cfg[field];cfg[field]=value
            with self.assertRaises(ValueError):self.pipeline.plan_send(req)
            cfg[field]=old
        with patch.dict(os.environ,{'PRICE_TEST_SECRET':''}):
            with self.assertRaises(ValueError):self.pipeline.plan_send(req)
        self.broker.connectors['price_marketing_email']['recipient_aliases']['cafe']='wrong@example.org'
        with self.assertRaises(ValueError):self.pipeline.plan_send(req)
    def test_changed_asset_transport_or_confirmation_blocks_network(self):
        plan=self.plan()
        with patch.object(self.broker,'_execute_email') as network:
            with self.assertRaises(ValueError):self.pipeline.send({'id':plan['id'],'expected_plan_hash':plan['plan_hash'],'confirm':'yes'})
            self.broker.connectors['price_marketing_email']['host']='changed.example.test'
            with self.assertRaises(ValueError):self.send(plan)
            self.broker.connectors['price_marketing_email']['host']='smtp.example.test'
            (self.fixture.output/'asset_a_service_sheet.pdf').write_bytes(b'%PDF-1.4 changed')
            with self.assertRaises(ValueError):self.send(plan)
            network.assert_not_called()
    def test_uncertain_send_and_restart_never_replayed(self):
        plan=self.plan()
        with patch.object(self.broker,'_execute_email',side_effect=OSError('synthetic interruption')) as network:
            self.assertEqual(self.send(plan)['status'],'UNCERTAIN')
            restarted=PricePipeline(self.desk,self.broker)
            with self.assertRaises(ValueError):restarted.send({'id':plan['id'],'expected_plan_hash':plan['plan_hash'],'confirm':'SEND THIS PRICE EMAIL NOW'})
            self.assertEqual(network.call_count,1)
    def test_restart_started_becomes_uncertain(self):
        plan=self.plan()
        with closing(self.desk.connect()) as con,con:con.execute("UPDATE price_send_plans SET status='STARTED'")
        restarted=PricePipeline(self.desk,self.broker);self.assertEqual(restarted.snapshot()['sends'][0]['status'],'UNCERTAIN')
    def test_daily_cap_blocks_before_network(self):
        plan=self.plan()
        from engine.price_outreach import now
        day=now()
        with closing(self.desk.connect()) as con,con:
            for i in range(10,15):con.execute("INSERT INTO price_send_plans VALUES(?,?,?,?,?,?,?)",(i,'{}','unused','other'+str(i),'FAILED','{}',day))
        with patch.object(self.broker,'_execute_email') as network:
            with self.assertRaises(ValueError):self.send(plan)
            network.assert_not_called()
    def test_scout_assets_auto_prepare_pending_only_and_resume(self):
        p=self.fixture.prospect;p.update(source_scout_mission_id='scout1',source_urls=['https://example.org/contact'],verified_gaps=['Weak booking flow'])
        self.fixture.revenue.snapshot=lambda missions:{}
        self.fixture.revenue.get_scout_run=lambda identity:{'id':identity,'mission_id':'scout1'}
        with closing(self.desk.connect()) as con,con:con.execute("INSERT INTO price_pipeline_runs VALUES('run1','today')")
        with patch.object(self.broker,'execute_action') as network:
            first=self.pipeline.tick();second=self.pipeline.tick();self.assertEqual(first['prepared_email_ids'],second['prepared_email_ids'])
            self.assertEqual(self.desk.snapshot()['items'][0]['status'],'PENDING_REVIEW');network.assert_not_called()
            p['source_urls']=[];self.assertEqual(len(self.pipeline.tick()['blocked']),1)
    def test_start_calls_existing_asset_scout_with_bounded_low_priority(self):
        self.fixture.revenue.start_scout=lambda *args,**kw:dict(id='run2',args=args,kwargs=kw)
        with patch.object(self.pipeline,'ensure_worker'):
            result=self.pipeline.start({'area':'Pinellas Park, FL','quantity':30,'asset_count':5,'confirm':'START PRICE ASSET PIPELINE'})
        self.assertEqual(result['scout']['args'][3],5);self.assertEqual(result['scout']['kwargs']['priority'],65)
        with self.assertRaises(ValueError):self.pipeline.start({'area':'FL','quantity':30,'asset_count':20,'confirm':'START PRICE ASSET PIPELINE'})

if __name__=='__main__':unittest.main()
