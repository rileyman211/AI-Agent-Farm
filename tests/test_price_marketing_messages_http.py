"""Private draft/review routes. Fictional local records; no email connector."""
from pathlib import Path
import sqlite3
import tempfile
import threading
import unittest
from unittest.mock import patch

from engine.price_marketing_review import create_server
from test_price_marketing_messages import setup_messages, prepare_values, review_values
import test_price_marketing_qualification_http as qualification_http


class MessageHttpTests(unittest.TestCase):
    request = qualification_http.QualificationHttpTests.request

    def setUp(self):
        temporary=tempfile.TemporaryDirectory(prefix='price messages http ');self.addCleanup(temporary.cleanup)
        self.db=Path(temporary.name)/'fictional.sqlite3'
        self.store,self.opps,self.discovery,self.proposal,self.qual,self.messages=setup_messages(self.db)
        self.server=create_server(self.db,0)
        self.worker=threading.Thread(target=self.server.serve_forever,kwargs={'poll_interval':.05},daemon=True);self.worker.start()
        self.addCleanup(self.stop)

    def stop(self):
        self.server.shutdown();self.server.server_close();self.worker.join(timeout=3)

    def test_private_reads_expose_bound_options_but_no_new_draft_or_transport(self):
        status,data=self.request('/api/enquiries/1');self.assertEqual(status,200)
        self.assertIsNone(data['sales_messages']['latest']);self.assertEqual(data['sales_messages']['basis']['holds'],[])
        self.assertEqual(self.request('/messages.js')[0],200)
        self.assertIsNone(self.request('/api/opportunities/1')[1]['sales_messages']['latest'])
        self.assertEqual(self.messages.bundle(1)['history'],[])
        self.assertEqual(self.request('/api/opportunities/1/messages/1',auth=False)[0],401)
        self.assertEqual(self.request('/api/opportunities/1/send',prepare_values(self.messages))[0],404)

    def test_saved_reply_and_review_are_exact_private_unsent_snapshots(self):
        values=prepare_values(self.messages)
        status,data=self.request('/api/opportunities/1/messages',values);self.assertEqual(status,200)
        row=data['message'];self.assertTrue(data['saved']);self.assertEqual(data['messages_sent'],0);self.assertEqual(data['model_calls'],0)
        self.assertIn('Hi Alex Demo,',row['body_text']);self.assertFalse(row['can_send'])
        self.assertTrue(self.request('/api/opportunities/1/messages',values)[1]['duplicate'])
        status,data=self.request('/api/opportunities/1/message-review',review_values(row));self.assertEqual(status,200)
        self.assertEqual(data['message']['review_status'],'REVIEWED_UNSENT');self.assertFalse(data['message']['can_send'])
        self.assertEqual(self.request('/api/opportunities/1/messages/1')[1]['message']['reviews'][0]['revision'],1)
        self.assertEqual(self.discovery.draft(self.proposal['id'])['price_status'],'NOT_QUOTED');self.assertFalse(self.opps.get(1)['sale_verified'])

    def test_auth_origin_and_exact_fields_hold_send_recipient_or_body_overrides(self):
        values=prepare_values(self.messages)
        self.assertEqual(self.request('/api/opportunities/1/messages',values,auth=False)[0],401)
        self.assertEqual(self.request('/api/opportunities/1/messages',values,origin=False)[0],403)
        for extra in ({'can_send':True},{'recipient':'other@example.com'},{'body_text':'Approved payment'}):
            self.assertEqual(self.request('/api/opportunities/1/messages',{**values,**extra})[0],400)
        values['options']['recipient']='other@example.com'
        self.assertEqual(self.request('/api/opportunities/1/messages',values)[0],400)
        self.assertEqual(self.messages.bundle(1)['history'],[])

    def test_changed_qualification_and_closed_source_hold_writes_without_losing_original(self):
        values=prepare_values(self.messages);row=self.request('/api/opportunities/1/messages',values)[1]['message']
        scope=self.discovery.bundle(1)['latest_discovery']['discovery'];scope['problem']='Changed fictional problem'
        self.discovery.save(1,expected_revision=1,expected_opportunity_version=1,expected_enquiry_version=2,owner='Riley',discovery=scope)
        self.assertEqual(self.request('/api/opportunities/1/messages',prepare_values(self.messages))[0],409)
        self.assertEqual(self.request('/api/opportunities/1/message-review',review_values(row))[0],409)
        self.store.review(1,expected_version=2,disposition='CLOSED',owner='Riley',note='Fictional closure')
        self.assertTrue(self.request('/api/opportunities/1/messages',values)[1]['duplicate'])
        old=self.request('/api/opportunities/1/messages/1')[1]['message'];self.assertTrue(old['stale']);self.assertEqual(old['body_text'],row['body_text'])
        self.assertEqual(self.request('/api/opportunities/1/message-review',review_values(row,disposition='DISCARDED'))[0],200)

    def test_lost_receipt_can_be_replayed_after_server_restart_and_token_rotation(self):
        values=prepare_values(self.messages);row=self.request('/api/opportunities/1/messages',values)[1]['message']
        token=self.server.session_token;self.stop()
        self.server=create_server(self.db,0);self.worker=threading.Thread(target=self.server.serve_forever,kwargs={'poll_interval':.05},daemon=True);self.worker.start()
        self.assertNotEqual(self.server.session_token,token)
        status,data=self.request('/api/opportunities/1/messages',values);self.assertEqual(status,200);self.assertTrue(data['duplicate'])
        self.assertEqual(data['message']['body_sha256'],row['body_sha256']);self.assertEqual(len(self.messages.bundle(1)['history']),1)

    def test_database_outage_is_visible_without_false_success_or_private_error(self):
        values=prepare_values(self.messages)
        with patch('engine.price_marketing_review.SalesMessageStore.prepare',side_effect=sqlite3.OperationalError('private account path')):
            status,data=self.request('/api/opportunities/1/messages',values)
        self.assertEqual(status,503);self.assertNotIn('private account path',data['error'])
        self.assertEqual(self.messages.bundle(1)['history'],[])


if __name__=='__main__':unittest.main()
