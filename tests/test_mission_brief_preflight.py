"""Known customer context must not acquire an impossible local mission."""
import json
import os
import unittest
from unittest.mock import patch

from engine.provider_context import ProviderContextError, admit_ollama_prompt, workflow_context_floors
from engine.providers import OllamaProvider, SimulationProvider
from engine.runner import AGENT_PROMPTS
from engine.workflows import WorkflowRegistry
from tests import test_engine
from tests.test_mission_context_preflight import DEFAULTS


class MissionBriefPreflightTests(unittest.TestCase):
    def setUp(self):
        allocation = patch.dict(os.environ, DEFAULTS)
        allocation.start()
        self.addCleanup(allocation.stop)

    def fixture(self):
        case = test_engine.EngineTests(methodName='runTest')
        case.setUp()
        self.addCleanup(case.tearDown)
        case.engine.provider = OllamaProvider()
        return case

    def refuse_without_effects(self, case, title, brief, **kwargs):
        before = case.store.path.read_bytes()
        roots = sorted(case.workspace.runs_dir.glob('*'))
        environment = dict(os.environ)
        with patch('engine.providers.urlopen') as http, patch.object(case.engine.provider, 'generate') as generate:
            with self.assertRaises(ProviderContextError) as caught:
                case.engine.create_mission(title, brief, **kwargs)
        http.assert_not_called()
        generate.assert_not_called()
        self.assertEqual(case.store.path.read_bytes(), before)
        self.assertEqual(sorted(case.workspace.runs_dir.glob('*')), roots)
        self.assertEqual(case.store.state['missions'], [])
        self.assertEqual(case.engine._workers, {})
        self.assertEqual(dict(os.environ), environment)
        return caught.exception

    def test_oversized_brief_refuses_manual_and_auto_without_acquiring_work(self):
        for mode in ('manual', 'auto'):
            with self.subTest(mode=mode):
                case = self.fixture()
                error = self.refuse_without_effects(case, 'Local acceptance', 'x' * 8000, run_mode=mode)
                self.assertEqual(error.admission['phase'], 'mission_preflight')
                self.assertTrue(error.admission['mission_context_included'])

    def test_non_ascii_brief_is_measured_in_utf8_bytes_and_never_exported(self):
        case = self.fixture()
        marker = 'PRIVATE_CUSTOMER_BRIEF_DO_NOT_EXPORT'
        brief = marker + '界' * 2400
        self.assertLess(len(brief), admit_ollama_prompt('', 'fixture')['max_prompt_utf8_bytes'])
        error = self.refuse_without_effects(case, marker, brief, run_mode='manual')
        self.assertGreater(error.admission['prompt_utf8_bytes'], error.admission['max_prompt_utf8_bytes'])
        self.assertNotIn(marker, str(error) + json.dumps(error.admission))

    def controlled_workflow(self, case):
        directory = case.base / 'config/workflows'
        directory.mkdir(parents=True)
        workflow = {'id': 'later_brief_floor', 'name': 'Known brief floor', 'require_approval': True,
                    'stages': [
                        {'id': 'route', 'agent_id': 'vector', 'label': 'ROUTE', 'instructions': 'Plan only.'},
                        {'id': 'qa', 'agent_id': 'watchdog', 'label': 'QA',
                         'instructions': 'Inspect the deliverable. ' + 'x' * 3000, 'on_pass': 'approval'}]}
        (directory / 'later_brief_floor.json').write_text(json.dumps(workflow))
        case.engine.workflows = WorkflowRegistry(directory)
        return workflow

    def test_later_stage_combines_fitting_brief_with_its_own_mandatory_context(self):
        case = self.fixture()
        workflow = self.controlled_workflow(case)
        floors = dict(workflow_context_floors(workflow, None, AGENT_PROMPTS))
        allowance = admit_ollama_prompt('', 'fixture')['max_prompt_utf8_bytes']
        title = 'Boundary'
        header = '\n\nMISSION TITLE: ' + title + '\nMISSION BRIEF: '
        brief = 'b' * (allowance - len((floors['qa'] + header).encode()) + 1)
        admit_ollama_prompt(brief, 'fixture')
        admit_ollama_prompt(floors['route'] + header + brief, 'fixture')
        error = self.refuse_without_effects(case, title, brief, workflow_id=workflow['id'], run_mode='manual')
        self.assertEqual(error.admission['stage_id'], 'qa')
        self.assertEqual(error.admission['prompt_utf8_bytes'], allowance + 1)

    def test_normalized_known_floor_boundary_preserves_exact_customer_text(self):
        case = self.fixture()
        workflow = self.controlled_workflow(case)
        floors = dict(workflow_context_floors(workflow, None, AGENT_PROMPTS))
        allowance = admit_ollama_prompt('', 'fixture')['max_prompt_utf8_bytes']
        title = 'é' * 120
        header = '\n\nMISSION TITLE: ' + title + '\nMISSION BRIEF: '
        brief = 'b' * (allowance - len((floors['qa'] + header).encode()))
        with patch('engine.providers.urlopen') as http, patch.object(case.engine.provider, 'generate') as generate:
            mission = case.engine.create_mission('  ' + title + 'extra  ', ' \n' + brief + '\t ',
                                                 workflow_id=workflow['id'], run_mode='manual')
        self.assertEqual(mission['title'], title)
        self.assertEqual(mission['brief'], brief)
        stage = workflow['stages'][1]
        prompt = case.engine._build_prompt('watchdog', mission, stage, '(no files)')
        self.assertIn(header + brief, prompt)
        # A fitting necessary floor is deliberately not full-request eligibility.
        with self.assertRaises(ProviderContextError):
            admit_ollama_prompt(prompt, case.engine.provider.model)
        http.assert_not_called()
        generate.assert_not_called()

    def test_simulation_and_other_provider_contracts_keep_large_briefs(self):
        class OtherProvider(SimulationProvider):
            name = 'other_fixture'
        for provider in (SimulationProvider(), OtherProvider()):
            with self.subTest(provider=provider.name):
                case = self.fixture()
                case.engine.provider = provider
                brief = '界' * 8000
                with patch.object(provider, 'generate') as generate:
                    mission = case.engine.create_mission('Separate contract', brief, run_mode='manual')
                self.assertEqual(mission['brief'], brief)
                generate.assert_not_called()


if __name__ == '__main__':
    unittest.main()
