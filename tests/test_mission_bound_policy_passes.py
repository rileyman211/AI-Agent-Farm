"""Actual engine dependency binding with owned loopback proposal fixtures."""
import copy
import json
import unittest
from unittest.mock import patch

from engine.mission_review_binding import MissionReviewBinding, MissionReviewCancelled
from engine.providers import OllamaProvider
from tests import test_engine
from tests import test_ollama_completion_acceptance as http_fixtures
from tools.build_service_offer_qa_requests import build_requests, compile_requests, verify_requests
from tools.build_service_offer_review import EXPECTED, PACKET, ROOT
from tools.collect_service_offer_qa_findings import collect_findings, mission_evidence
from tools.run_service_offer_qa_pass import run_next
from tools import run_service_offer_qa_pass as proposal_runner


class MissionBoundPolicyPassTests(unittest.TestCase):
    def setUp(self):
        self.case=test_engine.EngineTests('runTest');self.case.setUp();self.addCleanup(self.case.tearDown)
        self.http=http_fixtures.OllamaCompletionAcceptanceTests('runTest');self.http.setUp();self.addCleanup(self.http.tearDown)
        self.http.payload['response']=json.dumps({'outcome':'NO_FINDINGS','findings':[],'unknowns':[]})
        self.mission=self.create_mission()
        # Transport/grounding fixtures isolate one call with unlimited budgets;
        # finite-budget tests below set their own exact stage/mission limits.
        self.mission.update(stage_token_limit=0, token_budget=0, budget_remaining=None)
        self.case.store.save()
        # Stage isolation: SimulationProvider staged the mission. These tests do
        # not certify ordinary Ollama workflow creation/default-context eligibility.
        self.case.engine.provider=OllamaProvider()
        self.guard=MissionReviewBinding(self.case.engine,self.mission['id'])
        self.packet=self.case.base/'packet';self.state=self.case.base/'observed'
        build_requests(self.packet,root=ROOT,mode='complete_units')

    def create_mission(self):
        original=self.case.engine.provider
        from engine.providers import SimulationProvider
        self.case.engine.provider=SimulationProvider()
        try:
            mission=self.case.engine.create_mission('Existing offer binding fixture','Private brief remains hashed; no real buyer.',
                'service_offer_factory','manual',inputs=[{'name':'buyer_evidence.txt','content':'Current price49; demand unverified.'}])
        finally:self.case.engine.provider=original
        root=self.case.workspace.root(mission['id'])
        (root/'plans/service_offer_plan.md').write_text(
            'PROVENANCE: Fictional test brief; no real client or buyer proof.\n'
            'EVIDENCE STATUS: DEMO_ONLY\n'
            'Fixture plan; preserve source facts.\n')
        for p in EXPECTED:(root/p).write_bytes((ROOT/PACKET/p).read_bytes())
        mission.update(status='PAUSED',next_stage_id='qa',approval={'status':'NOT_REQUESTED'})
        self.case.store.save()
        return mission

    def execute(self,provider=None,guard=None):
        return run_next(self.packet,self.state,root=ROOT,provider=provider or self.case.engine.provider,
                        mission_binding=guard or self.guard)

    def test_invalid_plan_provenance_refuses_proposal_before_http(self):
        root=self.case.workspace.root(self.mission['id'])
        (root/'plans/service_offer_plan.md').write_text(
            'EVIDENCE STATUS: DEMO_ONLY\nNo first-line provenance.\n')
        with self.assertRaisesRegex(ValueError, 'service offer preflight.*provenance'):
            self.execute()
        self.assertEqual(self.http.requests,[])
        self.assertFalse(self.state.exists())
        self.assertEqual(self.mission['approval']['status'],'NOT_REQUESTED')

    def test_unverified_sourced_plan_refuses_proposal_before_http(self):
        root=self.case.workspace.root(self.mission['id'])
        (root/'plans/service_offer_plan.md').write_text(
            'PROVENANCE: Claims to cite current buyer input.\n'
            'EVIDENCE STATUS: SOURCED\n'
            'SOURCE EVIDENCE: input/buyer_evidence.txt\n'
            'SOURCE QUOTE: An exact quote that does not occur in the current input.\n'
            'Fixture plan; preserve source facts.\n')
        with self.assertRaisesRegex(ValueError, 'service offer preflight.*source quote'):
            self.execute()
        self.assertEqual(self.http.requests,[])
        self.assertFalse(self.state.exists())

    def test_demo_plan_cannot_bind_real_client_sample_proposals(self):
        root=self.case.workspace.root(self.mission['id'])
        sample=root/'output/sample_deliverable.md'
        sample.write_text('PROVENANCE: Fictional brief; not a real client.\n'
                          'SAMPLE STATUS: REAL_CLIENT\n# Claimed real delivery\n')
        packet=self.case.base/'real-client-packet'
        with self.assertRaisesRegex(ValueError, 'service offer preflight.*REAL_CLIENT'):
            build_requests(packet,root=ROOT,mode='mission_complete_units',
                           mission_binding=self.guard)
        self.assertEqual(self.http.requests,[])
        self.assertFalse(packet.exists())

    def test_missing_required_output_refuses_proposal_before_http(self):
        (self.case.workspace.root(self.mission['id'])/EXPECTED[0]).unlink()
        with self.assertRaisesRegex(ValueError, 'service offer preflight.*missing required file'):
            self.execute()
        self.assertEqual(self.http.requests,[])
        self.assertFalse(self.state.exists())

    def test_exact_current_mission_is_bound_without_advancing_or_claiming_source_delivery(self):
        before=copy.deepcopy(self.mission)
        result=self.execute();saved=json.loads((self.state/'SESSION.json').read_text())
        binding=saved['snapshot']['mission_binding']
        self.assertEqual(binding['mission_id'],self.mission['id'])
        self.assertIn('input/buyer_evidence.txt',binding['files'])
        self.assertIn('plans/service_offer_plan.md',binding['files'])
        self.assertTrue(set(EXPECTED).issubset(binding['files']))
        self.assertFalse(binding['source_content_delivered']);self.assertFalse(binding['semantic_qa_passed'])
        self.assertNotIn(self.mission['brief'],json.dumps(binding))
        for key in ('status', 'next_stage_id', 'approval', 'steps'):
            self.assertEqual(self.mission[key],before[key])
        self.assertEqual(self.mission['tokens_used'],before['tokens_used']+48)
        self.assertEqual(result['status'],'PARTIAL_OBSERVED_PROPOSALS')
        for key in ['runtime_qa_eligible','semantic_qa_passed','owner_approved']:self.assertFalse(result[key])

    def test_near_exhausted_qa_stage_refuses_next_proposal_before_http(self):
        self.mission['stage_token_limit'] = 11000
        self.case.store.save()
        self.http.payload['prompt_eval_count'] = 8000
        self.http.payload['eval_count'] = 1000
        first = self.execute()
        self.assertEqual(first['status'], 'PARTIAL_OBSERVED_PROPOSALS')
        self.assertEqual(len(self.http.requests), 1)
        self.assertEqual(self.mission['policy_proposal_usage']['input_tokens'], 8000)
        self.assertEqual(self.mission['policy_proposal_usage']['output_tokens'], 1000)

        second = self.execute()
        self.assertEqual(second['status'], 'ADMISSION_BLOCKED')
        self.assertEqual(second['admission_refusal'], 'BUDGET_ADMISSION_BLOCKED')
        self.assertEqual(len(self.http.requests), 1)
        self.assertEqual(self.mission['tokens_used'], 9000)
        calls = json.loads((self.state/'SESSION.json').read_text())['calls']
        self.assertEqual([call['status'] for call in calls], ['RECORDED', 'ADMISSION_BLOCKED'])
        self.assertEqual(calls[1]['admission_refusal'], 'BUDGET_ADMISSION_BLOCKED')
        self.assertNotIn('input_tokens', calls[1])
        self.assertEqual(self.mission['approval']['status'], 'NOT_REQUESTED')
        with self.assertRaises(RuntimeError):
            self.execute()  # No retry of the recorded budget refusal.
        self.assertEqual(len(self.http.requests), 1)

    def test_near_exhausted_mission_budget_refuses_next_proposal_before_http(self):
        self.mission['token_budget'] = 11000
        self.case.store.save()
        self.http.payload['prompt_eval_count'] = 8000
        self.http.payload['eval_count'] = 1000
        self.assertEqual(self.execute()['status'], 'PARTIAL_OBSERVED_PROPOSALS')
        second = self.execute()
        self.assertEqual(second['status'], 'ADMISSION_BLOCKED')
        self.assertEqual(second['admission_refusal'], 'BUDGET_ADMISSION_BLOCKED')
        self.assertEqual(len(self.http.requests), 1)
        self.assertEqual(self.mission['tokens_used'], 9000)
        self.assertEqual(self.mission['approval']['status'], 'NOT_REQUESTED')

    def test_mission_packet_uses_changed_output_and_complete_current_dependencies(self):
        root=self.case.workspace.root(self.mission['id'])
        path=root/EXPECTED[0];path.write_bytes(path.read_bytes()+b'\nCurrent mission revision only.\n')
        packet=self.case.base/'mission-packet';state=self.case.base/'mission-observed'
        report=build_requests(packet,root=ROOT,mode='mission_complete_units',mission_binding=self.guard)
        self.assertEqual(report['request_count'],49)
        self.assertLessEqual(report['max_prompt_utf8_bytes'],report['input_allowance_utf8_bytes'])
        self.assertEqual((packet/'mission_files'/EXPECTED[0]).read_bytes(),path.read_bytes())
        self.assertEqual((packet/'mission_files/input/buyer_evidence.txt').read_bytes(),
                         (root/'input/buyer_evidence.txt').read_bytes())
        self.assertEqual((packet/'mission_files/plans/service_offer_plan.md').read_bytes(),
                         (root/'plans/service_offer_plan.md').read_bytes())
        self.assertEqual((packet/'mission_brief.txt').read_text(),self.mission['brief'])
        manifest=json.loads((packet/'QA_REQUEST_MANIFEST.json').read_text())
        self.assertEqual(manifest['binding']['mission_materials']['mission_id'],self.mission['id'])
        self.assertFalse(manifest['semantic_qa_passed'])
        result=run_next(packet,state,root=ROOT,provider=self.case.engine.provider,
                        mission_binding=self.guard,request_mode='mission_complete_units')
        self.assertEqual(result['status'],'PARTIAL_OBSERVED_PROPOSALS')
        self.assertIn('Current mission revision only.',self.http.requests[0]['prompt'])
        self.assertIn(self.mission['brief'],self.http.requests[0]['prompt'])
        self.assertFalse(json.loads((state/'SESSION.json').read_text())['snapshot']['mission_binding']['source_content_delivered'])
        self.assertEqual(self.mission['approval']['status'],'NOT_REQUESTED')

    def test_11k_mission_packet_refuses_whole_review_before_any_http(self):
        self.mission['stage_token_limit'] = 11000
        self.case.store.save()
        packet = self.case.base / 'finite-packet'
        state = self.case.base / 'finite-observed'
        build_requests(packet, root=ROOT, mode='mission_complete_units',
                       mission_binding=self.guard)
        result = run_next(packet, state, root=ROOT, provider=self.case.engine.provider,
                          mission_binding=self.guard, request_mode='mission_complete_units')
        self.assertEqual(result['status'], 'INCOMPLETE_BUDGET')
        self.assertGreater(result['conservative_pending_floor_units'], 11000)
        self.assertEqual(result['stage_tokens_remaining'], 11000)
        self.assertEqual(self.http.requests, [])
        self.assertFalse((state / 'SESSION.json').exists())
        self.assertFalse((state / 'LOCK').exists())
        self.assertFalse((self.case.store.path.parent / 'proposal_execution.lock').exists())
        self.assertNotIn('policy_proposal_execution', self.mission)
        self.assertEqual(self.mission['tokens_used'], 0)
        self.assertEqual(self.mission['approval']['status'], 'NOT_REQUESTED')

    def test_11k_mission_budget_refuses_whole_review_before_any_http(self):
        self.mission['token_budget'] = 11000
        self.case.store.save()
        packet = self.case.base / 'mission-budget-packet'
        state = self.case.base / 'mission-budget-observed'
        build_requests(packet, root=ROOT, mode='mission_complete_units',
                       mission_binding=self.guard)
        result = run_next(packet, state, root=ROOT, provider=self.case.engine.provider,
                          mission_binding=self.guard, request_mode='mission_complete_units')
        self.assertEqual(result['status'], 'INCOMPLETE_BUDGET')
        self.assertGreater(result['conservative_pending_floor_units'], 11000)
        self.assertEqual(result['mission_tokens_remaining'], 11000)
        self.assertEqual(self.http.requests, [])
        self.assertFalse((state / 'SESSION.json').exists())
        self.assertEqual(self.mission['tokens_used'], 0)

    def test_mission_source_pass_contains_complete_current_brief_and_sources(self):
        root=self.case.workspace.root(self.mission['id'])
        packet=self.case.base/'source-packet';state=self.case.base/'source-observed'
        build_requests(packet,root=ROOT,mode='mission_complete_units',mission_binding=self.guard)
        manifest=json.loads((packet/'QA_REQUEST_MANIFEST.json').read_text())
        self.assertEqual(len(manifest['requests']),49)
        self.assertEqual([row['output_path'] for row in manifest['requests'][:7]],list(EXPECTED))
        self.assertTrue(manifest['mechanical_source_output_pair_coverage'])
        source_row=manifest['requests'][0]
        self.assertEqual(source_row['request_kind'],'source_review')
        prompt=(packet/source_row['path']).read_text()
        self.assertIn(self.mission['brief'],prompt)
        self.assertIn((root/'input/buyer_evidence.txt').read_text(),prompt)
        self.assertIn((root/'plans/service_offer_plan.md').read_text(),prompt)
        self.assertIn((root/EXPECTED[0]).read_text(),prompt)
        self.assertNotIn('BEGIN COMPLETE POLICY UNIT',prompt)
        self.assertLessEqual(source_row['admission']['prompt_utf8_bytes'],
                             manifest['binding']['budget']['max_prompt_utf8_bytes'])
        result=run_next(packet,state,root=ROOT,provider=self.case.engine.provider,
                        mission_binding=self.guard,request_mode='mission_complete_units')
        self.assertEqual(result['status'],'PARTIAL_OBSERVED_PROPOSALS')
        self.assertIn((root/'input/buyer_evidence.txt').read_text(),self.http.requests[0]['prompt'])
        self.assertIn(self.mission['brief'],self.http.requests[0]['prompt'])
        self.assertEqual(self.mission['approval']['status'],'NOT_REQUESTED')

    def test_mission_findings_compile_current_file_corrections_and_missing_peers(self):
        packet=self.case.base/'findings-packet';responses=self.case.base/'findings-responses'
        build_requests(packet,root=ROOT,mode='mission_complete_units',mission_binding=self.guard)
        responses.mkdir()
        manifest=json.loads((packet/'QA_REQUEST_MANIFEST.json').read_text())
        rows=manifest['requests']
        def respond(row, *, findings=(), unknowns=()):
            value={'version':1,'request_path':row['path'],
                   'binding_sha256':manifest['binding_sha256'],
                   'prompt_sha256':row['prompt_sha256'],
                   'outcome':'FINDINGS' if findings else 'UNKNOWN' if unknowns else 'NO_FINDINGS',
                   'findings':list(findings),'unknowns':list(unknowns)}
            (responses/(row['path'].split('/')[-1].replace('.txt','.json'))).write_text(json.dumps(value))
        quote=(packet/'mission_files'/rows[0]['output_path']).read_text()[:40]
        respond(rows[0],findings=[{'evidence_path':rows[0]['output_path'],
                                  'evidence_quote':quote,
                                  'text':'Correct the first output against the current buyer evidence.'}])
        respond(rows[7],unknowns=['The policy exception needs a cross-pass check.'])
        report=collect_findings(packet,responses,root=ROOT,mode='mission_complete_units',
                                mission_binding=self.guard)
        first=report['mission_review_coverage'][0]
        self.assertEqual(report['status'],'INCOMPLETE_PROPOSALS')
        self.assertEqual(report['mission_corrections'],[])
        self.assertEqual(len(report['mission_review_coverage']),7)
        self.assertEqual([row['output_path'] for row in report['mission_review_coverage']],list(EXPECTED))
        self.assertEqual(len(report['mission_files']),9)
        self.assertEqual(first['output_path'],EXPECTED[0])
        self.assertEqual(first['output_sha256'],manifest['binding']['mission_materials']['files'][EXPECTED[0]]['sha256'])
        self.assertEqual(first['source_request_path'],rows[0]['path'])
        self.assertEqual(len(first['missing_policy_request_paths']),5)
        self.assertEqual(first['findings'][0]['text'],'Correct the first output against the current buyer evidence.')
        self.assertEqual(first['findings'][0]['evidence_quote'],quote)
        self.assertEqual(first['unknowns'][0]['text'],'The policy exception needs a cross-pass check.')
        self.assertFalse(report['semantic_qa_passed']);self.assertFalse(report['owner_approved'])
        self.assertEqual(self.mission['approval']['status'],'NOT_REQUESTED')
        self.assertEqual(len(self.http.requests),0)
        for row in rows[1:]:
            if not (responses/(row['path'].split('/')[-1].replace('.txt','.json'))).exists():
                respond(row)
        complete=collect_findings(packet,responses,root=ROOT,mode='mission_complete_units',
                                  mission_binding=self.guard)
        self.assertEqual(complete['status'],'INCOMPLETE_PROPOSALS')
        self.assertEqual(complete['missing_response_files'],[])
        self.assertEqual(complete['mission_corrections'],[])
        self.assertTrue(all(not r['missing_peer_request_paths'] for r in complete['mission_review_coverage']))
        respond(rows[7])
        actionable=collect_findings(packet,responses,root=ROOT,mode='mission_complete_units',
                                    mission_binding=self.guard)
        self.assertEqual(actionable['status'],'REVISION_PROPOSED')
        self.assertTrue(actionable['corrections_ready'])
        self.assertEqual(actionable['mission_corrections'][0]['findings'][0]['evidence_quote'],quote)
        respond(rows[0])
        clear=collect_findings(packet,responses,root=ROOT,mode='mission_complete_units',
                               mission_binding=self.guard)
        self.assertEqual(clear['status'],'REQUIRES_FINAL_SEMANTIC_REVIEW')
        self.assertEqual(clear['mission_corrections'],[])
        self.assertFalse(clear['runtime_qa_eligible'])
        (responses/'0001.json').unlink()
        missing_source=collect_findings(packet,responses,root=ROOT,mode='mission_complete_units',
                                        mission_binding=self.guard)
        self.assertEqual(missing_source['status'],'INCOMPLETE_PROPOSALS')
        self.assertEqual(missing_source['mission_corrections'],[])
        self.assertEqual(missing_source['mission_review_coverage'][0]['missing_source_request_path'],rows[0]['path'])
        self.assertEqual(missing_source['mission_review_coverage'][0]['missing_peer_request_paths'],[rows[0]['path']])
        (self.case.workspace.root(self.mission['id'])/'input/buyer_evidence.txt').write_text('Changed source')
        with self.assertRaises(ValueError):
            collect_findings(packet,responses,root=ROOT,mode='mission_complete_units',
                             mission_binding=self.guard)

    def test_mission_finding_must_quote_its_named_current_file(self):
        packet=self.case.base/'quote-packet';responses=self.case.base/'quote-responses'
        build_requests(packet,root=ROOT,mode='mission_complete_units',mission_binding=self.guard)
        responses.mkdir()
        manifest=json.loads((packet/'QA_REQUEST_MANIFEST.json').read_text())
        row=manifest['requests'][0]
        neighbor=manifest['requests'][1]['output_path']
        quote=(packet/'mission_files'/neighbor).read_text()[:40]
        value={'version':1,'request_path':row['path'],
               'binding_sha256':manifest['binding_sha256'],
               'prompt_sha256':row['prompt_sha256'],'outcome':'FINDINGS',
               'findings':['Revise this claim; fabricated quote: '+quote],
               'unknowns':[]}
        response=responses/'0001.json'
        response.write_text(json.dumps(value))
        with self.assertRaises(ValueError):
            collect_findings(packet,responses,root=ROOT,mode='mission_complete_units',
                             mission_binding=self.guard)
        for evidence_path,evidence_quote in ((row['output_path'],quote),
                                             (neighbor,quote),
                                             (row['output_path'],'Entirely fabricated quote')):
            value['findings']=[{'evidence_path':evidence_path,
                                'evidence_quote':evidence_quote,
                                'text':'Revise this claim.'}]
            response.write_text(json.dumps(value))
            with self.assertRaises(ValueError):
                collect_findings(packet,responses,root=ROOT,mode='mission_complete_units',
                                 mission_binding=self.guard)
        source='input/buyer_evidence.txt'
        source_quote=(packet/'mission_files'/source).read_text()[:20]
        value['findings']=[{'evidence_path':source,'evidence_quote':source_quote,
                            'text':'Check the buyer evidence claim.'}]
        response.write_text(json.dumps(value))
        grounded=collect_findings(packet,responses,root=ROOT,mode='mission_complete_units',
                                  mission_binding=self.guard)
        self.assertEqual(grounded['mission_review_coverage'][0]['findings'][0]['evidence_path'],source)
        self.assertEqual(grounded['status'],'INCOMPLETE_PROPOSALS')
        self.assertEqual(grounded['mission_corrections'],[])
        self.assertFalse(grounded['semantic_qa_passed'])
        policy_row=manifest['requests'][7]
        policy_body=(packet/policy_row['path']).read_text().split(
            'BEGIN COMPLETE POLICY UNIT\n',1)[1].split('\nEND COMPLETE POLICY UNIT\n',1)[0]
        policy_quote=policy_body[:40]
        policy_value={**value,'request_path':policy_row['path'],
                      'prompt_sha256':policy_row['prompt_sha256'],
                      'findings':[{'evidence_path':policy_row['source_path'],
                                   'evidence_quote':policy_quote,
                                   'text':'Check this complete policy unit.'}]}
        (responses/'0008.json').write_text(json.dumps(policy_value))
        grounded=collect_findings(packet,responses,root=ROOT,mode='mission_complete_units',
                                  mission_binding=self.guard)
        self.assertEqual(grounded['mission_review_coverage'][0]['findings'][1]['evidence_quote'],policy_quote)

    def test_mission_unvalidated_price_quote_cannot_support_live_price_allegation(self):
        note='output/pricing_test_note.md'
        current=self.case.workspace.root(self.mission['id'])/note
        current.write_text('PROVENANCE: Internal fictional price test; no live listing.\n'
                           'The $49 test price is unvalidated.\n')
        packet=self.case.base/'price-packet';responses=self.case.base/'price-responses'
        build_requests(packet,root=ROOT,mode='mission_complete_units',mission_binding=self.guard)
        responses.mkdir()
        manifest=json.loads((packet/'QA_REQUEST_MANIFEST.json').read_text())
        row=next(row for row in manifest['requests']
                 if row['output_path']==note and row.get('request_kind')=='source_review')
        response=responses/(row['path'].split('/')[-1].replace('.txt','.json'))
        value={'version':1,'request_path':row['path'],
               'binding_sha256':manifest['binding_sha256'],
               'prompt_sha256':row['prompt_sha256'],'outcome':'FINDINGS',
               'findings':[{'evidence_path':note,
                            'evidence_quote':'The $49 test price is unvalidated.',
                            'text':'Claims the $49 test price is already live.'}],
               'unknowns':['No observed checkout evidence.']}
        response.write_text(json.dumps(value))
        with self.assertRaisesRegex(ValueError,'live-price allegation lacks supporting quotation'):
            collect_findings(packet,responses,root=ROOT,mode='mission_complete_units',
                             mission_binding=self.guard)
        value.update(outcome='UNKNOWN',findings=[])
        response.write_text(json.dumps(value))
        unresolved=collect_findings(packet,responses,root=ROOT,mode='mission_complete_units',
                                    mission_binding=self.guard)
        self.assertEqual(unresolved['status'],'INCOMPLETE_PROPOSALS')
        self.assertEqual(unresolved['mission_corrections'],[])
        price_correction=next(item for item in unresolved['mission_review_coverage']
                              if item['output_path']==note)
        self.assertEqual(price_correction['findings'],[])
        self.assertEqual(price_correction['unknowns'][0]['text'],'No observed checkout evidence.')
        self.assertFalse(unresolved['semantic_qa_passed'])
        proposal=json.dumps({'outcome':'FINDINGS',
            'findings':[{'evidence_path':note,
                         'evidence_quote':'The $49 test price is unvalidated.',
                         'text':'Claims the $49 test price is already live.'}],
            'unknowns':[]})
        # The runner's first request is for a different output, so validate the
        # same response against its exact row without making a provider call.
        with self.assertRaisesRegex(ValueError,'live-price allegation lacks supporting quotation'):
            proposal_runner._proposal(proposal,
                                      evidence=mission_evidence(packet,row))
        current.write_text('PROVENANCE: Internal fictional price test; no checkout evidence.\n'
                           'The unvalidated $49 test price is already live.\n')
        live_packet=self.case.base/'explicit-live-packet'
        live_responses=self.case.base/'explicit-live-responses'
        build_requests(live_packet,root=ROOT,mode='mission_complete_units',mission_binding=self.guard)
        live_responses.mkdir()
        live_manifest=json.loads((live_packet/'QA_REQUEST_MANIFEST.json').read_text())
        live_row=next(row for row in live_manifest['requests']
                      if row['output_path']==note and row.get('request_kind')=='source_review')
        value.update(binding_sha256=live_manifest['binding_sha256'],
                     request_path=live_row['path'],prompt_sha256=live_row['prompt_sha256'],
                     outcome='FINDINGS',unknowns=[],findings=[{
                         'evidence_path':note,
                         'evidence_quote':'The unvalidated $49 test price is already live.',
                         'text':'Claims the $49 test price is already live.'}])
        (live_responses/(live_row['path'].split('/')[-1].replace('.txt','.json'))).write_text(json.dumps(value))
        live=collect_findings(live_packet,live_responses,root=ROOT,
                              mode='mission_complete_units',mission_binding=self.guard)
        self.assertEqual(live['status'],'INCOMPLETE_PROPOSALS')
        self.assertEqual(live['mission_corrections'],[])
        live_price=next(item for item in live['mission_review_coverage']
                        if item['output_path']==note)
        self.assertEqual(live_price['findings'][0]['evidence_quote'],
                         'The unvalidated $49 test price is already live.')
        self.assertFalse(live['semantic_qa_passed'])

    def test_recorded_mission_proposal_joins_current_corrections_and_engine_usage(self):
        packet=self.case.base/'recorded-packet';state=self.case.base/'recorded-state'
        build_requests(packet,root=ROOT,mode='mission_complete_units',mission_binding=self.guard)
        quote=(packet/'mission_files'/EXPECTED[0]).read_text()[:40]
        self.http.payload['response']=json.dumps({'outcome':'FINDINGS',
            'findings':[{'evidence_path':EXPECTED[0],'evidence_quote':quote,
                         'text':'Check the sample statement against buyer evidence.'}],
            'unknowns':[]})
        run_next(packet,state,root=ROOT,provider=self.case.engine.provider,
                 mission_binding=self.guard,request_mode='mission_complete_units')
        report=proposal_runner.collect_recorded_mission_findings(
            packet,state,root=ROOT,provider=self.case.engine.provider,mission_binding=self.guard)
        self.assertEqual(report['host_recorded_calls'],1)
        self.assertEqual(report['expected_responses'],49)
        self.assertEqual(report['collected_responses'],1)
        self.assertEqual(report['reported_input_tokens'],37)
        self.assertEqual(report['reported_output_tokens'],11)
        self.assertTrue(report['engine_usage_ledger_matched'])
        self.assertTrue(report['all_usage_reported'])
        self.assertEqual(report['mission_corrections'],[])
        self.assertEqual(report['mission_review_coverage'][0]['missing_source_request_path'],None)
        self.assertEqual(len(report['mission_review_coverage'][0]['missing_policy_request_paths']),6)
        self.assertEqual(report['status'],'INCOMPLETE_PROPOSALS')
        self.assertEqual(report['mission_review_coverage'][0]['findings'][0]['evidence_quote'],quote)
        self.assertFalse(report['semantic_qa_passed']);self.assertFalse(report['owner_approved'])
        self.assertEqual(self.mission['approval']['status'],'NOT_REQUESTED')
        self.assertEqual(len(self.http.requests),1)
        journal_path=state/'SESSION.json';original_journal=journal_path.read_bytes()
        journal=json.loads(original_journal)
        journal['calls'][0]['input_tokens']+=1
        journal_path.write_text(json.dumps(journal))
        with self.assertRaises(ValueError):
            proposal_runner.collect_recorded_mission_findings(
                packet,state,root=ROOT,provider=self.case.engine.provider,mission_binding=self.guard)
        journal_path.write_bytes(original_journal)
        output=self.case.workspace.root(self.mission['id'])/EXPECTED[0]
        output.write_bytes(output.read_bytes()+b' changed after recorded call')
        with self.assertRaises(ValueError):
            proposal_runner.collect_recorded_mission_findings(
                packet,state,root=ROOT,provider=self.case.engine.provider,mission_binding=self.guard)
        self.assertEqual(len(self.http.requests),1)

    def test_recorded_mission_rejects_ungrounded_finding_without_correction(self):
        packet=self.case.base/'bad-quote-packet';state=self.case.base/'bad-quote-state'
        build_requests(packet,root=ROOT,mode='mission_complete_units',mission_binding=self.guard)
        self.http.payload['response']=json.dumps({'outcome':'FINDINGS',
                                                   'findings':['Unquoted correction'],
                                                   'unknowns':[]})
        result=run_next(packet,state,root=ROOT,provider=self.case.engine.provider,
                        mission_binding=self.guard,request_mode='mission_complete_units')
        self.assertEqual(result['status'],'INVALID_PROPOSAL')
        with self.assertRaises(ValueError):
            proposal_runner.collect_recorded_mission_findings(
                packet,state,root=ROOT,provider=self.case.engine.provider,
                mission_binding=self.guard)
        self.assertEqual(len(self.http.requests),1)
        self.assertEqual(self.mission['approval']['status'],'NOT_REQUESTED')

    def test_uncertain_mission_proposal_cannot_be_collected_or_replayed(self):
        packet=self.case.base/'uncertain-packet';state=self.case.base/'uncertain-state'
        build_requests(packet,root=ROOT,mode='mission_complete_units',mission_binding=self.guard)
        provider=self.case.engine.provider;original=provider.generate
        def uncertain(*args,**kwargs):
            original(*args,**kwargs)
            raise RuntimeError('fixture transport uncertainty')
        provider.generate=uncertain
        self.assertEqual(run_next(packet,state,root=ROOT,provider=provider,
                         mission_binding=self.guard,request_mode='mission_complete_units')['status'],'UNCERTAIN')
        with self.assertRaises((RuntimeError,ValueError)):
            proposal_runner.collect_recorded_mission_findings(
                packet,state,root=ROOT,provider=provider,mission_binding=self.guard)
        self.assertEqual(len(self.http.requests),1)
        self.assertEqual(self.mission['approval']['status'],'NOT_REQUESTED')

    def test_recorded_proposal_with_unreported_usage_keeps_reconciliation_hold(self):
        packet=self.case.base/'unreported-packet';state=self.case.base/'unreported-state'
        build_requests(packet,root=ROOT,mode='mission_complete_units',mission_binding=self.guard)
        self.http.payload.pop('prompt_eval_count')
        run_next(packet,state,root=ROOT,provider=self.case.engine.provider,
                 mission_binding=self.guard,request_mode='mission_complete_units')
        report=proposal_runner.collect_recorded_mission_findings(
            packet,state,root=ROOT,provider=self.case.engine.provider,mission_binding=self.guard)
        self.assertEqual(report['host_recorded_calls'],1)
        self.assertFalse(report['all_usage_reported'])
        self.assertTrue(report['usage_reconciliation_required'])
        self.assertEqual(report['status'],'USAGE_RECONCILIATION_REQUIRED')
        self.assertEqual(report['collection_status'],'INCOMPLETE_PROPOSALS')
        self.assertFalse(report['runtime_qa_eligible'])
        self.assertTrue(self.mission['token_usage_unreported'])
        self.assertEqual(self.mission['approval']['status'],'NOT_REQUESTED')

    def test_oversized_mission_source_refuses_without_packet_or_provider(self):
        root=self.case.workspace.root(self.mission['id'])
        (root/'input/buyer_evidence.txt').write_text('X'*7000)
        packet=self.case.base/'oversized-source'
        with self.assertRaises(RuntimeError):
            build_requests(packet,root=ROOT,mode='mission_complete_units',mission_binding=self.guard)
        self.assertFalse(packet.exists());self.assertEqual(len(self.http.requests),0)

    def test_mission_packet_drift_refuses_before_provider_or_session(self):
        packet=self.case.base/'mission-packet';state=self.case.base/'mission-observed'
        build_requests(packet,root=ROOT,mode='mission_complete_units',mission_binding=self.guard)
        path=self.case.workspace.root(self.mission['id'])/'input/buyer_evidence.txt'
        path.write_bytes(path.read_bytes()+b' changed')
        with self.assertRaises(ValueError):
            verify_requests(packet,root=ROOT,mode='mission_complete_units',mission_binding=self.guard)
        with self.assertRaises(ValueError):
            run_next(packet,state,root=ROOT,provider=self.case.engine.provider,
                     mission_binding=self.guard,request_mode='mission_complete_units')
        self.assertEqual(len(self.http.requests),0);self.assertFalse(state.exists())

    def test_mission_packet_copy_brief_and_new_source_drift_refuse(self):
        packet=self.case.base/'mission-packet';state=self.case.base/'mission-observed'
        build_requests(packet,root=ROOT,mode='mission_complete_units',mission_binding=self.guard)
        copy=packet/'mission_files/input/buyer_evidence.txt';copy.write_bytes(copy.read_bytes()+b' altered')
        with self.assertRaises(ValueError):
            run_next(packet,state,root=ROOT,provider=self.case.engine.provider,
                     mission_binding=self.guard,request_mode='mission_complete_units')
        copy.write_bytes((self.case.workspace.root(self.mission['id'])/'input/buyer_evidence.txt').read_bytes())
        self.mission['brief']='Revised private requirements.'
        with self.assertRaises(ValueError):
            run_next(packet,state,root=ROOT,provider=self.case.engine.provider,
                     mission_binding=self.guard,request_mode='mission_complete_units')
        self.mission['brief']='Private brief remains hashed; no real buyer.'
        (self.case.workspace.root(self.mission['id'])/'input/new_source.txt').write_text('New evidence')
        with self.assertRaises(ValueError):
            run_next(packet,state,root=ROOT,provider=self.case.engine.provider,
                     mission_binding=self.guard,request_mode='mission_complete_units')
        self.assertFalse(state.exists());self.assertEqual(len(self.http.requests),0)

    def test_added_customer_output_refuses_packet_and_existing_packet_reuse(self):
        packet=self.case.base/'seven-output-packet';state=self.case.base/'extra-output-state'
        build_requests(packet,root=ROOT,mode='mission_complete_units',mission_binding=self.guard)
        extra=self.case.workspace.root(self.mission['id'])/'output/extra_customer_note.md'
        extra.write_text('Additional customer-facing output requiring WATCHDOG inspection.')
        with self.assertRaisesRegex(ValueError,'additional current QA output'):
            verify_requests(packet,root=ROOT,mode='mission_complete_units',mission_binding=self.guard)
        with self.assertRaisesRegex(ValueError,'additional current QA output'):
            run_next(packet,state,root=ROOT,provider=self.case.engine.provider,
                     mission_binding=self.guard,request_mode='mission_complete_units')
        self.assertFalse(state.exists());self.assertEqual(len(self.http.requests),0)
        with self.assertRaisesRegex(ValueError,'additional current QA output'):
            build_requests(self.case.base/'new-extra-output-packet',root=ROOT,
                           mode='mission_complete_units',mission_binding=self.guard)
        self.assertFalse((self.case.base/'new-extra-output-packet').exists())

    def test_mission_packet_source_edit_during_call_keeps_usage_below_qa(self):
        packet=self.case.base/'mission-packet';state=self.case.base/'mission-observed'
        build_requests(packet,root=ROOT,mode='mission_complete_units',mission_binding=self.guard)
        provider=self.case.engine.provider;original=provider.generate
        def drift(*args,**kwargs):
            result=original(*args,**kwargs)
            (self.case.workspace.root(self.mission['id'])/'plans/service_offer_plan.md').write_text('Changed plan')
            return result
        provider.generate=drift
        report=run_next(packet,state,root=ROOT,provider=provider,
                        mission_binding=self.guard,request_mode='mission_complete_units')
        call=json.loads((state/'SESSION.json').read_text())['calls'][0]
        self.assertEqual(report['status'],'STALE_SOURCE')
        self.assertEqual(call['input_tokens'],37);self.assertEqual(call['output_tokens'],11)
        self.assertNotIn('proposal',call);self.assertEqual(self.mission['approval']['status'],'NOT_REQUESTED')

    def test_mission_packet_requires_exact_host_binding(self):
        with self.assertRaises(ValueError):
            build_requests(self.case.base/'unbound',root=ROOT,mode='mission_complete_units')
        self.assertFalse((self.case.base/'unbound').exists())

    def test_output_mismatch_or_missing_input_plan_refuses_before_http_or_session_creation(self):
        root=self.case.workspace.root(self.mission['id'])
        for p in [EXPECTED[0],'input/buyer_evidence.txt','plans/service_offer_plan.md']:
            with self.subTest(path=p):
                path=root/p;original=path.read_bytes()
                if p.startswith('output/'):path.write_bytes(original+b' changed')
                else:path.unlink()
                try:
                    with self.assertRaises((ValueError,RuntimeError)):self.execute()
                    self.assertFalse(self.state.exists());self.assertEqual(len(self.http.requests),0)
                finally:path.write_bytes(original)

    def test_mission_facts_source_bytes_and_new_source_invalidate_saved_binding(self):
        self.execute();root=self.case.workspace.root(self.mission['id'])
        for field,value in [('brief','Changed requirements'),('revision_count',3),('qa_feedback','New correction')]:
            original=self.mission.get(field);self.mission[field]=value
            try:
                with self.assertRaises(ValueError):self.execute()
            finally:self.mission[field]=original
        source=root/'input/buyer_evidence.txt';old=source.read_bytes();source.write_bytes(old+b' changed')
        with self.assertRaises(ValueError):self.execute()
        source.write_bytes(old);extra=root/'input/new_source.txt';extra.write_text('New supplied evidence.')
        with self.assertRaises(ValueError):self.execute()
        self.assertEqual(len(self.http.requests),1)

    def test_other_mission_cannot_reuse_proposals_with_identical_output_bytes(self):
        self.execute();other=self.create_mission();guard=MissionReviewBinding(self.case.engine,other['id'])
        with self.assertRaises(ValueError):self.execute(guard=guard)
        self.assertEqual(len(self.http.requests),1)

    def test_cancellation_during_call_keeps_usage_and_blocks_proposal_and_replay(self):
        provider=self.case.engine.provider;original=provider.generate
        def cancel(*args,**kwargs):
            result=original(*args,**kwargs);self.case.engine.cancel(self.mission['id']);return result
        provider.generate=cancel
        report=self.execute();call=json.loads((self.state/'SESSION.json').read_text())['calls'][0]
        self.assertEqual(report['status'],'CANCELLED');self.assertEqual(call['input_tokens'],37)
        self.assertNotIn('proposal',call);self.assertEqual(self.mission['status'],'CANCELLED')
        with self.assertRaises(MissionReviewCancelled):self.execute()
        self.assertEqual(len(self.http.requests),1)

    def test_source_edit_during_call_keeps_observation_below_qa(self):
        provider=self.case.engine.provider;original=provider.generate
        def drift(*args,**kwargs):
            result=original(*args,**kwargs)
            (self.case.workspace.root(self.mission['id'])/'plans/service_offer_plan.md').write_text('Changed plan')
            return result
        provider.generate=drift
        report=self.execute();call=json.loads((self.state/'SESSION.json').read_text())['calls'][0]
        self.assertEqual(report['status'],'STALE_SOURCE');self.assertEqual(call['output_tokens'],11)
        self.assertNotIn('proposal',call);self.assertEqual(self.mission['approval']['status'],'NOT_REQUESTED')

    def test_pinned_policy_active_work_and_different_provider_refuse(self):
        policy=next(row['path'] for row in self.mission['input_files'] if row['path'].startswith('input/_ultron_policy/'))
        path=self.case.workspace.root(self.mission['id'])/policy;old=path.read_bytes();path.write_bytes(old+b'\n')
        with self.assertRaises(RuntimeError):self.execute()
        path.write_bytes(old);self.mission['step_in_progress']=True
        with self.assertRaises(RuntimeError):self.execute()
        self.mission['step_in_progress']=False
        with self.assertRaises(ValueError):self.execute(provider=OllamaProvider())
        self.assertEqual(len(self.http.requests),0)

    def test_cancellation_after_intent_prevents_provider_http_and_invented_usage(self):
        from tools import run_service_offer_qa_pass as runner
        original=runner._save;calls=[]
        def save(directory,session):
            original(directory,session);calls.append(1)
            if len(calls)==1:self.case.engine.cancel(self.mission['id'])
        with patch.object(runner,'_save',save):report=self.execute()
        self.assertEqual(report['status'],'CANCELLED');self.assertEqual(len(self.http.requests),0)
        call=json.loads((self.state/'SESSION.json').read_text())['calls'][0]
        self.assertNotIn('input_tokens',call);self.assertNotIn('response_sha256',call)

    def authority_copy(self):
        path=self.case.base/'authority.json'
        path.write_bytes(self.case.permissions.path.read_bytes())
        self.case.permissions.path=path
        self.assertTrue(self.case.permissions.source_is_current())
        return path

    def revoke_model(self,path):
        data=json.loads(path.read_text())
        next(a for a in data['agents'] if a['id']=='watchdog')['deny'].append('model')
        path.write_text(json.dumps(data))

    def test_authority_source_change_blocks_before_state_or_provider(self):
        path=self.authority_copy();self.revoke_model(path)
        self.assertFalse(self.case.permissions.source_is_current())
        with self.assertRaises(RuntimeError):self.execute()
        self.assertFalse(self.state.exists());self.assertEqual(len(self.http.requests),0)

    def test_authority_revocation_during_call_retains_usage_and_rejects_proposal(self):
        path=self.authority_copy();provider=self.case.engine.provider;original=provider.generate
        def revoke(*args,**kwargs):
            result=original(*args,**kwargs);self.revoke_model(path);return result
        provider.generate=revoke
        report=self.execute();call=json.loads((self.state/'SESSION.json').read_text())['calls'][0]
        self.assertEqual(report['status'],'STALE_SOURCE');self.assertEqual(call['input_tokens'],37)
        self.assertNotIn('proposal',call);self.assertEqual(len(self.http.requests),1)
        self.assertEqual(self.mission['approval']['status'],'NOT_REQUESTED')


if __name__=='__main__':unittest.main()
