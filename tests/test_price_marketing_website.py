"""Actual loopback capture/review and SQLite tests; fictional details, no inference."""
import http.client
import json
import sqlite3
import tempfile
import threading
import unittest
import uuid
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlsplit
from unittest.mock import patch

from engine.price_marketing_enquiries import EnquiryStore
from engine.price_marketing_review import create_server as review_server
from engine.price_marketing_website import ASSETS, create_server


def sample(**changes):
    value = dict(event_id=str(uuid.uuid4()), name="Alex Demo", business="Fictional Workshop",
                 email="alex@example.com", interest="Website build or improvement", website="https://example.com",
                 challenge="Please connect our website enquiries to a review queue.", followup=True)
    value.update(changes)
    return value


class WebsiteTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="price website HTTP ")
        self.addCleanup(temporary.cleanup)
        self.path = Path(temporary.name) / "capture.sqlite3"
        self.start()
        self.addCleanup(self.stop)

    def start(self):
        self.server = create_server(self.path, 0)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.origin = f"http://127.0.0.1:{self.server.server_port}"

    def stop(self):
        self.server.shutdown(); self.server.server_close(); self.thread.join(timeout=5)

    def request(self, method="GET", path="/", body=None, headers=None):
        values = {"Content-Type": "application/json", "Origin": self.origin} if body is not None else {}
        for key, value in (headers or {}).items():
            if value is None:
                values.pop(key, None)
            else:
                values[key] = value
        encoded = json.dumps(body) if isinstance(body, dict) else body
        connection = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=5)
        try:
            connection.request(method, path, body=encoded, headers=values)
            response = connection.getresponse()
            return response.status, dict(response.getheaders()), response.read()
        finally:
            connection.close()

    def post(self, value=None, **kwargs):
        return self.request("POST", "/api/enquiries", body=sample() if value is None else value, **kwargs)

    def test_positioning_and_static_assets_are_isolated(self):
        status, headers, raw = self.request()
        self.assertEqual(status, 200)
        self.assertIn(b"WEBSITES &amp; AI BUSINESS SOLUTIONS", raw)
        self.assertIn("frame-ancestors 'none'", headers['Content-Security-Policy'])
        self.assertEqual(headers['Cache-Control'], 'no-store')
        for path in ('/index.html','/websites.html','/ai-workflows.html','/styles.css','/app.js','/privacy.html','/api/capture-status'):
            self.assertEqual(self.request(path=path)[0],200)
        for path in ('/README.md','/../config/agents.json','/%2e%2e/config/agents.json','/api/enquiries','/api/enquiries/1','/review.js','/data/capture.sqlite3'):
            self.assertEqual(self.request(path=path)[0],404)

    def test_receipt_means_one_durable_record_with_service_details_and_no_model(self):
        value=sample(); status,_,raw=self.post(value)
        receipt=json.loads(raw)
        self.assertEqual(status,201)
        self.assertEqual(receipt['event_id'],value['event_id'])
        self.assertEqual(receipt['receipt'],'PM-000001')
        self.assertTrue(receipt['saved'])
        for private in (b'alex@example.com',b'Fictional Workshop',b'review_note',b'X-Review-Token'):
            self.assertNotIn(private,raw)
        record=EnquiryStore(self.path).get(1)
        self.assertEqual(record['enquiry']['source'],'price_website_local_preview')
        self.assertEqual(record['enquiry']['data_kind'],'LOCAL_UNVERIFIED')
        self.assertIn(value['interest'],record['enquiry']['message'])
        self.assertIn(value['website'],record['enquiry']['message'])
        self.assertEqual(record['model_status'],'NOT_RUN')
        self.assertEqual(record['status'],'AWAITING_REVIEW')
        self.assertFalse(record['can_send'])

    def test_replay_after_restart_keeps_original_record_audit_and_receipt(self):
        value=sample(); first=json.loads(self.post(value)[2]); self.stop(); self.start()
        status,_,raw=self.post(value); second=json.loads(raw)
        self.assertEqual(status,200)
        self.assertTrue(second['duplicate'])
        self.assertEqual(second['receipt'],first['receipt'])
        store=EnquiryStore(self.path)
        self.assertEqual(len(store.queue()),1)
        self.assertEqual(len(store.history(1)),1)

    def test_changed_content_or_consent_cannot_overwrite_original_event(self):
        value=sample();self.post(value)
        for changes in ({'challenge':'Changed enquiry that must not overwrite.'},{'followup':False}):
            self.assertEqual(self.post({**value,**changes})[0],409)
        self.assertTrue(EnquiryStore(self.path).get(1)['enquiry']['contact_permission'])

    def test_intentional_second_enquiry_from_same_contact_stays_distinct(self):
        self.post(sample());self.post(sample())
        self.assertEqual(len(EnquiryStore(self.path).queue()),2)

    def test_unchecked_permission_is_durable_hold(self):
        receipt=json.loads(self.post(sample(followup=False))[2])
        self.assertFalse(receipt['contact_permission'])
        record=EnquiryStore(self.path).get(1)
        self.assertEqual(record['route'],'CONTACT_PERMISSION_REQUIRED')
        self.assertIn('contact_permission_not_recorded',record['review_issues'])

    def test_validation_blocks_missing_spoofed_and_unsafe_fields(self):
        invalid=[dict(name=''),dict(email='not-email'),dict(challenge='short'),dict(followup='true'),
                 dict(interest='Unagreed AI plan'),dict(event_id='reused-free-text'),dict(website='javascript:alert(1)'),
                 dict(website='https://user:password@example.com'),dict(website='https://['),dict(business='x'*141),
                 dict(source='verified_live'),dict(owner='Other owner'),dict(data_kind='VERIFIED_LIVE'),dict(name='Alex\x00')]
        for changes in invalid:
            with self.subTest(changes=changes):
                self.assertEqual(self.post(sample(**changes))[0],400)
        missing=sample();del missing['followup']
        self.assertEqual(self.post(missing)[0],400)
        self.assertEqual(EnquiryStore(self.path).queue(),[])

    def test_cross_origin_missing_origin_and_rebound_host_cannot_write(self):
        for headers in ({'Origin':None},{'Origin':'null'},{'Origin':'https://untrusted.example'},
                        {'Sec-Fetch-Site':'cross-site'},{'Host':'evil.example'},{'Host':'localhost:1'}):
            self.assertEqual(self.post(headers=headers)[0],403)
        self.assertEqual(EnquiryStore(self.path).queue(),[])

    def test_malformed_duplicate_keys_and_oversized_body_are_rejected(self):
        for raw in ('{', '[]', '{"name":"Alex","name":"Other"}'):
            self.assertEqual(self.request('POST','/api/enquiries',body=raw)[0],400)
        self.assertEqual(self.request('POST','/api/enquiries',body='x'*17000)[0],413)
        self.assertEqual(self.post(headers={'Content-Type':'text/plain'})[0],415)
        self.assertEqual(self.post(headers={'Transfer-Encoding':'chunked'})[0],400)
        self.assertEqual(EnquiryStore(self.path).queue(),[])

    def test_destination_outage_is_visible_and_unchanged_retry_can_recover(self):
        value=sample()
        with patch.object(EnquiryStore,'ingest',side_effect=sqlite3.OperationalError('private database detail')):
            status,_,raw=self.post(value)
        self.assertEqual(status,503)
        self.assertNotIn(b'private database detail',raw)
        self.assertEqual(EnquiryStore(self.path).queue(),[])
        self.assertEqual(self.post(value)[0],201)

    def test_website_intake_can_be_reviewed_only_through_private_workspace(self):
        self.post(sample())
        review=review_server(self.path,0)
        thread=threading.Thread(target=review.serve_forever,daemon=True);thread.start()
        try:
            connection=http.client.HTTPConnection('127.0.0.1',review.server_port,timeout=5)
            connection.request('GET','/api/enquiries')
            response=connection.getresponse();self.assertEqual(response.status,401);response.read()
            connection.close()
            connection=http.client.HTTPConnection('127.0.0.1',review.server_port,timeout=5)
            body=dict(expected_version=1,disposition='READY_FOR_DISCOVERY',owner='Riley',note='Fictional website handoff checked; no contact made.')
            connection.request('POST','/api/enquiries/1/review',json.dumps(body),headers={
                'Content-Type':'application/json','Origin':f'http://127.0.0.1:{review.server_port}','X-Review-Token':review.session_token})
            response=connection.getresponse();self.assertEqual(response.status,200);response.read();connection.close()
            self.assertEqual(EnquiryStore(self.path).get(1)['status'],'READY_FOR_DISCOVERY')
            self.assertEqual(EnquiryStore(self.path).history(1)[-1]['event'],'REVIEW_RECORDED')
        finally:
            review.shutdown();review.server_close();thread.join(timeout=5)

    def test_listener_is_loopback_and_no_send_or_processing_routes_exist(self):
        self.assertEqual(self.server.server_address[0],'127.0.0.1')
        for path in ('/api/enquiries/1/review','/api/enquiries/1/process','/api/enquiries/1/send'):
            self.assertEqual(self.request('POST',path,body=sample())[0],404)
        self.assertEqual(self.request('DELETE','/api/enquiries')[0],405)
        with self.assertRaises(OSError):
            create_server(self.path,self.server.server_port)

    def test_service_selection_queries_only_open_home_and_never_change_records(self):
        for path in ('/?service=website','/index.html?service=ai','/index.html?service=combined'):
            self.assertEqual(self.request(path=path)[0],200)
        for path in ('/index.html?service=','/index.html?service=unknown','/index.html?service=ai&service=website',
                     '/index.html?service=ai&owner=Other','/websites.html?service=ai',
                     '/api/capture-status?service=ai','/api/enquiries?service=ai'):
            self.assertEqual(self.request(path=path)[0],404)
        self.assertEqual(EnquiryStore(self.path).queue(),[])

    def test_internal_navigation_assets_and_fragment_destinations_resolve(self):
        class Links(HTMLParser):
            def __init__(self):
                super().__init__();self.ids=set();self.links=[]
            def handle_starttag(self,tag,attrs):
                values=dict(attrs)
                if values.get('id'):
                    self.ids.add(values['id'])
                for field in ('href','src'):
                    if field in values:
                        self.links.append(values[field])
        pages={}
        for name in ('index.html','websites.html','ai-workflows.html','privacy.html'):
            parsed=Links();parsed.feed((ASSETS/name).read_text());pages[name]=parsed
        for name,page in pages.items():
            for link in page.links:
                target=urlsplit(link)
                if target.scheme or target.netloc:
                    continue
                path=target.path or name
                with self.subTest(page=name,link=link):
                    self.assertEqual(self.request(path='/'+path+('?' + target.query if target.query else ''))[0],200)
                    if target.fragment:
                        self.assertIn(target.fragment,pages[path].ids)


if __name__=='__main__':
    unittest.main()
