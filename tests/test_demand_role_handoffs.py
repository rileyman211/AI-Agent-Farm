"""Physical demand-ranking handoffs through the configured role boundaries."""
import json
import tempfile
import unittest
from pathlib import Path

from engine.artifacts import ArtifactStore
from engine.permissions import CapabilityRegistry
from engine.providers import BaseProvider, ProviderResult
from engine.quality import QualityGate
from engine.runner import WorkflowEngine
from engine.state import StateStore
from engine.swarm import SwarmRegistry
from engine.workflows import WorkflowRegistry
from engine.workspace import WorkspaceManager


ROOT = Path(__file__).resolve().parents[1]


def default_state():
    return {'version': 'test', 'missions': [], 'events': [], 'agents': [],
            'metrics': {}, 'event_seq': 0, 'runtime': {}}


class RankingHandoffProvider(BaseProvider):
    name = 'handoff-fixture'
    model = 'NO_LIVE_MODEL'

    def __init__(self, name, alter_handoff=False):
        self.name_prefix = name
        self.alter_handoff = alter_handoff
        self.ranking = json.dumps({
            'checked_at': '2026-10-23T00:00:00Z', 'candidates': [],
            'recommendation': {}, 'fixture_note': 'No current market evidence claimed.',
        }, indent=2) + '\n'
        self.calls = []

    def generate(self, prompt, *, context=None):
        stage = context['stage_id']
        self.calls.append((stage, context['agent_id'], context['worker_pool']))
        prefix = self.name_prefix
        plan_path = f'plans/{prefix}_demand_rankings.json'
        output_path = f'output/{prefix}_demand_rankings.json'
        if stage == 'research':
            payload = {'summary': 'Synthetic handoff fixture; no public research performed.',
                       'writes': [{'path': f'intelligence/{prefix}_demand_research.md',
                                   'content': 'PROVENANCE: isolated test fixture. No market claims.'}]}
        elif stage == 'rank':
            if plan_path not in prompt:
                raise AssertionError('VECTOR must receive its permitted ranking plan target')
            payload = {'summary': 'Ranking plan prepared from the fixture.', 'writes': [
                {'path': f'plans/{prefix}_demand_strategy.md',
                 'content': 'PROVENANCE: synthetic fixture. No recommendation without evidence.'},
                {'path': plan_path, 'content': self.ranking},
            ]}
        elif stage == 'build':
            if context['agent_id'] != 'forge':
                raise AssertionError('Only the production role may materialize output')
            if self.ranking.strip() not in context['workspace_snapshot']:
                raise AssertionError('FORGE must receive the current physical ranking source')
            content = self.ranking
            if self.alter_handoff:
                changed = json.loads(content)
                changed['recommendation'] = {'invented_recommendation': 'unsupported by the ranking plan'}
                content = json.dumps(changed)
            payload = {'summary': 'Prepared the local ranking artifact.',
                       'writes': [{'path': output_path, 'content': content}]}
        elif stage == 'qa':
            payload = {'decision': 'PASS', 'reasons': ['Fixture handoff contents agree.'],
                       'instructions': '', 'inspected_paths': [
                           f'intelligence/{prefix}_demand_research.md',
                           f'plans/{prefix}_demand_strategy.md', plan_path, output_path,
                       ], 'writes': [{'path': f'qa/{prefix}_demand_monitor_report.md',
                                     'content': 'PASS: isolated handoff fixture only.'}]}
        else:
            raise AssertionError(f'Unexpected fixture stage {stage}')
        return ProviderResult(text=json.dumps(payload), input_tokens=1, output_tokens=1,
                              metadata={'provider': self.name, 'model': self.model})


