"""Planning and production receive the same declared final file requirements."""
import json
import os
from pathlib import Path
import unittest
from unittest.mock import patch

from engine.provider_context import ProviderContextError, admit_ollama_prompt, workflow_context_floors
from engine.providers import BaseProvider, ProviderResult, OllamaProvider
from engine.runner import AGENT_PROMPTS
from engine.workflows import WorkflowRegistry
from tests import test_engine


MARKER = 'HOST FINAL OUTPUT CONTRACT: '
OUTPUTS = ['output/first.md', 'output/second.md']


class ContractProvider(BaseProvider):
    name = 'contract-fixture'
    model = 'NO-LIVE-MODEL'

    def __init__(self):
        self.seen = []

    def generate(self, prompt, *, context=None):
        stage = context['stage_id']
        self.seen.append(stage)
        if stage in {'route', 'build'}:
            if MARKER not in prompt:
                raise AssertionError('Planning/production did not receive the host final file contract')
            contract = json.loads(prompt.split(MARKER, 1)[1].split('\n', 1)[0])
            if contract['required_text_outputs'] != OUTPUTS:
                raise AssertionError('Final output contract differs between roles')
        if stage == 'route':
            payload = {'summary': 'Plan the complete two-file handoff.', 'writes': [{
                'path': 'plans/production_plan.md',
                'content': 'PHYSICAL_CONTRACT_PLAN\n' + '\n'.join(OUTPUTS)
                           + '\nBoth files require source attribution and a finished useful body.'}]}
        elif stage == 'build':
            if 'PHYSICAL_CONTRACT_PLAN' not in context['workspace_snapshot']:
                raise AssertionError('FORGE did not receive the physical VECTOR plan')
            payload = {'summary': 'Build the assigned physical files.', 'writes': [
                {'path': path, 'content': 'PROVENANCE: synthetic fixture scope and physical production plan.\n'
                 '# Finished fixture document\nA complete local fixture body demonstrating the exact file handoff.'}
                for path in OUTPUTS]}
        elif stage == 'qa':
            payload = {'decision': 'PASS', 'reasons': [], 'instructions': '',
                       'inspected_paths': [*OUTPUTS, 'plans/production_plan.md'],
                       'writes': [{'path': 'qa/report.md', 'content': 'Synthetic physical-context review only.'}]}
        else:
            raise AssertionError('Fixture must stop before approval/shipping')
        return ProviderResult(text=json.dumps(payload), input_tokens=7, output_tokens=3)


