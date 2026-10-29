"""Historical research review acceptance. Fictional research and decisions only."""
import copy
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
import http.client
import json
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

from engine.price_marketing_acquisition import AcquisitionStore, RESEARCH, research
from engine.price_marketing_enquiries import EnquiryStore, EnquiryConflict, EnquiryError
from engine.price_marketing_opportunities import _today
from engine.price_marketing_review import create_server
from engine.price_marketing_workspace_recovery import backup_workspace,restore_workspace,verify_backup,RecoveryError
from engine.price_marketing_qualification import PROOF_SOURCES
from test_price_marketing_qualification import copy_proofs

ROOT=Path(__file__).resolve().parents[1]
ID='PM-RESEARCH-FICTIONAL'


def fixture_root(root):
    copy_proofs(root)
    value=json.loads((ROOT/RESEARCH).read_text());value['candidates']=value['candidates'][:1]
    value['candidates'][0].update(research_id=ID,business_name='Fictional Research Business')
    path=root/RESEARCH;path.parent.mkdir(parents=True,exist_ok=True);path.write_text(json.dumps(value))


def values(store,**changes):
    bundle=store.bundle(ID)
    value=dict(expected_revision=bundle['latest']['revision'] if bundle['latest'] else 0,
        expected_binding_sha256=bundle['binding_sha256'],owner='Fictional Riley',
        next_action='Reconcile the existing fictional draft and exclusions before considering contact.',next_action_due_date=_today().isoformat(),
        review=dict(decision='NEEDS_EVIDENCE',website_need='UNKNOWN',repeatable_task='UNKNOWN',buyer_interest='UNKNOWN',
            contact_state='UNKNOWN',exclusion_state='UNKNOWN',crm_reference='',notes='',proof_ids=[]))
    value.update(changes);return value


