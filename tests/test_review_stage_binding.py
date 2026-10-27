"""An old QA decision cannot certify a changed host review contract."""
import json
import unittest

from tests import test_engine
from tests.test_watchdog_context_evidence import LocalReviewer


class ReviewStageBindingTests(unittest.TestCase):
    def setUp(self):
        self.case = test_engine.EngineTests('runTest')
        self.case.setUp()
        self.addCleanup(self.case.tearDown)
        self.engine = self.case.engine

    def reviewed(self):
        mission = self.engine.create_mission('Stage binding fixture', 'Original customer brief.', run_mode='manual')
        self.case.run_manual_to_approval(mission['id'])
        stage = next(s for s in self.case.workflows.get(mission['workflow_id'])['stages'] if s['id'] == 'qa')
        self.assertTrue(self.engine._review_is_current(mission))
        return mission, stage

    def test_changed_instructions_block_approval_without_output_drift(self):
        mission, stage = self.reviewed()
        stage['instructions'] = 'Require independent supplied evidence for every factual claim.'
        self.assertFalse(self.engine._review_is_current(mission))
        with self.assertRaisesRegex(RuntimeError, '(?i)review|context|QA'):
            self.engine.approve(mission['id'], 'Must not reuse the old review contract.')
        self.assertEqual(mission['next_stage_id'], 'qa')
        self.assertIsNone(mission.get('outbox_file'))

    def test_changed_contract_after_approval_blocks_shipping_from_saved_state(self):
        mission, stage = self.reviewed()
        self.engine.approve(mission['id'], 'Approve original review contract only.')
        self.case.store.save()
        stage['instructions'] = 'Apply the new evidence requirement before delivery.'
        restored = next(m for m in json.loads(self.case.store.path.read_text())['missions'] if m['id'] == mission['id'])
        self.assertFalse(self.engine._review_is_current(restored))
        provider = LocalReviewer([])
        self.engine.provider = provider
        result = self.engine.step(mission['id'])
        self.assertTrue(result.get('review_required'), result)
        self.assertEqual(provider.prompts, [])
        self.assertIsNone(mission.get('outbox_file'))

    def test_stage_change_during_generation_downgrades_pass(self):
        mission, stage = self.reviewed()
        mission.update(next_stage_id='qa', status='PAUSED', approval={'status': 'NOT_REQUESTED'})
        def change_contract():
            stage['instructions'] = 'New review acceptance applies during this attempt.'
        self.engine.provider = LocalReviewer(['output/deliverable.md'], before_final=change_contract)
        result = self.engine.step(mission['id'])
        self.assertNotIn('error', result)
        self.assertEqual(mission['steps'][-1]['qa']['decision'], 'REVISE')
        self.assertNotEqual(mission['status'], 'AWAITING_APPROVAL')

    def test_missing_legacy_binding_requires_fresh_qa_and_key_order_is_stable(self):
        mission, stage = self.reviewed()
        step = mission['steps'][-1]
        step['review_context'].pop('stage_contract_sha256', None)
        path = self.case.workspace.root(mission['id']) / f"meta/review_context_qa_{step['attempt']}.json"
        path.write_text(json.dumps(step['review_context']))
        self.assertFalse(self.engine._review_is_current(mission))
        mission.update(next_stage_id='qa', status='PAUSED', approval={'status': 'NOT_REQUESTED'})
        self.engine.provider = LocalReviewer(['output/deliverable.md'])
        self.engine.step(mission['id'])
        self.assertTrue(self.engine._review_is_current(mission))
        reordered = dict(reversed(list(stage.items())))
        stage.clear()
        stage.update(reordered)
        self.assertTrue(self.engine._review_is_current(json.loads(json.dumps(mission))))
        self.engine.approve(mission['id'], 'Fresh current review contract.')


if __name__ == '__main__':
    unittest.main()
