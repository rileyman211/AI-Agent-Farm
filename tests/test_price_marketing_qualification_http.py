"""Private HTTP qualification snapshots using fictional source data only."""
import http.client
import json
from pathlib import Path
import sqlite3
import tempfile
import threading
import unittest
from unittest.mock import patch

from engine.price_marketing_qualification import QualificationStore,empty_assessment
from engine.price_marketing_review import create_server
from test_price_marketing_readiness import setup_proposal


class QualificationHttpTests(unittest.TestCase):
    def setUp(self):
        temporary=tempfile.TemporaryDirectory(prefix='price qualification http ');self.addCleanup(temporary.cleanup)
        self.db=Path(temporary.name)/'fictional.sqlite3'
        self.store,self.opps,self.discovery,self.draft=setup_proposal(self.db)
        self.qualification=QualificationStore(self.discovery)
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
        bundle=self.qualification.bundle(1);basis=bundle['basis']
        return dict(expected_revision=0,expected_opportunity_version=basis['opportunity_version'],
            expected_enquiry_version=basis['enquiry_version'],expected_discovery_revision=basis['discovery_revision'],
            expected_proof_sha256=bundle['proof_sha256'],owner='Riley',assessment=empty_assessment('WEBSITE'))

    def test_private_read_returns_finite_proof_metadata_without_creating_assessment(self):
        status,data=self.request('/api/enquiries/1');self.assertEqual(status,200)
        bundle=data['service_qualification'];self.assertIsNone(bundle['latest']);self.assertEqual(len(bundle['proofs']),6)
        self.assertTrue(all(proof['status']=='AVAILABLE_LOCAL_RECORD' for proof in bundle['proofs']))
        self.assertEqual(self.qualification.bundle(1)['history'],[])
        self.assertEqual(self.request('/qualification.js')[0],200)
        self.assertEqual(self.request('/api/opportunities/1',auth=False)[0],401)
        self.assertEqual(self.request('/api/opportunities/1/qualification/1',auth=False)[0],401)
        self.assertEqual(self.request('/business_setup/verification/enquiry-recovery-local.json')[0],404)

    def test_save_replay_and_snapshot_remain_internal_and_do_not_change_sales_scope_or_price(self):
        value=self.values();value['assessment']['proof_ids']=['website_capture']
        status,data=self.request('/api/opportunities/1/qualification',value);self.assertEqual(status,200)
        record=data['qualification'];self.assertTrue(data['saved']);self.assertFalse(record['buyer_verified'])
        self.assertEqual(record['result']['status'],'NEEDS_DISCOVERY');self.assertFalse(record['can_send'])
        self.assertIn('NO LIVE AI OR SALE',record['brief_text'])
        self.assertEqual([p['id'] for p in record['proof_snapshots']],['website_capture'])
        self.assertTrue(self.request('/api/opportunities/1/qualification',value)[1]['duplicate'])
        self.assertEqual(self.request('/api/opportunities/1/qualification/1')[1]['qualification']['assessment'],value['assessment'])
        self.assertEqual(len(self.qualification.bundle(1)['history']),1)
        self.assertEqual(self.discovery.draft(self.draft['id'])['body_sha256'],self.draft['body_sha256'])
        self.assertEqual(self.discovery.draft(self.draft['id'])['price_status'],'NOT_QUOTED');self.assertFalse(self.opps.get(1)['sale_verified'])

    def test_auth_origin_exact_fields_and_proof_path_flags_cannot_be_bypassed(self):
        value=self.values()
        self.assertEqual(self.request('/api/opportunities/1/qualification',value,auth=False)[0],401)
        self.assertEqual(self.request('/api/opportunities/1/qualification',value,origin=False)[0],403)
        self.assertEqual(self.request('/api/opportunities/1/qualification',{**value,'buyer_verified':True})[0],400)
        value['assessment']['proof_ids']=['../../account.json']
        self.assertEqual(self.request('/api/opportunities/1/qualification',value)[0],400)
        value['assessment']=empty_assessment('WEBSITE');value['assessment']['verified']=True
        self.assertEqual(self.request('/api/opportunities/1/qualification',value)[0],400)
        self.assertEqual(self.qualification.bundle(1)['history'],[])

    def test_changed_discovery_holds_old_write_and_preserves_original_brief(self):
        value=self.values();original=self.request('/api/opportunities/1/qualification',value)[1]['qualification']
        scope=self.discovery.bundle(1)['latest_discovery']['discovery'];scope['problem']='A changed fictional problem for discovery.'
        self.discovery.save(1,expected_revision=1,expected_opportunity_version=1,expected_enquiry_version=2,owner='Riley',discovery=scope)
        self.assertEqual(self.request('/api/opportunities/1/qualification',{**value,'expected_revision':1})[0],409)
        snapshot=self.request('/api/opportunities/1/qualification/1')[1]['qualification']
        self.assertTrue(snapshot['stale']);self.assertEqual(snapshot['brief_text'],original['brief_text'])
        self.assertTrue(self.request('/api/opportunities/1/qualification',value)[1]['duplicate'])
        self.assertEqual(len(self.qualification.bundle(1)['history']),1)

    def test_database_outage_has_no_false_success_or_private_error_detail(self):
        value=self.values()
        with patch('engine.price_marketing_review.QualificationStore.save',side_effect=sqlite3.OperationalError('private account path')):
            status,data=self.request('/api/opportunities/1/qualification',value)
        self.assertEqual(status,503);self.assertNotIn('private account path',data['error'])
        self.assertEqual(self.qualification.bundle(1)['history'],[])


if __name__=='__main__':unittest.main()
