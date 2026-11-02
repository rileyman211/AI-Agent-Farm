"""Physical completeness of an existing service offer precedes owner approval."""

import copy
import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from engine.review_context import ReviewContext
from engine.state import StateStore
from engine.workflows import WorkflowRegistry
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
                       + ('SAMPLE STATUS: DEMO\n' if path == 'output/sample_deliverable.md' else '') +
                       '# Local packet fixture\n' + path + '\n'
                       'This file exists only to exercise the physical review and approval contract.\n')

    def test_unlabeled_sample_cannot_be_accepted_as_demo_or_real_client_proof(self):
        case = self.fixture(); mission = self.mission(case)
        self.populate(case, mission)
        sample = case.workspace.root(mission['id']) / 'output/sample_deliverable.md'
        sample.write_text(sample.read_text().replace('SAMPLE STATUS: DEMO\n', ''))
        step, reviewer = self.review(case, mission)
        self.assert_revise(mission, step)
        self.assertIn('sample status', str(step['qa']['host_gate']).lower())
        self.assertIn('sample status', reviewer.prompts[-1].lower())
        self.assertFalse(step['review_context']['service_offer_preflight']['ok'])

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
                step, _ = self.review(case, mission)
                self.assert_revise(mission, step)

    def test_real_client_sample_without_named_current_source_cannot_pass(self):
        case = self.fixture(); mission = self.mission(case)
        self.populate(case, mission)
        sample = case.workspace.root(mission['id']) / 'output/sample_deliverable.md'
        sample.write_text(sample.read_text().replace('SAMPLE STATUS: DEMO', 'SAMPLE STATUS: REAL_CLIENT'))
        step, _ = self.review(case, mission)
        self.assert_revise(mission, step)

    def test_status_buried_after_header_window_does_not_satisfy_preflight(self):
        case = self.fixture(); mission = self.mission(case)
        self.populate(case, mission)
        sample = case.workspace.root(mission['id']) / 'output/sample_deliverable.md'
        sample.write_text(sample.read_text().replace('SAMPLE STATUS: DEMO\n', '')
                          + '\n'.join(['Non-status body line.'] * 12)
                          + '\nSAMPLE STATUS: DEMO\n')
        step, _ = self.review(case, mission)
        self.assert_revise(mission, step)

    def test_real_client_status_cannot_contradict_demo_only_plan(self):
        case = self.fixture(); mission = self.mission(case)
        self.populate(case, mission)
        self.write(case, mission, 'input/buyer_evidence.md', 'Synthetic client-source fixture.\n')
        sample = case.workspace.root(mission['id']) / 'output/sample_deliverable.md'
        sample.write_text(sample.read_text().replace('SAMPLE STATUS: DEMO',
                             'SAMPLE STATUS: REAL_CLIENT\nSOURCE EVIDENCE: input/buyer_evidence.md'))
        step, _ = self.review(case, mission, [*REQUIRED, 'input/buyer_evidence.md'])
        self.assert_revise(mission, step)
        self.assertIn('contradicts DEMO_ONLY', str(step['qa']['host_gate']))

    def test_named_source_still_requires_watchdog_to_inspect_current_text(self):
        case = self.fixture(); mission = self.mission(case)
        self.populate(case, mission)
        self.write(case, mission, 'input/buyer_evidence.md',
                   'Synthetic source fixture; authenticity is not certified.\n')
        plan = case.workspace.root(mission['id']) / 'plans/service_offer_plan.md'
        plan.write_text(plan.read_text().replace('EVIDENCE STATUS: DEMO_ONLY',
                             'EVIDENCE STATUS: SOURCED\nSOURCE EVIDENCE: input/buyer_evidence.md'))
        sample = case.workspace.root(mission['id']) / 'output/sample_deliverable.md'
        sample.write_text(sample.read_text().replace('SAMPLE STATUS: DEMO',
                             'SAMPLE STATUS: REAL_CLIENT\nSOURCE EVIDENCE: input/buyer_evidence.md'))
        step, _ = self.review(case, mission)
        self.assert_revise(mission, step)
        self.assertTrue(step['review_context']['service_offer_preflight']['ok'])

        mission['next_stage_id'] = 'qa'
        step, _ = self.review(case, mission, [*REQUIRED, 'input/buyer_evidence.md'])
        self.assertEqual(step['qa']['decision'], 'PASS')
        self.assertEqual(mission['approval']['status'], 'PENDING')

    def review(self, case, mission, claims=REQUIRED):
        mission.update(status='PAUSED', next_stage_id='qa', approval={'status': 'NOT_REQUESTED'})
        reviewer = LocalReviewer([*claims, 'plans/service_offer_plan.md'])
        case.engine.provider = reviewer
        result = case.engine.step(mission['id'])
        self.assertNotIn('error', result, result)
        step = mission['steps'][-1]
        self.assertEqual(step['agent_id'], 'watchdog')
        return step, reviewer

    def assert_revise(self, mission, step):
        self.assertEqual(step['qa']['decision'], 'REVISE')
        self.assertEqual(mission['next_stage_id'], 'build')
        self.assertEqual(mission['approval']['status'], 'NOT_REQUESTED')
        self.assertNotEqual(mission['status'], 'AWAITING_APPROVAL')
        self.assertIsNone(mission.get('outbox_file'))

    def test_one_file_or_any_missing_required_file_routes_back_to_forge(self):
        variants = [tuple(path for path in REQUIRED if path != missing) for missing in REQUIRED]
        variants.append((REQUIRED[0],))
        for paths in variants:
            with self.subTest(present=paths):
                case = self.fixture()
                mission = self.mission(case)
                self.populate(case, mission, paths)
                step, reviewer = self.review(case, mission, paths)
                self.assert_revise(mission, step)
                self.assertIn('HOST REQUIRED TEXT OUTPUTS', reviewer.prompts[-1])
                for required_path in REQUIRED:
                    self.assertIn(required_path, reviewer.prompts[-1])
                for missing in set(REQUIRED) - set(paths):
                    self.assertIn(missing, step['review_context']['required_text_paths'])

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
                step, _ = self.review(case, mission)
                self.assert_revise(mission, step)

    def test_empty_unreadable_and_incompletely_delivered_required_text_cannot_pass(self):
        for content in (b'', b'PROVENANCE: fixture\nInvalid UTF-8: \xff',
                        b'PROVENANCE: fixture\nNUL: \x00not-readable',
                        'PROVENANCE: fixture\n' + 'x' * 13000):
            with self.subTest(content_bytes=len(content)):
                case = self.fixture()
                mission = self.mission(case)
                self.populate(case, mission)
                self.write(case, mission, REQUIRED[3], content)
                step, _ = self.review(case, mission)
                self.assert_revise(mission, step)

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