class AgentOutputContractTests(unittest.TestCase):
    def setUp(self):
        self.case = test_engine.EngineTests(methodName='runTest')
        self.case.setUp()
        self.addCleanup(self.case.tearDown)
        self.engine = self.case.engine

    def workflow(self, *, instructions='Plan the host-declared file handoff.'):
        value = {'id': 'contract_handoff', 'name': 'Explicit file contract fixture',
                 'require_approval': True, 'max_revisions': 1, 'stages': [
                     {'id': 'route', 'agent_id': 'vector', 'label': 'PLAN', 'instructions': instructions},
                     {'id': 'build', 'agent_id': 'forge', 'label': 'BUILD', 'instructions': 'Build assigned files from the plan.'},
                     {'id': 'qa', 'agent_id': 'watchdog', 'label': 'QA', 'on_revise': 'build',
                      'required_text_outputs': OUTPUTS, 'require_output_provenance': True,
                      'require_source_review': True},
                     {'id': 'ship', 'agent_id': 'shipper', 'label': 'SHIP'}]}
        directory = self.case.base / 'contract-workflows'
        directory.mkdir(exist_ok=True)
        (directory / 'contract_handoff.json').write_text(json.dumps(value))
        self.engine.workflows = WorkflowRegistry(directory)
        return value

    def test_existing_offer_vector_and_forge_receive_all_seven_final_files(self):
        mission = self.engine.create_mission('Existing offer file contract', 'No model or external work.',
                                             'service_offer_factory', 'manual')
        workflow = self.engine.workflows.get('service_offer_factory')
        qa = next(row for row in workflow['stages'] if row['id'] == 'qa')
        for stage_id, role in [('route', 'vector'), ('build', 'forge')]:
            with self.subTest(role=role):
                stage = next(row for row in workflow['stages'] if row['id'] == stage_id)
                prompt = self.engine._build_prompt(role, mission, stage, '(fixture)')
                self.assertIn(MARKER, prompt)
                contract = json.loads(prompt.split(MARKER, 1)[1].split('\n', 1)[0])
                self.assertEqual(contract['required_text_outputs'], qa['required_text_outputs'])
                self.assertTrue(contract['require_source_review'])
                self.assertTrue(contract['require_output_provenance'])
                self.assertIn('Follow the current stage scope', prompt)

    def test_physical_plan_and_both_outputs_reach_qa_but_not_owner_approval(self):
        self.workflow()
        provider = ContractProvider()
        self.engine.provider = provider
        mission = self.engine.create_mission('Contract-backed fixture', 'One outcome; two complete files.',
                                             'contract_handoff', 'manual')
        for stage in ('route', 'build', 'qa'):
            result = self.engine.step(mission['id'])
            self.assertNotIn('error', result, result)
            self.assertEqual(mission['steps'][-1]['stage_id'], stage)
        root = self.case.workspace.root(mission['id'])
        plan = (root / 'plans/production_plan.md').read_text()
        for path in OUTPUTS:
            self.assertIn(path, plan)
            self.assertTrue((root / path).is_file())
        self.assertEqual(provider.seen, ['route', 'build', 'qa'])
        self.assertEqual(mission['status'], 'AWAITING_APPROVAL')
        self.assertEqual(mission['approval']['status'], 'PENDING')
        self.assertIsNone(mission['outbox_file'])
        self.assertFalse(mission['external_action_receipts'])

    def test_contract_bytes_count_in_preflight_before_any_model_or_mission_effect(self):
        role_bytes = len(AGENT_PROMPTS['vector'].encode())
        workflow = self.workflow(instructions='x' * (6912 - role_bytes - 1))
        old_floor = AGENT_PROMPTS['vector'] + '\n' + workflow['stages'][0]['instructions']
        self.assertEqual(len(old_floor.encode()), 6912)
        admit_ollama_prompt(old_floor, 'fixture', env={})
        floors = dict(workflow_context_floors(workflow, None, AGENT_PROMPTS))
        self.assertIn(MARKER, floors['route'])
        self.assertGreater(len(floors['route'].encode()), 6912)
        self.engine.provider = OllamaProvider()
        before = self.case.store.path.read_bytes()
        roots = sorted(self.case.workspace.runs_dir.glob('*'))
        with patch.dict(os.environ, {'OLLAMA_NUM_CTX': '8192', 'OLLAMA_NUM_PREDICT': '4096',
                                     'OLLAMA_MIN_OUTPUT_RESERVE': '1024', 'OLLAMA_CONTEXT_OVERHEAD': '256'}), patch(
                'engine.providers.urlopen') as http:
            with self.assertRaises(ProviderContextError):
                self.engine.create_mission('Oversized contract fixture', 'Refuse before acquiring work.',
                                           'contract_handoff', 'manual')
        http.assert_not_called()
        self.assertEqual(self.case.store.path.read_bytes(), before)
        self.assertEqual(sorted(self.case.workspace.runs_dir.glob('*')), roots)

    def test_no_declared_outputs_does_not_invent_contract_or_expand_other_roles(self):
        mission = self.engine.create_mission('Ordinary core fixture', 'No extra output declarations.', run_mode='manual')
        workflow = self.engine.workflows.get('core_handoff')
        for stage in workflow['stages']:
            prompt = self.engine._build_prompt(stage['agent_id'], mission, stage, '(fixture)')
            self.assertNotIn(MARKER, prompt)
        workflow = self.workflow()
        mission = self.engine.create_mission('Role scope fixture', 'Contract is a plan/production input.',
                                             'contract_handoff', 'manual')
        for role in ('oracle', 'watchdog', 'shipper'):
            stage = next(row for row in workflow['stages'] if row['id'] == 'qa')
            prompt = self.engine._build_prompt(role, mission, stage, '(fixture)')
            self.assertNotIn(MARKER, prompt)
        for role, path in [('vector', OUTPUTS[0]), ('watchdog', OUTPUTS[0]),
                           ('forge', 'plans/no.md'), ('shipper', OUTPUTS[0])]:
            self.assertFalse(self.engine.permissions.path_allowed(role, path, 'write'))


if __name__ == '__main__':
    unittest.main()
