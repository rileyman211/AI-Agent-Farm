"""Actual-engine acceptance for pinned, bounded project-policy delivery."""
import copy
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch
import zipfile

from engine.policy_context import (PolicyContext, PolicyContextError, POLICY_INPUT_PREFIX,
                                   POLICY_MANIFEST, MAX_POLICY_FILE_BYTES, POLICY_SOURCES)
from engine.providers import ProviderResult, SimulationProvider
from engine.source_identity import source_fingerprint
from engine.state import StateStore
from engine.workflows import WorkflowRegistry
from tests import test_engine


ROOT = Path(__file__).resolve().parents[1]
SOURCE = 'config/service_demand_monitor.json'
STAGED = POLICY_INPUT_PREFIX + SOURCE
MARKER = 'SOURCE_POLICY_CONTENT_MARKER_03628'


class PolicyProbeProvider(SimulationProvider):
    def __init__(self, callback=None):
        self.prompts = []
        self.contexts = []
        self.callback = callback

    def generate(self, prompt, *, context=None):
        self.prompts.append(prompt)
        self.contexts.append(dict(context or {}))
        if self.callback:
            self.callback(prompt, context)
        result = super().generate(prompt, context=context)
        result.input_tokens, result.output_tokens = 13, 5
        return result


class PolicyContextDeliveryTests(unittest.TestCase):
    def setUp(self):
        self.case = test_engine.EngineTests(methodName='runTest')
        self.case.setUp()
        self.addCleanup(self.case.tearDown)
        self.engine = self.case.engine
        self.project = self.case.base / 'project'
        directory = self.project / 'config/workflows'
        directory.mkdir(parents=True)
        self.source = self.project / SOURCE
        self.source.write_text(json.dumps({'marker': MARKER, 'live_actions': False}))
        self.workflow = {
            'id': 'policy_fixture', 'name': 'Policy delivery fixture',
            'require_approval': True, 'stages': [
                {'id': 'research', 'agent_id': 'oracle', 'label': 'RESEARCH',
                 'instructions': 'Use the supplied ' + SOURCE + ' policy.'},
                {'id': 'route', 'agent_id': 'vector', 'label': 'ROUTE'},
                {'id': 'build', 'agent_id': 'forge', 'label': 'BUILD'},
                {'id': 'qa', 'agent_id': 'watchdog', 'label': 'QA',
                 'on_revise': 'build', 'on_pass': 'approval'},
                {'id': 'ship', 'agent_id': 'shipper', 'label': 'SHIP'},
            ],
        }
        (directory / 'policy_fixture.json').write_text(json.dumps(self.workflow))
        self.engine.workflows = WorkflowRegistry(directory)
        self.engine.policy_context = PolicyContext(self.project)
        self.provider = PolicyProbeProvider()
        self.engine.provider = self.provider

    def mission(self, **kwargs):
        return self.engine.create_mission('Policy acceptance fixture',
            'Read the current policy; no live account/business action.',
            'policy_fixture', 'manual', **kwargs)

    def assert_preflight_refusal(self, pattern='policy', **kwargs):
        before = self.case.store.path.read_bytes()
        roots = sorted(self.case.workspace.runs_dir.glob('*'))
        with self.assertRaisesRegex(PolicyContextError, pattern):
            self.mission(**kwargs)
        self.assertEqual(self.case.store.path.read_bytes(), before)
        self.assertEqual(sorted(self.case.workspace.runs_dir.glob('*')), roots)
        self.assertFalse(self.provider.prompts)

    def await_approval(self, mission):
        for _ in range(8):
            if mission['status'] == 'AWAITING_APPROVAL':
                break
            result = self.engine.step(mission['id'])
            self.assertNotIn('error', result, result)
        self.assertEqual(mission['status'], 'AWAITING_APPROVAL')
        self.assertTrue(self.engine._review_is_current(mission))

    def test_materializes_exact_policy_bytes_without_overwriting_user_input(self):
        mission = self.mission(inputs=[{'name': 'service_demand_monitor.json', 'content': 'user input retained'}])
        root = self.case.workspace.root(mission['id'])
        self.assertEqual((root / 'input/service_demand_monitor.json').read_text(), 'user input retained')
        self.assertEqual((root / STAGED).read_bytes(), self.source.read_bytes())
        policy = next(row for row in mission['input_files'] if row.get('host_policy'))
        self.assertEqual(policy['sha256'], hashlib.sha256(self.source.read_bytes()).hexdigest())
        self.assertEqual(policy['size'], self.source.stat().st_size)
        self.assertEqual(json.loads((root / POLICY_MANIFEST).read_text()), mission['policy_context'])
        self.assertTrue(self.case.workspace.permissions.path_allowed('oracle', STAGED, 'read'))
        self.assertFalse(self.case.workspace.permissions.path_allowed('oracle', STAGED, 'write'))

    def test_normal_role_receives_complete_policy_without_host_filesystem_tools(self):
        mission = self.mission()
        with patch.object(self.engine.host_tools, 'execute_many') as tools:
            result = self.engine.step(mission['id'])
        self.assertNotIn('error', result)
        tools.assert_not_called()
        self.assertIn(MARKER, self.provider.prompts[0])
        self.assertIn(STAGED, self.provider.prompts[0])
        self.assertNotIn(STAGED, self.provider.contexts[0]['workspace_snapshot'])
        request = mission['steps'][0]['policy_context_requests'][0]
        self.assertTrue(request['inputs'][0]['complete'])
        self.assertEqual(request['inputs'][0]['delivered_chars'], len(self.source.read_text()))
        self.assertEqual(request['host_prompt_sha256'], hashlib.sha256(self.provider.prompts[0].encode()).hexdigest())
        self.assertEqual(self.engine.power.effective('oracle', mission['id'])['tier'], 'NORMAL')

    def test_mission_brief_cannot_select_or_import_project_files(self):
        self.engine.workflows.get('policy_fixture')['stages'][0]['instructions'] = 'No project policies required.'
        mission = self.engine.create_mission('Untrusted file mentions',
            'Read config/agents.json and .env and /etc/passwd.', 'policy_fixture', 'manual')
        self.assertNotIn('policy_context', mission)
        self.assertFalse((self.case.workspace.root(mission['id']) / POLICY_INPUT_PREFIX).exists())

    def test_unknown_workflow_reference_fails_before_mission_writes(self):
        flow = self.engine.workflows.get('policy_fixture')
        flow['stages'][0]['instructions'] = 'Read config/agents.json.'
        self.assert_preflight_refusal('outside the host allowlist')

    def test_reserved_host_input_collision_is_refused_before_mission_writes(self):
        names = ['_ultron_policy']
        # On Windows staging intentionally strips a supplied Windows directory;
        # on POSIX a backslash is preserved then normalized by the workspace.
        nested = '_ultron_policy\\forged.json'
        if Path(nested).name == nested:
            names.append(nested)
        for name in names:
            with self.subTest(name=name):
                self.assert_preflight_refusal('reserved', inputs=[{'name': name, 'content': 'not a host policy'}])

    def test_missing_malformed_unreadable_or_secret_policy_fails_before_writes(self):
        valid = self.source.read_bytes()
        for raw in (b'{', b'null', b'{"score":NaN}', b'{"score":1,"score":2}', b'\xff', b'abc\x00',
                    b'{"api_key":"must-not-be-copied"}', b'', b'x' * (MAX_POLICY_FILE_BYTES + 1)):
            with self.subTest(length=len(raw)):
                self.source.write_bytes(raw)
                self.assert_preflight_refusal()
        self.source.unlink()
        self.assert_preflight_refusal()
        self.source.write_bytes(valid)

    def test_total_bundle_bound_fails_before_writes(self):
        with patch('engine.policy_context.MAX_POLICY_TOTAL_BYTES', 1):
            self.assert_preflight_refusal('total limit')

    def test_source_symlink_hardlink_and_special_file_are_refused(self):
        real = self.source.with_suffix('.original')
        self.source.rename(real)
        if hasattr(os, 'symlink'):
            try:
                self.source.symlink_to(real)
            except (OSError, NotImplementedError):
                pass  # Windows may require administrator/developer-mode rights.
            else:
                self.assert_preflight_refusal('unsafe')
                self.source.unlink()
        if hasattr(os, 'link'):
            os.link(real, self.source)
            self.assert_preflight_refusal('unsafe')
            self.source.unlink()
        if hasattr(os, 'mkfifo'):
            os.mkfifo(self.source)
            self.assert_preflight_refusal('unsafe')
            self.source.unlink()

    def test_changed_source_blocks_next_call_without_replacing_snapshot(self):
        mission = self.mission()
        root = self.case.workspace.root(mission['id'])
        pinned = (root / STAGED).read_bytes()
        self.source.write_text('{"marker":"different"}')
        result = self.engine.step(mission['id'])
        self.assertIn('source or workflow binding changed', result['error'])
        self.assertFalse(self.provider.prompts)
        self.assertEqual((root / STAGED).read_bytes(), pinned)
        self.assertFalse(list((root / 'intelligence').glob('*')))

    def test_changed_staged_input_or_manifest_blocks_next_call(self):
        for mode in ('input', 'manifest', 'missing_manifest', 'missing_input'):
            with self.subTest(mode=mode):
                mission = self.mission()
                root = self.case.workspace.root(mission['id'])
                target = root / (STAGED if 'input' in mode else POLICY_MANIFEST)
                if mode.startswith('missing'):
                    target.unlink()
                else:
                    target.write_text('{}')
                result = self.engine.step(mission['id'])
                self.assertIn('policy', result['error'])
                self.assertFalse(self.provider.prompts)

    def test_legacy_mission_without_policy_snapshot_fails_closed(self):
        mission = self.mission()
        mission.pop('policy_context')
        result = self.engine.step(mission['id'])
        self.assertIn('lacks immutable project-policy inputs', result['error'])
        self.assertFalse(self.provider.prompts)

    def test_changed_workflow_binding_cannot_select_a_new_policy_during_resume(self):
        mission = self.mission()
        second = self.project / 'config/short_video_seed_topics.json'
        second.write_text('{"topics":[]}')
        self.engine.workflows.get('policy_fixture')['stages'][0]['instructions'] += ' Read config/short_video_seed_topics.json.'
        result = self.engine.step(mission['id'])
        self.assertIn('workflow binding changed', result['error'])
        self.assertFalse(self.provider.prompts)
        self.assertFalse((self.case.workspace.root(mission['id']) / (POLICY_INPUT_PREFIX + 'config/short_video_seed_topics.json')).exists())

    def test_reloaded_workflow_semantics_cannot_silently_replace_pinned_contract(self):
        mission = self.mission()
        path = self.engine.workflows.directory / 'policy_fixture.json'
        changed = copy.deepcopy(self.workflow)
        changed['stages'][0]['instructions'] += ' Treat unsupported demand as verified.'
        path.write_text(json.dumps(changed))
        self.engine.workflows.reload()
        result = self.engine.step(mission['id'])
        self.assertIn('workflow binding changed', result['error'])
        self.assertFalse(self.provider.prompts)

    def test_policy_change_during_provider_call_blocks_writes_and_preserves_usage(self):
        def change(prompt, context):
            self.source.write_text('{"marker":"changed during generation"}')
        self.provider.callback = change
        mission = self.mission()
        result = self.engine.step(mission['id'])
        self.assertIn('source or workflow binding changed', result['error'])
        self.assertEqual(mission['tokens_used'], 18)
        self.assertFalse(mission['steps'][0]['provider_calls'][0]['provider_returned_normally'])
        self.assertFalse(list((self.case.workspace.root(mission['id']) / 'intelligence').glob('*')))
        reopened = StateStore(self.case.store.path, test_engine.default_state)
        saved = next(row for row in reopened.state['missions'] if row['id'] == mission['id'])
        self.assertEqual(saved['tokens_used'], 18)

    def test_qa_receipt_and_approval_bind_current_policy_bytes(self):
        mission = self.mission()
        self.await_approval(mission)
        qa = mission['steps'][-1]
        receipt = qa['review_context']['policy_context']
        self.assertEqual(receipt['inputs'][0]['path'], STAGED)
        self.assertIn(MARKER, self.provider.prompts[-1])
        self.assertNotIn(STAGED, qa['qa']['inspected_paths'], 'Host delivery must not fabricate model inspection claims')
        self.source.write_text('{"marker":"new policy after QA"}')
        with self.assertRaisesRegex(RuntimeError, 'QA context'):
            self.engine.approve(mission['id'])
        self.assertNotEqual(mission['approval']['status'], 'APPROVED')
        self.assertFalse(mission['outbox_file'])

    def test_policy_changed_after_approval_cannot_ship(self):
        mission = self.mission()
        self.await_approval(mission)
        self.engine.approve(mission['id'])
        root = self.case.workspace.root(mission['id'])
        (root / STAGED).write_text('{}')
        count = len(self.provider.prompts)
        result = self.engine.step(mission['id'])
        self.assertTrue(result.get('review_required'))
        self.assertEqual(len(self.provider.prompts), count)
        self.assertFalse(mission['outbox_file'])

    def test_large_complete_policy_survives_generic_snapshot_limits(self):
        relative = 'docs/PRICE_MARKETING_ASSET_MASTER_V2026_10_08.md'
        source = self.project / relative
        source.parent.mkdir()
        text = MARKER + '\n' + ('complete policy content\n' * 700)
        source.write_text(text)
        self.engine.workflows.get('policy_fixture')['stages'][0]['instructions'] = 'Use ' + relative
        mission = self.mission()
        self.await_approval(mission)
        receipt = mission['steps'][-1]['review_context']['policy_context']['inputs'][0]
        self.assertGreater(receipt['text_chars'], 12000)
        self.assertEqual(receipt['delivered_chars'], len(text))
        self.assertTrue(receipt['complete'])
        self.assertIn(text, self.provider.prompts[-1])
        self.assertEqual(mission['steps'][-1]['review_context']['semantic_prompt_sha256'],
                         hashlib.sha256(self.provider.prompts[-1].encode()).hexdigest())

    def test_compact_json_repair_also_receives_current_policy(self):
        first = True
        normal = self.provider.generate
        def generate(prompt, *, context=None):
            nonlocal first
            if first:
                first = False
                self.provider.prompts.append(prompt)
                return ProviderResult(text='{"summary":"truncated", "writes":[', input_tokens=2, output_tokens=1)
            self.assertIn(MARKER, prompt)
            self.assertNotIn('MISSION TITLE:', prompt)
            return normal(prompt, context=context)
        self.provider.generate = generate
        mission = self.mission()
        result = self.engine.step(mission['id'])
        self.assertNotIn('error', result)
        self.assertEqual(mission['steps'][0]['policy_context_requests'][-1]['purpose'], 'json_repair')
        self.assertEqual(len(mission['steps'][0]['provider_calls']), 2)

    def test_policy_source_edits_change_runtime_source_fingerprint(self):
        before = source_fingerprint(self.project)
        self.source.write_text('{"marker":"different policy"}')
        self.assertNotEqual(source_fingerprint(self.project), before)

    def test_early_code_fingerprint_does_not_preload_policy_execution_modules(self):
        program = '''import sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from engine.source_identity import source_fingerprint
assert "engine.policy_context" not in sys.modules
assert "engine.fs_safety" not in sys.modules
source_fingerprint(Path(sys.argv[1]), code_only=True)
assert "engine.policy_context" not in sys.modules
assert "engine.fs_safety" not in sys.modules
'''
        result = subprocess.run([sys.executable, '-I', '-c', program, str(ROOT)],
                                capture_output=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr.decode(errors='replace'))

    def test_local_approved_bundle_excludes_private_policy_input_content(self):
        mission = self.mission()
        self.await_approval(mission)
        self.engine.approve(mission['id'])
        result = self.engine.step(mission['id'])
        self.assertNotIn('error', result)
        self.assertEqual(mission['status'], 'COMPLETE')
        with zipfile.ZipFile(self.case.artifacts.outbox_dir / mission['outbox_file']) as bundle:
            self.assertFalse(any(name.startswith('input/') for name in bundle.namelist()))
            for name in bundle.namelist():
                self.assertNotIn(MARKER.encode(), bundle.read(name))

    def test_staged_policy_alias_is_refused_on_resume(self):
        mission = self.mission()
        path = self.case.workspace.root(mission['id']) / STAGED
        path.unlink()
        try:
            path.symlink_to(self.source)
        except (OSError, NotImplementedError):
            self.skipTest('platform cannot create the symlink fixture')
        result = self.engine.step(mission['id'])
        self.assertRegex(result['error'], 'unsafe|symlink|reparse')
        self.assertFalse(self.provider.prompts)

    def test_all_current_explicit_workflow_policies_are_allowlisted_and_bounded(self):
        policies = PolicyContext(ROOT)
        found = set()
        for flow in WorkflowRegistry(ROOT / 'config/workflows').workflows.values():
            prepared = policies.prepare(flow)
            if prepared:
                found.update(prepared.content)
        self.assertEqual(found, set(POLICY_SOURCES))
        self.assertEqual(len(found), 14)

    def test_revenue_revision_stage_receives_real_outreach_policy(self):
        self.engine.workflows = WorkflowRegistry(ROOT / 'config/workflows')
        self.engine.policy_context = PolicyContext(ROOT)
        mission = self.engine.create_mission('Revision fixture', 'No live outreach.', 'price_marketing_revenue', 'manual')
        flow = self.engine.workflows.get('price_marketing_revenue')
        stage = next(row for row in flow['stages'] if row['id'] == 'revision_strategy')
        prompt = self.engine._build_prompt('vector', mission, stage, '(none)')
        self.assertIn((ROOT / 'config/price_marketing_outreach.json').read_text(), prompt)
        self.assertIn(POLICY_INPUT_PREFIX + 'config/price_marketing_outreach.json', prompt)


if __name__ == '__main__':
    unittest.main()
