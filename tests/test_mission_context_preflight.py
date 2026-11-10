"""Refuse known-impossible local missions before acquiring state or workspace."""

import json
import os
import unittest
from pathlib import Path
from unittest.mock import patch

from engine.packs import WorkflowPackRegistry
from engine.policy_context import POLICY_INPUT_PREFIX, PolicyContext, PolicyContextError
from engine.provider_context import ProviderContextError, admit_ollama_prompt
from engine.providers import OllamaProvider, SimulationProvider
from engine.queueing import AutomationQueue
from engine.runner import AGENT_PROMPTS
from engine.workflows import WorkflowRegistry
from tests import test_engine


ROOT = Path(__file__).resolve().parents[1]
SOURCE = 'config/service_demand_monitor.json'
DEFAULTS = {'OLLAMA_NUM_CTX': '8192', 'OLLAMA_NUM_PREDICT': '4096',
            'OLLAMA_MIN_OUTPUT_RESERVE': '1024', 'OLLAMA_CONTEXT_OVERHEAD': '256'}
LARGE_FIXTURE = {**DEFAULTS, 'OLLAMA_NUM_CTX': '65536'}


class MissionContextPreflightTests(unittest.TestCase):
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

    def assert_no_mission_effects(self, case, before, roots):
        self.assertEqual(case.store.path.read_bytes(), before)
        self.assertEqual(sorted(case.workspace.runs_dir.glob('*')), roots)
        self.assertEqual(case.store.state['missions'], [])
        self.assertEqual(case.engine._workers, {})

    def test_actual_policy_workflow_refuses_manual_and_auto_before_any_mission_writes(self):
        for mode in ('manual', 'auto'):
            with self.subTest(mode=mode):
                case = self.fixture()
                before = case.store.path.read_bytes()
                roots = sorted(case.workspace.runs_dir.glob('*'))
                with patch('engine.providers.urlopen') as http, patch.object(case.engine.provider, 'generate') as generate:
                    with self.assertRaises(ProviderContextError) as caught:
                        case.engine.create_mission('Existing service evidence', 'No external actions.',
                                                   'service_demand_monitor', mode)
                http.assert_not_called()
                generate.assert_not_called()
                self.assertIn('CONTEXT', str(caught.exception))
                self.assertGreater(caught.exception.admission['prompt_utf8_bytes'],
                                   caught.exception.admission['max_prompt_utf8_bytes'])
                self.assert_no_mission_effects(case, before, roots)

    def test_later_qa_floor_cannot_hide_behind_a_fitting_first_stage(self):
        case = self.fixture()
        directory = case.base / 'config/workflows'
        directory.mkdir(parents=True)
        workflow = {
            'id': 'qa_policy_floor', 'name': 'Later QA required policy', 'require_approval': True,
            'stages': [
                {'id': 'route', 'agent_id': 'vector', 'label': 'ROUTE', 'instructions': 'Plan one local output.'},
                {'id': 'qa', 'agent_id': 'watchdog', 'label': 'QA',
                 'instructions': 'Read ' + SOURCE + ' for complete scope review.', 'on_pass': 'approval'},
            ],
        }
        (directory / 'qa_policy_floor.json').write_text(json.dumps(workflow))
        case.engine.workflows = WorkflowRegistry(directory)
        case.engine.policy_context = PolicyContext(ROOT)
        admit_ollama_prompt(AGENT_PROMPTS['vector'] + '\n' + workflow['stages'][0]['instructions'],
                            case.engine.provider.model)
        before = case.store.path.read_bytes()
        roots = sorted(case.workspace.runs_dir.glob('*'))
        with patch('engine.providers.urlopen') as http:
            with self.assertRaises(ProviderContextError) as caught:
                case.engine.create_mission('Later QA gate', 'Local fixture only.', 'qa_policy_floor', 'manual')
        http.assert_not_called()
        self.assertIn('qa', str(caught.exception).lower())
        self.assert_no_mission_effects(case, before, roots)

    def test_later_qa_floor_exceeding_finite_stage_budget_refuses_before_creation(self):
        case = self.fixture()
        directory = case.base / 'config/workflows'
        directory.mkdir(parents=True)
        workflow = {
            'id': 'qa_stage_budget_floor', 'name': 'Finite QA budget fixture',
            'stages': [
                {'id': 'route', 'agent_id': 'vector', 'label': 'ROUTE'},
                {'id': 'qa', 'agent_id': 'watchdog', 'label': 'QA'},
            ],
        }
        (directory / 'qa_stage_budget_floor.json').write_text(json.dumps(workflow))
        case.engine.workflows = WorkflowRegistry(directory)
        before = case.store.path.read_bytes()
        roots = sorted(case.workspace.runs_dir.glob('*'))
        with patch('engine.providers.urlopen') as http, patch.object(case.engine.provider, 'generate') as generate:
            with self.assertRaisesRegex(ProviderContextError, 'BUDGET_ADMISSION_BLOCKED') as caught:
                case.engine.create_mission('Budget fixture', 'No external actions.',
                                           'qa_stage_budget_floor', 'manual', stage_token_limit=2200)
        self.assertEqual(caught.exception.admission['stage_id'], 'qa')
        self.assertGreater(caught.exception.admission['minimum_stage_budget_units'], 2200)
        http.assert_not_called(); generate.assert_not_called()
        self.assert_no_mission_effects(case, before, roots)

        # A viable finite allocation still admits the same mission. This does
        # not alter the real model configuration or call a provider.
        admitted = case.engine.create_mission('Budget fixture', 'No external actions.',
                                               'qa_stage_budget_floor', 'manual', stage_token_limit=3000)
        self.assertEqual(admitted['stage_token_limit'], 3000)
        unlimited = case.engine.create_mission('Budget fixture', 'No external actions.',
                                                'qa_stage_budget_floor', 'manual', stage_token_limit=0)
        self.assertEqual(unlimited['stage_token_limit'], 0)
        generate.assert_not_called()

    def test_invalid_allocations_and_missing_policy_fail_without_acquiring_work(self):
        for key, value in [('OLLAMA_NUM_CTX', '0'), ('OLLAMA_NUM_CTX', 'nan'),
                           ('OLLAMA_NUM_PREDICT', '-1'), ('OLLAMA_MIN_OUTPUT_RESERVE', '0')]:
            with self.subTest(setting=key, value=value):
                case = self.fixture()
                before = case.store.path.read_bytes()
                roots = sorted(case.workspace.runs_dir.glob('*'))
                with patch.dict(os.environ, {**DEFAULTS, key: value}), patch('engine.providers.urlopen') as http:
                    with self.assertRaises(ProviderContextError):
                        case.engine.create_mission('Invalid local allocation', 'No work.', run_mode='manual')
                http.assert_not_called()
                self.assert_no_mission_effects(case, before, roots)
        case = self.fixture()
        before = case.store.path.read_bytes()
        roots = sorted(case.workspace.runs_dir.glob('*'))
        with patch.object(case.engine.policy_context, 'prepare', side_effect=PolicyContextError('required policy missing')):
            with self.assertRaises(PolicyContextError):
                case.engine.create_mission('Missing policy', 'No work.', 'service_demand_monitor', 'manual')
        self.assert_no_mission_effects(case, before, roots)

    def test_fitting_core_and_explicit_larger_fake_allocation_are_not_rewritten(self):
        for workflow_id, allocation in [('core_handoff', DEFAULTS), ('service_demand_monitor', LARGE_FIXTURE)]:
            with self.subTest(workflow_id=workflow_id):
                case = self.fixture()
                with patch.dict(os.environ, allocation):
                    before = dict(os.environ)
                    with patch('engine.providers.urlopen') as http, patch.object(case.engine.provider, 'generate') as generate:
                        mission = case.engine.create_mission('Local fixture acceptance', 'No live model requested.',
                                                             workflow_id, 'manual')
                    self.assertEqual(dict(os.environ), before)
                self.assertEqual(mission['status'], 'PAUSED')
                self.assertEqual(mission['tokens_used'], 0)
                self.assertTrue(case.workspace.root(mission['id']).is_dir())
                http.assert_not_called()
                generate.assert_not_called()
                if workflow_id == 'service_demand_monitor':
                    staged = case.workspace.root(mission['id']) / POLICY_INPUT_PREFIX / SOURCE
                    self.assertEqual(staged.read_bytes(), (ROOT / SOURCE).read_bytes())
                # The 65,536 value is an isolated acceptance fixture, not a native capacity recommendation.

    def test_simulation_and_other_provider_contracts_are_not_subject_to_ollama_limits(self):
        class OtherProvider(SimulationProvider):
            name = 'fixture_other_provider'
        for provider in (SimulationProvider(), OtherProvider()):
            with self.subTest(provider=provider.name):
                case = self.fixture()
                case.engine.provider = provider
                with patch.dict(os.environ, {**DEFAULTS, 'OLLAMA_NUM_CTX': '0'}), patch.object(provider, 'generate') as generate:
                    mission = case.engine.create_mission('Separate provider contract', 'No inference.',
                                                         'service_demand_monitor', 'manual')
                self.assertEqual(mission['status'], 'PAUSED')
                self.assertIn('policy_context', mission)
                generate.assert_not_called()

    def test_refusal_exports_sizes_and_bindings_without_private_policy_contents(self):
        case = self.fixture()
        root = case.base / 'policy-source'
        source = root / SOURCE
        source.parent.mkdir(parents=True)
        policy = json.loads((ROOT / SOURCE).read_text())
        marker = 'PRIVATE_SCOPE_MARKER_DO_NOT_EXPORT'
        policy['private_fixture_field'] = marker
        source.write_text(json.dumps(policy))
        case.engine.policy_context = PolicyContext(root)
        before = case.store.path.read_bytes()
        roots = sorted(case.workspace.runs_dir.glob('*'))
        with patch('engine.providers.urlopen') as http:
            with self.assertRaises(ProviderContextError) as caught:
                case.engine.create_mission('Private policy fixture', 'No inference.', 'service_demand_monitor', 'manual')
        rendered = str(caught.exception) + json.dumps(caught.exception.admission)
        self.assertNotIn(marker, rendered)
        self.assertNotIn('private_fixture_field', rendered)
        self.assertGreater(caught.exception.admission['prompt_utf8_bytes'], 0)
        http.assert_not_called()
        self.assert_no_mission_effects(case, before, roots)

    def test_queue_refusal_is_durable_without_mission_creation_or_duplicate_launch(self):
        case = self.fixture()
        packs = WorkflowPackRegistry(ROOT / 'config/workflow_packs.json')
        path = case.base / 'data/automation.sqlite3'
        queue = AutomationQueue(path, packs, case.engine, case.store)
        self.addCleanup(queue.stop)
        job = queue.enqueue('service_demand_monitor', {}, [], idempotency_key='local-context-gate-fixture')
        roots = sorted(case.workspace.runs_dir.glob('*'))
        with patch.object(case.engine, 'start_auto') as start, patch.object(case.engine.provider, 'generate') as generate, patch('engine.providers.urlopen') as http:
            queue.tick()
            failed = queue.get_job(job['id'])
            self.assertEqual(failed['state'], 'FAILED')
            self.assertIsNone(failed['mission_id'])
            self.assertIn('CONTEXT', failed['error'])
            start.assert_not_called()
            generate.assert_not_called()
            http.assert_not_called()
        self.assertEqual(case.store.state['missions'], [])
        self.assertEqual(sorted(case.workspace.runs_dir.glob('*')), roots)
        queue.stop()
        restarted = AutomationQueue(path, packs, case.engine, case.store)
        self.addCleanup(restarted.stop)
        with patch.object(case.engine, 'create_mission') as create:
            repeated = restarted.enqueue('service_demand_monitor', {}, [], idempotency_key='local-context-gate-fixture')
            restarted.tick()
            self.assertEqual(repeated['id'], job['id'])
            self.assertEqual(repeated['state'], 'FAILED')
            self.assertEqual(restarted.get_job(job['id'])['state'], 'FAILED')
            self.assertEqual(len(restarted.snapshot()['jobs']), 1)
            create.assert_not_called()


if __name__ == '__main__':
    unittest.main()
