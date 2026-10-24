"""Runtime-wired context admission and delivery-recipe role boundaries."""
import json
import os
from pathlib import Path
import unittest
from unittest.mock import Mock, patch

from engine.provider_context import admit_ollama_prompt
from engine.providers import ProviderResult, SimulationProvider
from engine.recipes import ActionRecipeRegistry, RecipeError
from tests import test_engine


ROOT = Path(__file__).resolve().parents[1]
DEFAULTS = {'OLLAMA_NUM_CTX': '8192', 'OLLAMA_NUM_PREDICT': '4096',
            'OLLAMA_MIN_OUTPUT_RESERVE': '1024', 'OLLAMA_CONTEXT_OVERHEAD': '256'}


class AdmittedSimulation(SimulationProvider):
    """Exercise the real local admission policy without an inference endpoint."""
    name = 'ollama'
    model = 'fixture-local'

    def __init__(self):
        self.admitted = []

    def generate(self, prompt, *, context=None):
        receipt = admit_ollama_prompt(prompt, self.model)
        self.admitted.append(receipt)
        return super().generate(prompt, context=context)


class NonShippingRecipeProposal(SimulationProvider):
    def generate(self, prompt, *, context=None):
        return ProviderResult(text=json.dumps({
            'summary': 'A local proposal cannot authorize delivery.',
            'writes': [{'path': 'intelligence/recon.md', 'content': 'Local fixture research.'}],
            'action_recipes': [{'recipe_id': 'enabled_delivery', 'params': {'instruction': 'send'}}],
        }), metadata={'provider': 'simulation', 'model': 'fixture'})


