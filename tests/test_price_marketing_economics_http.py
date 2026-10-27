"""Private connected sales-costing HTTP acceptance with fictional source data."""
import http.client
import json
from pathlib import Path
import sqlite3
import tempfile
import threading
import unittest
from unittest.mock import patch

from engine.price_marketing_economics import EconomicsStore, assumptions_for
from engine.price_marketing_review import create_server
from test_price_marketing_readiness import setup_proposal


class EconomicsHttpTests(unittest.TestCase):
    def setUp(self):
        temporary=tempfile.TemporaryDirectory(prefix='price economics http ');self.addCleanup(temporary.cleanup)
        self.db=Path(temporary.name)/'fictional.sqlite3'
        self.store,self.opps,self.discovery,self.draft=setup_proposal(self.db)
        self.economics=EconomicsStore(self.discovery)
        self.server=create_server(self.db,0)
        self.worker=threading.Thread(target=self.server.serve_forever,kwargs={'poll_interval':.05},daemon=True);self.worker.start()
        self.addCleanup(self.stop)

    def stop(self):
        self.server.shutdown();self.server.server_close();self.worker.join(timeout=3)

    def request(self,path,body=None,*,auth=True,origin=True):
        headers={}
        if auth:headers['X-Review-Token']=self.server.session_token
        if body is not None:
            headers['Content-Type']='application/json'
            if origin:headers['Origin']=f'http://127.0.0.1:{self.server.server_port}'
        client=http.client.HTTPConnection('127.0.0.1',self.server.server_port,timeout=5)
        try:
            client.request('POST' if body is not None else 'GET',path,body=json.dumps(body) if body is not None else None,headers=headers)
            response=client.getresponse();raw=response.read()
            try:value=json.loads(raw)
            except ValueError:value=raw.decode()
            return response.status,value
        finally:client.close()

    def values(self):
        bundle=self.economics.bundle(1);basis=bundle['basis']
        return dict(expected_revision=0,expected_opportunity_version=basis['opportunity_version'],
            expected_enquiry_version=basis['enquiry_version'],expected_discovery_revision=basis['discovery_revision'],
            expected_catalog_sha256=bundle['catalog_sha256'],owner='Riley',assumptions=assumptions_for(bundle['catalog'],'website_starter'))

    def test_private_catalog_read_does_not_create_an_estimate(self):
        status,data=self.request('/api/enquiries/1');self.assertEqual(status,200)
        self.assertIsNone(data['offer_economics']['latest'])
        self.assertEqual(set(data['offer_economics']['catalog']['offers']),{'website_starter','website_care','ai_enquiry_pilot','ai_care'})
        self.assertEqual(self.economics.bundle(1)['history'],[])
        self.assertEqual(self.request('/economics.js')[0],200)
        self.assertEqual(self.request('/api/opportunities/1',auth=False)[0],401)
        self.assertEqual(self.request('/api/opportunities/1/economics/1',auth=False)[0],401)

    def test_save_replay_and_snapshot_keep_internal_estimate_separate_from_proposal(self):
        value=self.values();status,data=self.request('/api/opportunities/1/economics',value)
        self.assertEqual(status,200);self.assertTrue(data['saved']);self.assertFalse(data['price_approved'])
        record=data['estimate'];self.assertEqual(record['result']['modeled_target_price_cents'],190000)
        self.assertFalse(record['result']['can_send']);self.assertFalse(record['result']['can_start_delivery'])
        self.assertEqual(record['discovery_sha256'],self.economics.bundle(1)['basis']['discovery_sha256'])
        self.assertTrue(self.request('/api/opportunities/1/economics',value)[1]['duplicate'])
        status,snapshot=self.request('/api/opportunities/1/economics/1');self.assertEqual(status,200)
        self.assertEqual(snapshot['estimate']['assumptions'],value['assumptions'])
        self.assertEqual(len(self.economics.bundle(1)['history']),1)
        draft=self.discovery.draft(self.draft['id']);self.assertEqual(draft['price_status'],'NOT_QUOTED')
        self.assertEqual(draft['body_sha256'],self.draft['body_sha256']);self.assertFalse(self.opps.get(1)['sale_verified'])

    def test_new_estimate_fields_cannot_bypass_private_origin_or_assert_price_approval(self):
        value=self.values()
        self.assertEqual(self.request('/api/opportunities/1/economics',value,auth=False)[0],401)
        self.assertEqual(self.request('/api/opportunities/1/economics',value,origin=False)[0],403)
        self.assertEqual(self.request('/api/opportunities/1/economics',{**value,'price_approved':True})[0],400)
        value['assumptions']['can_start_delivery']=True
        self.assertEqual(self.request('/api/opportunities/1/economics',value)[0],400)
        self.assertEqual(self.economics.bundle(1)['history'],[])

    def test_changed_discovery_holds_old_inputs_and_preserves_historical_scope(self):
        value=self.values();self.request('/api/opportunities/1/economics',value)
        notes=self.discovery.bundle(1)['latest_discovery']['discovery'];notes['deliverables']=['A changed fictional website scope.']
        self.discovery.save(1,expected_revision=1,expected_opportunity_version=1,expected_enquiry_version=2,owner='Riley',discovery=notes)
        changed={**value,'expected_revision':1}
        self.assertEqual(self.request('/api/opportunities/1/economics',changed)[0],409)
        status,data=self.request('/api/opportunities/1/economics/1');self.assertEqual(status,200)
        self.assertTrue(data['estimate']['stale'])
        self.assertNotEqual(data['estimate']['discovery_sha256'],self.economics.bundle(1)['basis']['discovery_sha256'])
        self.assertEqual(data['estimate']['result']['modeled_target_price_cents'],190000)

    def test_database_failure_returns_unconfirmed_without_false_save_or_private_details(self):
        value=self.values()
        with patch('engine.price_marketing_review.EconomicsStore.save',side_effect=sqlite3.OperationalError('private path must not leak')):
            status,data=self.request('/api/opportunities/1/economics',value)
        self.assertEqual(status,503);self.assertNotIn('private path',data['error'])
        self.assertEqual(self.economics.bundle(1)['history'],[])


if __name__=='__main__':unittest.main()
