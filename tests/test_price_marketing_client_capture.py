"""Actual loopback client-site adapter tests; fictional inputs, no providers."""
import http.client
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import threading
import unittest
from unittest.mock import patch
import uuid

from engine.price_marketing_enquiries import EnquiryStore
from engine.price_marketing_website import capture_payload, create_server
from engine.price_marketing_review import create_server as review_server


class ClientCaptureTests(unittest.TestCase):
    def setUp(self):
        temporary=tempfile.TemporaryDirectory(prefix='client capture ');self.addCleanup(temporary.cleanup)
        self.folder=Path(temporary.name);self.public=self.folder/'public';self.public.mkdir()
        self.path=self.folder/'private'/'records.sqlite3'
        for name in ('index.html','services.html','privacy.html'):(self.public/name).write_text('<html>Fictional studio</html>')
        self.names=tuple((name,'text/html') for name in ('index.html','services.html','privacy.html'))
        self.start();self.addCleanup(self.stop)

    def start(self):
        self.server=create_server(self.path,0,asset_root=self.public,asset_names=self.names,receipt_prefix='SITE',
            payload_adapter=lambda value:capture_payload(value,interests={'Example consultation'},source='client_preview_fieldwork'))
        self.thread=threading.Thread(target=self.server.serve_forever,kwargs={'poll_interval':.02},daemon=True);self.thread.start()

    def stop(self):
        self.server.shutdown();self.server.server_close();self.thread.join(timeout=5)

    def request(self,path='/',value=None,headers=None):
        port=self.server.server_port
        values={'Content-Type':'application/json','Origin':f'http://127.0.0.1:{port}'} if value is not None else {}
        values.update(headers or {});connection=http.client.HTTPConnection('127.0.0.1',port,timeout=4)
        try:
            connection.request('POST' if value is not None else 'GET',path,body=json.dumps(value) if value is not None else None,headers=values)
            response=connection.getresponse();return response.status,response.read()
        finally:connection.close()

    def sample(self,**changes):
        value=dict(event_id=str(uuid.uuid4()),name='Alex Fictional',business='Example Buyer',email='alex@example.com',
                   interest='Example consultation',website='',challenge='Please discuss a fictional studio project.',followup=True)
        value.update(changes);return value

    def test_client_service_choices_persist_with_distinct_source_and_private_owner_review(self):
        value=self.sample();status,raw=self.request('/api/enquiries',value);receipt=json.loads(raw)
        self.assertEqual(status,201);self.assertEqual(receipt['receipt'],'SITE-000001')
        self.assertNotIn(b'alex@example.com',raw);self.assertNotIn(b'Example Buyer',raw)
        record=EnquiryStore(self.path).get(1)
        self.assertEqual(record['source'],'client_preview_fieldwork');self.assertIn('Example consultation',record['enquiry']['message'])
        self.assertEqual(record['enquiry']['data_kind'],'LOCAL_UNVERIFIED');self.assertEqual(record['model_status'],'NOT_RUN')
        self.assertFalse(record['can_send'])
        server=review_server(self.path,0);worker=threading.Thread(target=server.serve_forever,daemon=True);worker.start()
        connection=http.client.HTTPConnection('127.0.0.1',server.server_port,timeout=4)
        try:
            connection.request('GET','/api/enquiries/1',headers={'X-Review-Token':server.session_token})
            response=connection.getresponse();self.assertEqual(response.status,200)
            self.assertEqual(json.loads(response.read())['record']['enquiry']['business_name'],'Example Buyer')
        finally:connection.close();server.shutdown();server.server_close();worker.join(timeout=5)

    def test_replay_and_restart_keep_one_receipt_and_original_consent(self):
        value=self.sample();self.request('/api/enquiries',value);self.stop();self.start()
        status,raw=self.request('/api/enquiries',value)
        self.assertEqual(status,200);self.assertTrue(json.loads(raw)['duplicate'])
        self.assertEqual(self.request('/api/enquiries',{**value,'followup':False})[0],409)
        self.assertEqual(len(EnquiryStore(self.path).queue()),1)

    def test_service_and_source_cannot_be_spoofed_by_browser(self):
        for changes in ({'interest':'Website build or improvement'},{'source':'other_client'},{'data_kind':'SYNTHETIC'}):
            self.assertEqual(self.request('/api/enquiries',self.sample(**changes))[0],400)
        self.assertEqual(EnquiryStore(self.path).queue(),[])

    def test_optout_and_required_fields_retain_existing_holds_and_validation(self):
        self.assertEqual(self.request('/api/enquiries',self.sample(email='invalid'))[0],400)
        self.assertEqual(self.request('/api/enquiries',self.sample(challenge=''))[0],400)
        self.assertEqual(self.request('/api/enquiries',self.sample(followup=False))[0],201)
        self.assertEqual(EnquiryStore(self.path).get(1)['route'],'CONTACT_PERMISSION_REQUIRED')

    def test_only_explicit_public_assets_are_served_and_local_origin_guard_applies(self):
        for path in ('/','/index.html','/services.html','/privacy.html'):
            self.assertEqual(self.request(path)[0],200)
        for path in ('/scope.json','/site-manifest.json','/client-config.json','/records.sqlite3','/api/enquiries','/../private/records.sqlite3'):
            self.assertEqual(self.request(path)[0],404)
        self.assertEqual(self.request('/api/enquiries',self.sample(),{'Origin':'https://other.example'})[0],403)
        self.assertEqual(self.request(headers={'Host':'other.example'})[0],403)

    def test_destination_outage_exposes_failure_then_exact_retry_saves_once(self):
        value=self.sample()
        with patch.object(EnquiryStore,'ingest',side_effect=sqlite3.OperationalError('private path detail')):
            status,raw=self.request('/api/enquiries',value)
        self.assertEqual(status,503);self.assertNotIn(b'private path',raw)
        self.assertEqual(self.request('/api/enquiries',value)[0],201)
        self.assertTrue(json.loads(self.request('/api/enquiries',value)[1])['duplicate'])

    def test_database_inside_public_root_and_unsafe_asset_lists_are_rejected(self):
        with self.assertRaises(ValueError):create_server(self.public/'records.sqlite3',0,asset_root=self.public,asset_names=self.names)
        for names in ((('index.html','text/html'),('../private.json','text/html')),
                      (('index.html','text/html'),('index.html','text/html')),
                      (('index.html','text/javascript'),), (('client-config.json','application/json'),)):
            with self.assertRaises(ValueError):create_server(self.path,0,asset_root=self.public,asset_names=names)

    def test_public_source_aliases_are_rejected(self):
        source=self.public/'services.html';source.unlink();target=self.folder/'private.txt';target.write_text('private fictional bytes')
        try:source.symlink_to(target)
        except OSError:self.skipTest('Symlinks unavailable')
        with self.assertRaises(ValueError):create_server(self.path,0,asset_root=self.public,asset_names=self.names)
        source.unlink();os.link(target,source)
        with self.assertRaises(ValueError):create_server(self.path,0,asset_root=self.public,asset_names=self.names)


if __name__=='__main__':unittest.main()
