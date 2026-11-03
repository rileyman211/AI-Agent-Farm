"""An offer review must inspect its physical source handoff before owner approval."""
import copy
import json
from pathlib import Path
import tempfile
import unittest

from engine.review_context import ReviewContext
from engine.state import StateStore
from engine.workflows import WorkflowRegistry
from tests import test_engine
from tests import test_service_offer_required_files as offer_fixtures
from tests.test_watchdog_context_evidence import LocalReviewer


PLAN = 'plans/service_offer_plan.md'
SOURCE = 'input/buyer_evidence.txt'
REQUIRED = offer_fixtures.REQUIRED


class ServiceOfferSourceReviewTests(unittest.TestCase):
    def fixture(self):
        helper = offer_fixtures.ServiceOfferRequiredFilesTests('runTest')
        self.addCleanup(helper.doCleanups)
        case = helper.fixture()
        mission = case.engine.create_mission(
            'Existing promo-copy fixture', 'USER BRIEF: preserve the supplied $49 scope; no invented results.',
            'service_offer_factory', 'manual',
            inputs=[{'name': 'buyer_evidence.txt', 'content': 'SOURCE FACT: current price $49; demand unverified.\n'}])
        helper.populate(case, mission)
        claims = [*REQUIRED, PLAN, SOURCE]
        claims += [row['sidecar_path'] for row in mission['ingestion'] if row.get('sidecar_path')]
        return case, mission, claims

    def review(self, case, mission, claims, *, before_final=None):
        mission.update(next_stage_id='qa', status='PAUSED', approval={'status': 'NOT_REQUESTED'})
        records = offer_fixtures.ServiceOfferRequiredFilesTests('runTest').file_reviews(case, mission)
        reviewer = LocalReviewer(claims, before_final=before_final,
                                 extra={'file_reviews': records})
        case.engine.provider = reviewer
        result = case.engine.step(mission['id'])
        self.assertNotIn('error', result, result)
        return mission['steps'][-1], reviewer

    def rejected(self, mission, step):
        self.assertEqual(step['qa']['decision'], 'REVISE')
        self.assertEqual(mission['next_stage_id'], 'build')
        self.assertEqual(mission['approval']['status'], 'NOT_REQUESTED')
        self.assertIsNone(mission.get('outbox_file'))

    def test_output_only_pass_cannot_skip_supplied_evidence_or_vector_plan(self):
        case, mission, claims = self.fixture()
        step, reviewer = self.review(case, mission, REQUIRED)
        self.rejected(mission, step)
        for path in (SOURCE, PLAN):
            self.assertIn(path, step['review_context']['required_text_paths'])
            self.assertIn(path, reviewer.prompts[-1])
            self.assertNotIn(path, step['review_context']['verified_text_paths'])
        self.assertIn(mission['brief'], reviewer.prompts[-1])
        self.assertNotIn(mission['brief'], json.dumps(step['review_context']))

    def test_missing_plan_or_staged_input_cannot_disappear_before_qa_snapshot(self):
        for missing in (PLAN, SOURCE):
            with self.subTest(missing=missing):
                case, mission, claims = self.fixture()
                (case.workspace.root(mission['id']) / missing).unlink()
                if missing == PLAN:
                    mission.update(next_stage_id='qa', status='PAUSED',
                                   approval={'status': 'NOT_REQUESTED'})
                    reviewer = LocalReviewer([p for p in claims if p != missing])
                    case.engine.provider = reviewer
                    result = case.engine.step(mission['id'])
                    self.assertTrue(result['artifact_preflight_blocked'])
                    self.assertEqual(mission['artifact_preflight']['issues'], [
                        {'path': PLAN, 'problem': 'missing'},
                    ])
                    self.assertEqual(mission['next_stage_id'], 'route')
                    self.assertEqual(mission['steps'], [])
                    self.assertEqual(mission['tokens_used'], 0)
                    self.assertEqual(reviewer.prompts, [])
                    self.assertEqual(mission['approval']['status'], 'NOT_REQUESTED')
                    self.assertIsNone(mission.get('outbox_file'))
                else:
                    step, _ = self.review(case, mission, [p for p in claims if p != missing])
                    self.rejected(mission, step)
                    self.assertIn(missing, step['review_context']['required_text_paths'])

    def test_current_complete_source_review_survives_state_reload_with_host_proof(self):
        case, mission, claims = self.fixture()
        step, reviewer = self.review(case, mission, claims)
        self.assertEqual(step['qa']['decision'], 'PASS')
        self.assertEqual(mission['status'], 'AWAITING_APPROVAL')
        self.assertTrue(case.engine._review_is_current(mission))
        saved = StateStore(case.store.path, test_engine.default_state)
        reloaded = next(row for row in saved.state['missions'] if row['id'] == mission['id'])
        stage = next(row for row in case.workflows.get('service_offer_factory')['stages'] if row['id'] == 'qa')
        self.assertTrue(ReviewContext.current_proof(case.workspace, reloaded, stage, reloaded['steps'][-1]))
        self.assertTrue(set(claims).issubset(step['review_context']['verified_text_paths']))
        receipt = case.workspace.root(mission['id']) / f"meta/review_context_qa_{step['attempt']}.json"
        self.assertEqual(json.loads(receipt.read_text()), step['review_context'])
        self.assertEqual(mission['approval']['status'], 'PENDING')
        self.assertIsNone(mission['outbox_file'])

    def test_unreadable_binary_empty_and_truncated_sources_cannot_use_metadata_as_review(self):
        for value in (b'', b'not valid UTF8\xff', b'x' * 13001):
            with self.subTest(value_bytes=len(value)):
                case, mission, claims = self.fixture()
                (case.workspace.root(mission['id']) / SOURCE).write_bytes(value)
                step, _ = self.review(case, mission, claims)
                self.rejected(mission, step)
        case, mission, claims = self.fixture()
        binary = case.workspace.root(mission['id']) / 'input/source.png'
        binary.write_bytes(b'\x89PNG\r\n\x1a\nnot a text source')
        step, _ = self.review(case, mission, [*claims, 'input/source.png'])
        self.rejected(mission, step)
        self.assertIn('input/source.png', step['review_context']['failures'][0])

    def test_source_or_brief_change_during_generation_refuses_returned_pass(self):
        for mutation in ('source', 'brief', 'new_source'):
            with self.subTest(mutation=mutation):
                case, mission, claims = self.fixture()
                def change():
                    if mutation == 'brief':
                        mission['brief'] += ' Changed owner scope.'
                    else:
                        path = SOURCE if mutation == 'source' else 'input/new_evidence.md'
                        (case.workspace.root(mission['id']) / path).write_text('New unreviewed evidence.\n')
                step, _ = self.review(case, mission, claims, before_final=change)
                self.rejected(mission, step)

    def test_source_deletion_edit_addition_brief_and_inventory_drift_block_approval_and_shipping(self):
        for after_approval in (False, True):
            for mutation in ('delete', 'edit', 'add', 'brief', 'inventory', 'revision'):
                with self.subTest(after_approval=after_approval, mutation=mutation):
                    case, mission, claims = self.fixture()
                    self.review(case, mission, claims)
                    if after_approval:
                        case.engine.approve(mission['id'], 'Synthetic fixture only.')
                    path = case.workspace.root(mission['id']) / SOURCE
                    if mutation == 'delete': path.unlink()
                    elif mutation == 'edit': path.write_text('Changed source.\n')
                    elif mutation == 'add': (path.parent / 'late.md').write_text('New source.\n')
                    elif mutation == 'brief': mission['brief'] += ' Unreviewed scope.'
                    elif mutation == 'inventory': mission['input_files'] = []
                    else: mission['revision_count'] += 1
                    provider = LocalReviewer([])
                    case.engine.provider = provider
                    if after_approval:
                        result = case.engine.step(mission['id'])
                        self.assertTrue(result.get('review_required'), result)
                        self.assertEqual(provider.prompts, [])
                    else:
                        with self.assertRaisesRegex(RuntimeError, '(?i)review|context|QA'):
                            case.engine.approve(mission['id'], 'Must refuse changed source scope.')
                    self.assertEqual(mission['next_stage_id'], 'qa')
                    self.assertEqual(mission['approval']['status'], 'STALE')
                    self.assertIsNone(mission.get('outbox_file'))

    def test_legacy_or_model_supplied_source_flags_do_not_create_host_receipt(self):
        case, mission, claims = self.fixture()
        step, _ = self.review(case, mission, claims)
        stage = next(row for row in case.workflows.get('service_offer_factory')['stages'] if row['id'] == 'qa')
        self.assertTrue(ReviewContext.current_proof(case.workspace, mission, stage, step))
        for key in ('require_source_review', 'required_source_paths', 'mission_context_sha256'):
            altered = copy.deepcopy(step)
            altered['review_context'].pop(key)
            receipt = case.workspace.root(mission['id']) / f"meta/review_context_qa_{step['attempt']}.json"
            receipt.write_text(json.dumps(altered['review_context']))
            self.assertFalse(ReviewContext.current_proof(case.workspace, mission, stage, altered))
        receipt.write_text(json.dumps(step['review_context']))
        self.assertTrue(ReviewContext.current_proof(case.workspace, mission, stage, step))

    def test_bad_source_contract_rejected_and_unrelated_workflow_remains_unchanged(self):
        case, mission, claims = self.fixture()
        workflow = copy.deepcopy(case.workflows.get('service_offer_factory'))
        for value in ('yes', 1, None, []):
            with self.subTest(value=value), tempfile.TemporaryDirectory() as tmp:
                altered = copy.deepcopy(workflow)
                next(row for row in altered['stages'] if row['id'] == 'qa')['require_source_review'] = value
                (Path(tmp) / 'invalid.json').write_text(json.dumps(altered))
                with self.assertRaises(ValueError): WorkflowRegistry(Path(tmp))
        workflow['stages'][0]['require_source_review'] = True
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / 'invalid.json').write_text(json.dumps(workflow))
            with self.assertRaises(ValueError): WorkflowRegistry(Path(tmp))
        self.assertNotIn('require_source_review', next(row for row in case.workflows.get('core_handoff')['stages'] if row['id'] == 'qa'))


if __name__ == '__main__':
    unittest.main()
