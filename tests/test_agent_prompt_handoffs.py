"""Physical handoffs and truthful tool availability in delivered role prompts."""
import json
from pathlib import Path
import re
import unittest
from unittest.mock import patch

from engine.hosttools import HostToolError
from engine.providers import BaseProvider, ProviderResult
from engine.workspace import WorkspaceError
from tests import test_engine


class RevenueHandoffProvider(BaseProvider):
    name = 'handoff-fixture'
    model = 'NO-LIVE-MODEL'

    def generate(self, prompt, *, context=None):
        stage = context['stage_id']
        if stage == 'sales_pack':
            if 'output/outreach_draft_v1.md' not in prompt:
                raise AssertionError('Production was never asked for the draft its consumer needs')
            writes = [{'path': 'output/outreach_draft_v1.md', 'content': 'DRAFT_V1_PHYSICAL_MARKER'}]
        elif stage == 'revision_strategy':
            if 'DRAFT_V1_PHYSICAL_MARKER' not in context['workspace_snapshot']:
                raise AssertionError('Strategy did not receive the physical draft')
            writes = [{'path': 'plans/revision_notes.md', 'content': 'REVISION_PLAN_PHYSICAL_MARKER'}]
        elif stage == 'conversion_revision':
            for marker in ('DRAFT_V1_PHYSICAL_MARKER', 'REVISION_PLAN_PHYSICAL_MARKER'):
                if marker not in context['workspace_snapshot']:
                    raise AssertionError('Rewrite did not receive its physical input')
            writes = [{'path': 'output/outreach_revised_v2.md', 'content': 'REVISED_V2_PHYSICAL_MARKER'}]
        elif stage == 'adversarial_critique':
            for marker in ('REVISED_V2_PHYSICAL_MARKER', 'REVISION_PLAN_PHYSICAL_MARKER'):
                if marker not in context['workspace_snapshot']:
                    raise AssertionError('Adversarial reviewer did not receive its physical input')
            writes = [{'path': 'intelligence/preapproval_critique.md', 'content': 'MUST_FIX: none in fixture'}]
        else:
            raise AssertionError('Unexpected fixture stage')
        return ProviderResult(text=json.dumps({'summary': 'Fixture handoff', 'writes': writes}))


class AgentPromptHandoffTests(unittest.TestCase):
    def setUp(self):
        self.case = test_engine.EngineTests(methodName='runTest')
        self.case.setUp()
        self.addCleanup(self.case.tearDown)
        self.engine = self.case.engine
        self.mission = self.engine.create_mission('Handoff acceptance', 'Fixture only; no external work.', run_mode='manual')

    def prompt(self, role='oracle'):
        return self.engine._build_prompt(role, self.mission, {'id': 'fixture', 'label': 'FIXTURE'}, '(fixture)')

    def availability(self, role='oracle'):
        marker = 'HOST TOOL AVAILABILITY (this stage): '
        prompt = self.prompt(role)
        self.assertIn(marker, prompt)
        return json.loads(prompt.split(marker, 1)[1].split('\n', 1)[0])

    def test_downstream_review_roles_read_physical_inputs_but_cannot_rewrite_them(self):
        workspace = self.case.workspace
        mid = self.mission['id']
        workspace.write_text(mid, 'vector', 'plans/qualification.json', '{"qualified":true}')
        workspace.write_text(mid, 'forge', 'output/draft.md', 'physical draft')
        for role, path in [('oracle', 'plans/qualification.json'), ('oracle', 'output/draft.md'), ('vector', 'output/draft.md')]:
            with self.subTest(role=role, path=path):
                self.assertTrue(workspace.read_text(mid, role, path))
                self.assertIn(path, workspace.snapshot(mid, role))
                with self.assertRaises(WorkspaceError):
                    workspace.write_text(mid, role, path, 'forbidden rewrite')
        for role in ('oracle', 'vector'):
            with self.assertRaises(WorkspaceError):
                workspace.read_text(mid, role, 'meta/evidence_baseline.json')

    def test_revenue_draft_crosses_production_strategy_rewrite_and_critique(self):
        self.engine.provider = RevenueHandoffProvider()
        mission = self.engine.create_mission('Revenue handoff fixture', 'Only test file handoffs.', 'price_marketing_revenue', 'manual')
        mission['next_stage_id'] = 'sales_pack'
        for expected in ('sales_pack', 'revision_strategy', 'conversion_revision', 'adversarial_critique'):
            result = self.engine.step(mission['id'])
            self.assertNotIn('error', result, result)
            self.assertEqual(mission['steps'][-1]['stage_id'], expected)
            self.assertEqual(mission['steps'][-1]['status'], 'COMPLETE')
        self.assertTrue((self.case.workspace.root(mission['id']) / 'intelligence/preapproval_critique.md').is_file())
        self.assertEqual(mission['approval']['status'], 'NOT_REQUESTED')
        self.assertFalse(mission['external_action_receipts'])

    def test_normal_prompt_reports_no_host_filesystem_or_web_access(self):
        self.engine.host_tools.web_enabled = False
        self.assertEqual(self.availability()['tools'], [])
        with self.assertRaises(HostToolError):
            self.engine.host_tools.execute('oracle', self.mission['id'], {'tool': 'fs.read', 'path': 'input/missing.txt'})

    def test_tool_prompt_tracks_mission_grant_revocation_and_web_setting(self):
        self.engine.host_tools.web_enabled = True
        self.case.engine.power.grant('oracle', 'ELEVATED', self.mission['id'])
        tools = self.availability()['tools']
        self.assertIn('fs.read', tools)
        self.assertIn('shell.exec', tools)
        self.assertIn('web.fetch', tools)
        self.case.engine.power.revoke(agent_id='oracle', mission_id=self.mission['id'])
        tools = self.availability()['tools']
        self.assertNotIn('fs.read', tools)
        self.assertIn('web.fetch', tools)
        self.engine.host_tools.web_enabled = False
        self.assertEqual(self.availability()['tools'], [])

    def test_shipping_network_denial_is_advertised_and_enforced_before_broker(self):
        self.engine.host_tools.web_enabled = True
        self.assertNotIn('web.fetch', self.availability('shipper')['tools'])
        for tool in ('web.fetch', 'web.search', 'jobfeed.search', 'ats.search'):
            with self.subTest(tool=tool), patch.object(self.engine.host_tools, 'execute_many') as execute:
                receipts = self.engine._execute_host_tools('shipper', self.mission, [{'tool': tool, 'url': 'https://example.com'}])
                execute.assert_not_called()
                self.assertFalse(receipts[0]['ok'])
                self.assertIn('denies network', receipts[0]['error'])
                self.assertEqual(self.mission['host_tool_audit'][-1], receipts[0])
        self.assertEqual(self.case.store.state['metrics']['host_tool_denials'], 4)

    def test_project_file_references_in_current_stage_instructions_resolve(self):
        root = Path(__file__).resolve().parents[1]
        for workflow in self.case.workflows.list():
            for stage in workflow['stages']:
                for path in re.findall(r'(?:config|docs)/[A-Za-z0-9_./-]+\.(?:json|md)', stage.get('instructions', '')):
                    with self.subTest(workflow=workflow['id'], stage=stage['id'], path=path):
                        self.assertTrue((root / path).is_file(), 'Stage refers to an absent project file')
        outreach = json.loads((root / 'config/price_marketing_outreach.json').read_text())
        self.assertTrue((root / outreach['revision_system']).is_file())


if __name__ == '__main__':
    unittest.main()
