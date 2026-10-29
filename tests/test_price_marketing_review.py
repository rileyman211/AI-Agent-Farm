"""Real loopback HTTP/SQLite tests with synthetic records; no model calls."""
import http.client
import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch
import sqlite3

from engine.price_marketing_enquiries import EnquiryStore
from engine.price_marketing_enquiry_model import EnquiryModelProcessor
from engine.price_marketing_review import create_server
from engine.price_marketing_opportunities import OpportunityStore
from engine.price_marketing_discovery import TEXT_FIELDS
from engine.price_marketing_readiness import COMMERCIAL_TEXT, MONEY_FIELDS, INTAKE_TEXT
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
        for asset in ("/review.js", "/readiness.js", "/onboarding.js", "/review.css"):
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

    def opportunity(self, **changes):
        value=dict(expected_enquiry_version=self.store.get(1)['version'],owner='Riley',
                   next_action='Prepare discovery questions for owner review.',next_action_due_date='2026-10-26',
                   note='Fictional local handoff; no buyer contact.')
        value.update(changes);return value

    def ready(self):
        self.store.review(1,expected_version=1,disposition='READY_FOR_DISCOVERY',owner='Riley',note='Fictional source review.')

    def test_opportunity_http_handoff_update_and_detail_are_persistent(self):
        self.ready();values=self.opportunity()
        status,_,raw=self.request('POST','/api/enquiries/1/opportunity',body=values)
        self.assertEqual(status,200);result=json.loads(raw)
        self.assertTrue(result['saved']);self.assertEqual(result['messages_sent'],0)
        self.assertEqual(result['opportunity']['stage'],'DISCOVERY_TO_ARRANGE')
        self.assertEqual(len(json.loads(self.request(path='/api/opportunities')[2])['records']),1)
        detail=json.loads(self.request(path='/api/enquiries/1')[2])
        self.assertEqual(detail['opportunity']['id'],1)
        self.assertEqual(detail['opportunity_history'][0]['event'],'OPPORTUNITY_CREATED')
        values.update(expected_version=1,stage='ON_HOLD',owner='Taylor')
        self.assertEqual(self.request('POST','/api/opportunities/1/update',body=values)[0],200)
        self.assertEqual(OpportunityStore(EnquiryStore(self.path)).get(1)['owner'],'Taylor')
        self.assertEqual(len(json.loads(self.request(path='/api/opportunities/1')[2])['history']),2)

    def test_opportunity_creation_replay_is_safe_and_conflicting_content_is_rejected(self):
        self.ready();values=self.opportunity()
        self.request('POST','/api/enquiries/1/opportunity',body=values)
        replay=json.loads(self.request('POST','/api/enquiries/1/opportunity',body=values)[2])
        self.assertTrue(replay['duplicate'])
        values['owner']='Other owner'
        self.assertEqual(self.request('POST','/api/enquiries/1/opportunity',body=values)[0],409)
        self.assertEqual(len(OpportunityStore(self.store).history(1)),1)

    def test_opportunity_routes_require_private_session_matching_origin_and_source_gate(self):
        values=self.opportunity()
        self.assertEqual(self.request(path='/api/opportunities',auth=False)[0],401)
        self.assertEqual(self.request('POST','/api/enquiries/1/opportunity',body=values,auth=False)[0],401)
        self.assertEqual(self.request('POST','/api/enquiries/1/opportunity',body=values,headers={'Origin':'https://untrusted.example'})[0],403)
        self.assertEqual(self.request('POST','/api/enquiries/1/opportunity',body=values)[0],400)
        self.assertEqual(json.loads(self.request(path='/api/opportunities')[2])['records'],[])

    def test_opportunity_fields_cannot_record_sale_and_queue_filters_are_bounded(self):
        self.ready()
        values=self.opportunity(sale_verified=True)
        self.assertEqual(self.request('POST','/api/enquiries/1/opportunity',body=values)[0],400)
        values=self.opportunity();self.request('POST','/api/enquiries/1/opportunity',body=values)
        values.update(expected_version=1,stage='PAID')
        self.assertEqual(self.request('POST','/api/opportunities/1/update',body=values)[0],400)
        values['stage']='CLOSED_NO_FIT'
        self.assertEqual(self.request('POST','/api/opportunities/1/update',body=values)[0],200)
        self.assertEqual(json.loads(self.request(path='/api/opportunities')[2])['records'],[])
        self.assertEqual(len(json.loads(self.request(path='/api/opportunities?include_closed=true')[2])['records']),1)
        self.assertEqual(self.request(path='/api/opportunities?include_closed=true&include_closed=false')[0],400)
        self.assertEqual(self.request(path='/api/opportunities?limit=9999')[0],400)

    def test_opportunity_stale_source_and_lost_acknowledgement_can_be_reconciled(self):
        self.ready();values=self.opportunity()
        self.request('POST','/api/enquiries/1/opportunity',body=values)
        self.store.review(1,expected_version=2,disposition='CLOSED',owner='Riley',note='Source changed elsewhere.')
        values.update(expected_version=1,stage='DISCOVERY_TO_ARRANGE')
        self.assertEqual(self.request('POST','/api/opportunities/1/update',body=values)[0],409)
        detail=json.loads(self.request(path='/api/opportunities/1')[2])
        self.assertFalse(detail['opportunity']['source_ready'])
        values.update(expected_enquiry_version=3,stage='ON_HOLD')
        self.assertEqual(self.request('POST','/api/opportunities/1/update',body=values)[0],200)
        self.assertEqual(self.request('POST','/api/opportunities/1/update',body=values)[0],409)
        self.assertEqual(len(OpportunityStore(self.store).history(1)),2)

    def test_opportunity_database_failure_is_visible_without_false_saved_receipt(self):
        self.ready()
        with patch.object(OpportunityStore,'create',side_effect=sqlite3.OperationalError('Private database detail')):
            status,_,raw=self.request('POST','/api/enquiries/1/opportunity',body=self.opportunity())
        self.assertEqual(status,503);self.assertNotIn(b'Private database detail',raw)
        self.assertNotIn(b'"saved": true',raw)
        self.assertEqual(OpportunityStore(self.store).queue(),[])

    def discovery_values(self):
        value={key:'' for key in TEXT_FIELDS}
        value.update(service_kind='WEBSITE',evidence_kind='PREPARATION',evidence_reference='Fictional source enquiry; no actual conversation.',
            participant='',conversation_date='',problem='Review the enquiry journey.',deliverables=['One scoped website enquiry page.'],exclusions=[],
            acceptance=['Required fields reach the named reviewer.'],client_inputs=['Approved service details.'],support_handoff='Walkthrough and care scope to agree.')
        return dict(expected_revision=0,expected_opportunity_version=1,expected_enquiry_version=2,owner='Riley',discovery=value)

    def draft_values(self):
        return dict(expected_discovery_revision=1,expected_opportunity_version=1,expected_enquiry_version=2,owner='Riley')

    def discovery_ready(self):
        self.ready();self.request('POST','/api/enquiries/1/opportunity',body=self.opportunity())

    def test_discovery_revision_and_internal_draft_http_path_persists_without_approval(self):
        self.discovery_ready()
        status,_,raw=self.request('POST','/api/opportunities/1/discovery',body=self.discovery_values())
        self.assertEqual(status,200);self.assertEqual(json.loads(raw)['discovery']['revision'],1)
        detail=json.loads(self.request(path='/api/enquiries/1')[2])
        self.assertEqual(detail['sales_discovery']['latest_discovery']['discovery']['evidence_kind'],'PREPARATION')
        status,_,raw=self.request('POST','/api/opportunities/1/proposal-draft',body=self.draft_values())
        self.assertEqual(status,200);draft=json.loads(raw)['draft']
        self.assertEqual(json.loads(raw)['model_calls'],0);self.assertEqual(draft['approval_status'],'NOT_APPROVED')
        self.assertEqual(draft['price_status'],'NOT_QUOTED');self.assertFalse(draft['can_send'])
        self.assertEqual(json.loads(self.request(path='/api/proposal-drafts/1')[2])['draft']['body_sha256'],draft['body_sha256'])
        self.assertFalse(json.loads(self.request(path='/api/opportunities/1')[2])['opportunity']['sale_verified'])

    def test_discovery_and_draft_private_access_origin_and_exact_fields(self):
        self.discovery_ready()
        for path,body in (('/api/opportunities/1/discovery',self.discovery_values()),('/api/opportunities/1/proposal-draft',self.draft_values())):
            self.assertEqual(self.request('POST',path,body=body,auth=False)[0],401)
            self.assertEqual(self.request('POST',path,body=body,headers={'Origin':'https://untrusted.example'})[0],403)
            self.assertEqual(self.request('POST',path,body={**body,'approved':True})[0],400)
        self.assertEqual(self.request(path='/api/proposal-drafts/1',auth=False)[0],401)
        value=self.discovery_values();value['discovery']['final_price']=1750
        self.assertEqual(self.request('POST','/api/opportunities/1/discovery',body=value)[0],400)
        self.assertEqual(self.request('POST','/api/proposal-drafts/1/send',body={})[0],404)

    def test_discovery_and_draft_replays_do_not_duplicate_history(self):
        self.discovery_ready();value=self.discovery_values()
        self.request('POST','/api/opportunities/1/discovery',body=value)
        self.assertTrue(json.loads(self.request('POST','/api/opportunities/1/discovery',body=value)[2])['duplicate'])
        self.request('POST','/api/opportunities/1/proposal-draft',body=self.draft_values())
        self.assertTrue(json.loads(self.request('POST','/api/opportunities/1/proposal-draft',body=self.draft_values())[2])['duplicate'])
        bundle=json.loads(self.request(path='/api/opportunities/1')[2])['sales_discovery']
        self.assertEqual(len(bundle['discovery_history']),1);self.assertEqual(len(bundle['draft_history']),1)

    def test_discovery_stale_inputs_and_partial_scope_never_become_current_approved_draft(self):
        self.discovery_ready();value=self.discovery_values();value['discovery']['deliverables']=[]
        self.request('POST','/api/opportunities/1/discovery',body=value)
        self.assertEqual(self.request('POST','/api/opportunities/1/proposal-draft',body=self.draft_values())[0],400)
        value=self.discovery_values();value['expected_revision']=1
        self.request('POST','/api/opportunities/1/discovery',body=value)
        self.assertEqual(self.request('POST','/api/opportunities/1/proposal-draft',body=self.draft_values())[0],409)
        draft_values=self.draft_values();draft_values['expected_discovery_revision']=2
        self.request('POST','/api/opportunities/1/proposal-draft',body=draft_values)
        self.store.review(1,expected_version=2,disposition='CLOSED',owner='Riley',note='Source was closed.')
        draft=json.loads(self.request(path='/api/proposal-drafts/1')[2])['draft']
        self.assertTrue(draft['stale']);self.assertEqual(draft['approval_status'],'NOT_APPROVED')

    def test_discovery_database_error_is_visible_without_false_success(self):
        from engine.price_marketing_discovery import DiscoveryStore
        self.discovery_ready()
        with patch.object(DiscoveryStore,'save',side_effect=sqlite3.OperationalError('Private database detail')):
            status,_,raw=self.request('POST','/api/opportunities/1/discovery',body=self.discovery_values())
        self.assertEqual(status,503);self.assertNotIn(b'Private database detail',raw);self.assertNotIn(b'"saved": true',raw)
        self.assertIsNone(json.loads(self.request(path='/api/opportunities/1')[2])['sales_discovery']['latest_discovery'])

    def readiness_ready(self):
        self.discovery_ready()
        self.request('POST','/api/opportunities/1/discovery',body=self.discovery_values())
        return json.loads(self.request('POST','/api/opportunities/1/proposal-draft',body=self.draft_values())[2])['draft']

    def readiness_values(self,draft):
        commercial={key:'' for key in COMMERCIAL_TEXT};commercial.update({key:None for key in MONEY_FIELDS});commercial['currency']='USD'
        intake={key:'' for key in INTAKE_TEXT};intake.update(allowed_data_categories=[],excluded_data_categories=[])
        return dict(expected_revision=0,expected_opportunity_version=1,expected_enquiry_version=2,proposal_id=draft['id'],
            proposal_sha256=draft['body_sha256'],owner='Riley',readiness=dict(commercial=commercial,intake=intake,unresolved_items=''))

    def test_readiness_http_record_binds_exact_proposal_and_check_keeps_live_gates_closed(self):
        import uuid
        draft=self.readiness_ready();value=self.readiness_values(draft)
        status,_,raw=self.request('POST','/api/opportunities/1/readiness',body=value)
        self.assertEqual(status,200);record=json.loads(raw)['readiness']
        self.assertEqual(record['proposal_sha256'],draft['body_sha256']);self.assertFalse(record['can_start_delivery'])
        self.assertIn('commercial.amount_due_cents',record['missing_fields'])
        check=dict(expected_revision=1,owner='Riley',check_key=str(uuid.uuid4()))
        status,_,raw=self.request('POST','/api/opportunities/1/readiness-check',body=check)
        self.assertEqual(status,200);result=json.loads(raw)
        self.assertFalse(result['delivery_started']);self.assertFalse(result['check']['payment_verified'])
        self.assertEqual(result['check']['result']['evidence_mode'],'NOT_CONNECTED')
        bundle=json.loads(self.request(path='/api/enquiries/1')[2])['sales_readiness']
        self.assertEqual(bundle['latest_check']['id'],result['check']['id']);self.assertFalse(bundle['live_release_enabled'])

    def test_readiness_routes_require_auth_origin_and_reject_live_claim_flags(self):
        draft=self.readiness_ready();value=self.readiness_values(draft)
        self.assertEqual(self.request('POST','/api/opportunities/1/readiness',body=value,auth=False)[0],401)
        self.assertEqual(self.request('POST','/api/opportunities/1/readiness',body=value,headers={'Origin':'https://untrusted.example'})[0],403)
        value['readiness']['commercial']['payment_verified']=True
        self.assertEqual(self.request('POST','/api/opportunities/1/readiness',body=value)[0],400)
        self.assertEqual(self.request('POST','/api/opportunities/1/start-delivery',body={})[0],404)

    def test_readiness_and_check_replay_do_not_create_duplicate_history(self):
        import uuid
        draft=self.readiness_ready();value=self.readiness_values(draft)
        self.request('POST','/api/opportunities/1/readiness',body=value)
        self.assertTrue(json.loads(self.request('POST','/api/opportunities/1/readiness',body=value)[2])['duplicate'])
        check=dict(expected_revision=1,owner='Riley',check_key=str(uuid.uuid4()))
        self.request('POST','/api/opportunities/1/readiness-check',body=check)
        self.assertTrue(json.loads(self.request('POST','/api/opportunities/1/readiness-check',body=check)[2])['duplicate'])
        bundle=json.loads(self.request(path='/api/opportunities/1')[2])['sales_readiness']
        self.assertEqual(len(bundle['history']),1);self.assertEqual(len(bundle['check_history']),1)
        self.assertEqual(self.request('POST','/api/opportunities/1/readiness-check',body={**check,'observer':'LIVE'})[0],400)

    def test_readiness_stale_source_and_wrong_proposal_are_held(self):
        draft=self.readiness_ready();value=self.readiness_values(draft);value['proposal_sha256']='0'*64
        self.assertEqual(self.request('POST','/api/opportunities/1/readiness',body=value)[0],409)
        self.request('POST','/api/opportunities/1/readiness',body=self.readiness_values(draft))
        self.store.review(1,expected_version=2,disposition='CLOSED',owner='Riley',note='Hold this fixture source.')
        record=json.loads(self.request(path='/api/enquiries/1')[2])['sales_readiness']['latest']
        self.assertTrue(record['stale']);self.assertFalse(record['agreement_verified'])
        self.assertEqual(self.request('POST','/api/opportunities/1/readiness',body={**self.readiness_values(draft),'expected_revision':1})[0],409)

    def test_readiness_database_error_never_returns_success_or_delivery_permission(self):
        from engine.price_marketing_readiness import ReadinessStore
        draft=self.readiness_ready()
        with patch.object(ReadinessStore,'save',side_effect=sqlite3.OperationalError('Private database detail')):
            status,_,raw=self.request('POST','/api/opportunities/1/readiness',body=self.readiness_values(draft))
        self.assertEqual(status,503);self.assertNotIn(b'Private database detail',raw);self.assertNotIn(b'"saved": true',raw)
        self.assertIsNone(json.loads(self.request(path='/api/opportunities/1')[2])['sales_readiness']['latest'])

    def project_values(self):
        draft=self.readiness_ready()
        self.assertEqual(self.request('POST','/api/opportunities/1/readiness',body=self.readiness_values(draft))[0],200)
        bundle=json.loads(self.request(path='/api/opportunities/1')[2])['delivery_project'];basis=bundle['basis']
        return dict(expected_revision=0,expected_opportunity_version=1,expected_enquiry_version=2,
            readiness_id=basis['readiness_id'],readiness_sha256=basis['readiness_sha256'],proposal_id=basis['proposal_id'],
            proposal_sha256=basis['proposal_sha256'],owner='Riley',plan=bundle['template'])

    def test_project_http_save_replay_snapshot_and_parent_bundle_keep_delivery_blocked(self):
        value=self.project_values();status,_,raw=self.request('POST','/api/opportunities/1/project',body=value)
        self.assertEqual(status,200);result=json.loads(raw);self.assertFalse(result['delivery_started'])
        row=result['project'];self.assertFalse(row['can_start_delivery']);self.assertFalse(row['client_acceptance_verified'])
        self.assertTrue(json.loads(self.request('POST','/api/opportunities/1/project',body=value)[2])['duplicate'])
        fetched=json.loads(self.request(path='/api/project-revisions/'+str(row['id']))[2])['revision']
        self.assertEqual(fetched['plan'],row['plan']);self.assertEqual(fetched['proposal_sha256'],value['proposal_sha256'])
        bundle=json.loads(self.request(path='/api/enquiries/1')[2])['delivery_project']
        self.assertEqual(bundle['latest']['project_id'],row['project_id']);self.assertEqual(len(bundle['history']),1)

    def test_project_private_routes_require_origin_auth_and_reject_start_flags(self):
        value=self.project_values()
        self.assertEqual(self.request('POST','/api/opportunities/1/project',body=value,auth=False)[0],401)
        self.assertEqual(self.request('POST','/api/opportunities/1/project',body=value,headers={'Origin':None})[0],403)
        self.assertEqual(self.request(path='/api/project-revisions/1',auth=False)[0],401)
        self.assertEqual(self.request('POST','/api/opportunities/1/project',body={**value,'start':True})[0],400)
        value['plan']['payment_verified']=True
        self.assertEqual(self.request('POST','/api/opportunities/1/project',body=value)[0],400)
        self.assertEqual(self.request('POST','/api/opportunities/1/start-delivery',body={})[0],404)
        self.assertEqual(self.request('POST','/api/project-revisions/1/release',body={})[0],404)

    def test_project_stale_context_and_conflicting_revisions_return_409(self):
        value=self.project_values();wrong={**value,'readiness_sha256':'0'*64}
        self.assertEqual(self.request('POST','/api/opportunities/1/project',body=wrong)[0],409)
        self.request('POST','/api/opportunities/1/project',body=value)
        self.assertEqual(self.request('POST','/api/opportunities/1/project',body={**value,'owner':'Other'})[0],409)
        self.store.review(1,expected_version=2,disposition='CLOSED',owner='Riley',note='Fictional hold.')
        row=json.loads(self.request(path='/api/project-revisions/1')[2])['revision']
        self.assertTrue(row['stale']);self.assertFalse(row['can_start_delivery'])
        self.assertEqual(self.request('POST','/api/opportunities/1/project',body={**value,'expected_revision':1})[0],409)

    def test_project_database_outage_has_no_false_save_or_private_error_detail(self):
        from engine.price_marketing_onboarding import OnboardingStore
        value=self.project_values()
        with patch.object(OnboardingStore,'save',side_effect=sqlite3.OperationalError('Private path')):
            status,_,raw=self.request('POST','/api/opportunities/1/project',body=value)
        self.assertEqual(status,503);self.assertNotIn(b'Private path',raw);self.assertNotIn(b'"saved": true',raw)
        self.assertIsNone(json.loads(self.request(path='/api/enquiries/1')[2])['delivery_project']['latest'])

    def test_project_missing_readiness_and_unknown_snapshot_are_visible(self):
        self.discovery_ready()
        bundle=json.loads(self.request(path='/api/opportunities/1')[2])['delivery_project']
        self.assertIsNone(bundle['basis']);self.assertFalse(bundle['live_start_enabled'])
        self.assertEqual(self.request(path='/api/project-revisions/999')[0],404)


if __name__ == "__main__":
    unittest.main()