class RoleRecipeContextTests(unittest.TestCase):
    def setUp(self):
        self.case = test_engine.EngineTests(methodName='runTest')
        self.case.setUp()
        self.addCleanup(self.case.tearDown)
        self.engine = self.case.engine
        # Match runtime.py wiring: ordinary EngineTests omit this real catalog.
        self.engine.action_recipes = ActionRecipeRegistry(ROOT / 'config/action_recipes.json')

    def mission(self, **kwargs):
        return self.engine.create_mission('acceptance', 'one useful existing offer',
                                          'core_handoff', 'manual', **kwargs)

    def fixture_catalog(self):
        path = self.case.base / 'recipe-fixture.json'
        path.write_text(json.dumps({'recipes': [
            {'id': 'enabled_delivery', 'enabled': True, 'label': 'Approved handoff',
             'description': 'ENABLED_RECIPE_SCHEMA_MARKER', 'connector_id': 'fixture_connector',
             'action_kind': 'webhook.post', 'fields': {
                 'instruction': {'type': 'string', 'required': True, 'max_length': 123},
                 'mode': {'type': 'string', 'allowed': ['draft'], 'default': 'draft'},
             }},
            {'id': 'disabled_delivery', 'enabled': False, 'label': 'Disabled',
             'description': 'DISABLED_RECIPE_SCHEMA_MARKER', 'connector_id': 'unavailable',
             'action_kind': 'webhook.post', 'fields': {'secret_destination': {'type': 'string'}}},
        ]}))
        self.engine.action_recipes = ActionRecipeRegistry(path)

    def test_current_runtime_catalog_does_not_block_empty_core_stage_admission(self):
        self.engine.provider = AdmittedSimulation()
        mission = self.mission()
        with patch.dict(os.environ, DEFAULTS):
            for stage in self.engine.workflows.get('core_handoff')['stages']:
                with self.subTest(role=stage['agent_id']):
                    prompt = self.engine._build_prompt(stage['agent_id'], mission, stage, '')
                    receipt = admit_ollama_prompt(prompt, self.engine.provider.model)
                    self.assertEqual(receipt['num_ctx'], 8192)
                    self.assertLessEqual(receipt['prompt_utf8_bytes'], 6912)
        self.assertFalse(self.engine.provider.admitted)

    def test_actual_first_stage_reaches_physical_output_with_unchanged_local_limits(self):
        self.engine.provider = AdmittedSimulation()
        mission = self.mission()
        with patch.dict(os.environ, DEFAULTS), patch('engine.providers.urlopen') as network:
            before = dict(os.environ)
            result = self.engine.step(mission['id'])
            self.assertEqual(dict(os.environ), before)
        self.assertNotIn('error', result, result.get('error'))
        self.assertEqual(len(self.engine.provider.admitted), 1)
        self.assertEqual(mission['next_stage_id'], 'route')
        files = self.case.workspace.list_files(mission['id'], 'oracle', True)
        intelligence = [row for row in files if row['path'].startswith('intelligence/')]
        self.assertTrue(intelligence)
        self.assertTrue(all(self.case.workspace.read_text(mission['id'], 'oracle', row['path']).strip()
                            for row in intelligence))
        network.assert_not_called()

    def test_nonshipping_context_excludes_connector_schemas_and_still_blocks_proposals(self):
        self.fixture_catalog()
        mission = self.mission(delivery_recipe_id='enabled_delivery')
        for stage in self.engine.workflows.get('core_handoff')['stages'][:-1]:
            prompt = self.engine._build_prompt(stage['agent_id'], mission, stage, '')
            self.assertNotIn('ENABLED_RECIPE_SCHEMA_MARKER', prompt)
            self.assertNotIn('DISABLED_RECIPE_SCHEMA_MARKER', prompt)
        self.engine.provider = NonShippingRecipeProposal()
        self.engine.external_actions = Mock()
        with patch.object(self.engine.action_recipes, 'compile', wraps=self.engine.action_recipes.compile) as compile_recipe:
            result = self.engine.step(mission['id'])
        self.assertNotIn('error', result, result.get('error'))
        compile_recipe.assert_not_called()
        self.engine.external_actions.plan.assert_not_called()
        self.engine.external_actions.execute_plan.assert_not_called()
        self.assertEqual(mission['steps'][-1]['blocked_external_actions'][0]['recipe_id'], 'enabled_delivery')

    def test_shipping_retains_complete_enabled_schema_and_selected_recipe(self):
        self.fixture_catalog()
        mission = self.mission(delivery_recipe_id='enabled_delivery')
        stage = self.engine.workflows.get('core_handoff')['stages'][-1]
        prompt = self.engine._build_prompt('shipper', mission, stage, '')
        bay = prompt.split('ACTION RECIPE BAY:\n', 1)[1].split('\nCOMMANDER-SELECTED DELIVERY RECIPE:', 1)[0]
        rows = json.loads(bay)
        self.assertEqual([row['id'] for row in rows], ['enabled_delivery'])
        expected = self.engine.action_recipes.enabled('enabled_delivery')
        self.assertEqual(rows[0]['fields'], expected['fields'])
        self.assertEqual(rows[0]['connector_id'], expected['connector_id'])
        self.assertIn('COMMANDER-SELECTED DELIVERY RECIPE: enabled_delivery', prompt)
        self.assertIn('A second approval is bound to the compiled exact action-plan hash.', prompt)
        self.assertNotIn('DISABLED_RECIPE_SCHEMA_MARKER', prompt)

    def test_disabled_and_unknown_selected_recipes_refuse_before_mission_creation(self):
        self.fixture_catalog()
        before = self.case.store.path.read_bytes()
        for selected in ('disabled_delivery', 'unknown_delivery'):
            with self.subTest(selected=selected), self.assertRaises(RecipeError):
                self.mission(delivery_recipe_id=selected)
        self.assertEqual(self.case.store.path.read_bytes(), before)
        self.assertFalse(self.case.store.state['missions'])
        with self.assertRaises(RecipeError):
            self.engine.action_recipes.compile({'id': 'fixture'}, [{
                'recipe_id': 'disabled_delivery', 'params': {},
            }])


if __name__ == '__main__':
    unittest.main()
