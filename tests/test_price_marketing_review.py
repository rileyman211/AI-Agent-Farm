"""Real loopback HTTP/SQLite tests with synthetic records; no model calls."""
import http.client
import json
import tempfile
import threading
import unittest
from pathlib import Path

from engine.price_marketing_enquiries import EnquiryStore
from engine.price_marketing_enquiry_model import EnquiryModelProcessor
from engine.price_marketing_review import create_server
from engine.providers import ProviderResult


def sample(**changes):
    result = dict(source="synthetic_review_acceptance", event_id="review-1", business_name="Fictional Example Catering",
                  contact_name="Alex Demo", email="alex@example.com", message="Please organize our catering enquiries.",
                  contact_permission=True, sensitive_data=False, data_kind="SYNTHETIC")
    result.update(changes)
    return result


class FixtureProvider:
    name, model, timeout = "fixture", "SIMULATED_REVIEW", 1
    calls = 0

    def generate(self, *_args, **_kwargs):
        self.calls += 1
        return ProviderResult(text=json.dumps(dict(request_excerpt="Please organize our catering enquiries.", detail_excerpts=[], uncertainties=[])))


class OwnerReviewTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="price review HTTP ")
        self.addCleanup(temporary.cleanup)
        self.path = Path(temporary.name) / "enquiries.sqlite3"
        self.store = EnquiryStore(self.path)
        self.record = self.store.ingest(sample())["record"]
        self.server = create_server(self.path, 0)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self.stop)
        self.origin = "http://127.0.0.1:" + str(self.server.server_port)

    def stop(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)

    def request(self, method="GET", path="/api/enquiries", *, body=None, auth=True, headers=None):
        values = {"X-Review-Token": self.server.session_token} if auth else {}
        if body is not None:
            values.update({"Content-Type": "application/json", "Origin": self.origin})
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

    def decision(self, **updates):
        value = dict(expected_version=self.store.get(self.record["id"])["version"], disposition="READY_FOR_DISCOVERY", owner="Riley", note="Synthetic local HTTP acceptance; no contact made.")
        value.update(updates)
        return value

    def test_static_workspace_has_content_policy_and_no_record_or_session_secret(self):
        status, headers, body = self.request(path="/", auth=False)
        self.assertEqual(status, 200)
        self.assertIn("Review the request", body.decode())
        self.assertIn("frame-ancestors 'none'", headers["Content-Security-Policy"])
        self.assertEqual(headers["Cache-Control"], "no-store")
        self.assertNotIn(self.server.session_token.encode(), body)
        self.assertNotIn(b"alex@example.com", body)
        for asset in ("/review.js", "/review.css"):
            self.assertEqual(self.request(path=asset, auth=False)[0], 200)

    def test_api_requires_token_and_local_host(self):
        self.assertEqual(self.request(auth=False)[0], 401)
        self.assertEqual(self.request(headers={"X-Review-Token": "wrong"})[0], 401)
        self.assertEqual(self.request(headers={"Host": "untrusted.example"})[0], 403)
        self.assertEqual(self.request(headers={"Host": "localhost:1"})[0], 403)
        status, _, body = self.request()
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["records"][0]["enquiry"]["data_kind"], "SYNTHETIC")

    def test_browser_decision_persists_and_survives_reconstructed_store(self):
        status, _, body = self.request("POST", "/api/enquiries/1/review", body=self.decision())
        self.assertEqual(status, 200)
        saved = json.loads(body)
        self.assertTrue(saved["saved"])
        self.assertEqual(saved["messages_sent"], 0)
        self.assertFalse(saved["record"]["can_send"])
        restarted = EnquiryStore(self.path)
        self.assertEqual(restarted.get(1)["status"], "READY_FOR_DISCOVERY")
        self.assertEqual(restarted.history(1)[-1]["event"], "REVIEW_RECORDED")

    def test_cross_origin_cross_site_and_missing_origin_cannot_write(self):
        for headers in ({"Origin": "https://untrusted.example"}, {"Origin": "null"},
                        {"Sec-Fetch-Site": "cross-site"}, {"Origin": None}):
            with self.subTest(headers=headers):
                self.assertEqual(self.request("POST", "/api/enquiries/1/review", body=self.decision(), headers=headers)[0], 403)
        self.assertEqual(self.store.get(1)["version"], 1)

    def test_stale_review_gets_conflict_without_overwriting_another_owner(self):
        decision = self.decision()
        self.store.review(1, expected_version=1, disposition="NEEDS_INFORMATION", owner="Other reviewer", note="Keep this newer decision")
        self.assertEqual(self.request("POST", "/api/enquiries/1/review", body=decision)[0], 409)
        self.assertEqual(self.store.get(1)["review_note"], "Keep this newer decision")

    def test_detail_exposes_attributed_proposal_and_history_without_running_provider(self):
        provider = FixtureProvider()
        EnquiryModelProcessor(self.store).process(1, provider)
        status, _, raw = self.request(path="/api/enquiries/1")
        data = json.loads(raw)
        self.assertEqual(status, 200)
        self.assertEqual(data["model_runs"][0]["evidence_mode"], "SIMULATED_FIXTURE")
        self.assertEqual(data["record"]["model_proposal"]["request_excerpt"], sample()["message"])
        self.assertEqual(provider.calls, 1)
        self.assertNotIn("claim_sha256", data["model_runs"][0])

    def test_internal_files_and_unsupported_actions_are_not_exposed(self):
        for path in ("/../config/agents.json", "/%2e%2e/config/agents.json", "/data/enquiries.sqlite3", "/api/enquiries/1/process", "/api/enquiries/1/send"):
            with self.subTest(path=path):
                self.assertEqual(self.request(path=path)[0], 404)
        self.assertEqual(self.request("POST", "/api/enquiries/1/send", body=self.decision())[0], 404)
        self.assertEqual(self.request("DELETE", "/api/enquiries/1")[0], 405)

    def test_invalid_or_oversized_decisions_do_not_mutate_records(self):
        cases = [self.decision(note=""), self.decision(expected_version=True), self.decision(disposition="PAID"), self.decision(payment_received=True)]
        for payload in cases:
            self.assertEqual(self.request("POST", "/api/enquiries/1/review", body=payload)[0], 400)
        self.assertEqual(self.request("POST", "/api/enquiries/1/review", body=self.decision(), headers={"Content-Type": "text/plain"})[0], 415)
        self.assertEqual(self.request("POST", "/api/enquiries/1/review", body="x" * 17000)[0], 413)
        self.assertEqual(self.store.get(1)["version"], 1)

    def test_closed_queue_filter_and_missing_records(self):
        self.store.review(1, expected_version=1, disposition="CLOSED", owner="Riley", note="Closed synthetic example")
        self.assertEqual(json.loads(self.request()[2])["records"], [])
        self.assertEqual(len(json.loads(self.request(path="/api/enquiries?include_closed=true")[2])["records"]), 1)
        self.assertEqual(self.request(path="/api/enquiries?include_closed=true&include_closed=false")[0], 400)
        self.assertEqual(self.request(path="/api/enquiries?unexpected=1")[0], 400)
        self.assertEqual(self.request(path="/api/enquiries/999")[0], 404)

    def test_listener_is_loopback_only_and_never_replaces_an_existing_port(self):
        self.assertEqual(self.server.server_address[0], "127.0.0.1")
        with self.assertRaises(OSError):
            create_server(self.path, self.server.server_port)
        self.assertEqual(self.request(path="/health", auth=False)[0], 200)

    def test_processing_pause_api_persists_and_rejects_stale_or_nonboolean_changes(self):
        control = json.loads(self.request(path='/api/processing')[2])['control']
        body = dict(paused=True, expected_version=control['version'], owner='Riley', note='HTTP pause acceptance')
        self.assertEqual(self.request('POST','/api/processing',body=body)[0],200)
        self.assertTrue(EnquiryModelProcessor(EnquiryStore(self.path)).processing_control()['paused'])
        self.assertEqual(self.request('POST','/api/processing',body=body)[0],409)
        body['expected_version'] += 1; body['paused'] = 'false'
        self.assertEqual(self.request('POST','/api/processing',body=body)[0],400)
        self.assertEqual(EnquiryModelProcessor(self.store).runs(1),[])

    def test_recovery_permission_is_saved_without_inference_and_can_choose_manual_fallback(self):
        class Failure(FixtureProvider):
            def generate(self, *_args, **_kwargs):
                self.calls += 1
                raise TimeoutError('Synthetic HTTP provider interruption')
        provider = Failure(); processor = EnquiryModelProcessor(self.store); run = processor.process(1,provider)
        body = dict(run_id=run['id'], expected_attempt=1, expected_version=self.store.get(1)['version'],
            request_sha256=run['request_sha256'], disposition='AUTHORIZE_RETRY', owner='Riley', note='Check completed',
            evidence_reference='fixture: attempt ended and has no usable result', prior_attempt_resolved=True)
        status,_,raw = self.request('POST','/api/enquiries/1/resolve-model',body=body)
        self.assertEqual(status,200)
        self.assertEqual(json.loads(raw)['model_calls'],0)
        self.assertEqual(json.loads(raw)['run']['status'],'RETRY_AUTHORIZED')
        self.assertEqual(provider.calls,1)
        body.update(disposition='CONTINUE_MANUALLY',expected_version=self.store.get(1)['version'],prior_attempt_resolved=False)
        self.assertEqual(self.request('POST','/api/enquiries/1/resolve-model',body=body)[0],200)
        self.assertEqual(processor.runs(1)[0]['status'],'RESOLVED_MANUALLY')
        self.assertEqual(len(processor.runs(1)[0]['attempt_history']),1)

    def test_processing_control_requires_session_and_matching_origin(self):
        body = dict(paused=True,expected_version=1,owner='Riley',note='Synthetic access test')
        self.assertEqual(self.request('POST','/api/processing',body=body,auth=False)[0],401)
        self.assertEqual(self.request('POST','/api/processing',body=body,headers={'Origin':'https://untrusted.example'})[0],403)
        self.assertFalse(EnquiryModelProcessor(self.store).processing_control()['paused'])


if __name__ == "__main__":
    unittest.main()