class DemandRoleHandoffTests(unittest.TestCase):
    def exercise_pipeline(self, prefix, *, alter_handoff=False):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            permissions = CapabilityRegistry(ROOT / 'config' / 'agents.json')
            workspace = WorkspaceManager(base / 'runs', permissions)
            store = StateStore(base / 'data' / 'state.json', default_state)
            provider = RankingHandoffProvider(prefix, alter_handoff)
            engine = WorkflowEngine(
                store, WorkflowRegistry(ROOT / 'config' / 'workflows'), permissions,
                ArtifactStore(base / 'runs', base / 'outbox'), workspace, provider,
                'simulation', swarm=SwarmRegistry(ROOT / 'config' / 'swarm.json'),
            )
            mission = engine.create_mission(
                'Demand ranking handoff fixture',
                'Exercise local role handoff only; no live research or business action.',
                f'{prefix}_demand_monitor', 'manual',
            )
            root = workspace.root(mission['id'])
            output = root / 'output' / f'{prefix}_demand_rankings.json'
            source = root / 'plans' / f'{prefix}_demand_rankings.json'
            for stage in ('research', 'rank', 'build', 'qa'):
                self.assertEqual(mission['next_stage_id'], stage)
                engine.step(mission['id'])
                self.assertNotEqual(mission['status'], 'FAILED', mission.get('error'))
                if stage == 'rank':
                    self.assertEqual(source.read_text(), provider.ranking)
                    self.assertFalse(output.exists(), 'VECTOR must not produce output directly')
                if stage == 'build' and not alter_handoff:
                    self.assertEqual(output.read_bytes(), source.read_bytes())
            report = json.loads((root / 'meta' / 'quality_report.json').read_text())
            check = next(x for x in report['checks'] if x['id'] == 'demand_ranking_handoff')
            if alter_handoff:
                self.assertFalse(check['ok'])
                self.assertEqual(report['decision'], 'REVISE')
                self.assertEqual(mission['steps'][-1]['qa']['semantic_decision'], 'PASS')
                self.assertEqual(mission['steps'][-1]['qa']['decision'], 'REVISE')
                self.assertEqual(mission['next_stage_id'], 'research')
                self.assertNotEqual(mission['status'], 'COMPLETE')
                self.assertIsNone(mission['outbox_file'])
                return
            self.assertTrue(check['ok'])
            self.assertEqual(mission['status'], 'COMPLETE')
            self.assertEqual(mission['approval']['status'], 'NOT_REQUIRED')
            self.assertIsNone(mission['outbox_file'])
            self.assertFalse(list((base / 'outbox').glob('*.zip')))
            self.assertEqual(provider.calls, [
                ('research', 'oracle', 'passive_research'),
                ('rank', 'vector', 'passive_strategy'),
                ('build', 'forge', 'passive_build'),
                ('qa', 'watchdog', 'passive_qa'),
            ])
            self.assertEqual(permissions.agent('vector')['write_paths'], ['plans'])
            self.assertFalse(permissions.path_allowed('vector',
                             f'output/{prefix}_demand_rankings.json', 'write'))
            self.assertTrue(report['review_context']['verified_text_paths'])

    def test_etsy_ranking_reaches_local_qa_through_forge(self):
        self.exercise_pipeline('etsy')

    def test_service_ranking_reaches_local_qa_through_forge(self):
        self.exercise_pipeline('service')

    def test_semantic_pass_cannot_accept_altered_ranking_output(self):
        for prefix in ('etsy', 'service'):
            with self.subTest(workflow=prefix):
                self.exercise_pipeline(prefix, alter_handoff=True)

    def evaluate_handoff(self, prefix, source, output):
        with tempfile.TemporaryDirectory() as tmp:
            permissions = CapabilityRegistry(ROOT / 'config' / 'agents.json')
            workspace = WorkspaceManager(Path(tmp) / 'runs', permissions)
            paths = [f'plans/{prefix}_demand_rankings.json',
                     f'output/{prefix}_demand_rankings.json']
            for role, path, content in zip(('vector', 'forge'), paths, (source, output)):
                if content is not None:
                    workspace.write_text('fixture', role, path, content)
            report = QualityGate(workspace).evaluate(
                {'id': 'fixture', 'workflow_id': f'{prefix}_demand_monitor'},
                {'decision': 'PASS', 'inspected_paths': paths},
            )
            return next(x for x in report['checks'] if x['id'] == 'demand_ranking_handoff')

    def test_missing_or_malformed_ranking_handoff_fails_closed(self):
        for prefix in ('etsy', 'service'):
            for source, output in (
                (None, '{}'), ('{}', None), ('{', '{}'), ('{}', '{'),
                ('[]', '{}'), ('{}', '[]'),
                ('{"score": NaN}', '{"score": NaN}'),
            ):
                with self.subTest(workflow=prefix, source=source, output=output):
                    self.assertFalse(self.evaluate_handoff(prefix, source, output)['ok'])

    def test_handoff_comparison_ignores_formatting_and_object_key_order(self):
        for prefix in ('etsy', 'service'):
            with self.subTest(workflow=prefix):
                self.assertTrue(self.evaluate_handoff(
                    prefix, '{"a": 1, "b": ["x", "y"]}',
                    '{\n  "b": ["x", "y"],\n  "a": 1\n}',
                )['ok'])

    def test_handoff_comparison_preserves_value_types(self):
        for prefix in ('etsy', 'service'):
            with self.subTest(workflow=prefix):
                self.assertFalse(self.evaluate_handoff(
                    prefix, '{"current_price_usd": 1}', '{"current_price_usd": true}',
                )['ok'])


if __name__ == '__main__':
    unittest.main()
