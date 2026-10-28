"""Accepted engine executions prove workers; metadata and saved labels cannot."""
import json
import os
import hashlib
import unittest
from unittest.mock import patch

from engine.readiness import ReadinessError, RevenueLaunchDoctor
from engine.providers import OllamaProvider, SimulationProvider
from engine.runner import WorkflowEngine
from tests import test_engine, test_ollama_completion_acceptance, test_readiness


class WorkerVerificationTests(unittest.TestCase):
    def setUp(self):
        self.http = test_ollama_completion_acceptance.OllamaCompletionAcceptanceTests('runTest')
        self.http.setUp()
        self.addCleanup(self.http.tearDown)

        def tags(handler):
            body = json.dumps({'models': [{'name': 'qwen3:8b'}]}).encode()
            handler.send_response(200)
            handler.send_header('Content-Length', str(len(body)))
            handler.end_headers()
            handler.wfile.write(body)

        self.tags_patch = patch.object(self.http.server.RequestHandlerClass, 'do_GET', tags, create=True)
        self.tags_patch.start()
        self.addCleanup(self.tags_patch.stop)
        self.case = test_engine.EngineTests('runTest')
        self.case.setUp()
        self.addCleanup(self.case.tearDown)
        self.provider = OllamaProvider()
        self.case.engine.provider = self.provider
        self.case.engine.runtime_mode = 'ollama'
        self.readiness_case = test_readiness.RevenueReadinessTests('runTest')
        self.readiness_case.setUp()
        self.addCleanup(self.readiness_case.tearDown)
        self.readiness_case.automation.engine = self.case.engine
        self.doctor = RevenueLaunchDoctor(
            self.readiness_case.root, self.provider, self.readiness_case.packs,
            self.readiness_case.automation,
            test_readiness.FakeRevenue(self.readiness_case.automation), self.readiness_case.store,
            host_tools=test_readiness.FakeHostWeb())
        # Deliberately large fake capacity isolates worker verification. This
        # changes only this test environment, never actual model configuration.
        self.context_patch = patch.dict(os.environ, {'OLLAMA_NUM_CTX': '65536'})
        self.context_patch.start()
        self.addCleanup(self.context_patch.stop)

    def mission(self):
        return self.case.engine.create_mission(
            'Owned HTTP worker acceptance fixture', 'Build the ordinary physical local artifact.',
            'core_handoff', 'manual')

    def execute(self, mission):
        stage = next(s for s in self.case.workflows.get(mission['workflow_id'])['stages']
                     if s['id'] == mission['next_stage_id'])
        aid = stage['agent_id']
        # These are deterministic HTTP fixture bytes, never an actual-model
        # mission or useful output claim. The real engine/provider path runs.
        response = SimulationProvider().generate('', context={
            'agent': self.case.permissions.agent(aid)['name'], 'agent_id': aid,
            'brief': mission['brief'], 'title': mission['title'],
            'revision': mission['revision_count'], 'qa_feedback': mission.get('qa_feedback', ''),
            'workspace_snapshot': self.case.workspace.snapshot(mission['id'], aid),
        }).text
        self.http.payload.update(model='qwen3:8b', response=response)
        return self.case.engine.step(mission['id'])

    def workers(self):
        return self.case.engine.worker_verification.snapshot([
            {'id': 'worker_fixture', 'workflow_id': 'core_handoff'}])

    def oracle(self):
        return next(row for row in self.workers()['workers'] if row['agent_id'] == 'oracle')

    def test_metadata_and_web_probe_cannot_arm_an_unexecuted_worker(self):
        self.http.payload['response'] = ''  # Generation would fail, but metadata is healthy.
        self.assertTrue(self.provider.status()['ok'])
        observed = self.doctor.probe_web()
        self.assertTrue(observed['web_probe']['ok'])
        self.assertFalse(observed['ready_to_arm'])
        self.assertEqual(observed['recommendation'], 'RUN ADMITTED MANUAL MISSION TO VERIFY LOCAL WORKERS')
        with self.assertRaisesRegex(ReadinessError, 'worker|Worker'):
            self.doctor.arm_revenue()
        self.assertEqual(self.http.requests, [])
        self.assertEqual(self.readiness_case.automation.schedules, [])

    def test_accepted_stage_supplies_current_role_model_and_physical_evidence(self):
        mission = self.mission()
        result = self.execute(mission)
        self.assertNotIn('error', result)
        row = self.oracle()
        self.assertEqual(row['state'], 'VERIFIED')
        receipt = row['receipt']
        self.assertEqual(receipt['mission_id'], mission['id'])
        self.assertEqual(receipt['model'], 'qwen3:8b')
        self.assertEqual(receipt['input_tokens'] + receipt['output_tokens'], 48)
        artifact = self.case.artifacts.runs_dir / receipt['artifact']['path']
        self.assertEqual(hashlib.sha256(artifact.read_bytes()).hexdigest(), receipt['artifact']['sha256'])
        saved = json.loads(self.case.store.path.read_text())['missions'][0]['steps'][0]['worker_verification']
        self.assertEqual(saved, receipt)
        self.assertFalse(self.workers()['ok'])  # Other roles did not execute.
        self.assertEqual(len(self.http.requests), 1)
        self.assertFalse(self.doctor.snapshot()['ready_to_arm'])

    def test_only_completed_engine_execution_can_verify_all_required_roles(self):
        mission = self.mission()
        for _ in range(8):
            self.assertNotIn('error', self.execute(mission))
            if mission['status'] == 'AWAITING_APPROVAL':
                break
        self.assertEqual(mission['status'], 'AWAITING_APPROVAL')
        self.assertFalse(self.workers()['ok'])
        self.case.engine.approve(mission['id'], 'Approval of isolated deterministic fixture only.')
        self.assertNotIn('error', self.execute(mission))
        self.assertEqual(mission['status'], 'COMPLETE')
        self.assertTrue(self.workers()['ok'])
        observed = self.doctor.probe_web()
        self.assertTrue(observed['ready_to_arm'])
        self.assertEqual(len(self.http.requests), len(mission['steps']))
        self.assertEqual(mission['tokens_used'], 48 * len(mission['steps']))
        self.assertEqual(self.readiness_case.automation.schedules, [])

    def test_direct_provider_call_cannot_create_engine_verification(self):
        self.http.payload.update(model='qwen3:8b')
        self.provider.generate('Return the fixture envelope.')
        self.assertEqual(self.oracle()['state'], 'UNVERIFIED')
        self.assertEqual(len(self.http.requests), 1)

    def test_legacy_completion_identity_or_unknown_usage_cannot_verify(self):
        for field in ['model', 'done', 'done_reason', 'prompt_eval_count']:
            with self.subTest(field=field):
                mission = self.mission()
                self.http.payload.update(model='qwen3:8b', done=True, done_reason='stop', prompt_eval_count=37)
                original = self.provider.generate

                def omit(prompt, *, context=None):
                    self.http.payload.pop(field, None)
                    return original(prompt, context=context)

                with patch.object(self.provider, 'generate', side_effect=omit):
                    self.execute(mission)
                self.assertEqual(self.oracle()['state'], 'UNVERIFIED')

    def test_later_failed_execution_removes_prior_role_verification(self):
        mission = self.mission()
        self.execute(mission)
        self.assertEqual(self.oracle()['state'], 'VERIFIED')
        later = self.mission()
        self.http.payload.update(done=False, model='qwen3:8b')
        self.execute(later)
        self.assertEqual(later['status'], 'FAILED')
        self.assertEqual(self.oracle()['state'], 'UNVERIFIED')

    def test_missing_or_changed_step_artifact_invalidates_verification(self):
        for mutation in ['delete', 'change']:
            with self.subTest(mutation=mutation):
                mission = self.mission()
                self.execute(mission)
                row = self.oracle()
                path = self.case.artifacts.runs_dir / row['receipt']['artifact']['path']
                if mutation == 'delete':
                    path.unlink()
                else:
                    path.write_text('changed evidence')
                self.assertEqual(self.oracle()['state'], 'UNVERIFIED')

    def test_provider_configuration_and_loaded_authority_drift_invalidate(self):
        for mutation in ['endpoint', 'model', 'allocation', 'permission', 'workflow']:
            with self.subTest(mutation=mutation):
                mission = self.mission()
                self.execute(mission)
                self.assertEqual(self.oracle()['state'], 'VERIFIED')
                target, attribute, value = {
                    'endpoint': (self.provider, 'url', self.provider.url + '/changed'),
                    'model': (self.provider, 'model', 'unobserved-model'),
                    'permission': (self.case.permissions, 'agents', {}),
                    'workflow': (self.case.workflows, 'workflows', {}),
                }.get(mutation, (None, None, None))
                if mutation == 'allocation':
                    with patch.dict(os.environ, {'OLLAMA_TEMPERATURE': '0.9'}):
                        self.assertEqual(self.oracle()['state'], 'UNVERIFIED')
                elif mutation == 'permission':
                    agents = json.loads(json.dumps(self.case.permissions.agents))
                    agents['oracle']['capabilities'].append('changed-fixture-authority')
                    with patch.object(target, attribute, agents):
                        self.assertEqual(self.oracle()['state'], 'UNVERIFIED')
                elif mutation == 'workflow':
                    workflows = json.loads(json.dumps(self.case.workflows.workflows))
                    workflows['core_handoff']['stages'][0]['label'] += ' changed'
                    with patch.object(target, attribute, workflows):
                        self.assertEqual(self.oracle()['state'], 'UNVERIFIED')
                else:
                    with patch.object(target, attribute, value):
                        self.assertTrue(all(r['state'] != 'VERIFIED' for r in self.workers()['workers']))

    def test_replacing_provider_and_restarting_engine_cannot_import_saved_verification(self):
        mission = self.mission()
        self.execute(mission)
        self.assertEqual(self.oracle()['state'], 'VERIFIED')
        with patch.object(self.case.engine, 'provider', OllamaProvider()):
            self.assertEqual(self.oracle()['state'], 'UNVERIFIED')
        restarted = WorkflowEngine(
            self.case.store, self.case.workflows, self.case.permissions, self.case.artifacts,
            self.case.workspace, self.provider, 'ollama', memory=self.case.memory, evidence=self.case.evidence)
        rows = restarted.worker_verification.snapshot([{'id': 'fixture', 'workflow_id': 'core_handoff'}])
        self.assertTrue(all(row['state'] == 'UNVERIFIED' for row in rows['workers']))

    def test_old_success_cannot_complete_a_newer_failed_verification(self):
        older, newer = self.mission(), self.mission()
        original, nested = self.provider.generate, []

        def generate(prompt, *, context=None):
            if not nested:
                nested.append(True)
                self.assertEqual(self.oracle()['state'], 'VERIFYING')
                self.http.payload['done'] = False
                self.execute(newer)
                self.assertEqual(newer['status'], 'FAILED')
                self.http.payload['done'] = True
            return original(prompt, context=context)

        with patch.object(self.provider, 'generate', side_effect=generate):
            self.execute(older)
        self.assertEqual(older['steps'][-1]['status'], 'COMPLETE')
        self.assertEqual(older['steps'][-1]['worker_verification']['state'], 'UNVERIFIED')
        self.assertEqual(self.oracle()['state'], 'UNVERIFIED')
        self.assertFalse(self.case.engine.worker_verification._attempts)
        self.assertEqual(len(self.http.requests), 2)

    def test_state_save_failure_never_opens_verification(self):
        mission = self.mission()
        original, failed = self.case.store.save, []

        def save():
            if mission['steps'] and mission['steps'][-1]['status'] == 'COMPLETE' and not failed:
                failed.append(True)
                raise OSError('owned fixture state persistence failure')
            return original()

        with patch.object(self.case.store, 'save', side_effect=save):
            self.execute(mission)
        self.assertTrue(failed)
        self.assertEqual(mission['status'], 'FAILED')
        self.assertEqual(self.oracle()['state'], 'UNVERIFIED')
        self.assertFalse(self.case.engine.worker_verification._attempts)

    def test_cancelled_admitted_call_retains_usage_but_never_verifies(self):
        mission = self.mission()
        original = self.provider.generate

        def generate(prompt, *, context=None):
            result = original(prompt, context=context)
            self.case.engine.cancel(mission['id'])
            return result

        with patch.object(self.provider, 'generate', side_effect=generate):
            self.execute(mission)
        self.assertEqual(mission['status'], 'CANCELLED')
        self.assertEqual(mission['tokens_used'], 48)
        self.assertEqual(self.oracle()['state'], 'UNVERIFIED')

    def test_real_swarm_configuration_can_verify_only_its_selected_model(self):
        from engine.swarm import SwarmRegistry
        self.case.engine.swarm = SwarmRegistry(test_engine.ROOT / 'config/swarm.json')
        mission = self.mission()
        self.execute(mission)
        self.assertEqual(self.oracle()['state'], 'VERIFIED')
        row = self.oracle()
        self.assertEqual(row['receipt']['model'], mission['steps'][-1]['worker_model'])

    def test_current_disk_authority_is_required_and_old_proof_does_not_revive(self):
        path = self.case.base / 'agents.json'
        original = self.case.permissions.path.read_bytes()
        path.write_bytes(original)
        with patch.object(self.case.permissions, 'path', path):
            mission = self.mission()
            self.execute(mission)
            self.assertEqual(self.oracle()['state'], 'VERIFIED')
            path.write_bytes(original + b'\n')
            self.assertEqual(self.oracle()['state'], 'UNVERIFIED')
            path.write_bytes(original)
            self.assertEqual(self.oracle()['state'], 'UNVERIFIED')


if __name__ == '__main__':
    unittest.main()
