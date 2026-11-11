"""Physical completeness of an existing service offer precedes owner approval."""

import copy
import hashlib
import json
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from engine.providers import BaseProvider, ProviderResult, SimulationProvider
from engine.review_context import ReviewContext
from engine.service_offer_qa_preflight import inspect_service_offer
from engine.service_offer_file_reviews import FILES as REVIEW_FILES
from engine.state import StateStore
from engine.workflows import WorkflowRegistry
from engine.workspace import WorkspaceError
from tests import test_engine
from tests.test_watchdog_context_evidence import LocalReviewer


ROOT = Path(__file__).resolve().parents[1]
REQUIRED = (
    'output/offer_sheet.md',
    'output/listing_or_sales_page_draft.md',
    'output/faq_and_requirements.md',
    'output/sample_deliverable.md',
    'output/fulfillment_checklist.md',
    'output/pricing_test_note.md',
    'output/channel_launch_packet.md',
)


class ServiceOfferRequiredFilesTests(unittest.TestCase):
    def fixture(self):
        case = test_engine.EngineTests(methodName='runTest')
        case.setUp()
        self.addCleanup(case.tearDown)
        return case

    def mission(self, case):
        return case.engine.create_mission(
            'Existing local promo-copy offer',
            'Prepare a local review fixture only; no real customer, publication or sale.',
            'service_offer_factory', 'manual',
        )

    def write(self, case, mission, path, content):
        target = case.workspace.root(mission['id']) / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content if isinstance(content, bytes) else content.encode('utf-8'))
        return target

    def populate(self, case, mission, paths=REQUIRED):
        self.write(case, mission, 'plans/service_offer_plan.md',
                   'PROVENANCE: isolated synthetic acceptance fixture; no client or sales claim.\n'
                   'EVIDENCE STATUS: DEMO_ONLY\nVECTOR source fixture: local copy only; no external actions.\n')
        for path in paths:
            self.write(case, mission, path,
                       'PROVENANCE: isolated synthetic acceptance fixture; no client or sales claim.\n'
                       + ('SAMPLE STATUS: DEMO\nSAMPLE BASIS: FICTIONAL\n'
                          if path == 'output/sample_deliverable.md' else '') +
                       '# Local packet fixture\n' + path + '\n'
                       'This file exists only to exercise the physical review and approval contract.\n')

    def test_unlabeled_sample_cannot_be_accepted_as_demo_or_real_client_proof(self):
        case = self.fixture(); mission = self.mission(case)
        self.populate(case, mission)
        sample = case.workspace.root(mission['id']) / 'output/sample_deliverable.md'
        sample.write_text(sample.read_text().replace('SAMPLE STATUS: DEMO\n', ''))
        preflight, reviewer = self.review(case, mission, expect_preflight=True)
        self.assertIn('sample status', str(preflight['issues']).lower())
        self.assertEqual(reviewer.prompts, [])

    def test_demo_status_alone_does_not_explicitly_label_a_fictional_sample(self):
        case = self.fixture(); mission = self.mission(case)
        self.populate(case, mission)
        sample = case.workspace.root(mission['id']) / 'output/sample_deliverable.md'
        sample.write_text(sample.read_text().replace('SAMPLE BASIS: FICTIONAL\n', ''))
        qa = next(stage for stage in case.workflows.get('service_offer_factory')['stages']
                  if stage['id'] == 'qa')
        # This is the V2 failure shape: a demo tag without a clear fictional
        # basis can be mistaken for real prior client work.
        result = inspect_service_offer(case.workspace, mission['id'], qa)
        self.assertFalse(result['ok'])
        self.assertIn('fictional', ' '.join(result['issues']).lower())

    def test_real_client_status_cannot_carry_fictional_basis(self):
        case = self.fixture(); mission = self.mission(case)
        self.populate(case, mission)
        sample = case.workspace.root(mission['id']) / 'output/sample_deliverable.md'
        sample.write_text(sample.read_text().replace('SAMPLE STATUS: DEMO', 'SAMPLE STATUS: REAL_CLIENT'))
        qa = next(stage for stage in case.workflows.get('service_offer_factory')['stages']
                  if stage['id'] == 'qa')
        result = inspect_service_offer(case.workspace, mission['id'], qa)
        self.assertFalse(result['ok'])
        self.assertIn('fictional sample basis', ' '.join(result['issues']))

    def test_plan_requires_provenance_and_sourced_status_needs_current_input(self):
        for replacement in (
            'EVIDENCE STATUS: DEMO_ONLY\nNo provenance header.\n',
            'PROVENANCE: synthetic fixture.\nEVIDENCE STATUS: SOURCED\n'
            'SOURCE EVIDENCE: input/neighboring_file.md\nNo such source exists.\n',
            'PROVENANCE: synthetic fixture.\nEVIDENCE STATUS: SOURCED\n'
            'SOURCE EVIDENCE: input/_manifest.json\nHost metadata is not buyer evidence.\n',
        ):
            with self.subTest(replacement=replacement):
                case = self.fixture(); mission = self.mission(case)
                self.populate(case, mission)
                self.write(case, mission, 'plans/service_offer_plan.md', replacement)
                preflight, reviewer = self.review(
                    case, mission, expect_preflight=True, preflight_repair_stage='route')
                self.assertEqual(reviewer.prompts, [])
                self.assertTrue(preflight['issues'])

    def test_real_client_sample_without_named_current_source_cannot_pass(self):
        case = self.fixture(); mission = self.mission(case)
        self.populate(case, mission)
        sample = case.workspace.root(mission['id']) / 'output/sample_deliverable.md'
        sample.write_text(sample.read_text().replace('SAMPLE STATUS: DEMO', 'SAMPLE STATUS: REAL_CLIENT'))
        preflight, reviewer = self.review(case, mission, expect_preflight=True)
        self.assertIn('REAL_CLIENT', str(preflight['issues']))
        self.assertEqual(reviewer.prompts, [])

    def test_status_buried_after_header_window_does_not_satisfy_preflight(self):
        case = self.fixture(); mission = self.mission(case)
        self.populate(case, mission)
        sample = case.workspace.root(mission['id']) / 'output/sample_deliverable.md'
        sample.write_text(sample.read_text().replace('SAMPLE STATUS: DEMO\n', '')
                          + '\n'.join(['Non-status body line.'] * 12)
                          + '\nSAMPLE STATUS: DEMO\n')
        preflight, reviewer = self.review(case, mission, expect_preflight=True)
        self.assertIn('sample status', str(preflight['issues']).lower())
        self.assertEqual(reviewer.prompts, [])

    def test_real_client_status_cannot_contradict_demo_only_plan(self):
        case = self.fixture(); mission = self.mission(case)
        self.populate(case, mission)
        self.write(case, mission, 'input/buyer_evidence.md', 'Synthetic client-source fixture.\n')
        sample = case.workspace.root(mission['id']) / 'output/sample_deliverable.md'
        sample.write_text(sample.read_text().replace('SAMPLE STATUS: DEMO',
                             'SAMPLE STATUS: REAL_CLIENT\nSOURCE EVIDENCE: input/buyer_evidence.md'))
        preflight, reviewer = self.review(case, mission, [*REQUIRED, 'input/buyer_evidence.md'],
                                          expect_preflight=True)
        self.assertIn('contradicts DEMO_ONLY', str(preflight['issues']))
        self.assertEqual(reviewer.prompts, [])

    def test_named_source_still_requires_watchdog_to_inspect_current_text(self):
        case = self.fixture(); mission = self.mission(case)
        self.populate(case, mission)
        self.write(case, mission, 'input/buyer_evidence.md',
                   'Synthetic source fixture; authenticity is not certified.\n')
        plan = case.workspace.root(mission['id']) / 'plans/service_offer_plan.md'
        plan.write_text(plan.read_text().replace('EVIDENCE STATUS: DEMO_ONLY',
                             'EVIDENCE STATUS: SOURCED\nSOURCE EVIDENCE: input/buyer_evidence.md\n'
                             'SOURCE QUOTE: Synthetic source fixture; authenticity is not certified.'))
        sample = case.workspace.root(mission['id']) / 'output/sample_deliverable.md'
        sample.write_text(sample.read_text().replace('SAMPLE BASIS: FICTIONAL\n', '').replace('SAMPLE STATUS: DEMO',
                             'SAMPLE STATUS: REAL_CLIENT\nSOURCE EVIDENCE: input/buyer_evidence.md\n'
                             'SOURCE QUOTE: Synthetic source fixture; authenticity is not certified.'))
        step, _ = self.review(case, mission)
        self.assert_revise(mission, step)
        self.assertTrue(step['review_context']['service_offer_preflight']['ok'])

        mission['next_stage_id'] = 'qa'
        step, _ = self.review(case, mission, [*REQUIRED, 'input/buyer_evidence.md'])
        self.assertEqual(step['qa']['decision'], 'PASS')
        self.assertEqual(mission['approval']['status'], 'PENDING')

    def test_sourced_status_requires_exact_quote_from_its_named_current_input(self):
        case = self.fixture(); mission = self.mission(case)
        self.populate(case, mission)
        self.write(case, mission, 'input/buyer_evidence.md',
                   'Current source says the example is synthetic only.\n')
        self.write(case, mission, 'input/neighbor.md',
                   'Neighbor claims confirmed real-client demand.\n')
        plan = case.workspace.root(mission['id']) / 'plans/service_offer_plan.md'
        original = plan.read_text()
        qa = next(stage for stage in case.workflows.get('service_offer_factory')['stages']
                  if stage['id'] == 'qa')

        for quote in ('', 'SOURCE QUOTE: Neighbor claims confirmed real-client demand.\n'):
            with self.subTest(quote=quote):
                plan.write_text(original.replace('EVIDENCE STATUS: DEMO_ONLY',
                                'EVIDENCE STATUS: SOURCED\n'
                                'SOURCE EVIDENCE: input/buyer_evidence.md\n' + quote))
                result = inspect_service_offer(case.workspace, mission['id'], qa)
                self.assertFalse(result['ok'])
                self.assertIn('source quote', ' '.join(result['issues']).lower())

        plan.write_text(original.replace('EVIDENCE STATUS: DEMO_ONLY',
                        'EVIDENCE STATUS: SOURCED\n'
                        'SOURCE EVIDENCE: input/buyer_evidence.md\n'
                        'SOURCE QUOTE: Current source says the example is synthetic only.'))
        result = inspect_service_offer(case.workspace, mission['id'], qa)
        self.assertTrue(result['ok'], result['issues'])

    def test_real_client_status_rejects_neighboring_file_quote(self):
        case = self.fixture(); mission = self.mission(case)
        self.populate(case, mission)
        self.write(case, mission, 'input/client_record.md',
                   'The current record describes a fictional client example.\n')
        self.write(case, mission, 'input/neighbor.md',
                   'A neighboring source claims a paid client delivery.\n')
        plan = case.workspace.root(mission['id']) / 'plans/service_offer_plan.md'
        plan.write_text(plan.read_text().replace('EVIDENCE STATUS: DEMO_ONLY',
                        'EVIDENCE STATUS: SOURCED\nSOURCE EVIDENCE: input/client_record.md\n'
                        'SOURCE QUOTE: The current record describes a fictional client example.'))
        sample = case.workspace.root(mission['id']) / 'output/sample_deliverable.md'
        original = sample.read_text()
        qa = next(stage for stage in case.workflows.get('service_offer_factory')['stages']
                  if stage['id'] == 'qa')
        for quote in ('', 'SOURCE QUOTE: A neighboring source claims a paid client delivery.\n'):
            with self.subTest(quote=quote):
                sample.write_text(original.replace('SAMPLE STATUS: DEMO',
                                  'SAMPLE STATUS: REAL_CLIENT\n'
                                  'SOURCE EVIDENCE: input/client_record.md\n' + quote))
                result = inspect_service_offer(case.workspace, mission['id'], qa)
                self.assertFalse(result['ok'])
                self.assertIn('source quote', ' '.join(result['issues']).lower())

        sample.write_text(original.replace('SAMPLE BASIS: FICTIONAL\n', '').replace('SAMPLE STATUS: DEMO',
                          'SAMPLE STATUS: REAL_CLIENT\nSOURCE EVIDENCE: input/client_record.md\n'
                          'SOURCE QUOTE: The current record describes a fictional client example.'))
        result = inspect_service_offer(case.workspace, mission['id'], qa)
        self.assertTrue(result['ok'], result['issues'])

    def test_source_quote_refuses_bytes_changed_after_file_snapshot(self):
        case = self.fixture(); mission = self.mission(case)
        self.populate(case, mission)
        old_source = 'Old input contains no matching quote.\n'
        new_source = 'New input says this source is a synthetic fixture only.\n'
        source = self.write(case, mission, 'input/buyer_evidence.md', old_source)
        plan = case.workspace.root(mission['id']) / 'plans/service_offer_plan.md'
        plan.write_text(plan.read_text().replace('EVIDENCE STATUS: DEMO_ONLY',
                        'EVIDENCE STATUS: SOURCED\nSOURCE EVIDENCE: input/buyer_evidence.md\n'
                        'SOURCE QUOTE: New input says this source is a synthetic fixture only.'))
        qa = next(stage for stage in case.workflows.get('service_offer_factory')['stages']
                  if stage['id'] == 'qa')
        original_read = case.workspace.read_text

        def change_before_read(mission_id, agent_id, path, *, limit):
            if path == 'input/buyer_evidence.md':
                source.write_text(new_source)
            return original_read(mission_id, agent_id, path, limit=limit)

        with patch.object(case.workspace, 'read_text', side_effect=change_before_read):
            result = inspect_service_offer(case.workspace, mission['id'], qa)
        self.assertFalse(result['ok'])
        self.assertIn('changed', ' '.join(result['issues']).lower())
        self.assertEqual(result['file_sha256']['input/buyer_evidence.md'],
                         hashlib.sha256(old_source.encode()).hexdigest())
        self.assertNotEqual(result['file_sha256']['input/buyer_evidence.md'],
                            hashlib.sha256(source.read_bytes()).hexdigest())

    def test_plan_refuses_bytes_changed_after_file_snapshot(self):
        case = self.fixture(); mission = self.mission(case)
        self.populate(case, mission)
        plan = case.workspace.root(mission['id']) / 'plans/service_offer_plan.md'
        old_sha = hashlib.sha256(plan.read_bytes()).hexdigest()
        qa = next(stage for stage in case.workflows.get('service_offer_factory')['stages']
                  if stage['id'] == 'qa')
        original_read = case.workspace.read_text

        def change_before_read(mission_id, agent_id, path, *, limit):
            if path == 'plans/service_offer_plan.md':
                plan.write_text(plan.read_text().replace('VECTOR source fixture:',
                                                        'Changed VECTOR source fixture:'))
            return original_read(mission_id, agent_id, path, limit=limit)

        with patch.object(case.workspace, 'read_text', side_effect=change_before_read):
            result = inspect_service_offer(case.workspace, mission['id'], qa)
        self.assertFalse(result['ok'])
        self.assertIn('changed since preflight file snapshot', ' '.join(result['issues']))
        self.assertEqual(result['file_sha256']['plans/service_offer_plan.md'], old_sha)
        self.assertNotEqual(old_sha, hashlib.sha256(plan.read_bytes()).hexdigest())

    def test_named_source_disappearing_after_snapshot_fails_closed(self):
        case = self.fixture(); mission = self.mission(case)
        self.populate(case, mission)
        source = self.write(case, mission, 'input/buyer_evidence.md',
                            'Synthetic source fixture; authenticity is not certified.\n')
        plan = case.workspace.root(mission['id']) / 'plans/service_offer_plan.md'
        plan.write_text(plan.read_text().replace('EVIDENCE STATUS: DEMO_ONLY',
                        'EVIDENCE STATUS: SOURCED\nSOURCE EVIDENCE: input/buyer_evidence.md\n'
                        'SOURCE QUOTE: Synthetic source fixture; authenticity is not certified.'))
        qa = next(stage for stage in case.workflows.get('service_offer_factory')['stages']
                  if stage['id'] == 'qa')
        original_read = case.workspace.read_text

        def remove_before_read(mission_id, agent_id, path, *, limit):
            if path == 'input/buyer_evidence.md':
                source.unlink()
            return original_read(mission_id, agent_id, path, limit=limit)

        with patch.object(case.workspace, 'read_text', side_effect=remove_before_read):
            result = inspect_service_offer(case.workspace, mission['id'], qa)
        self.assertFalse(result['ok'])
        self.assertIn('named source evidence missing or unreadable', ' '.join(result['issues']))

    def file_reviews(self, case, mission):
        root = case.workspace.root(mission['id'])
        result = []
        for name in REVIEW_FILES:
            path = root / name
            if path.is_file():
                result.append({'version': 1, 'path': name,
                               'sha256': hashlib.sha256(path.read_bytes()).hexdigest(),
                               'findings': [], 'unknowns': []})
        return result

    def review(self, case, mission, claims=REQUIRED, *, file_reviews=None,
               semantic_decision='PASS', expect_preflight=False,
               preflight_repair_stage='build', usage_observed=None, provider_name=None):
        mission.update(status='PAUSED', next_stage_id='qa', approval={'status': 'NOT_REQUESTED'})
        reviewer = LocalReviewer([*claims, 'plans/service_offer_plan.md'],
                                 decision=semantic_decision,
                                 extra={'file_reviews': self.file_reviews(case, mission)
                                        if file_reviews is None else file_reviews})
        if provider_name is not None:
            reviewer.name = provider_name
        if usage_observed is not None:
            generate = reviewer.generate
            def with_usage_observation(prompt, *, context=None):
                result = generate(prompt, context=context)
                result.metadata['token_usage_observed'] = usage_observed
                return result
            reviewer.generate = with_usage_observation
        case.engine.provider = reviewer
        result = case.engine.step(mission['id'])
        self.assertNotIn('error', result, result)
        if expect_preflight:
            self.assertTrue(result['artifact_preflight_blocked'])
            self.assertFalse(result['terminal'])
            self.assertEqual(mission['steps'], [])
            self.assertEqual(reviewer.prompts, [])
            self.assertEqual(mission['next_stage_id'], preflight_repair_stage)
            self.assertEqual(mission['approval']['status'], 'NOT_REQUESTED')
            self.assertIsNone(mission.get('outbox_file'))
            self.assertEqual(mission['tokens_used'], 0)
            return mission['artifact_preflight'], reviewer
        step = mission['steps'][-1]
        self.assertEqual(step['agent_id'], 'watchdog')
        return step, reviewer

    def test_finite_qa_cannot_approve_when_provider_usage_is_unreported(self):
        case = self.fixture(); mission = self.mission(case)
        self.populate(case, mission)
        mission['stage_token_limit'] = 30000
        step, _ = self.review(case, mission, usage_observed=False)
        self.assertTrue(step['token_usage_unreported'])
        self.assertEqual(mission['status'], 'FAILED')
        self.assertIn('QA_INCOMPLETE_FILE_REVIEW', mission['error'])
        self.assertIs(step['qa'].get('incomplete_review'), True)
        self.assertEqual(mission['approval']['status'], 'NOT_REQUESTED')
        self.assertIn('usage', str(step['qa']['reasons']).lower())

        case = self.fixture(); mission = self.mission(case)
        self.populate(case, mission)
        mission['stage_token_limit'] = 30000
        step, _ = self.review(case, mission, usage_observed=True)
        self.assertEqual(step['qa']['decision'], 'PASS')
        self.assertEqual(mission['status'], 'AWAITING_APPROVAL')

        case = self.fixture(); mission = self.mission(case)
        self.populate(case, mission)
        mission['stage_token_limit'] = 0
        mission['token_budget'] = 30000
        mission['token_usage_unreported'] = True  # an earlier stage lacked counters
        mission.update(status='PAUSED', next_stage_id='qa', approval={'status': 'NOT_REQUESTED'})
        reviewer = LocalReviewer([*REQUIRED, 'plans/service_offer_plan.md'],
                                 extra={'file_reviews': self.file_reviews(case, mission)})
        case.engine.provider = reviewer
        case.engine.step(mission['id'])
        self.assertEqual(mission['status'], 'FAILED')
        self.assertIn('unreported token usage prevents finite service-offer QA budget', mission['error'])
        self.assertEqual(reviewer.prompts, [])

    def test_11k_qa_refuses_unknown_prior_usage_before_reviewer_call(self):
        case = self.fixture(); mission = self.mission(case)
        self.populate(case, mission)
        mission.update(status='PAUSED', next_stage_id='qa', stage_token_limit=11000,
                       token_budget=80000, token_usage_unreported=True,
                       policy_proposal_usage={'input_tokens': 240, 'output_tokens': 80,
                                              'token_usage_unreported': True},
                       approval={'status': 'NOT_REQUESTED'})
        reviewer = LocalReviewer([*REQUIRED, 'plans/service_offer_plan.md'],
                                 extra={'file_reviews': self.file_reviews(case, mission)})
        case.engine.provider = reviewer
        result = case.engine.step(mission['id'])
        self.assertTrue(result['terminal'])
        self.assertIn('unreported token usage prevents finite service-offer QA budget', mission['error'])
        self.assertEqual(reviewer.prompts, [])
        self.assertEqual(mission['steps'][-1].get('provider_calls'), None)
        self.assertEqual(mission['tokens_used'], 0)
        self.assertEqual(mission['approval']['status'], 'NOT_REQUESTED')
        self.assertEqual(mission['status'], 'FAILED')

    def test_11k_qa_observed_overrun_fails_after_accounting_before_approval(self):
        case = self.fixture(); mission = self.mission(case)
        self.populate(case, mission)
        mission.update(status='PAUSED', next_stage_id='qa', stage_token_limit=11000,
                       approval={'status': 'NOT_REQUESTED'})
        reviewer = LocalReviewer([*REQUIRED, 'plans/service_offer_plan.md'],
                                 extra={'file_reviews': self.file_reviews(case, mission)})
        generated = reviewer.generate
        def counted(prompt, *, context=None):
            result = generated(prompt, context=context)
            result.input_tokens = 10000
            result.output_tokens = 1001
            result.metadata['token_usage_observed'] = True
            return result
        reviewer.generate = counted
        case.engine.provider = reviewer
        result = case.engine.step(mission['id'])
        self.assertTrue(result['terminal'])
        self.assertIn('stage token limit exceeded', mission['error'])
        self.assertEqual(len(reviewer.prompts), 1)
        self.assertEqual(mission['tokens_used'], 11001)
        self.assertEqual(mission['steps'][-1]['provider_calls'][0]['token_usage_observed'], True)
        self.assertEqual(mission['approval']['status'], 'NOT_REQUESTED')
        self.assertEqual(mission['status'], 'FAILED')

    def test_finite_qa_cannot_approve_when_usage_observation_is_missing(self):
        case = self.fixture(); mission = self.mission(case)
        self.populate(case, mission)
        mission['stage_token_limit'] = 30000
        step, _ = self.review(case, mission, usage_observed=None, provider_name='ollama')
        self.assertNotIn('token_usage_observed', step['provider_calls'][0])
        self.assertEqual(mission['status'], 'FAILED')
        self.assertIn('QA_INCOMPLETE_FILE_REVIEW', mission['error'])
        self.assertIs(step['qa'].get('incomplete_review'), True)
        self.assertEqual(mission['approval']['status'], 'NOT_REQUESTED')

        case = self.fixture(); mission = self.mission(case)
        self.populate(case, mission)
        mission['stage_token_limit'] = 30000
        step, _ = self.review(case, mission, usage_observed=True, provider_name='ollama')
        self.assertIs(step['provider_calls'][0]['token_usage_observed'], True)
        self.assertEqual(mission['status'], 'AWAITING_APPROVAL')

    def test_wrong_file_quote_cannot_make_service_offer_qa_pass(self):
        case = self.fixture(); mission = self.mission(case)
        self.populate(case, mission)
        records = self.file_reviews(case, mission)
        sample = next(row for row in records if row['path'] == 'output/sample_deliverable.md')
        sample['findings'] = [{'quote': 'VECTOR source fixture: local copy only; no external actions.',
                               'issue': 'This quotation belongs to the neighboring plan.'}]
        step, reviewer = self.review(case, mission, file_reviews=records)
        self.assert_incomplete(mission, step)
        self.assertIn('quote is absent from its named current file', mission['error'])
        self.assertIn('Do not revise customer files', step['qa']['instructions'])
        self.assertIn('HOST PER-FILE QA', reviewer.prompts[-1])
        self.assertIn('unknown, missing or invalid review evidence ends QA incomplete',
                      reviewer.prompts[-1])

    def test_grounded_criticism_remains_unapproved_and_requires_revision(self):
        case = self.fixture(); mission = self.mission(case)
        self.populate(case, mission)
        records = self.file_reviews(case, mission)
        sample = next(row for row in records if row['path'] == 'output/sample_deliverable.md')
        sample['findings'] = [{'quote': 'SAMPLE STATUS: DEMO',
                               'issue': 'Possible concern; semantic soundness is unverified.'}]
        step, _ = self.review(case, mission, file_reviews=records,
                              semantic_decision='REVISE')
        self.assert_revise(mission, step)
        self.assertIn('1 findings', str(step['qa']['host_gate']))
        self.assertEqual(step['review_context']['service_offer_file_reviews'], records)
        self.assertIn('output/sample_deliverable.md', mission['qa_feedback'])
        self.assertIn('Possible concern; semantic soundness is unverified.', mission['qa_feedback'])
        self.assertNotIn('Supply complete current text', mission['qa_feedback'])

    def test_grounded_plan_finding_routes_to_vector_with_exact_feedback(self):
        case = self.fixture(); mission = self.mission(case)
        self.populate(case, mission)
        records = self.file_reviews(case, mission)
        plan = next(row for row in records if row['path'] == 'plans/service_offer_plan.md')
        plan['findings'] = [{'quote': 'VECTOR source fixture: local copy only; no external actions.',
                             'issue': 'Clarify the plan source boundary.'}]
        step, _ = self.review(case, mission, file_reviews=records,
                              semantic_decision='REVISE')
        self.assertEqual(step['qa']['decision'], 'REVISE')
        self.assertEqual(mission['next_stage_id'], 'route')
        self.assertIn('plans/service_offer_plan.md', mission['qa_feedback'])
        self.assertIn('Clarify the plan source boundary.', mission['qa_feedback'])
        self.assertEqual(mission['approval']['status'], 'NOT_REQUESTED')
        self.assertNotEqual(mission['status'], 'AWAITING_APPROVAL')

    def test_mixed_plan_and_output_findings_survive_vector_forge_handoff(self):
        case = self.fixture(); mission = self.mission(case)
        self.populate(case, mission)
        plan_path = 'plans/service_offer_plan.md'
        sample_path = 'output/sample_deliverable.md'
        plan = case.workspace.root(mission['id']) / plan_path
        sample = case.workspace.root(mission['id']) / sample_path
        records = self.file_reviews(case, mission)
        next(row for row in records if row['path'] == plan_path)['findings'] = [
            {'quote': 'VECTOR source fixture: local copy only; no external actions.',
             'issue': 'Clarify plan source boundary.'}]
        next(row for row in records if row['path'] == sample_path)['findings'] = [
            {'quote': 'SAMPLE STATUS: DEMO', 'issue': 'Clarify fictional sample scope.'}]
        qa_step, _ = self.review(case, mission, file_reviews=records,
                                 semantic_decision='REVISE')
        self.assertEqual(mission['next_stage_id'], 'route')
        feedback = mission['qa_feedback']
        for expected in (plan_path, sample_path, 'Clarify plan source boundary.',
                         'Clarify fictional sample scope.'):
            self.assertIn(expected, feedback)

        class RevisionFixture(BaseProvider):
            name = 'isolated-revision-fixture'
            model = 'SIMULATION'

            def __init__(self):
                self.calls = []

            def generate(self, prompt, *, context=None):
                context = context or {}
                stage = context['stage_id']
                self.calls.append((stage, prompt, context['qa_feedback']))
                if stage == 'route':
                    target, content = plan_path, plan.read_text() + 'PLAN CORRECTED\n'
                elif stage == 'build':
                    target, content = sample_path, sample.read_text() + 'SAMPLE CORRECTED\n'
                else:
                    raise AssertionError('unexpected stage without fresh QA')
                return ProviderResult(text=json.dumps({'summary': 'Isolated revision fixture.',
                    'writes': [{'path': target, 'content': content}]}),
                    metadata={'provider': self.name, 'model': self.model})

        provider = RevisionFixture()
        case.engine.provider = provider
        original_plan = plan.read_bytes()
        original_sample = sample.read_bytes()
        with self.assertRaises(WorkspaceError):
            case.workspace.write_text(mission['id'], 'vector', sample_path, 'unauthorized')
        with self.assertRaises(WorkspaceError):
            case.workspace.write_text(mission['id'], 'forge', plan_path, 'unauthorized')
        self.assertEqual(plan.read_bytes(), original_plan)
        self.assertEqual(sample.read_bytes(), original_sample)

        route_result = case.engine.step(mission['id'])
        self.assertNotIn('error', route_result, route_result)
        self.assertEqual(mission['steps'][-1]['agent_id'], 'vector')
        self.assertEqual(mission['next_stage_id'], 'build')
        self.assertIn(b'PLAN CORRECTED', plan.read_bytes())
        self.assertEqual(sample.read_bytes(), original_sample)
        revised_plan = plan.read_bytes()
        build_result = case.engine.step(mission['id'])
        self.assertNotIn('error', build_result, build_result)
        self.assertEqual(mission['steps'][-1]['agent_id'], 'forge')
        self.assertEqual(mission['next_stage_id'], 'qa')
        self.assertEqual(plan.read_bytes(), revised_plan)
        self.assertIn(b'SAMPLE CORRECTED', sample.read_bytes())
        self.assertEqual([call[0] for call in provider.calls], ['route', 'build'])
        self.assertTrue(all(call[2] == feedback and feedback in call[1]
                            for call in provider.calls))
        self.assertEqual(mission['qa_feedback'], feedback)
        self.assertEqual(mission['approval']['status'], 'NOT_REQUESTED')
        self.assertIsNone(mission.get('outbox_file'))
        prior = {row['path']: row['sha256'] for row in qa_step['review_context']['service_offer_file_reviews']}
        self.assertNotEqual(prior[plan_path], hashlib.sha256(plan.read_bytes()).hexdigest())
        self.assertNotEqual(prior[sample_path], hashlib.sha256(sample.read_bytes()).hexdigest())
        fresh_records = self.file_reviews(case, mission)
        case.engine.provider = LocalReviewer([*REQUIRED, plan_path],
                                             extra={'file_reviews': fresh_records})
        fresh_result = case.engine.step(mission['id'])
        self.assertNotIn('error', fresh_result, fresh_result)
        fresh_qa = mission['steps'][-1]
        self.assertEqual(fresh_qa['agent_id'], 'watchdog')
        self.assertEqual(fresh_qa['review_context']['service_offer_file_reviews'], fresh_records)
        self.assertEqual(mission['status'], 'AWAITING_APPROVAL')
        self.assertEqual(mission['next_stage_id'], 'ship')
        self.assertEqual(mission['qa_feedback'], '')
        self.assertEqual(qa_step['qa']['instructions'], feedback)
        self.assertEqual(mission['approval']['status'], 'PENDING')
        self.assertIsNone(mission.get('outbox_file'))

    def test_pass_with_grounded_finding_is_incomplete_without_forge_revision(self):
        case = self.fixture(); mission = self.mission(case)
        self.populate(case, mission)
        records = self.file_reviews(case, mission)
        sample = next(row for row in records if row['path'] == 'output/sample_deliverable.md')
        sample['findings'] = [{'quote': 'SAMPLE STATUS: DEMO',
                               'issue': 'The sample status needs independent review.'}]
        step, _ = self.review(case, mission, file_reviews=records,
                              semantic_decision='PASS')
        self.assert_incomplete(mission, step)
        self.assertIn('claimed PASS with grounded per-file findings', mission['error'])
        self.assertIn('Do not revise customer files', step['qa']['instructions'])

    def test_oversized_grounded_revision_feedback_fails_incomplete_without_truncation(self):
        case = self.fixture(); mission = self.mission(case)
        self.populate(case, mission)
        records = self.file_reviews(case, mission)
        sample = next(row for row in records if row['path'] == 'output/sample_deliverable.md')
        sample['findings'] = [{'quote': 'SAMPLE STATUS: DEMO', 'issue': 'X' * 2000}]
        step, _ = self.review(case, mission, file_reviews=records,
                              semantic_decision='REVISE')
        self.assert_incomplete(mission, step)
        self.assertIn('bounded revision feedback', mission['error'])

    def test_source_grounded_omission_can_request_revision_without_target_quote(self):
        case = self.fixture(); mission = self.mission(case)
        self.populate(case, mission)
        source = 'input/buyer_evidence.md'
        requirement = 'SOURCE REQUIREMENT: include a handoff checklist.'
        self.write(case, mission, source, requirement + '\n')
        records = self.file_reviews(case, mission)
        sample = next(row for row in records if row['path'] == 'output/sample_deliverable.md')
        sample['findings'] = [{
            'evidence_path': source, 'evidence_quote': requirement,
            'issue': 'The sample omits the sourced handoff checklist.',
        }]
        step, _ = self.review(case, mission, [*REQUIRED, source], file_reviews=records,
                              semantic_decision='REVISE')
        self.assert_revise(mission, step)
        self.assertFalse(step['qa'].get('incomplete_review', False))
        self.assertEqual(step['review_context']['service_offer_file_reviews'], records)

    def test_brief_grounded_omission_can_request_revision_without_target_quote(self):
        case = self.fixture(); mission = self.mission(case)
        self.populate(case, mission)
        requirement = 'Owner requires a warranty paragraph.'
        mission['brief'] += ' ' + requirement
        records = self.file_reviews(case, mission)
        offer = next(row for row in records if row['path'] == 'output/offer_sheet.md')
        offer['findings'] = [{
            'evidence_path': 'mission:brief', 'evidence_quote': requirement,
            'issue': 'The offer sheet omits the requested warranty paragraph.',
        }]
        step, _ = self.review(case, mission, file_reviews=records,
                              semantic_decision='REVISE')
        self.assert_revise(mission, step)
        self.assertFalse(step['qa'].get('incomplete_review', False))

    def test_fabricated_wrong_or_uninspected_source_evidence_is_incomplete(self):
        for mutation in ('fake_quote', 'missing_path', 'uninspected'):
            with self.subTest(mutation=mutation):
                case = self.fixture(); mission = self.mission(case)
                self.populate(case, mission)
                source = 'input/buyer_evidence.md'
                requirement = 'SOURCE REQUIREMENT: include a handoff checklist.'
                self.write(case, mission, source, requirement + '\n')
                records = self.file_reviews(case, mission)
                sample = next(row for row in records if row['path'] == 'output/sample_deliverable.md')
                sample['findings'] = [{
                    'evidence_path': 'input/missing.md' if mutation == 'missing_path' else source,
                    'evidence_quote': 'Invented source text.' if mutation == 'fake_quote' else requirement,
                    'issue': 'The sample omits the sourced handoff checklist.',
                }]
                claims = [*REQUIRED, source] if mutation != 'uninspected' else REQUIRED
                step, _ = self.review(case, mission, claims, file_reviews=records,
                                      semantic_decision='REVISE')
                self.assert_incomplete(mission, step)

    def test_fabricated_brief_quote_is_incomplete(self):
        case = self.fixture(); mission = self.mission(case)
        self.populate(case, mission)
        records = self.file_reviews(case, mission)
        offer = next(row for row in records if row['path'] == 'output/offer_sheet.md')
        offer['findings'] = [{
            'evidence_path': 'mission:brief', 'evidence_quote': 'No such owner requirement.',
            'issue': 'The offer sheet omits a requested section.',
        }]
        step, _ = self.review(case, mission, file_reviews=records,
                              semantic_decision='REVISE')
        self.assert_incomplete(mission, step)

    def test_source_grounded_plan_edit_cannot_be_routed_to_forge(self):
        case = self.fixture(); mission = self.mission(case)
        self.populate(case, mission)
        source = 'input/buyer_evidence.md'
        requirement = 'SOURCE REQUIREMENT: name the intended buyer.'
        self.write(case, mission, source, requirement + '\n')
        records = self.file_reviews(case, mission)
        plan = next(row for row in records if row['path'] == 'plans/service_offer_plan.md')
        plan['findings'] = [{
            'evidence_path': source, 'evidence_quote': requirement,
            'issue': 'The plan omits the intended buyer.',
        }]
        step, _ = self.review(case, mission, [*REQUIRED, source], file_reviews=records,
                              semantic_decision='REVISE')
        self.assert_incomplete(mission, step)

    def test_complete_host_policy_can_ground_omission_above_snapshot_limit(self):
        case = self.fixture(); mission = self.mission(case)
        self.populate(case, mission)
        path = 'input/_ultron_policy/service_offer_policy.txt'
        requirement = 'POLICY REQUIREMENT: disclose the unvalidated test price.'
        content = 'P' * 13000 + '\n' + requirement + '\n'
        self.write(case, mission, path, content)
        stage = next(row for row in case.workflows.get('service_offer_factory')['stages']
                     if row['id'] == 'qa')
        review = ReviewContext(case.workspace, mission['id'], stage, mission=mission)
        raw = content.encode('utf-8')
        review.bind_policy_context(content, {'inputs': [{
            'path': path, 'sha256': hashlib.sha256(raw).hexdigest(),
            'size': len(raw), 'text_chars': len(content), 'delivered_chars': len(content),
        }]})
        self.assertIn(requirement, review._service_offer_evidence_sources([path])[path])

    def test_missing_or_replayed_file_review_cannot_make_qa_pass(self):
        for mutation in ('missing', 'duplicate', 'stale_hash', 'unknown'):
            with self.subTest(mutation=mutation):
                case = self.fixture(); mission = self.mission(case)
                self.populate(case, mission)
                records = self.file_reviews(case, mission)
                if mutation == 'missing':
                    records.pop()
                elif mutation == 'duplicate':
                    records[-1] = copy.deepcopy(records[0])
                elif mutation == 'stale_hash':
                    records[0]['sha256'] = '0' * 64
                else:
                    records[0]['unknowns'] = ['Source truth cannot be verified here.']
                step, _ = self.review(case, mission, file_reviews=records)
                self.assert_incomplete(mission, step)
                self.assertIn('service offer per-file QA', mission['error'])

    def test_unvalidated_price_quote_cannot_support_already_live_allegation(self):
        case = self.fixture(); mission = self.mission(case)
        self.populate(case, mission)
        note = case.workspace.root(mission['id']) / 'output/pricing_test_note.md'
        note.write_text(note.read_text() + 'The $49 test price is unvalidated.\n')
        records = self.file_reviews(case, mission)
        price = next(row for row in records if row['path'] == 'output/pricing_test_note.md')
        price['findings'] = [{'quote': 'The $49 test price is unvalidated.',
                              'issue': 'Claims the test price is already live.'}]
        step, _ = self.review(case, mission, file_reviews=records)
        self.assert_incomplete(mission, step)
        self.assertIn('live-price allegation lacks supporting quotation', mission['error'])
        self.assertEqual(mission['approval']['status'], 'NOT_REQUESTED')

    def test_actual_live_price_quote_still_routes_to_revision(self):
        case = self.fixture(); mission = self.mission(case)
        self.populate(case, mission)
        note = case.workspace.root(mission['id']) / 'output/pricing_test_note.md'
        note.write_text(note.read_text() + 'The unvalidated $49 test price is already live.\n')
        records = self.file_reviews(case, mission)
        price = next(row for row in records if row['path'] == 'output/pricing_test_note.md')
        price['findings'] = [{'quote': 'The unvalidated $49 test price is already live.',
                              'issue': 'Claims the test price is already live without owner approval.'}]
        step, _ = self.review(case, mission, file_reviews=records,
                              semantic_decision='REVISE')
        self.assert_revise(mission, step)

    def test_revise_without_grounded_finding_is_incomplete_not_artifact_revision(self):
        case = self.fixture(); mission = self.mission(case)
        self.populate(case, mission)
        step, _ = self.review(case, mission, semantic_decision='REVISE')
        self.assert_incomplete(mission, step)
        self.assertIn('without a grounded per-file finding', mission['error'])

    def test_same_length_edit_between_inventory_and_read_cannot_bind_old_hash(self):
        case = self.fixture(); mission = self.mission(case)
        self.populate(case, mission)
        stage = next(row for row in case.workflows.get('service_offer_factory')['stages']
                     if row['id'] == 'qa')
        review = ReviewContext(case.workspace, mission['id'], stage, mission=mission)
        original = case.workspace.read_text

        def changed_read(mid, agent, path, limit=12000):
            value = original(mid, agent, path, limit)
            return value.replace('SAMPLE STATUS: DEMO', 'SAMPLE STATUS: FAKE') if path == 'output/sample_deliverable.md' else value

        with patch.object(case.workspace, 'read_text', side_effect=changed_read):
            with self.assertRaisesRegex(ValueError, 'current text changed'):
                review._service_offer_sources()

    def test_file_review_receipt_tampering_cannot_survive_approval_restart(self):
        case = self.fixture(); mission = self.mission(case)
        self.populate(case, mission)
        step, _ = self.review(case, mission)
        self.assertEqual(step['qa']['decision'], 'PASS')
        stage = next(row for row in case.workflows.get('service_offer_factory')['stages']
                     if row['id'] == 'qa')
        self.assertTrue(ReviewContext.current_proof(case.workspace, mission, stage, step))
        step['review_context']['service_offer_file_reviews'][0]['sha256'] = '0' * 64
        receipt = case.workspace.root(mission['id']) / f"meta/review_context_qa_{step['attempt']}.json"
        receipt.write_text(json.dumps(step['review_context']))
        self.assertFalse(ReviewContext.current_proof(case.workspace, mission, stage, step))

    def test_oversized_combined_file_reviews_fail_closed(self):
        case = self.fixture(); mission = self.mission(case)
        self.populate(case, mission)
        records = self.file_reviews(case, mission)
        for row in records:
            row['unknowns'] = ['X' * 2000]
        step, _ = self.review(case, mission, file_reviews=records)
        self.assert_incomplete(mission, step)
        self.assertIn('bounded response size', mission['error'])

    def assert_revise(self, mission, step):
        self.assertEqual(step['qa']['decision'], 'REVISE')
        self.assertEqual(mission['next_stage_id'], 'build')
        self.assertEqual(mission['approval']['status'], 'NOT_REQUESTED')
        self.assertNotEqual(mission['status'], 'AWAITING_APPROVAL')
        self.assertIsNone(mission.get('outbox_file'))

    def assert_incomplete(self, mission, step):
        self.assertEqual(step['qa']['decision'], 'REVISE')
        self.assertTrue(step['qa']['incomplete_review'])
        self.assertEqual(mission['status'], 'FAILED')
        self.assertIn('QA_INCOMPLETE_FILE_REVIEW', mission['error'])
        self.assertEqual(mission['revision_count'], 0)
        self.assertEqual(mission['approval']['status'], 'NOT_REQUESTED')
        self.assertIsNone(mission.get('outbox_file'))

    def test_one_file_or_any_missing_required_file_routes_back_to_forge(self):
        variants = [tuple(path for path in REQUIRED if path != missing) for missing in REQUIRED]
        variants.append((REQUIRED[0],))
        for paths in variants:
            with self.subTest(present=paths):
                case = self.fixture()
                mission = self.mission(case)
                self.populate(case, mission, paths)
                preflight, _ = self.review(case, mission, paths, expect_preflight=True)
                self.assertEqual(preflight['status'], 'BLOCKED')
                self.assertEqual(preflight['repair_stage'], 'build')
                self.assertEqual(
                    {(issue['path'], issue['problem']) for issue in preflight['issues']},
                    {(missing, 'missing') for missing in set(REQUIRED) - set(paths)},
                )

    def test_missing_or_empty_plan_routes_to_vector_before_watchdog(self):
        for problem in ('missing', 'empty'):
            with self.subTest(problem=problem):
                case = self.fixture()
                mission = self.mission(case)
                self.populate(case, mission)
                plan = case.workspace.root(mission['id']) / 'plans/service_offer_plan.md'
                if problem == 'missing':
                    plan.unlink()
                else:
                    plan.write_bytes(b'')
                preflight, _ = self.review(
                    case, mission, expect_preflight=True,
                    preflight_repair_stage='route',
                )
                self.assertEqual(preflight['issues'], [
                    {'path': 'plans/service_offer_plan.md', 'problem': problem},
                ])
                self.assertEqual(preflight['repair_stage'], 'route')

    def test_invalid_plan_provenance_routes_to_vector_before_provider(self):
        case = self.fixture(); mission = self.mission(case)
        self.populate(case, mission)
        self.write(case, mission, 'plans/service_offer_plan.md',
                   'EVIDENCE STATUS: DEMO_ONLY\nNo first-line provenance.\n')
        preflight, reviewer = self.review(
            case, mission, expect_preflight=True, preflight_repair_stage='route')
        self.assertEqual(reviewer.prompts, [])
        self.assertIn('provenance', str(preflight['issues']).lower())

    def test_real_client_sample_with_demo_plan_routes_to_forge_before_provider(self):
        case = self.fixture(); mission = self.mission(case)
        self.populate(case, mission)
        sample = case.workspace.root(mission['id']) / 'output/sample_deliverable.md'
        sample.write_text(sample.read_text().replace('SAMPLE STATUS: DEMO',
                                                  'SAMPLE STATUS: REAL_CLIENT'))
        preflight, reviewer = self.review(case, mission, expect_preflight=True)
        self.assertEqual(reviewer.prompts, [])
        self.assertIn('REAL_CLIENT', str(preflight['issues']))

    def test_all_files_with_only_one_inspection_claim_still_require_revision(self):
        case = self.fixture()
        mission = self.mission(case)
        self.populate(case, mission)
        step, _ = self.review(case, mission, [REQUIRED[0]])
        self.assert_revise(mission, step)
        self.assertTrue(set(REQUIRED).issubset(step['review_context']['required_text_paths']))

    def test_required_files_need_a_nonempty_provenance_header_on_the_first_line(self):
        invalid = (
            '# Offer sheet\nNo provenance header.\n',
            '# Offer sheet\nPROVENANCE: declaration appears too late.\n',
            'PROVENANCE:   \nUnattributed body.\n',
            '\nPROVENANCE: declaration follows an empty first line.\n',
            'PROVENANCE: header alone is not a deliverable.\n   \n',
        )
        for content in invalid:
            with self.subTest(content=content):
                case = self.fixture()
                mission = self.mission(case)
                self.populate(case, mission)
                self.write(case, mission, REQUIRED[0], content)
                preflight, reviewer = self.review(case, mission, expect_preflight=True)
                self.assertEqual(reviewer.prompts, [])
                self.assertIn('provenance', str(preflight['issues']).lower())

    def test_empty_unreadable_and_incompletely_delivered_required_text_cannot_pass(self):
        for content in (b'', b'PROVENANCE: fixture\nInvalid UTF-8: \xff',
                        b'PROVENANCE: fixture\nNUL: \x00not-readable',
                        'PROVENANCE: fixture\n' + 'x' * 13000):
            with self.subTest(content_bytes=len(content)):
                case = self.fixture()
                mission = self.mission(case)
                self.populate(case, mission)
                self.write(case, mission, REQUIRED[3], content)
                if not content:
                    preflight, _ = self.review(case, mission, expect_preflight=True)
                    self.assertEqual(preflight['issues'], [
                        {'path': REQUIRED[3], 'problem': 'empty'},
                    ])
                else:
                    preflight, reviewer = self.review(case, mission, expect_preflight=True)
                    self.assertEqual(reviewer.prompts, [])
                    self.assertEqual(preflight['issues'][0]['path'], REQUIRED[3])

        # A file with a binary extension can be acknowledged as metadata in
        # ordinary QA, but cannot satisfy a declared text-deliverable contract.
        case = self.fixture()
        mission = self.mission(case)
        self.populate(case, mission)
        binary = 'output/required-preview.png'
        self.write(case, mission, binary, b'\x89PNG\r\n\x1a\nbinary fixture bytes')
        review = ReviewContext(case.workspace, mission['id'], {
            'id': 'qa', 'required_text_outputs': [binary],
        })
        review.record_prompt(review.snapshot)
        check = review.validate([*REQUIRED, binary])
        self.assertFalse(check['ok'])
        self.assertNotIn(binary, review.receipt['verified_text_paths'])

    def test_all_seven_current_reviewed_files_reach_approval_with_durable_host_proof(self):
        case = self.fixture()
        mission = self.mission(case)
        self.populate(case, mission)
        step, _ = self.review(case, mission)
        self.assertEqual(step['qa']['decision'], 'PASS')
        self.assertEqual(mission['status'], 'AWAITING_APPROVAL')
        self.assertEqual(mission['approval']['status'], 'PENDING')
        self.assertIsNone(mission.get('outbox_file'))
        self.assertTrue(case.engine._review_is_current(mission))
        saved_store = StateStore(case.store.path, test_engine.default_state)
        saved = next(row for row in saved_store.state['missions'] if row['id'] == mission['id'])
        saved_step = saved['steps'][-1]
        self.assertEqual(saved_step['review_context'], step['review_context'])
        qa = next(stage for stage in case.engine.workflows.get('service_offer_factory')['stages'] if stage['id'] == 'qa')
        self.assertTrue(ReviewContext.current_proof(case.workspace, saved, qa, saved_step))
        delivered = {row['path']: row for row in saved_step['review_context']['files']}
        for path in REQUIRED:
            actual = (case.workspace.root(mission['id']) / path).read_bytes()
            self.assertTrue(delivered[path]['complete'])
            self.assertEqual(delivered[path]['sha256'], hashlib.sha256(actual).hexdigest())

    def test_deleted_or_changed_required_file_invalidates_approval_and_shipping(self):
        for after_approval in (False, True):
            with self.subTest(after_approval=after_approval):
                case = self.fixture()
                mission = self.mission(case)
                self.populate(case, mission)
                self.review(case, mission)
                if after_approval:
                    case.engine.approve(mission['id'], 'Synthetic local fixture approval only.')
                    path = case.workspace.root(mission['id']) / REQUIRED[-1]
                    path.write_text(path.read_text() + '\nUnreviewed replacement bytes.\n')
                    provider = LocalReviewer([])
                    case.engine.provider = provider
                    result = case.engine.step(mission['id'])
                    self.assertTrue(result.get('review_required'), result)
                    self.assertEqual(provider.prompts, [])
                else:
                    (case.workspace.root(mission['id']) / REQUIRED[-1]).unlink()
                    with self.assertRaisesRegex(RuntimeError, '(?i)review|context|QA'):
                        case.engine.approve(mission['id'], 'Synthetic deleted-file fixture.')
                self.assertEqual(mission['approval']['status'], 'STALE')
                self.assertEqual(mission['next_stage_id'], 'qa')
                self.assertIsNone(mission.get('outbox_file'))

    def test_restart_cannot_approve_output_added_after_service_offer_qa(self):
        case = self.fixture(); mission = self.mission(case)
        self.populate(case, mission)
        step, _ = self.review(case, mission)
        self.assertEqual(step['qa']['decision'], 'PASS')
        self.assertEqual(mission['qa_feedback'], '')
        pending = copy.deepcopy(mission['approval']['snapshot'])

        loaded = StateStore(case.store.path, test_engine.default_state)
        restarted = test_engine.WorkflowEngine(
            loaded, case.workflows, case.permissions, case.artifacts, case.workspace,
            test_engine.SimulationProvider(), 'simulation', memory=case.memory,
            evidence=case.evidence,
        )
        saved = restarted._mission(mission['id'])
        self.assertEqual(saved['qa_feedback'], '')
        self.assertEqual(saved['approval']['snapshot'], pending)
        self.assertTrue(restarted._review_is_current(saved))

        # Every current service-offer output, including binary metadata, is now
        # a QA dependency even if it is outside the required text set.
        self.write(case, saved, 'output/unreviewed.bin', b'unreviewed fixture bytes')
        self.assertFalse(restarted._review_is_current(saved))
        self.assertNotEqual(pending, restarted._approval_snapshot(saved))
        with self.assertRaisesRegex(RuntimeError, 'current QA context evidence required'):
            restarted.approve(saved['id'], 'Synthetic local approval check only.')
        self.assertEqual(saved['approval']['status'], 'STALE')
        self.assertEqual(saved['next_stage_id'], 'qa')
        self.assertEqual(saved['status'], 'PAUSED')
        self.assertIsNone(saved.get('outbox_file'))
        self.assertFalse((case.workspace.root(saved['id']) / 'meta/approval_receipt.json').exists())
        again = StateStore(case.store.path, test_engine.default_state)
        persisted = next(row for row in again.state['missions'] if row['id'] == saved['id'])
        self.assertEqual(persisted['approval']['status'], 'STALE')
        self.assertEqual(persisted['next_stage_id'], 'qa')

    def test_quality_report_changed_after_qa_still_trips_approval_snapshot(self):
        case = self.fixture(); mission = self.mission(case)
        self.populate(case, mission)
        step, _ = self.review(case, mission)
        self.assertEqual(step['qa']['decision'], 'PASS')
        pending = copy.deepcopy(mission['approval']['snapshot'])
        report = case.workspace.root(mission['id']) / 'meta/quality_report.json'
        report.write_text(report.read_text() + '\n')
        self.assertTrue(case.engine._review_is_current(mission))
        self.assertNotEqual(pending, case.engine._approval_snapshot(mission))
        with self.assertRaisesRegex(RuntimeError, 'output snapshot changed since QA'):
            case.engine.approve(mission['id'], 'Synthetic stale-report check.')
        self.assertEqual(mission['approval']['status'], 'STALE')
        self.assertEqual(mission['next_stage_id'], 'qa')
        self.assertFalse((case.workspace.root(mission['id']) / 'meta/approval_receipt.json').exists())

    def test_preexisting_binary_output_requires_explicit_metadata_acknowledgment(self):
        case = self.fixture(); mission = self.mission(case)
        self.populate(case, mission)
        binary = 'output/preview.bin'
        target = self.write(case, mission, binary, b'Isolated binary fixture bytes')

        unacknowledged, _ = self.review(case, mission)
        self.assertEqual(unacknowledged['qa']['decision'], 'REVISE')
        self.assertNotEqual(mission['status'], 'AWAITING_APPROVAL')
        self.assertEqual(mission['approval']['status'], 'NOT_REQUESTED')
        self.assertIsNone(mission.get('outbox_file'))
        self.assertIn('binary output metadata requires explicit acknowledgment',
                      str(unacknowledged['qa']['host_gate']))

        acknowledged, _ = self.review(case, mission, [*REQUIRED, binary])
        self.assertEqual(acknowledged['qa']['decision'], 'PASS')
        self.assertEqual(mission['status'], 'AWAITING_APPROVAL')
        receipt = acknowledged['review_context']
        self.assertIn(binary, receipt['binary_metadata_paths'])
        self.assertNotIn(binary, receipt['verified_text_paths'])
        shown = next(row for row in receipt['files'] if row['path'] == binary)
        self.assertEqual(shown['sha256'], hashlib.sha256(target.read_bytes()).hexdigest())
        self.assertEqual(shown['kind'], 'binary_metadata')
        self.assertTrue(case.engine._review_is_current(mission))
        case.engine.approve(mission['id'], 'Synthetic metadata-only approval check.')
        self.assertEqual(mission['approval']['status'], 'APPROVED')
        self.assertIsNone(mission.get('outbox_file'))

    def test_shipping_bundle_labels_binary_as_metadata_only(self):
        case = self.fixture(); mission = self.mission(case)
        self.populate(case, mission)
        binary = 'output/preview.bin'
        payload = b'Isolated preview bytes; no semantic binary review'
        self.write(case, mission, binary, payload)
        qa, _ = self.review(case, mission, [*REQUIRED, binary])
        self.assertEqual(qa['qa']['decision'], 'PASS')
        case.engine.approve(mission['id'], 'Synthetic local fixture approval only.')
        case.engine.provider = SimulationProvider()
        result = case.engine.step(mission['id'])
        self.assertNotIn('error', result, result)
        self.assertEqual(mission['status'], 'COMPLETE')
        with zipfile.ZipFile(case.base / 'outbox' / mission['outbox_file']) as archive:
            self.assertEqual(archive.read(binary), payload)
            manifest = json.loads(archive.read('bundle_manifest.json'))
            scope = manifest['output_review_scope']
            self.assertEqual(scope['binary_metadata_only_paths'], [binary])
            self.assertEqual(scope['qa_verified_text_paths'], sorted(REQUIRED))
            self.assertEqual(scope['unclassified_output_paths'], [])
            readme = archive.read('README.md').decode('utf-8')
            self.assertIn('Binary output metadata only', readme)
            self.assertIn('text QA did not semantically inspect content', readme)
            self.assertIn(binary, readme)

    def test_clean_service_offer_qa_snapshot_can_be_approved_after_restart(self):
        case = self.fixture(); mission = self.mission(case)
        self.populate(case, mission)
        step, _ = self.review(case, mission)
        self.assertEqual(step['qa']['decision'], 'PASS')
        pending = copy.deepcopy(mission['approval']['snapshot'])
        loaded = StateStore(case.store.path, test_engine.default_state)
        restarted = test_engine.WorkflowEngine(
            loaded, case.workflows, case.permissions, case.artifacts, case.workspace,
            test_engine.SimulationProvider(), 'simulation', memory=case.memory,
            evidence=case.evidence,
        )
        saved = restarted._mission(mission['id'])
        self.assertEqual(saved['qa_feedback'], '')
        self.assertEqual(saved['approval']['snapshot'], pending)
        self.assertTrue(restarted._review_is_current(saved))
        restarted.approve(saved['id'], 'Synthetic local approval check only.')
        self.assertEqual(saved['approval']['status'], 'APPROVED')
        self.assertEqual(saved['approval']['snapshot'], pending)
        self.assertEqual(saved['next_stage_id'], 'ship')
        self.assertIsNone(saved.get('outbox_file'))

        approved_store = StateStore(case.store.path, test_engine.default_state)
        provider = LocalReviewer([])
        shipping_engine = test_engine.WorkflowEngine(
            approved_store, case.workflows, case.permissions, case.artifacts,
            case.workspace, provider, 'simulation', memory=case.memory,
            evidence=case.evidence,
        )
        approved = shipping_engine._mission(saved['id'])
        sample = case.workspace.root(approved['id']) / 'output/sample_deliverable.md'
        sample.write_text(sample.read_text() + '\nUnreviewed replacement bytes.\n')
        result = shipping_engine.step(approved['id'])
        self.assertTrue(result.get('review_required'), result)
        self.assertEqual(provider.prompts, [])
        self.assertEqual(approved['approval']['status'], 'STALE')
        self.assertEqual(approved['next_stage_id'], 'qa')
        self.assertIsNone(approved.get('outbox_file'))

    def test_declared_files_are_prioritized_over_many_unrelated_input_previews(self):
        case = self.fixture()
        mission = self.mission(case)
        self.populate(case, mission)
        for index in range(32):
            self.write(case, mission, f'input/early-{index:02}.txt', f'Unrelated local fixture {index}.\n')
        step, reviewer = self.review(case, mission)
        self.assert_revise(mission, step)
        self.assertGreater(step['review_context']['omitted_file_count'], 0)
        self.assertTrue(set(REQUIRED).issubset(step['review_context']['verified_text_paths']))
        for path in REQUIRED:
            self.assertIn(path, reviewer.contexts[-1]['workspace_snapshot'])
            self.assertIn((case.workspace.root(mission['id']) / path).read_text(),
                          reviewer.contexts[-1]['workspace_snapshot'])

    def test_registry_validates_the_trusted_file_contract_before_any_mission_work(self):
        workflow = json.loads((ROOT / 'config/workflows/service_offer_factory.json').read_text())
        qa = next(stage for stage in workflow['stages'] if stage['id'] == 'qa')
        self.assertEqual(set(qa.get('required_text_outputs', [])), set(REQUIRED))
        self.assertIs(qa.get('require_output_provenance'), True)
        invalid_paths = [None, 'output/offer_sheet.md', [], [REQUIRED[0], REQUIRED[0]],
                         [None], [123], ['output/../qa/report.md'], ['/output/offer.md'],
                         ['plans/not-an-output.md'], ['output\\offer.md'], ['output//offer.md'],
                         ['output/./offer.md'], ['output/C:offer.md'],
                         [f'output/extra-{index}.md' for index in range(25)]]
        variants = [('required_text_outputs', value) for value in invalid_paths]
        variants += [('require_output_provenance', value) for value in ('yes', 1, None, [])]
        for field, value in variants:
            with self.subTest(field=field, value=value), tempfile.TemporaryDirectory() as tmp:
                altered = copy.deepcopy(workflow)
                stage = next(row for row in altered['stages'] if row['id'] == 'qa')
                stage[field] = value
                target = Path(tmp) / 'service_offer_factory.json'
                target.write_text(json.dumps(altered))
                with self.assertRaises(ValueError):
                    WorkflowRegistry(Path(tmp))
        altered = copy.deepcopy(workflow)
        build = next(stage for stage in altered['stages'] if stage['id'] == 'build')
        build['required_text_outputs'] = [REQUIRED[0]]
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / 'service_offer_factory.json').write_text(json.dumps(altered))
            with self.assertRaises(ValueError):
                WorkflowRegistry(Path(tmp))


if __name__ == '__main__':
    unittest.main()