class AcquisitionTests(unittest.TestCase):
    def setUp(self):
        temporary=tempfile.TemporaryDirectory(prefix='price research review ');self.addCleanup(temporary.cleanup);self.root=Path(temporary.name)
        self.sources=self.root/'sources';self.sources.mkdir();fixture_root(self.sources)
        self.path=self.root/'workspace.sqlite3';self.enquiries=EnquiryStore(self.path);self.store=AcquisitionStore(self.enquiries,self.sources)

    def test_queue_projects_only_historical_internal_fields_and_no_contact_or_price(self):
        queue=self.store.queue();self.assertEqual(len(queue['candidates']),1)
        item=queue['candidates'][0];self.assertEqual(item['current_contact_clearance'],'UNKNOWN_NOT_RECONCILED')
        self.assertFalse(item['new_lead']);self.assertIn('HISTORICAL',item['research_status'])
        raw=json.dumps(queue)
        for text in ('yahoo.com','public_professional_contact_paths','price_usd','quick_marketing_audit_35'):
            self.assertNotIn(text,raw)
        self.assertEqual(self.enquiries.queue(),[]);self.assertIsNone(self.store.bundle(ID)['latest'])

    def test_unknowns_exact_source_proof_and_owned_action_survive_without_becoming_clearance(self):
        request=values(self.store);request['review']['proof_ids']=['website_delivery_qa','scoped_ai_delivery']
        row=self.store.save(ID,**request)['record']
        self.assertEqual(row['source'],self.store.bundle(ID)['source']);self.assertEqual(len(row['proofs']),2)
        self.assertEqual(row['next_action'],request['next_action']);self.assertEqual(row['assessment']['buyer_interest'],'UNKNOWN')
        for key in ('can_prepare_outreach','can_send','qualified_lead','buyer_verified','price_approved'):self.assertFalse(row[key])
        self.assertEqual(row['external_actions'],0);self.assertEqual(self.enquiries.queue(),[])

    def test_all_hypotheses_declines_and_exclusions_never_enable_outreach(self):
        for change in ({'decision':'WEBSITE_HYPOTHESIS'},{'decision':'AI_HYPOTHESIS'},{'decision':'COMBINED_HYPOTHESIS'},
                       {'decision':'DECLINED'},{'decision':'EXCLUDED'},{'contact_state':'OPTED_OUT_REPORTED'},
                       {'exclusion_state':'REPORTED_EXCLUDED'},{'buyer_interest':'REPORTED_NO'}):
            request=values(self.store);request['review'].update(change);row=self.store.save(ID,**request)['record']
            self.assertFalse(row['can_prepare_outreach']);self.assertFalse(row['buyer_verified'])
            if any(v in {'DECLINED','EXCLUDED','OPTED_OUT_REPORTED','REPORTED_EXCLUDED','REPORTED_NO'} for v in change.values()):self.assertEqual(row['status'],'HELD_INTERNAL_REVIEW')

    def test_concurrent_replay_is_one_revision_and_conflicting_owner_is_held(self):
        request=values(self.store)
        with ThreadPoolExecutor(max_workers=4) as pool:rows=list(pool.map(lambda _:self.store.save(ID,**request),range(4)))
        self.assertEqual(sum(not row['duplicate'] for row in rows),1);self.assertEqual(len(self.store.bundle(ID)['history']),1)
        with self.assertRaises(EnquiryConflict):self.store.save(ID,**{**request,'owner':'Another reviewer'})
        restored=AcquisitionStore(EnquiryStore(self.path),self.sources)
        self.assertTrue(restored.save(ID,**request)['duplicate']);self.assertEqual(restored.bundle(ID)['latest']['source'],rows[0]['record']['source'])

    def test_saved_request_reconciles_after_due_date_passes(self):
        request=values(self.store);self.store.save(ID,**request)
        with patch('engine.price_marketing_acquisition._today',return_value=_today()+timedelta(days=2)):
            self.assertTrue(self.store.save(ID,**request)['duplicate'])
            with self.assertRaises(EnquiryError):self.store.save(ID,**values(self.store,next_action_due_date=request['next_action_due_date']))

    def test_changed_or_missing_research_preserves_old_review_and_holds_stale_writes(self):
        request=values(self.store);old=self.store.save(ID,**request)['record']
        path=self.sources/RESEARCH;path.write_bytes(path.read_bytes()+b'\n')
        self.assertTrue(self.store.bundle(ID)['latest']['stale'])
        with self.assertRaises(EnquiryConflict):self.store.save(ID,**{**request,'expected_revision':1})
        self.assertTrue(self.store.save(ID,**request)['duplicate'])
        path.unlink();bundle=self.store.bundle(ID);self.assertFalse(bundle['source_available']);self.assertEqual(bundle['latest']['source'],old['source'])
        self.assertIn(ID,self.store.queue()['saved_research_ids'])
        with self.assertRaises(EnquiryConflict):self.store.save(ID,**values(self.store))

    def test_changed_or_unavailable_proof_requires_current_review(self):
        request=values(self.store);request['review']['proof_ids']=['scoped_ai_delivery'];old=self.store.save(ID,**request)['record']
        path=self.sources/PROOF_SOURCES['scoped_ai_delivery']['path'];path.unlink()
        self.assertTrue(self.store.bundle(ID)['latest']['stale'])
        with self.assertRaises(EnquiryConflict):self.store.save(ID,**{**request,'expected_revision':1})
        current=values(self.store);current['review']['proof_ids']=['scoped_ai_delivery']
        with self.assertRaises(EnquiryError):self.store.save(ID,**current)
        self.assertEqual(self.store.bundle(ID)['latest']['proofs'],old['proofs'])
        self.assertFalse(self.store.save(ID,**values(self.store))['record']['stale'])

    def test_invalid_aliased_future_or_duplicate_research_is_unavailable(self):
        path=self.sources/RESEARCH;original=path.read_bytes();value=json.loads(original)
        bad=[]
        for change in ('future','duplicate','qualified','contacted'):
            item=copy.deepcopy(value)
            if change=='future':item['candidates'][0]['checked_at_utc']='2999-01-01T00:00:00Z'
            elif change=='duplicate':item['candidates']*=2;item['candidate_count']=2
            elif change=='qualified':item['qualified_lead_count']=1
            else:item['external_actions']['outreach_sent']=True
            bad.append(json.dumps(item).encode())
        for raw in [b'{}',b'{"version":1,"version":1}',b' ' *262145,*bad]:
            path.write_bytes(raw);self.assertFalse(research(self.sources)[0])
        path.unlink();other=self.root/'other.json';other.write_bytes(original);path.symlink_to(other)
        self.assertFalse(research(self.sources)[0])

    def test_forged_clearance_unbounded_proof_and_bad_inputs_never_save(self):
        for change in ({'can_send':True},{'buyer_verified':True},{'decision':[]},{'proof_ids':['../../private']},{'proof_ids':['website_capture']*2}):
            request=values(self.store);request['review'].update(change)
            with self.assertRaises(EnquiryError):self.store.save(ID,**request)
        for change in ({'expected_revision':True},{'expected_binding_sha256':'wrong'},{'owner':''},{'next_action':''}):
            with self.assertRaises(EnquiryError):self.store.save(ID,**values(self.store,**change))
        for key in ([], '../../private', 'unknown'):
            with self.assertRaises(EnquiryError):self.store.bundle(key)
        self.assertEqual(self.store.bundle(ID)['history'],[])

    def test_insert_failure_rolls_back_review(self):
        with self.enquiries._db() as db:db.execute("CREATE TRIGGER fixture_failure BEFORE INSERT ON price_acquisition_reviews BEGIN SELECT RAISE(ABORT,'Fixture database outage'); END")
        with self.assertRaises(sqlite3.Error):self.store.save(ID,**values(self.store))
        self.assertEqual(self.store.bundle(ID)['history'],[])

    def test_current_backup_restore_preserves_research_reviews_without_enquiry_or_auto_send(self):
        server=create_server(self.path,0);server.server_close()
        old=self.store.save(ID,**values(self.store))['record'];backup=self.root/'backup';restored=self.root/'restored.sqlite3'
        backup_workspace(self.path,backup);restore_workspace(backup,restored)
        reopened=AcquisitionStore(EnquiryStore(restored),self.sources)
        self.assertEqual(reopened.bundle(ID)['latest']['source'],old['source']);self.assertEqual(reopened.bundle(ID)['latest']['assessment'],old['assessment'])
        self.assertEqual(EnquiryStore(restored).queue(),[])

    def test_legacy_backup_stays_verifiable_and_upgrade_retains_existing_records(self):
        server=create_server(self.path,0);server.server_close()
        with self.enquiries._db() as db:db.execute('DROP TABLE price_acquisition_reviews')
        backup=self.root/'legacy';restored=self.root/'legacy-restored.sqlite3'
        backup_workspace(self.path,backup);self.assertTrue(verify_backup(backup))
        restore_workspace(backup,restored)
        with sqlite3.connect(restored) as db:self.assertEqual(db.execute('SELECT paused FROM price_enquiry_processing_control').fetchone()[0],1)
        server=create_server(restored,0);server.server_close()
        self.assertEqual(AcquisitionStore(EnquiryStore(restored),self.sources).bundle(ID)['history'],[])
        with sqlite3.connect(restored) as db:self.assertEqual(db.execute('SELECT paused FROM price_enquiry_processing_control').fetchone()[0],1)

    def test_private_http_read_save_auth_origin_and_outage(self):
        with patch('engine.price_marketing_review.AcquisitionStore',lambda store:AcquisitionStore(store,self.sources)):
            server=create_server(self.path,0)
        worker=threading.Thread(target=server.serve_forever,kwargs={'poll_interval':.05},daemon=True);worker.start()
        def call(body=None,auth=True,origin=True):
            client=http.client.HTTPConnection('127.0.0.1',server.server_port);headers={}
            if auth:headers['X-Review-Token']=server.session_token
            if body is not None:
                headers['Content-Type']='application/json'
                if origin:headers['Origin']=f'http://127.0.0.1:{server.server_port}'
            try:
                client.request('POST' if body is not None else 'GET','/api/acquisition/'+ID+('/reviews' if body is not None else ''),body=json.dumps(body) if body is not None else None,headers=headers)
                response=client.getresponse();return response.status,json.loads(response.read())
            finally:client.close()
        try:
            self.assertEqual(call(auth=False)[0],401);request=values(self.store)
            self.assertEqual(call(request,origin=False)[0],403);self.assertEqual(call(request)[0],200);self.assertTrue(call(request)[1]['duplicate'])
            self.assertEqual(call({**request,'can_send':True})[0],400)
            with patch('engine.price_marketing_acquisition.AcquisitionStore.save',side_effect=sqlite3.OperationalError('PRIVATE')):
                status,data=call(values(self.store));self.assertEqual(status,503);self.assertNotIn('PRIVATE',data['error'])
        finally:server.shutdown();server.server_close();worker.join(timeout=3)


if __name__=='__main__':unittest.main()
