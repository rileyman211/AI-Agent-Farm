"""Actual approved engine/broker batches, using only fixture loopback delivery."""
import json
import threading
import unittest
from unittest.mock import patch

from engine.connectors import ConnectorError
from engine.providers import ProviderResult, SimulationProvider
from engine.runner import WorkflowEngine
from engine.state import StateStore
from tests import test_connectors as connectors
from tests import test_engine as engines


class BatchProvider(SimulationProvider):
    def generate(self, prompt, *, context=None):
        if context.get('agent_id') == 'shipper':
            return ProviderResult(json.dumps({'summary': 'fixture batch', 'writes': [],
                'action_recipes': [{'recipe_id': 'test_webhook_recipe',
                                    'params': {'instruction': label}}
                                   for label in ['first', 'second', 'third']]}))
        return super().generate(prompt, context=context)


class ExternalBatchCancellationTests(unittest.TestCase):
    def setUp(self):
        self.fixture = engines.EngineTests(methodName='runTest')
        self.fixture.setUp()
        self.addCleanup(self.fixture.tearDown)
        self.connector = connectors.ConnectorTests(methodName='runTest')
        self.connector.setUp()
        self.addCleanup(self.connector.tearDown)
        self.engine = self.fixture.engine
        self.engine.provider = BatchProvider()
        self.engine.external_actions = self.connector.broker
        self.engine.action_recipes = self.connector.recipes
        self.mission = self.engine.create_mission('Fixture batch', 'Local acceptance only.',
            'core_handoff', 'manual', delivery_recipe_id='test_webhook_recipe')
        self.mid = self.mission['id']
        self.fixture.run_manual_to_approval(self.mid)
        self.engine.approve(self.mid)
        self.engine.step(self.mid)
        self.assertEqual(self.mission['status'], 'AWAITING_ACTION_APPROVAL')
        self.assertEqual(len(self.mission['external_action_plan']['actions']), 3)

    def approve(self):
        return self.engine.approve_external_actions(self.mid, confirm='EXECUTE EXTERNAL ACTIONS')

    def saved(self):
        return next(row for row in json.loads(self.fixture.store.path.read_text())['missions'] if row['id'] == self.mid)

    def assert_stopped(self, count=1):
        self.assertEqual(len(connectors.CaptureHandler.calls), count)
        self.assertEqual(self.mission['status'], 'CANCELLED')
        self.assertIsNone(self.mission['outbox_file'])
        self.assertEqual(self.fixture.store.state['metrics']['cancelled'], 1)
        self.assertEqual(self.fixture.store.state['metrics']['completed'], 0)
        self.assertEqual(len(self.saved()['external_action_receipts']), count)

    def test_cancel_after_first_success_prevents_remaining_real_posts(self):
        original = self.connector.broker._execute_webhook
        def post(*args):
            receipt = original(*args)
            self.engine.cancel(self.mid)
            return receipt
        with patch.object(self.connector.broker, '_execute_webhook', side_effect=post):
            self.approve()
        self.assert_stopped()
        self.assertEqual(self.saved()['external_action_receipts'][0]['status'], 'SUCCEEDED')

    def test_cancel_after_approval_before_dispatch_makes_no_post(self):
        original = self.fixture.store.event
        def event(kind, *args, **kwargs):
            result = original(kind, *args, **kwargs)
            if kind == 'ACTION_APPROVAL':
                self.engine.cancel(self.mid)
            return result
        with patch.object(self.fixture.store, 'event', side_effect=event):
            self.approve()
        self.assert_stopped(0)

    def test_partial_receipts_survive_later_broker_exception(self):
        original = self.connector.broker.execute_action
        calls = []
        def execute(*args):
            calls.append(args)
            if len(calls) > 1:
                raise ConnectorError('fixture uncertain dispatch', uncertain=True)
            return original(*args)
        with patch.object(self.connector.broker, 'execute_action', side_effect=execute):
            with self.assertRaisesRegex(ConnectorError, 'uncertain dispatch'):
                self.approve()
        self.assertEqual(self.saved()['status'], 'ACTION_REVIEW')
        self.assertEqual(len(self.saved()['external_action_receipts']), 1)
        self.assertEqual(self.saved()['external_action_receipts'][0]['status'], 'SUCCEEDED')
        self.assertEqual(len(connectors.CaptureHandler.calls), 1)

    def test_uncertain_result_stops_later_independent_actions(self):
        original = self.connector.broker._execute_webhook
        calls = []
        def post(*args):
            calls.append(args)
            if len(calls) == 2:
                raise ConnectorError('fixture response lost', uncertain=True)
            return original(*args)
        with patch.object(self.connector.broker, '_execute_webhook', side_effect=post):
            self.approve()
        self.assertEqual(len(calls), 2)
        saved = self.saved()
        self.assertEqual(saved['status'], 'ACTION_REVIEW')
        self.assertEqual([row['status'] for row in saved['external_action_receipts']], ['SUCCEEDED', 'UNCERTAIN'])
        self.assertIsNone(saved['outbox_file'])

    def test_receipt_artifact_failure_prevents_the_next_post(self):
        original = self.fixture.workspace.runtime_write_json
        def write(mid, path, data):
            if path == 'meta/external_action_receipts.json':
                raise OSError('fixture receipt disk unavailable')
            return original(mid, path, data)
        with patch.object(self.fixture.workspace, 'runtime_write_json', side_effect=write):
            with self.assertRaisesRegex(OSError, 'receipt disk'):
                self.approve()
        self.assertEqual(len(connectors.CaptureHandler.calls), 1)
        self.assertEqual(self.saved()['status'], 'ACTION_REVIEW')
        self.assertEqual(len(self.saved()['external_action_receipts']), 1)

    def test_real_thread_stop_waits_for_receipt_and_duplicate_approval_is_refused(self):
        entered, release = threading.Event(), threading.Event()
        errors = []
        original = self.connector.broker._execute_webhook
        def post(*args):
            entered.set()
            if not release.wait(3):
                raise AssertionError('fixture action release missing')
            return original(*args)
        def run():
            try:self.approve()
            except Exception as exc:errors.append(exc)
        with patch.object(self.connector.broker, '_execute_webhook', side_effect=post):
            worker = threading.Thread(target=run)
            worker.start()
            try:
                self.assertTrue(entered.wait(2))
                with self.assertRaisesRegex(RuntimeError, 'in progress|reconciliation'):
                    self.approve()
                with self.assertRaisesRegex(RuntimeError, 'in progress'):
                    self.engine.reject_external_actions(self.mid)
                with self.assertRaisesRegex(RuntimeError, 'in progress'):
                    self.engine.pause(self.mid)
                with self.assertRaisesRegex(RuntimeError, 'in progress'):
                    self.engine.resume(self.mid)
                self.assertTrue(self.engine.step(self.mid)['external_action_in_progress'])
                self.engine.start_auto(self.mid)
                self.assertEqual(self.engine._workers, {})
                with self.fixture.store.lock:
                    with self.assertRaisesRegex(RuntimeError, 'in progress'):
                        self.engine._complete_locked(self.mission)
                self.engine.cancel(self.mid)
                self.assertTrue(self.mission['cancel_requested'])
                self.assertTrue(self.engine.step(self.mid)['terminal'])
                self.assertNotEqual(self.mission['status'], 'CANCELLED')
            finally:
                release.set()
                worker.join(4)
            self.assertFalse(worker.is_alive())
        self.assertEqual(errors, [])
        self.assert_stopped()
        self.assertEqual(self.fixture.store.state['metrics']['external_action_approvals'], 1)

    def test_restart_after_receipt_leaves_batch_for_review_without_replay(self):
        original = self.connector.broker.execute_action
        calls = []
        def execute(*args):
            calls.append(args)
            if len(calls) == 2:
                raise SystemExit('fixture process loss')
            return original(*args)
        with patch.object(self.connector.broker, 'execute_action', side_effect=execute):
            with self.assertRaises(SystemExit):self.approve()
        restored = StateStore(self.fixture.store.path, engines.default_state)
        engine = WorkflowEngine(restored, self.fixture.workflows, self.fixture.permissions,
            self.fixture.artifacts, self.fixture.workspace, BatchProvider(), 'simulation',
            external_actions=self.connector.broker, action_recipes=self.connector.recipes)
        saved = engine._mission(self.mid)
        self.assertEqual(saved['status'], 'ACTION_REVIEW')
        self.assertEqual(len(saved['external_action_receipts']), 1)
        self.assertTrue(saved['recovery_required'])
        with self.assertRaises(RuntimeError):engine.approve_external_actions(self.mid, confirm='EXECUTE EXTERNAL ACTIONS')
        self.assertEqual(len(connectors.CaptureHandler.calls), 1)

    def test_normal_batch_completes_and_each_receipt_counts_once(self):
        self.approve()
        saved = self.saved()
        self.assertEqual(saved['status'], 'COMPLETE')
        self.assertEqual(len(connectors.CaptureHandler.calls), 3)
        self.assertEqual(len(saved['external_action_receipts']), 3)
        self.assertEqual(self.fixture.store.state['metrics']['external_action_execs'], 3)
        self.assertEqual(self.fixture.store.state['metrics']['completed'], 1)
        self.assertTrue(saved['outbox_file'])

    def test_local_packaging_failure_keeps_known_delivery_receipts_for_review(self):
        with patch.object(self.fixture.artifacts, 'ship', side_effect=OSError('fixture ZIP unavailable')):
            with self.assertRaisesRegex(OSError, 'ZIP unavailable'):
                self.approve()
        saved = self.saved()
        self.assertEqual(saved['status'], 'ACTION_REVIEW')
        self.assertEqual(saved['external_execution']['status'], 'REVIEW')
        self.assertEqual(len(saved['external_action_receipts']), 3)
        self.assertEqual(self.fixture.store.state['metrics']['completed'], 0)

    def test_unknown_receipt_identity_stops_batch_and_preserves_broker_truth(self):
        original = self.connector.broker.execute_action
        def wrong(*args):
            result = original(*args)
            return {**result, 'action_id': 'not-approved'}
        with patch.object(self.connector.broker, 'execute_action', side_effect=wrong):
            with self.assertRaisesRegex(RuntimeError, 'approved action'):
                self.approve()
        self.assertEqual(len(connectors.CaptureHandler.calls), 1)
        self.assertEqual(self.saved()['status'], 'ACTION_REVIEW')
        self.assertEqual(self.saved()['external_action_receipts'], [])
        self.assertEqual(self.connector.broker.ledger_snapshot(self.mid)['actions'][0]['status'], 'SUCCEEDED')


if __name__ == '__main__':unittest.main()
