"""The existing verified production pack must review its physical source handoff."""
import json
from pathlib import Path
import unittest

from engine.packs import WorkflowPackRegistry
from engine.providers import BaseProvider, ProviderResult, SimulationProvider
from engine.review_context import ReviewContext
from engine.state import StateStore
from tests import test_engine
from tests.test_watchdog_context_evidence import LocalReviewer


ROOT = Path(__file__).resolve().parents[1]
SOURCE = 'input/brief.txt'
FACTS = 'intelligence/intake.md'
PLAN = 'plans/production_plan.md'
OUTPUT = 'output/customer_copy.md'
CLAIMS = [SOURCE, FACTS, PLAN, OUTPUT]


class CompleteProducer(BaseProvider):
    name = 'verified-production-local-fixture'
    model = 'NO_NETWORK'

    def generate(self, prompt, *, context=None):
        agent = context['agent_id']
        path, body = {
            'oracle': (FACTS, 'PROVENANCE: supplied brief.txt\nSaturday hours are 8 a.m.–2 p.m.; no discount supplied.\n'),
            'vector': (PLAN, 'PROVENANCE: supplied brief and intake\nWrite customer_copy.md with the supplied hours; no added offer.\n'),
            'forge': (OUTPUT, 'PROVENANCE: supplied fictional brief\nVisit our fictional café Saturday, 8 a.m.–2 p.m.\n'),
        }[agent]
        return ProviderResult(text=json.dumps({'summary': 'Local fixture stage',
            'writes': [{'path': path, 'content': body}]}), metadata={'provider': self.name})


class VerifiedProductionSourceReviewTests(unittest.TestCase):
    def fixture(self, source='Fictional café: Saturday 8 a.m.–2 p.m.; no discount.\n', provider=None):
        case = test_engine.EngineTests('runTest')
        case.setUp()
        self.addCleanup(case.tearDown)
        compiled = WorkflowPackRegistry(ROOT / 'config/workflow_packs.json').compile(
            'verified_production', {'subject': 'Source-bound customer copy',
                                    'instructions': 'Use the complete supplied brief. Preserve the requested output names.'})
        case.engine.provider = provider or CompleteProducer()
        mission = case.engine.create_mission(compiled['title'], compiled['brief'],
            compiled['workflow_id'], 'manual', inputs=[{'name': 'brief.txt', 'content': source}],
            workflow_pack=compiled)
        if provider is None:
            for _ in range(3):
                result = case.engine.step(mission['id'])
                self.assertNotIn('error', result, result)
            self.assertEqual(mission['next_stage_id'], 'qa')
        return case, mission

    def review(self, case, mission, paths):
        case.engine.provider = LocalReviewer(paths)
        result = case.engine.step(mission['id'])
        self.assertNotIn('error', result, result)
        return mission['steps'][-1]

    def refuses_approval(self, mission, step):
        self.assertEqual(step['qa']['decision'], 'REVISE')
        self.assertEqual(mission['next_stage_id'], 'build')
        self.assertNotEqual(mission['status'], 'AWAITING_APPROVAL')
        self.assertEqual(mission['approval']['status'], 'NOT_REQUESTED')
        self.assertIsNone(mission['outbox_file'])

    def test_output_only_pass_cannot_skip_supplied_brief_and_handoff(self):
        case, mission = self.fixture()
        step = self.review(case, mission, [OUTPUT])
        self.refuses_approval(mission, step)
        self.assertTrue(set(CLAIMS).issubset(step['review_context']['required_text_paths']))

    def test_each_unclaimed_current_source_blocks_an_otherwise_complete_pass(self):
        for omitted in (SOURCE, FACTS, PLAN):
            with self.subTest(omitted=omitted):
                case, mission = self.fixture()
                step = self.review(case, mission, [p for p in CLAIMS if p != omitted])
                self.refuses_approval(mission, step)
                self.assertIn(omitted, step['review_context']['required_text_paths'])

    def test_truncated_unclaimed_brief_cannot_hide_behind_complete_outputs(self):
        case, mission = self.fixture(source='x' * 13000 + '\nSource tail must not be guessed.\n')
        step = self.review(case, mission, [FACTS, PLAN, OUTPUT])
        self.refuses_approval(mission, step)
        receipt = next(row for row in step['review_context']['files'] if row['path'] == SOURCE)
        self.assertFalse(receipt['complete'])
        self.assertEqual(step['review_context']['max_chars_each'], 12000)

    def test_deleted_vector_handoff_remains_an_explicit_review_dependency(self):
        case, mission = self.fixture()
        (case.workspace.root(mission['id']) / PLAN).unlink()
        step = self.review(case, mission, [SOURCE, FACTS, OUTPUT])
        self.refuses_approval(mission, step)
        self.assertIn(PLAN, step['review_context']['required_text_paths'])

    def test_complete_current_source_review_passes_and_survives_state_reload(self):
        case, mission = self.fixture()
        step = self.review(case, mission, CLAIMS)
        self.assertEqual(step['qa']['decision'], 'PASS')
        self.assertEqual(mission['status'], 'AWAITING_APPROVAL')
        self.assertEqual(mission['approval']['status'], 'PENDING')
        self.assertTrue(step['review_context'].get('require_source_review', False))
        self.assertTrue(set(CLAIMS).issubset(step['review_context']['verified_text_paths']))
        reloaded = next(m for m in StateStore(case.store.path, test_engine.default_state).state['missions']
                        if m['id'] == mission['id'])
        stage = next(s for s in case.workflows.get(mission['workflow_id'])['stages'] if s['id'] == 'qa')
        self.assertTrue(ReviewContext.current_proof(case.workspace, reloaded, stage, reloaded['steps'][-1]))
        self.assertIsNone(mission['outbox_file'])

    def test_existing_bounded_simulation_line_names_delivered_source_files(self):
        case, mission = self.fixture(provider=SimulationProvider())
        case.run_manual_to_approval(mission['id'])
        qa = next(s for s in reversed(mission['steps']) if s['agent_id'] == 'watchdog')
        self.assertTrue(set((SOURCE, FACTS, PLAN)).issubset(qa['qa']['inspected_paths']))
        self.assertTrue(qa['review_context']['require_source_review'])
        self.assertTrue(case.engine._review_is_current(mission))
        self.assertEqual(mission['approval']['status'], 'PENDING')
        self.assertFalse(list(case.artifacts.outbox_dir.glob('*.zip')))


if __name__ == '__main__':
    unittest.main()
