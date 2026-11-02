"""A syntax-recovered QA decision still needs the current physical review input."""
import hashlib
import json
import unittest

from engine.providers import ProviderResult
from engine.provider_context import ProviderContextError, admit_ollama_prompt
from engine.review_context import ReviewContext
from engine.state import StateStore
from tests import test_engine
from tests import test_service_offer_source_review as fixtures
from tests import test_service_offer_required_files as offer_fixtures
from tests.test_watchdog_context_evidence import LocalReviewer


class RepairReviewer(LocalReviewer):
    def __init__(self, paths, *, malformed=1, refuse_oversize=False, **kwargs):
        super().__init__(paths, **kwargs)
        self.malformed = malformed
        self.refuse_oversize = refuse_oversize
        self.refused_prompts = []

    def generate(self, prompt, *, context=None):
        context = context or {}
        if self.refuse_oversize and context.get('json_repair_attempt'):
            try:
                admit_ollama_prompt(prompt, 'UNEXECUTED_REPAIR_FIXTURE', env={})
            except ProviderContextError:
                self.refused_prompts.append(prompt)
                raise  # Admission occurs before the simulated generation.
        result = super().generate(prompt, context=context)
        if len(self.action_batches) < len(self.prompts) <= len(self.action_batches) + self.malformed:
            return ProviderResult(text='{"decision":"PASS","writes":[', input_tokens=3,
                                  output_tokens=2, metadata={'provider': self.name})
        return result


