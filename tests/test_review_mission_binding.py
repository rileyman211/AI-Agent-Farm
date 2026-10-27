"""Persisted QA cannot approve or ship a changed customer brief."""
import json
import unittest

from tests import test_engine
from tests.test_watchdog_context_evidence import LocalReviewer


class ReviewMissionBindingTests(unittest.TestCase):
    def setUp(self):
        self.case = test_engine.EngineTests('runTest')
        self.case.setUp()
        self.addCleanup(self.case.tearDown)
        self.engine = self.case.engine

    def reviewed(self):
        mission = self.engine.create_mission('Local binding fixture', 'Produce the original deliverable.', run_mode='manual')
        self.case.run_manual_to_approval(mission['id'])
        self.assertTrue(self.engine._review_is_current(mission))
        return mission

    def test_changed_brief_title_or_revision_requires_new_qa_before_approval(self):
        for key, value in (('brief', 'Additional customer requirement: a second finished file.'),
                           ('title', 'A different customer outcome'), ('revision_count', 7)):
            with self.subTest(key=key):
                mission = self.reviewed()
                mission[key] = value
                self.assertFalse(self.engine._review_is_current(mission))
                with self.assertRaisesRegex(RuntimeError, '(?i)review|context|QA'):
                    self.engine.approve(mission['id'], 'Must not approve stale requirements.')
                self.assertEqual(mission['next_stage_id'], 'qa')
                self.assertIsNone(mission.get('outbox_file'))

    def test_changed_brief_after_approval_cannot_ship_from_saved_state(self):
        mission = self.reviewed()
        self.engine.approve(mission['id'], 'Approve original fixture only.')
        mission['brief'] += ' Changed after approval.'
        self.case.store.save()
        restored = next(m for m in json.loads(self.case.store.path.read_text())['missions'] if m['id'] == mission['id'])
        self.assertFalse(self.engine._review_is_current(restored))
        reviewer = LocalReviewer([])
        self.engine.provider = reviewer
        result = self.engine.step(mission['id'])
        self.assertTrue(result.get('review_required'), result)
        self.assertEqual(reviewer.prompts, [])
        self.assertEqual(mission['next_stage_id'], 'qa')
        self.assertIsNone(mission.get('outbox_file'))

    def test_brief_change_during_qa_response_is_revise_not_pass(self):
        mission = self.reviewed()
        mission.update(next_stage_id='qa', status='PAUSED', approval={'status': 'NOT_REQUESTED'})
        def change():
            mission['brief'] += ' Requirement changed during model call.'
        self.engine.provider = LocalReviewer(['output/deliverable.md'], before_final=change)
        result = self.engine.step(mission['id'])
        self.assertNotIn('error', result)
        self.assertEqual(mission['steps'][-1]['qa']['decision'], 'REVISE')
        self.assertNotEqual(mission['status'], 'AWAITING_APPROVAL')

    def test_legacy_missing_binding_refuses_and_fresh_qa_restores_current_proof(self):
        mission = self.reviewed()
        step = mission['steps'][-1]
        step['review_context'].pop('mission_context_sha256', None)
        path = self.case.workspace.root(mission['id']) / f"meta/review_context_qa_{step['attempt']}.json"
        path.write_text(json.dumps(step['review_context']))
        self.assertFalse(self.engine._review_is_current(mission))
        mission['brief'] += ' New brief for fresh review.'
        mission.update(next_stage_id='qa', status='PAUSED', approval={'status': 'NOT_REQUESTED'})
        self.engine.provider = LocalReviewer(['output/deliverable.md'])
        self.engine.step(mission['id'])
        self.assertTrue(self.engine._review_is_current(mission))
        restored = json.loads(json.dumps(mission))
        self.assertTrue(self.engine._review_is_current(restored))
        self.engine.approve(mission['id'], 'Fresh fixture review only.')


if __name__ == '__main__':
    unittest.main()
