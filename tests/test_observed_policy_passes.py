"""Owned loopback protocol acceptance, never real-model QA evidence."""
import hashlib
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from engine.providers import OllamaProvider
from tests import test_ollama_completion_acceptance as http_fixtures
from tests import test_service_offer_qa_requests as packet_fixtures


class ObservedPolicyPassTests(unittest.TestCase):
    def setUp(self):
        self.packet_case = packet_fixtures.ServiceOfferQARequestTests('runTest')
        self.packet_case.setUp(); self.addCleanup(self.packet_case.doCleanups)
        self.http = http_fixtures.OllamaCompletionAcceptanceTests('runTest')
        self.http.setUp(); self.addCleanup(self.http.tearDown)
        self.http.payload['response'] = json.dumps({'outcome':'NO_FINDINGS','findings':[],'unknowns':[]})
        self.root = self.packet_case.root
        self.packet = self.packet_case.target
        self.directory = self.packet_case.base / 'observed'

    def module(self):
        from tools import run_service_offer_qa_pass as runner
        return runner

    def run_pass(self, provider=None):
        from tools.build_service_offer_qa_requests import build_requests
        if not self.packet.exists(): build_requests(self.packet,root=self.root,mode='complete_units')
        return self.module().run_next(self.packet,self.directory,root=self.root,
                                      provider=provider or OllamaProvider())

    def journal(self):
        return json.loads((self.directory / 'SESSION.json').read_text())

    def test_exact_actual_prompt_and_one_call_then_next_request_survive_reload(self):
        first = self.run_pass()
        self.assertEqual(first['status'],'PARTIAL_OBSERVED_PROPOSALS')
        self.assertFalse(first['runtime_qa_eligible']); self.assertFalse(first['semantic_qa_passed'])
        saved = self.journal(); call = saved['calls'][0]
        self.assertEqual(len(self.http.requests),1)
        self.assertEqual(call['execution_prompt_sha256'],hashlib.sha256(self.http.requests[0]['prompt'].encode()).hexdigest())
        self.assertNotEqual(call['execution_prompt_sha256'],call['source_prompt_sha256'])
        self.assertEqual((call['input_tokens'],call['output_tokens']),(37,11))
        self.assertTrue(call['token_usage_observed'])
        self.assertGreater(call['host_elapsed_ns'],0)
        second = self.run_pass()
        self.assertEqual(second['recorded_proposals'],2)
        self.assertEqual(len(self.http.requests),2)
        self.assertEqual(self.journal()['calls'][0],call)
        self.assertEqual([c['request_path'] for c in self.journal()['calls']],['requests/0001.txt','requests/0002.txt'])

    def test_unknown_transport_after_generation_refuses_replay_and_next_call(self):
        provider = OllamaProvider(); original = provider.generate
        def uncertain(*args,**kwargs):
            original(*args,**kwargs)
            raise RuntimeError('untrusted private transport detail')
        provider.generate = uncertain
        report = self.run_pass(provider)
        self.assertEqual(report['status'],'UNCERTAIN')
        self.assertEqual(self.journal()['calls'][0]['status'],'UNCERTAIN')
        with self.assertRaises(RuntimeError): self.run_pass()
        self.assertEqual(len(self.http.requests),1)
        self.assertNotIn('private transport detail',(self.directory/'SESSION.json').read_text())

    def test_context_rejection_is_not_recorded_as_generation_and_not_replayed(self):
        from engine.provider_context import ProviderContextError
        provider = OllamaProvider()
        provider.generate = lambda *a,**k: (_ for _ in ()).throw(ProviderContextError('fixture before HTTP',{}))
        report = self.run_pass(provider)
        self.assertEqual(report['status'],'ADMISSION_BLOCKED')
        self.assertEqual(len(self.http.requests),0)
        self.assertNotIn('input_tokens',self.journal()['calls'][0])
        with self.assertRaises(RuntimeError): self.run_pass()

    def test_rejected_completion_keeps_partial_usage_and_never_advances(self):
        self.http.payload['done_reason']='length';self.http.payload.pop('eval_count')
        report = self.run_pass()
        self.assertEqual(report['status'],'PROVIDER_REJECTED')
        call = self.journal()['calls'][0]
        self.assertFalse(call['token_usage_observed']);self.assertEqual(call['input_tokens'],37)
        self.assertNotIn('proposal',call)
        with self.assertRaises(RuntimeError): self.run_pass()
        self.assertEqual(len(self.http.requests),1)

    def test_pass_or_action_envelope_is_not_a_findings_proposal(self):
        self.http.payload['response']=json.dumps({'outcome':'PASS','findings':[],'unknowns':[],'writes':[]})
        report=self.run_pass()
        self.assertEqual(report['status'],'INVALID_PROPOSAL')
        self.assertFalse(report['owner_approved'])
        self.assertEqual(self.journal()['calls'][0]['input_tokens'],37)
        with self.assertRaises(RuntimeError):self.run_pass()

    def test_source_drift_after_response_keeps_observation_and_blocks_next(self):
        provider=OllamaProvider();original=provider.generate
        def drift(*args,**kwargs):
            result=original(*args,**kwargs)
            path=self.root/'config/service_demand_monitor.json'
            path.write_bytes(path.read_bytes()+b'\n')
            return result
        provider.generate=drift
        report=self.run_pass(provider)
        self.assertEqual(report['status'],'STALE_SOURCE')
        self.assertEqual(self.journal()['calls'][0]['output_tokens'],11)
        with self.assertRaises((RuntimeError,ValueError)):self.run_pass()
        self.assertEqual(len(self.http.requests),1)

    def test_existing_lock_malformed_journal_and_changed_receipt_refuse(self):
        self.run_pass();path=self.directory/'SESSION.json';original=path.read_bytes()
        (self.directory/'LOCK').write_text('uncertain prior owner')
        with self.assertRaises(RuntimeError):self.run_pass()
        (self.directory/'LOCK').unlink()
        path.write_bytes(b'{')
        with self.assertRaises(ValueError):self.run_pass()
        path.write_bytes(original);value=self.journal();value['calls'][0]['execution_prompt_sha256']='0'*64
        path.write_text(json.dumps(value))
        with self.assertRaises(ValueError):self.run_pass()
        self.assertEqual(len(self.http.requests),1)

    def test_nonlocal_endpoint_and_preview_never_issue_http_or_create_state(self):
        runner=self.module();provider=OllamaProvider();provider.url='https://example.com/api/generate'
        from tools.build_service_offer_qa_requests import build_requests
        build_requests(self.packet,root=self.root,mode='complete_units')
        with self.assertRaises(ValueError):runner.run_next(self.packet,self.directory,root=self.root,provider=provider)
        preview=runner.preview(self.packet,root=self.root)
        self.assertEqual(preview['request_count'],42)
        self.assertLessEqual(preview['max_execution_prompt_bytes'],6912)
        self.assertFalse(self.directory.exists());self.assertEqual(len(self.http.requests),0)

    def test_complete_fixture_session_still_requires_semantic_review_and_stops_calling(self):
        report=None
        for _ in range(42):report=self.run_pass()
        self.assertEqual(report['status'],'REQUIRES_FINAL_SEMANTIC_REVIEW')
        self.assertEqual(report['recorded_proposals'],42)
        for key in ['runtime_qa_eligible','semantic_qa_passed','owner_approved']:
            self.assertFalse(report[key])
        self.assertEqual(self.run_pass(),report)
        self.assertEqual(len(self.http.requests),42)

    def test_interrupted_intent_and_oversized_prompt_never_replay_or_call(self):
        provider=OllamaProvider()
        provider.generate=lambda *a,**k: (_ for _ in ()).throw(KeyboardInterrupt())
        with self.assertRaises(KeyboardInterrupt):self.run_pass(provider)
        self.assertEqual(self.journal()['calls'][0]['status'],'IN_FLIGHT')
        with self.assertRaises(RuntimeError):self.run_pass()
        self.assertEqual(len(self.http.requests),0)
        runner=self.module()
        other=self.packet_case.base/'too-large'
        with patch.object(runner,'SUFFIX','x'*7000):
            with self.assertRaises(runner.ProviderContextError):
                runner.run_next(self.packet,other,root=self.root,provider=OllamaProvider())
        self.assertFalse(other.exists())

    def test_directory_sync_precedes_http_and_sync_failure_refuses_execution(self):
        runner=self.module(); events=[];sync=runner._sync_directory
        provider=OllamaProvider();generate=provider.generate
        def synchronized(path):events.append(('sync',Path(path)));sync(path)
        def generated(*args,**kwargs):events.append(('http',None));return generate(*args,**kwargs)
        provider.generate=generated
        with patch.object(runner,'_sync_directory',synchronized):self.run_pass(provider)
        before_http=events[:next(i for i,x in enumerate(events) if x[0]=='http')]
        self.assertEqual(before_http,[('sync',self.directory.parent),('sync',self.directory),('sync',self.directory)])
        other=self.packet_case.base/'sync-refused'
        with patch.object(runner,'_sync_directory',side_effect=OSError('unsupported directory sync')):
            with self.assertRaises(OSError):runner.run_next(self.packet,other,root=self.root,provider=OllamaProvider())
        self.assertEqual(len(self.http.requests),1)

    def test_failed_result_directory_sync_leaves_blocked_intent_after_http(self):
        runner=self.module();sync=runner._sync_directory;calls=[]
        def fault(path):
            calls.append(path)
            if len(calls)==4:raise OSError('result metadata sync failed')
            sync(path)
        with patch.object(runner,'_sync_directory',fault):
            with self.assertRaises(OSError):self.run_pass()
        self.assertEqual(len(self.http.requests),1)
        self.assertEqual(self.journal()['calls'][0]['status'],'IN_FLIGHT')
        with self.assertRaises(RuntimeError):self.run_pass()
        self.assertEqual(len(self.http.requests),1)


if __name__=='__main__':unittest.main()
