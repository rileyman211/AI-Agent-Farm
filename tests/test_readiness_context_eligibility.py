"""Do not arm recurring work that already fails its required context floor."""
import json
import os
import unittest
from unittest.mock import patch

from engine.policy_context import POLICY_SOURCES, PolicyContext, PolicyContextError
from engine.readiness import ReadinessError
from tests import test_engine, test_readiness


DEFAULTS = {'OLLAMA_NUM_CTX': '8192', 'OLLAMA_NUM_PREDICT': '4096',
            'OLLAMA_MIN_OUTPUT_RESERVE': '1024', 'OLLAMA_CONTEXT_OVERHEAD': '256'}
LARGE_FIXTURE = {**DEFAULTS, 'OLLAMA_NUM_CTX': '65536'}


class ReadinessContextEligibilityTests(unittest.TestCase):
    def setUp(self):
        self.case = test_readiness.RevenueReadinessTests(methodName='runTest')
        self.case.setUp()
        self.addCleanup(self.case.tearDown)
        self.engine_case = test_engine.EngineTests(methodName='runTest')
        self.engine_case.setUp()
        self.addCleanup(self.engine_case.tearDown)
        self.case.automation.engine = self.engine_case.engine
        self.provider = test_readiness.FakeOllama()
        self.provider.model = 'qwen3:8b'
        self.host = test_readiness.FakeHostWeb()
        self.doctor = self.case.doctor(self.provider, live=True, host_tools=self.host)

    def prove_host_web(self):
        # Deliberately larger fake allocation isolates an observed web receipt.
        # It is not a proposed hardware setting or a real-model capability test.
        with patch.dict(os.environ, LARGE_FIXTURE):
            self.doctor.probe_web()

    def test_default_context_cannot_arm_even_with_healthy_provider_and_fresh_web_receipt(self):
        self.prove_host_web()
        before = self.case.store.path.read_bytes()
        with patch.dict(os.environ, DEFAULTS):
            snapshot = self.doctor.snapshot()
            self.assertFalse(snapshot['ready_to_arm'])
            check = next(x for x in snapshot['checks'] if x['id'] == 'local_context')
            self.assertFalse(check['ok'])
            self.assertTrue(check['required'])
            self.assertFalse(snapshot['local_context']['ok'])
            failed = snapshot['local_context']['blocked_stages']
            self.assertTrue(any(x['workflow_id'] == 'price_marketing_scout'
                                and x['stage_id'] == 'discover' for x in failed))
            self.assertTrue(any(x['stage_id'] == 'qa' for x in failed))
            with self.assertRaisesRegex(ReadinessError, 'context'):
                self.doctor.arm_revenue()
        self.assertEqual(self.case.automation.schedules, [])
        self.assertEqual(self.doctor.revenue.calls, 0)
        self.assertEqual(self.provider.calls, 0)
        self.assertEqual(len(self.host.calls), 1)
        self.assertEqual(self.case.store.path.read_bytes(), before)
        self.assertEqual(self.engine_case.store.state['missions'], [])
        self.assertFalse(list(self.engine_case.workspace.runs_dir.glob('*')))

    def test_larger_declared_fake_capacity_can_arm_without_changing_limits(self):
        self.prove_host_web()
        with patch.dict(os.environ, LARGE_FIXTURE):
            before = dict(os.environ)
            snapshot = self.doctor.snapshot()
            self.assertTrue(snapshot['local_context']['ok'])
            self.assertTrue(snapshot['local_context']['minimum_context_only'])
            self.assertFalse(snapshot['local_context']['provider_input_retention_verified'])
            self.assertGreater(snapshot['local_context']['checked_stages'], 0)
            self.assertTrue(snapshot['ready_to_arm'])
            result = self.doctor.arm_revenue(auto_prepare_count=0, interval_hours=24)
            self.assertTrue(result['ok'])
            self.assertEqual(dict(os.environ), before)
        self.assertEqual(len(self.case.automation.schedules), 1)
        self.assertEqual(self.provider.calls, 0)

    def test_invalid_context_configuration_is_a_failed_check_not_snapshot_exception(self):
        for key, value in [('OLLAMA_NUM_CTX', '0'), ('OLLAMA_NUM_CTX', 'nan'),
                           ('OLLAMA_NUM_PREDICT', '-1'), ('OLLAMA_MIN_OUTPUT_RESERVE', '0')]:
            with self.subTest(key=key, value=value), patch.dict(os.environ, {**DEFAULTS, key: value}):
                snapshot = self.doctor.snapshot()
                self.assertFalse(snapshot['ready_to_probe'])
                self.assertFalse(snapshot['ready_to_arm'])
                self.assertFalse(snapshot['local_context']['ok'])
                with self.assertRaises(ReadinessError):
                    self.doctor.arm_revenue()
        self.assertEqual(self.case.automation.schedules, [])
        self.assertEqual(self.provider.calls, 0)
        self.assertEqual(self.host.calls, [])

    def test_missing_loaded_execution_metadata_fails_closed(self):
        del self.case.automation.engine
        with patch.dict(os.environ, LARGE_FIXTURE):
            snapshot = self.doctor.snapshot()
            self.assertFalse(snapshot['ready_to_arm'])
            self.assertFalse(snapshot['local_context']['ok'])
            with self.assertRaises(ReadinessError):
                self.doctor.arm_revenue()
        self.assertFalse(self.case.automation.schedules)
        self.assertEqual(self.provider.calls, 0)

    def test_missing_or_unsafe_required_policy_cannot_arm(self):
        with patch.dict(os.environ, LARGE_FIXTURE), patch.object(
                self.engine_case.engine.policy_context, 'prepare',
                side_effect=PolicyContextError('unavailable required policy')):
            snapshot = self.doctor.snapshot()
            self.assertFalse(snapshot['local_context']['ok'])
            self.assertFalse(snapshot['ready_to_arm'])
            with self.assertRaises(ReadinessError):
                self.doctor.arm_revenue()
        self.assertFalse(self.case.automation.schedules)
        self.assertEqual(self.provider.calls, 0)

    def test_preflight_never_exports_required_policy_contents(self):
        source = self.engine_case.base / 'policy-source-fixture'
        for name in POLICY_SOURCES:
            destination = source / name
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes((test_readiness.ROOT / name).read_bytes())
        path = source / 'config/prospect_finder.json'
        value = json.loads(path.read_text())
        private = 'PRIVATE_POLICY_CONTENT_DO_NOT_EXPORT'
        value['fixture_marker'] = private
        path.write_text(json.dumps(value))
        self.engine_case.engine.policy_context = PolicyContext(source)
        with patch.dict(os.environ, DEFAULTS):
            report = self.doctor.snapshot()['local_context']
        dumped = json.dumps(report)
        self.assertNotIn(private, dumped)
        self.assertNotIn('fixture_marker', dumped)
        for stage in report['blocked_stages']:
            self.assertGreater(stage['minimum_prompt_utf8_bytes'], stage['max_prompt_utf8_bytes'])


if __name__ == '__main__':
    unittest.main()