class WatchdogJSONRepairContextTests(unittest.TestCase):
    def fixture(self, **provider_options):
        helper = fixtures.ServiceOfferSourceReviewTests('runTest')
        self.addCleanup(helper.doCleanups)
        case, mission, claims = helper.fixture()
        mission.update(next_stage_id='qa', status='PAUSED', approval={'status': 'NOT_REQUESTED'})
        records = offer_fixtures.ServiceOfferRequiredFilesTests('runTest').file_reviews(case, mission)
        provider = RepairReviewer(claims, extra={'file_reviews': records}, **provider_options)
        case.engine.provider = provider
        return case, mission, provider

    def test_legacy_repaired_proof_cannot_approve_or_ship_after_upgrade(self):
        for approved in (False, True):
            for marker in (None, True, 0, '1'):
                with self.subTest(approved=approved, marker=marker):
                    case, mission, provider = self.fixture()
                    case.engine.step(mission['id'])
                    if approved:
                        case.engine.approve(mission['id'], 'Synthetic prior approval.')
                    step = mission['steps'][-1]
                    receipt = step['review_context']
                    if marker is None:
                        receipt.pop('json_repair_context_version', None)
                    else:
                        receipt['json_repair_context_version'] = marker
                    # Reproduce a persisted legacy record, not merely a mismatch
                    # between state and its physical host receipt.
                    receipt['semantic_prompt_sha256'] = hashlib.sha256(provider.prompts[0].encode()).hexdigest()
                    step['provider_metadata'].update(json_repair_compact=True)
                    path = case.workspace.root(mission['id']) / f"meta/review_context_qa_{step['attempt']}.json"
                    path.write_text(json.dumps(receipt))
                    case.store.save()
                    stage = next(s for s in case.workflows.get('service_offer_factory')['stages'] if s['id']=='qa')
                    self.assertFalse(ReviewContext.current_proof(case.workspace, mission, stage, step))
                    if approved:
                        next_provider = LocalReviewer([])
                        case.engine.provider = next_provider
                        result = case.engine.step(mission['id'])
                        self.assertTrue(result.get('review_required'), result)
                        self.assertEqual(next_provider.prompts, [])
                    else:
                        with self.assertRaisesRegex(RuntimeError, '(?i)review|context|QA'):
                            case.engine.approve(mission['id'], 'Must refuse legacy compact repair.')
                    self.assertEqual(mission['next_stage_id'], 'qa')
                    self.assertIsNone(mission.get('outbox_file'))

    def test_unrepaired_current_review_does_not_require_a_syntax_repair_marker(self):
        case, mission, provider = self.fixture(malformed=0)
        case.engine.step(mission['id'])
        self.assertTrue(case.engine._review_is_current(mission))
        self.assertNotIn('json_repair_context_version', mission['steps'][-1]['review_context'])
        case.engine.approve(mission['id'], 'Ordinary synthetic review remains valid.')

    def test_malformed_repair_history_cannot_masquerade_as_an_unrepaired_review(self):
        case, mission, provider = self.fixture()
        case.engine.step(mission['id'])
        step = mission['steps'][-1]
        stage = next(s for s in case.workflows.get('service_offer_factory')['stages'] if s['id']=='qa')
        for metadata in ([], False, 0, '', None):
            with self.subTest(metadata=metadata):
                step['provider_metadata'] = metadata
                self.assertFalse(ReviewContext.current_proof(case.workspace, mission, stage, step))

    def test_each_syntax_repair_delivers_the_full_brief_sources_outputs_and_exact_receipt(self):
        for malformed in (1, 2):
            with self.subTest(malformed=malformed):
                case, mission, provider = self.fixture(malformed=malformed)
                result = case.engine.step(mission['id'])
                self.assertNotIn('error', result, result)
                step = mission['steps'][-1]
                self.assertEqual(mission['status'], 'AWAITING_APPROVAL')
                self.assertEqual(len(provider.prompts), malformed + 1)
                root = case.workspace.root(mission['id'])
                for prompt in provider.prompts[1:]:
                    self.assertIn(provider.prompts[0], prompt)
                    self.assertIn(mission['brief'], prompt)
                    for path in (*fixtures.REQUIRED, fixtures.PLAN, fixtures.SOURCE):
                        self.assertIn((root / path).read_text(), prompt)
                self.assertEqual(step['review_context']['semantic_prompt_sha256'],
                                 hashlib.sha256(provider.prompts[-1].encode()).hexdigest())
                self.assertFalse(step['provider_metadata']['json_repair_compact'])
                self.assertTrue(step['provider_metadata']['json_repair_full_review_context'])
                # Retry two reuses the same complete semantic input, not retry one's
                # already-expanded wrapper (which would grow on each attempt).
                if malformed == 2:
                    self.assertEqual(len(provider.prompts[-1]), len(provider.prompts[-2]))
                self.assertTrue(case.engine._review_is_current(mission))
                saved = StateStore(case.store.path, test_engine.default_state)
                restored = next(m for m in saved.state['missions'] if m['id'] == mission['id'])
                stage = next(s for s in case.workflows.get('service_offer_factory')['stages'] if s['id'] == 'qa')
                self.assertTrue(ReviewContext.current_proof(case.workspace, restored, stage, restored['steps'][-1]))

    def test_tool_read_source_context_is_retained_in_the_syntax_repair(self):
        action = {'tool': 'fs.read', 'path': fixtures.SOURCE}
        case, mission, provider = self.fixture(actions=[action])
        case.engine.power.grant('watchdog', 'ELEVATED', mission['id'], reason='Isolated read-only fixture')
        source = (case.workspace.root(mission['id']) / fixtures.SOURCE).read_text()
        result = case.engine.step(mission['id'])
        self.assertNotIn('error', result, result)
        self.assertEqual(len(provider.prompts), 3)
        self.assertIn(provider.prompts[1], provider.prompts[-1])
        self.assertIn('HOST TOOL RESULTS', provider.prompts[-1])
        self.assertIn(json.dumps(source)[1:-1], provider.prompts[-1])
        step = mission['steps'][-1]
        self.assertEqual(step['qa']['decision'], 'PASS')
        row = next(r for r in step['review_context']['files'] if r['path'] == fixtures.SOURCE)
        self.assertTrue(row['complete'])
        self.assertEqual(row['via'], 'host_fs_read')
        self.assertEqual(step['review_context']['semantic_prompt_sha256'],
                         hashlib.sha256(provider.prompts[-1].encode()).hexdigest())

    def test_repair_that_exceeds_default_input_refuses_before_second_generation(self):
        # Initial call is a synthetic non-Ollama fixture. The repair probes the
        # actual conservative admission function; no HTTP/model is used.
        case, mission, provider = self.fixture(refuse_oversize=True)
        result = case.engine.step(mission['id'])
        self.assertIn('context_admission_blocked:', str(result).lower())
        self.assertEqual(len(provider.prompts), 1)
        self.assertEqual(len(provider.refused_prompts), 1)
        self.assertIn(provider.prompts[0], provider.refused_prompts[0])
        self.assertEqual(mission['status'], 'FAILED')
        self.assertNotEqual(mission['approval']['status'], 'PENDING')
        self.assertIsNone(mission.get('outbox_file'))
        self.assertFalse(case.engine._review_is_current(mission))

    def test_source_drift_during_repair_cannot_use_earlier_complete_delivery(self):
        case, mission, provider = self.fixture()
        path = case.workspace.root(mission['id']) / fixtures.SOURCE
        def mutate_during_repair():
            if provider.contexts[-1].get('json_repair_attempt'):
                path.write_text('Changed after the supplied review snapshot.\n')
        provider.before_final = mutate_during_repair
        result = case.engine.step(mission['id'])
        self.assertNotIn('error', result, result)
        step = mission['steps'][-1]
        self.assertEqual(step['qa']['decision'], 'REVISE')
        self.assertEqual(mission['next_stage_id'], 'build')
        self.assertNotEqual(mission['approval']['status'], 'PENDING')
        self.assertIsNone(mission.get('outbox_file'))
        self.assertEqual(step['review_context']['semantic_prompt_sha256'],
                         hashlib.sha256(provider.prompts[-1].encode()).hexdigest())


if __name__ == '__main__':
    unittest.main()
