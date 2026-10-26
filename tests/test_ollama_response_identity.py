"""Observed response tags must agree with the model checked for eligibility."""
import json
import os
import unittest
from unittest.mock import patch

from engine.providers import OllamaProvider, ProviderResultRejected
from engine.state import StateStore
from tests import test_engine
from tests.ollama_fixture import MODEL_METADATA
from tests.test_provider_context_admission import Response


class OllamaResponseIdentityTests(unittest.TestCase):
    def response(self, **overrides):
        return {'response': '{"summary":"fixture","writes":[]}', 'done': True,
                'done_reason': 'stop', 'prompt_eval_count': 37, 'eval_count': 11, **overrides}

    def generate(self, payload, selected='qwen3:8b'):
        with patch.dict(os.environ, {'OLLAMA_NUM_CTX':'8192'}), patch(
                'engine.providers.urlopen', side_effect=[Response(MODEL_METADATA), Response(payload)]):
            return OllamaProvider().generate('Small identity fixture.', context={'model':selected})

    def test_equal_and_implicit_latest_tags_match_without_claiming_atomic_identity(self):
        for selected, returned in [('qwen3:8b','qwen3:8b'), ('qwen3','qwen3:latest'),
                                   ('ns/model:latest','ns/model'),
                                   ('localhost:5000/ns/model','localhost:5000/ns/model:latest')]:
            with self.subTest(selected=selected, returned=returned):
                result = self.generate(self.response(model=returned), selected)
                identity = result.metadata['model_identity']
                self.assertEqual(identity['status'], 'TAG_MATCH')
                self.assertEqual(identity['requested_model'], selected)
                self.assertEqual(identity['response_model'], returned)
                self.assertIs(identity['tag_match_verified'], True)
                self.assertIs(identity['atomic_model_identity_verified'], False)

    def test_mismatched_and_invalid_response_identity_rejects_with_observed_usage(self):
        for value in ('different:latest', 'Qwen3:8b', 'qwen3:1.7b', None, '', True,
                      3, [], {}, 'qwen3:8b\n', 'x'*257):
            with self.subTest(value=value):
                with self.assertRaises(ProviderResultRejected) as caught:
                    self.generate(self.response(model=value))
                result = caught.exception.observed_result
                self.assertEqual((result.input_tokens, result.output_tokens), (37,11))
                identity = result.metadata['model_identity']
                self.assertIn(identity['status'], ('TAG_MISMATCH','INVALID_RESPONSE_MODEL'))
                self.assertEqual(identity['requested_model'], 'qwen3:8b')
                self.assertIs(identity['tag_match_verified'], False)
                self.assertTrue(result.metadata['context_admission']['model_metadata_checked'])
                self.assertNotEqual(result.metadata['model'], 'qwen3:8b')

    def test_omitted_response_identity_is_explicitly_unverified_compatibility(self):
        result = self.generate(self.response())
        identity = result.metadata['model_identity']
        self.assertEqual(identity['status'], 'RESPONSE_MODEL_MISSING')
        self.assertIsNone(identity['response_model'])
        self.assertIs(identity['tag_match_verified'], False)
        self.assertIs(identity['atomic_model_identity_verified'], False)

    def test_actual_engine_rejects_before_writes_or_qa_and_preserves_usage_after_reload(self):
        for stage in ('intake','qa'):
            with self.subTest(stage=stage):
                case = test_engine.EngineTests('runTest');case.setUp();self.addCleanup(case.tearDown)
                mission = case.engine.create_mission('Identity fixture', 'No live action.',run_mode='manual')
                if stage == 'qa':
                    case.run_manual_to_approval(mission['id'])
                    mission.update(status='PAUSED', next_stage_id='qa', approval={'status':'NOT_REQUESTED'})
                before_tokens = mission['tokens_used'];before_writes=case.store.state['metrics']['tool_writes']
                payload=self.response(model='unexpected:latest', response=json.dumps({
                    'summary':'Must not apply','decision':'PASS','reasons':[], 'instructions':'',
                    'inspected_paths':['output/deliverable.md'],
                    'writes':[{'path': 'intelligence/unexpected.md' if stage=='intake' else 'qa/unexpected.md', 'content':'Must not write'}]}))
                case.engine.provider=OllamaProvider()
                requested=[]
                def request(req, timeout):
                    if req.full_url.endswith('/api/show'):return Response(MODEL_METADATA)
                    requested.append(json.loads(req.data)['model'])
                    return Response(payload)
                # Isolate response identity from oversized dynamic QA snapshots;
                # this is not a claim that the ordinary live QA prompt is eligible.
                with patch.dict(os.environ, {'OLLAMA_NUM_CTX':'8192'}), patch(
                        'engine.providers.urlopen',request), patch.object(
                        case.engine,'_build_prompt',return_value='Small engine identity fixture.'):
                    outcome=case.engine.step(mission['id'])
                self.assertIn('model identity',str(outcome).lower())
                self.assertEqual(mission['status'],'FAILED')
                self.assertEqual(mission['tokens_used'],before_tokens+48)
                self.assertEqual(case.store.state['metrics']['tool_writes'],before_writes)
                self.assertFalse(list(case.workspace.root(mission['id']).rglob('unexpected.md')))
                self.assertNotEqual(mission['approval']['status'],'PENDING')
                self.assertIsNone(mission.get('outbox_file'))
                restored=StateStore(case.store.path,test_engine.default_state)
                saved=next(m for m in restored.state['missions'] if m['id']==mission['id'])
                call=saved['steps'][-1]['provider_calls'][-1]
                self.assertEqual(call['input_tokens']+call['output_tokens'],48)
                self.assertIs(call['provider_returned_normally'],False)
                self.assertEqual(call['model'],'unexpected:latest')
                self.assertEqual(call['model_identity']['status'],'TAG_MISMATCH')
                self.assertEqual(call['model_identity']['requested_model'],requested[0])


if __name__=='__main__':unittest.main()
