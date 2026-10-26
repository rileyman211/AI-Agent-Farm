import base64
import json
import os
import tempfile
import time
import unittest
from unittest.mock import patch
from pathlib import Path

from engine.artifacts import ArtifactStore
from engine.permissions import CapabilityRegistry, CapabilityError
from engine.providers import BaseProvider, ProviderResult, SimulationProvider
from engine.runner import WorkflowEngine
from engine.state import StateStore, utcnow
from engine.workspace import WorkspaceManager, WorkspaceError
from engine.workflows import WorkflowRegistry
from engine.memory import MemoryStore
from engine.evidence import EvidenceLedger
from engine.packs import WorkflowPackRegistry
from tests.pack_fixture import enabled_pack_registry

ROOT = Path(__file__).resolve().parents[1]


class HighTokenProvider(BaseProvider):
    name = 'high-token'
    model = 'TEST'

    def generate(self, prompt: str, *, context=None) -> ProviderResult:
        payload = {'summary': 'would have written', 'writes': [{'path': 'intelligence/should_not_exist.md', 'content': 'blocked by budget'}]}
        return ProviderResult(text=json.dumps(payload), input_tokens=60, output_tokens=60, metadata={'provider': self.name, 'model': self.model})


class MalformedThenRepairProvider(BaseProvider):
    name = 'repair-test'
    model = 'TEST'

    def __init__(self):
        self.calls = 0

    def generate(self, prompt: str, *, context=None) -> ProviderResult:
        self.calls += 1
        if self.calls == 1:
            return ProviderResult(
                text='{"summary":"draft","writes":[{"path":"intelligence/repaired.md","content":"unfinished',
                input_tokens=10,
                output_tokens=10,
                metadata={'provider': self.name, 'model': self.model},
            )
        if 'STRUCTURED OUTPUT REPAIR REQUIRED' not in prompt:
            raise AssertionError('second provider call must be the bounded JSON repair request')
        payload = {
            'summary': 'repaired syntax without host mutation',
            'writes': [{'path': 'intelligence/repaired.md', 'content': 'recovered safely'}],
        }
        return ProviderResult(
            text=json.dumps(payload),
            input_tokens=12,
            output_tokens=8,
            metadata={'provider': self.name, 'model': self.model},
        )


class DoubleMalformedThenCompactRepairProvider(BaseProvider):
    name = 'double-repair-test'
    model = 'TEST'

    def __init__(self):
        self.calls = 0
        self.prompts = []

    def generate(self, prompt: str, *, context=None) -> ProviderResult:
        self.calls += 1
        self.prompts.append(prompt)
        if self.calls == 1:
            return ProviderResult(
                text='{"summary":"first truncated","writes":[{"path":"intelligence/repaired_twice.md","content":"unfinished',
                input_tokens=10, output_tokens=10,
                metadata={'provider': self.name, 'model': self.model},
            )
        if 'STRUCTURED OUTPUT REPAIR REQUIRED' not in prompt:
            raise AssertionError('repair calls must use compact structured repair')
        if 'PHYSICAL WORKSPACE SNAPSHOT:' in prompt or 'MISSION TITLE:' in prompt:
            raise AssertionError('compact JSON repair must not resend the full mission prompt')
        if self.calls == 2:
            return ProviderResult(
                text='{"summary":"second repair also truncated","writes":[{"path":"intelligence/repaired_twice.md","content":"still unfinished',
                input_tokens=8, output_tokens=8,
                metadata={'provider': self.name, 'model': self.model},
            )
        payload = {
            'summary': 'second bounded repair recovered safely',
            'writes': [{'path': 'intelligence/repaired_twice.md', 'content': 'recovered on compact repair two'}],
        }
        return ProviderResult(
            text=json.dumps(payload),
            input_tokens=8, output_tokens=8,
            metadata={'provider': self.name, 'model': self.model},
        )


class MisroutedThenScopeRepairProvider(BaseProvider):
    name = 'scope-repair-test'
    model = 'TEST'

    def __init__(self):
        self.calls = 0

    def generate(self, prompt: str, *, context=None) -> ProviderResult:
        self.calls += 1
        if self.calls == 1:
            return ProviderResult(
                text=json.dumps({
                    'summary': 'accidentally jumped to FORGE output',
                    'writes': [{'path': 'output/buyer_shortlist.json', 'content': '{"wrong_stage":true}'}],
                }),
                input_tokens=7,
                output_tokens=7,
                metadata={'provider': self.name, 'model': self.model},
            )
        if 'ROLE-SCOPE WRITE REPAIR REQUIRED' not in prompt:
            raise AssertionError('second provider call must be the bounded role-scope repair')
        if 'output/buyer_shortlist.json' not in prompt or 'intelligence' not in prompt:
            raise AssertionError('repair prompt must identify rejected path and allowed scope')
        return ProviderResult(
            text=json.dumps({
                'summary': 'corrected to ORACLE workspace scope',
                'writes': [{'path': 'intelligence/scope_repaired.json', 'content': '{"ok":true}'}],
            }),
            input_tokens=8,
            output_tokens=6,
            metadata={'provider': self.name, 'model': self.model},
        )


class OllamaScoutResearchProvider(BaseProvider):
    name = 'ollama'
    model = 'qwen3:1.7b'

    def __init__(self):
        self.calls = 0

    def generate(self, prompt: str, *, context=None) -> ProviderResult:
        self.calls += 1
        if self.calls == 1:
            return ProviderResult(
                text=json.dumps({
                    'summary': 'Tried to finish too early.',
                    'writes': [{'path':'intelligence/candidate_research.json','content':'{"candidates":[]}'}],
                    'research_sources': [],
                }),
                input_tokens=5,
                output_tokens=5,
                metadata={'provider': self.name, 'model': self.model},
            )
        if self.calls == 2 and 'HOST TOOL RESULTS' in prompt:
            return ProviderResult(
                text=json.dumps({
                    'summary': 'Grounded final research.',
                    'writes': [{
                        'path':'intelligence/candidate_research.json',
                        'content':'{"candidates":[{"business":"Example"}]}'
                    }],
                    'research_sources': [{
                        'url':'https://example.com/research',
                        'title':'Example Research',
                        'claim':'Public evidence observed by the host.',
                        'evidence':'Observed result.',
                        'tool':'web.search',
                    }],
                }),
                input_tokens=5,
                output_tokens=5,
                metadata={'provider': self.name, 'model': self.model},
            )
        if self.calls == 2:
            if 'LIVE RESEARCH TOOL ROUND REQUIRED' not in prompt:
                raise AssertionError('ULTRON must force or host-own a bounded web research round')
            return ProviderResult(
                text=json.dumps({
                    'summary': 'Requesting bounded public research.',
                    'writes': [],
                    'host_actions': [{'tool':'web.search','query':'example local business marketing need','limit':3}],
                }),
                input_tokens=5,
                output_tokens=5,
                metadata={'provider': self.name, 'model': self.model},
            )
        if 'HOST TOOL RESULTS' not in prompt:
            raise AssertionError('final research call must receive authoritative host results')
        return ProviderResult(
            text=json.dumps({
                'summary': 'Grounded final research.',
                'writes': [{
                    'path':'intelligence/candidate_research.json',
                    'content':'{"candidates":[{"business":"Example"}]}'
                }],
                'research_sources': [{
                    'url':'https://example.com/research',
                    'title':'Example Research',
                    'claim':'Public evidence observed by the host.',
                    'evidence':'Observed result.',
                    'tool':'web.search',
                }],
            }),
            input_tokens=5,
            output_tokens=5,
            metadata={'provider': self.name, 'model': self.model},
        )


class FakeWebHostTools:
    web_enabled = True

    def execute_many(self, agent_id, mission_id, actions):
        self.last_actions = list(actions)
        return [{
            'tool':'web.search',
            'ok':True,
            'query':'example local business marketing need',
            'results':[{'title':'Example Research','url':'https://example.com/research'}],
        }]


class FalsePassProvider(SimulationProvider):
    def generate(self, prompt: str, *, context=None) -> ProviderResult:
        context = context or {}
        if context.get('agent') == 'WATCHDOG':
            payload = {
                'decision': 'PASS', 'reasons': ['looks fine'], 'instructions': 'ship it',
                'inspected_paths': [],
                'writes': [{'path': 'qa/latest_report.md', 'content': '# bad reviewer\nPASS without naming output'}],
            }
            return ProviderResult(text=json.dumps(payload), metadata={'provider': self.name, 'model': self.model})
        return super().generate(prompt, context=context)


class ResearchProvider(SimulationProvider):
    name = 'starnet'
    model = 'FAKE-STARNET'

    def generate(self, prompt: str, *, context=None) -> ProviderResult:
        context = context or {}
        if context.get('agent') == 'ORACLE':
            sink = context.get('event_sink')
            if callable(sink):
                sink({'event': 'run.started', 'run_id': 'research-run'})
                sink({'event': 'tool.started', 'run_id': 'research-run', 'tool': 'web_search', 'call_id': 'w1'})
                sink({'event': 'tool.completed', 'run_id': 'research-run', 'tool': 'web_search', 'call_id': 'w1', 'error': False})
                sink({'event': 'run.completed', 'run_id': 'research-run'})
            payload = {
                'summary': 'Researched one public source.',
                'writes': [{'path': 'intelligence/research.md', 'content': '# Research\nSource-backed fact captured.'}],
                'research_sources': [{
                    'url': 'https://example.com/research', 'title': 'Example Research',
                    'claim': 'Example source supports the test claim.', 'evidence': 'A short source-backed excerpt.', 'tool': 'web_search',
                }],
                'memory_candidates': [{'kind': 'research-pattern', 'text': 'Prefer source-backed current research over unsupported assumptions.', 'tags': ['research'], 'confidence': 0.9}],
            }
            return ProviderResult(text=json.dumps(payload), input_tokens=10, output_tokens=10, metadata={'provider': self.name, 'model': self.model, 'run_id': 'research-run'})
        return super().generate(prompt, context=context)


def default_state():
    return {
        'version': '0.8', 'booted_at': utcnow(), 'event_seq': 0,
        'missions': [], 'events': [], 'agents': [], 'runtime': {},
        'metrics': {
            'runs': 0, 'completed': 0, 'failed': 0, 'cancelled': 0, 'revisions': 0,
            'spend': 0.0, 'input_tokens': 0, 'output_tokens': 0, 'tool_writes': 0, 'triggered': 0,
        },
    }


class EngineTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.store = StateStore(base / 'data' / 'state.json', default_state)
        self.permissions = CapabilityRegistry(ROOT / 'config' / 'agents.json')
        self.workflows = WorkflowRegistry(ROOT / 'config' / 'workflows')
        self.artifacts = ArtifactStore(base / 'runs', base / 'outbox')
        self.workspace = WorkspaceManager(base / 'runs', self.permissions)
        self.memory = MemoryStore(base / 'data' / 'memory.sqlite3')
        self.evidence = EvidenceLedger(self.workspace)
        self.engine = WorkflowEngine(
            self.store, self.workflows, self.permissions, self.artifacts,
            self.workspace, SimulationProvider(), 'simulation', memory=self.memory, evidence=self.evidence
        )
        self.base = base

    def tearDown(self):
        # An auto mission can finish its last artifact write just after the test
        # observes COMPLETE. Quiesce and join worker threads before deleting the
        # test's temporary state tree to avoid a cross-thread rmtree race.
        with self.store.lock:
            for mission in self.store.state.get("missions", []):
                if mission.get("run_mode") == "auto":
                    mission["run_mode"] = "manual"
        workers = list(self.engine._workers.values())
        for worker in workers:
            if worker.is_alive():
                worker.join(timeout=5)
        if any(worker.is_alive() for worker in workers):
            self.fail("Auto mission worker still alive during test teardown")
        self.tmp.cleanup()

    def wait_status(self, mission_id, statuses, timeout=35):
        statuses = set(statuses if isinstance(statuses, (list, tuple, set)) else [statuses])
        end = time.time() + timeout
        while time.time() < end:
            # A worker assigns status before finishing its manifest/state write
            # under this same lock. Observe the committed boundary before the
            # caller inspects physical artifacts or issues an approval.
            with self.store.lock:
                mission = next(m for m in self.store.state['missions'] if m['id'] == mission_id)
                if mission['status'] in statuses:
                    return mission
            time.sleep(0.05)
        self.fail(f'mission did not reach one of {sorted(statuses)}')

    def wait_terminal(self, mission_id, timeout=35):
        return self.wait_status(mission_id, {'COMPLETE', 'FAILED', 'CANCELLED'}, timeout=timeout)

    def run_manual_to_approval(self, mission_id, max_steps=12):
        for _ in range(max_steps):
            mission = next(m for m in self.store.state['missions'] if m['id'] == mission_id)
            if mission['status'] == 'AWAITING_APPROVAL':
                return mission
            result = self.engine.step(mission_id)
            if result.get('error'):
                self.fail(result['error'])
        self.fail('manual mission did not reach AWAITING_APPROVAL')

    def test_live_research_receipt_requires_actual_search_result_or_fetched_content(self):
        self.assertFalse(WorkflowEngine._has_successful_host_web_result([
            {'tool':'web.search','ok':True,'results':[]}
        ]))
        self.assertFalse(WorkflowEngine._has_successful_host_web_result([
            {'tool':'web.fetch','ok':True,'url':'https://example.com','content':''}
        ]))
        self.assertTrue(WorkflowEngine._has_successful_host_web_result([
            {'tool':'web.search','ok':True,'results':[{'url':'https://example.com'}]}
        ]))
        self.assertTrue(WorkflowEngine._has_successful_host_web_result([
            {'tool':'web.fetch','ok':True,'url':'https://example.com','content':'page text'}
        ]))

    def test_ollama_live_scout_forces_host_web_round_before_accepting_research(self):
        provider = OllamaScoutResearchProvider()
        host_tools = FakeWebHostTools()
        engine = WorkflowEngine(
            self.store, self.workflows, self.permissions, self.artifacts, self.workspace,
            provider, 'ollama', memory=self.memory, evidence=self.evidence, host_tools=host_tools
        )
        # Isolate the host-web contract with synthetic capacity. This fake
        # provider does not measure any real model's context or hardware.
        with patch.dict(os.environ, {'OLLAMA_NUM_CTX': '65536'}):
            mission = engine.create_mission(
                'bounded scout',
                'Find one evidence-backed local prospect.',
                'price_marketing_scout',
                'manual',
                workflow_pack={'pack_id':'price_marketing_scout'},
            )
        result = engine.step(mission['id'])
        self.assertFalse(result['terminal'])
        current = next(m for m in self.store.state['missions'] if m['id'] == mission['id'])
        self.assertEqual(current['next_stage_id'], 'screen')
        self.assertEqual(provider.calls, 2)
        self.assertIn(host_tools.last_actions[0]['tool'], {'web.search', 'web.fetch'})
        web = [x for x in current['evidence_ledger']['sources'] if x.get('type') == 'web_research']
        self.assertEqual(len(web), 1)
        self.assertEqual(web[0]['verification'], 'ultron_host_web_tool_backed_attestation')
        self.assertGreaterEqual(self.store.state['metrics']['tool_backed_sources'], 1)
        research_file = self.base / 'runs' / mission['id'] / 'workspace' / 'intelligence' / 'candidate_research.json'
        self.assertTrue(research_file.exists())
        self.assertIn('Example', research_file.read_text(encoding='utf-8'))

    def test_live_scout_capability_accepts_starnet_or_web_enabled_ollama_only(self):
        class Provider:
            model = 'TEST'
            def __init__(self, name):
                self.name = name

        self.engine.provider = Provider('simulation')
        self.engine.host_tools.web_enabled = False
        self.assertFalse(self.engine._live_research_capable())

        self.engine.provider = Provider('ollama')
        self.assertFalse(self.engine._live_research_capable())
        self.engine.host_tools.web_enabled = True
        self.assertTrue(self.engine._live_research_capable())

        self.engine.provider = Provider('starnet')
        self.engine.host_tools.web_enabled = False
        self.assertTrue(self.engine._live_research_capable())

    def test_embedded_complete_json_object_is_parsed_without_semantic_rewrite(self):
        payload = WorkflowEngine._json_from_text(
            'preface that should be ignored\n```json\n{"summary":"ok","writes":[]}\n```\ntrailing note'
        )
        self.assertEqual(payload['summary'], 'ok')
        self.assertEqual(payload['writes'], [])

    def test_single_write_object_is_normalized_to_array(self):
        payload = self.engine._parse_agent_payload(
            '{"summary":"ok","writes":{"path":"plans/one.md","content":"safe"}}',
            'vector',
        )
        self.assertEqual(payload['writes'], [{'path':'plans/one.md','content':'safe'}])
        self.assertEqual(self.engine._invalid_write_paths('vector', payload['writes']), [])

    def test_arbitrary_write_object_shape_still_fails_closed(self):
        payload = self.engine._parse_agent_payload(
            '{"summary":"bad","writes":{"unexpected":"shape"}}',
            'vector',
        )
        self.assertEqual(self.engine._invalid_write_paths('vector', payload['writes']), ['<writes must be an array>'])

    def test_malformed_agent_json_gets_one_bounded_repair_before_stage_failure(self):
        provider = MalformedThenRepairProvider()
        engine = WorkflowEngine(
            self.store, self.workflows, self.permissions, self.artifacts, self.workspace,
            provider, 'repair-test', memory=self.memory, evidence=self.evidence
        )
        mission = engine.create_mission('repair json', 'Return a small valid intake packet.', 'core_handoff', 'manual')
        result = engine.step(mission['id'])
        self.assertFalse(result['terminal'])
        current = next(m for m in self.store.state['missions'] if m['id'] == mission['id'])
        self.assertEqual(current['next_stage_id'], 'route')
        self.assertEqual(provider.calls, 2)
        self.assertEqual(current['steps'][-1]['provider_metadata']['json_repair_retry'], True)
        self.assertEqual(current['steps'][-1]['provider_metadata']['json_repair_attempts'], 1)
        self.assertEqual(self.store.state['metrics']['structured_json_repairs'], 1)
        repaired = self.base / 'runs' / mission['id'] / 'workspace' / 'intelligence' / 'repaired.md'
        self.assertEqual(repaired.read_text(encoding='utf-8'), 'recovered safely')

    def test_second_compact_json_repair_recovers_repeated_truncation(self):
        provider = DoubleMalformedThenCompactRepairProvider()
        engine = WorkflowEngine(
            self.store, self.workflows, self.permissions, self.artifacts, self.workspace,
            provider, 'double-repair-test', memory=self.memory, evidence=self.evidence
        )
        mission = engine.create_mission('repair json twice', 'Return a small valid intake packet.', 'core_handoff', 'manual')
        result = engine.step(mission['id'])
        self.assertFalse(result['terminal'])
        current = next(m for m in self.store.state['missions'] if m['id'] == mission['id'])
        self.assertEqual(current['next_stage_id'], 'route')
        self.assertEqual(provider.calls, 3)
        meta = current['steps'][-1]['provider_metadata']
        self.assertTrue(meta['json_repair_retry'])
        self.assertTrue(meta['json_repair_compact'])
        self.assertEqual(meta['json_repair_attempts'], 2)
        self.assertEqual(self.store.state['metrics']['structured_json_repairs'], 2)
        repaired = self.base / 'runs' / mission['id'] / 'workspace' / 'intelligence' / 'repaired_twice.md'
        self.assertEqual(repaired.read_text(encoding='utf-8'), 'recovered on compact repair two')

    def test_passive_factory_requires_host_web_evidence_in_local_ollama_mode(self):
        mission = {
            'workflow_id': 'passive_income_factory',
            'workflow_pack': {'pack_id': 'passive_income_factory'},
        }
        original_name = self.engine.provider.name
        original_web = getattr(self.engine.host_tools, 'web_enabled', False)
        try:
            self.engine.provider.name = 'ollama'
            self.engine.host_tools.web_enabled = True
            self.assertTrue(self.engine._requires_ollama_host_web_evidence(mission, 'oracle'))
            self.assertFalse(self.engine._requires_ollama_host_web_evidence(mission, 'forge'))
        finally:
            self.engine.provider.name = original_name
            self.engine.host_tools.web_enabled = original_web

    def test_passive_distribution_requires_host_web_evidence(self):
        mission = {
            'workflow_id': 'passive_distribution_prep',
            'workflow_pack': {'pack_id': 'passive_distribution_prep'},
        }
        original_name = self.engine.provider.name
        original_web = getattr(self.engine.host_tools, 'web_enabled', False)
        try:
            self.engine.provider.name = 'ollama'
            self.engine.host_tools.web_enabled = True
            self.assertTrue(self.engine._requires_ollama_host_web_evidence(mission, 'oracle'))
            self.assertFalse(self.engine._requires_ollama_host_web_evidence(mission, 'forge'))
        finally:
            self.engine.provider.name = original_name
            self.engine.host_tools.web_enabled = original_web

    def test_passive_income_factory_is_sequential_same_audience_workflow(self):
        workflow = self.workflows.get('passive_income_factory')
        by_id = {s['id']: s for s in workflow['stages']}
        self.assertEqual(by_id['research_qa']['on_revise'], 'research')
        self.assertEqual(by_id['research_qa']['on_pass'], 'strategy')
        self.assertEqual(by_id['scope_qa']['on_revise'], 'strategy')
        self.assertEqual(by_id['scope_qa']['on_pass'], 'production')
        self.assertEqual(workflow.get('revision_scope'), 'per_stage')
        self.assertEqual(by_id['qa']['on_revise'], 'production')
        self.assertIn('Product 1 and Product 2', by_id['production']['instructions'])
        self.assertIn('same primary audience', by_id['production']['instructions'])

    def test_passive_income_factory_host_gate_requires_full_catalog(self):
        from engine.passive_income_builder import build_passive_income_workspace

        mission = self.engine.create_mission(
            'passive factory', 'Build two products for one audience.',
            'passive_income_factory', 'manual',
            workflow_pack={'pack_id':'passive_income_factory'},
        )
        required = [
            'output/product_1.md', 'output/product_1_quick_start.md', 'output/product_1_sales_page.md',
            'output/product_2.md', 'output/product_2_quick_start.md', 'output/product_2_sales_page.md',
            'output/lead_magnet.md', 'output/content_cluster.md',
            'output/fulfillment_plan.md', 'output/storefront_bundle.md',
        ]
        sizes = {
            'output/product_1.md': 2300,
            'output/product_1_quick_start.md': 1200,
            'output/product_1_sales_page.md': 1200,
            'output/product_2.md': 2700,
            'output/product_2_quick_start.md': 1200,
            'output/product_2_sales_page.md': 1200,
            'output/lead_magnet.md': 1900,
            'output/content_cluster.md': 2500,
            'output/fulfillment_plan.md': 1700,
            'output/storefront_bundle.md': 1900,
        }
        for i, rel in enumerate(required):
            prefix = 'PROVENANCE: test\n# ' + rel + '\n'
            if rel in {'output/fulfillment_plan.md','output/storefront_bundle.md'}:
                prefix += 'Owned landing page with direct Stripe checkout after human approval.\n'
            body = prefix + (('A' if i == 0 else chr(66 + (i % 20))) * sizes[rel])
            self.workspace.write_text(mission['id'], 'forge', rel, body)
        self.workspace.write_text(
            mission['id'], 'vector', 'plans/passive_catalog_strategy.md',
            'Primary audience: solo consultants\nProduct 1 and Product 2 solve adjacent problems.'
        )
        build_passive_income_workspace(self.workspace.root(mission['id']), mission)

        report = self.engine.quality.evaluate(mission, {
            'decision':'PASS','reasons':[],'instructions':'','inspected_paths':required,
        })
        self.assertEqual(report['decision'], 'PASS')
        self.assertNotIn('passive_income_factory_required_outputs', report['hard_failures'])
        self.assertNotIn('passive_income_factory_distinct_products', report['hard_failures'])
        self.assertNotIn('passive_income_factory_customer_packages', report['hard_failures'])
        self.assertNotIn('passive_income_factory_zip_structure', report['hard_failures'])


    def test_passive_distribution_workflow_and_host_gate(self):
        workflow = self.workflows.get('passive_distribution_prep')
        by_id = {s['id']: s for s in workflow['stages']}
        self.assertEqual(by_id['research_qa']['on_revise'], 'research')
        self.assertEqual(by_id['qa']['on_revise'], 'build')
        self.assertIn('distribution_channel_matrix.md', by_id['build']['instructions'])

        mission = self.engine.create_mission(
            'distribution prep', 'Prepare storefront launch materials.',
            'passive_distribution_prep', 'manual',
            workflow_pack={'pack_id':'passive_distribution_prep'},
        )
        required = [
            'output/distribution_channel_matrix.md',
            'output/primary_storefront_launch.md',
            'output/product_1_listing.md',
            'output/product_2_listing.md',
            'output/bundle_listing.md',
            'output/lead_magnet_capture.md',
            'output/payment_fulfillment_map.md',
            'output/publish_checklist.md',
        ]
        self.workspace.write_text(
            mission['id'], 'vector', 'plans/distribution_strategy.md',
            'PRIMARY_PROVIDER: payhip\nPrimary storefront: evidence-backed test channel. Fallback: another current channel.'
        )
        for rel in required:
            body = 'PROVENANCE: test\n# Distribution output\n' + ('useful storefront detail\n' * 60)
            if rel.endswith('primary_storefront_launch.md'):
                body += '\nPRIMARY_PROVIDER: payhip\n'
            if rel.endswith('payment_fulfillment_map.md'):
                body += '\ncheckout payment settlement payout bank arrival customer delivery\n'
            if rel.endswith('publish_checklist.md'):
                body += '\nHUMAN ACTION REQUIRED: login, identity/tax, terms, payment connection, publish approval.\n'
            self.workspace.write_text(mission['id'], 'forge', rel, body)
        inspected = ['plans/distribution_strategy.md'] + required
        report = self.engine.quality.evaluate(mission, {
            'decision':'PASS','reasons':[],'instructions':'','inspected_paths':inspected,
        })
        self.assertEqual(report['decision'], 'PASS', report)
        self.assertNotIn('passive_distribution_required_outputs', report['hard_failures'])
        self.assertNotIn('passive_distribution_payment_truth_chain', report['hard_failures'])
        self.assertNotIn('passive_distribution_human_gate', report['hard_failures'])
        self.assertNotIn('passive_distribution_provider_marker', report['hard_failures'])

    def test_active_cash_service_routes_revisions_to_stage_that_can_fix_them(self):
        workflow = self.workflows.get('active_cash_service')
        by_id = {s['id']: s for s in workflow['stages']}
        self.assertEqual(by_id['research_qa']['on_revise'], 'research')
        self.assertEqual(by_id['scope_qa']['on_revise'], 'strategy')
        self.assertEqual(by_id['qa']['on_revise'], 'production')
        self.assertIn('output/proof_sample.md', by_id['production']['instructions'])
        self.assertIn('output/outreach_draft.md', by_id['production']['instructions'])

    def test_active_cash_service_host_qa_requires_exact_outputs_and_provenance(self):
        mission = self.engine.create_mission(
            'active cash contract', 'Prepare a local sales package.',
            'active_cash_service', 'manual',
            workflow_pack={'pack_id': 'active_cash_microservice'},
        )
        required = [
            'output/proof_sample.md', 'output/outreach_draft.md',
            'output/fulfillment_checklist.md', 'output/delivery_manifest.md',
        ]
        for rel in required:
            self.workspace.write_text(mission['id'], 'forge', rel, 'PROVENANCE: test\ncontent')
        report = self.engine.quality.evaluate(mission, {
            'decision': 'PASS',
            'reasons': [],
            'instructions': '',
            'inspected_paths': required,
        })
        self.assertNotIn('active_cash_service_required_outputs', report['hard_failures'])
        self.assertNotIn('active_cash_service_provenance', report['hard_failures'])
        self.assertNotIn('active_cash_service_watchdog_coverage', report['hard_failures'])

    def test_money_scout_pack_uses_dedicated_exact_output_workflow(self):
        packs = enabled_pack_registry(ROOT / 'config' / 'workflow_packs.json', self.base / 'money_packs.test.json', {'money_opportunity_scout'})
        compiled = packs.compile('money_opportunity_scout', {})
        self.assertEqual(compiled['workflow_id'], 'money_opportunity_scout')
        workflow = self.workflows.get('money_opportunity_scout')
        production = next(s for s in workflow['stages'] if s['id'] == 'production')
        self.assertIn('output/opportunity_rankings.md', production['instructions'])
        self.assertIn('output/tonight_plan.md', production['instructions'])
        self.assertIn('Do not collapse', production['instructions'])

    def test_money_scout_host_qa_rejects_generic_deliverable_and_requires_both_files(self):
        mission = self.engine.create_mission(
            'money scout contract',
            'Rank current cash paths.',
            'money_opportunity_scout',
            'manual',
            workflow_pack={'pack_id':'money_opportunity_scout'},
        )
        self.workspace.write_text(mission['id'], 'forge', 'output/deliverable.md', 'generic result')
        report = self.engine.quality.evaluate(mission, {
            'decision':'PASS',
            'reasons':[],
            'instructions':'',
            'inspected_paths':['output/deliverable.md'],
        })
        self.assertEqual(report['decision'], 'REVISE')
        self.assertIn('money_scout_required_outputs', report['hard_failures'])
        self.assertIn('money_scout_not_collapsed_to_generic_deliverable', report['hard_failures'])

        self.workspace.write_text(mission['id'], 'forge', 'output/opportunity_rankings.md', 'ranked cash paths')
        self.workspace.write_text(mission['id'], 'forge', 'output/tonight_plan.md', 'safe action plan')
        report = self.engine.quality.evaluate(mission, {
            'decision':'PASS',
            'reasons':[],
            'instructions':'',
            'inspected_paths':['output/opportunity_rankings.md','output/tonight_plan.md'],
        })
        self.assertEqual(report['decision'], 'PASS')

    def test_workspace_pipeline_requires_human_approval_then_shipping_and_bundle(self):
        mission = self.engine.create_mission(
            'workspace loop test', 'Use the local source and prove physical-file QA.', 'core_handoff', 'auto',
            inputs=[{'name': 'source.txt', 'content': 'LOCAL SOURCE: alpha', 'encoding': 'utf-8'}],
        )
        mission = self.wait_status(mission['id'], 'AWAITING_APPROVAL')
        self.assertEqual(mission['revision_count'], 1)
        self.assertEqual(len([s for s in mission['steps'] if s['agent_id'] == 'forge']), 2)
        self.assertEqual(len([s for s in mission['steps'] if s['agent_id'] == 'watchdog']), 2)
        self.assertIsNone(mission['outbox_file'])
        self.assertEqual(self.memory.stats()['total'], 0, 'provisional memories must not commit before approval+shipping')

        approved = self.engine.approve(mission['id'], note='Commander reviewed the verified output.')
        self.assertEqual(approved['approval']['status'], 'APPROVED')
        mission = self.wait_terminal(mission['id'])
        self.assertEqual(mission['status'], 'COMPLETE')
        self.assertEqual(mission['steps'][-1]['agent_id'], 'shipper')
        self.assertGreater(len(mission['memories_committed']), 0)
        self.assertGreater(self.memory.stats()['total'], 0)

        workspace = self.base / 'runs' / mission['id'] / 'workspace'
        self.assertTrue((workspace / 'input' / 'source.txt').exists())
        self.assertTrue((workspace / 'intelligence' / 'intake.md').exists())
        self.assertTrue((workspace / 'plans' / 'production_plan.md').exists())
        self.assertIn('PROVENANCE:', (workspace / 'output' / 'deliverable.md').read_text())
        self.assertTrue((workspace / 'qa' / 'latest_report.md').exists())
        self.assertTrue((workspace / 'shipping' / 'delivery_notes.md').exists())
        self.assertTrue((workspace / 'meta' / 'approval_receipt.json').exists())

        zip_path = self.base / 'outbox' / mission['outbox_file']
        self.assertTrue(zip_path.exists())
        self.assertEqual(zip_path.suffix, '.zip')
        manifest = json.loads((self.base / 'runs' / mission['id'] / 'manifest.json').read_text())
        self.assertEqual(manifest['approval']['status'], 'APPROVED')

    def test_manual_step_mode_stops_between_stages_with_real_workspace(self):
        mission = self.engine.create_mission('manual', 'Step this line.', 'core_handoff', 'manual')
        self.assertEqual(mission['status'], 'PAUSED')
        result = self.engine.step(mission['id'])
        self.assertFalse(result['terminal'])
        mission = next(m for m in self.store.state['missions'] if m['id'] == mission['id'])
        self.assertEqual(len(mission['steps']), 1)
        self.assertEqual(mission['next_stage_id'], 'route')
        self.assertEqual(mission['status'], 'PAUSED')
        self.assertTrue((self.base / 'runs' / mission['id'] / 'workspace' / 'intelligence' / 'intake.md').exists())

    def test_model_misrouted_write_is_repaired_before_workspace_mutation(self):
        provider = MisroutedThenScopeRepairProvider()
        engine = WorkflowEngine(
            self.store, self.workflows, self.permissions, self.artifacts, self.workspace,
            provider, 'simulation', memory=self.memory, evidence=self.evidence
        )
        mission = engine.create_mission('scope repair', 'Keep ORACLE in its own workspace scope.', 'core_handoff', 'manual')
        result = engine.step(mission['id'])
        self.assertFalse(result['terminal'])
        workspace = self.base / 'runs' / mission['id'] / 'workspace'
        self.assertFalse((workspace / 'output' / 'buyer_shortlist.json').exists())
        self.assertTrue((workspace / 'intelligence' / 'scope_repaired.json').exists())
        mission = next(m for m in self.store.state['missions'] if m['id'] == mission['id'])
        self.assertEqual(mission['steps'][-1].get('role_scope_write_repair_attempts'), 1)
        self.assertEqual(provider.calls, 2)

    def test_agent_write_scope_and_shipping_publish_scope_are_enforced(self):
        mission = self.engine.create_mission('scope', 'test', 'core_handoff', 'manual')
        with self.assertRaises(WorkspaceError):
            self.workspace.write_text(mission['id'], 'oracle', 'output/forbidden.md', 'no')
        with self.assertRaises(WorkspaceError):
            self.workspace.write_text(mission['id'], 'shipper', 'output/forbidden.md', 'no')
        with self.assertRaises(WorkspaceError):
            self.workspace.write_text(mission['id'], 'forge', '../escape.txt', 'no')
        with self.assertRaises(CapabilityError):
            self.permissions.require('shipper', 'publish')

    def test_docx_input_is_semantically_extracted_before_oracle(self):
        from docx import Document
        src = self.base / 'sample.docx'
        doc = Document()
        doc.add_heading('Client Brief', level=1)
        doc.add_paragraph('The launch target is forty qualified local leads.')
        doc.add_table(rows=2, cols=2)
        doc.tables[0].cell(0, 0).text = 'Metric'; doc.tables[0].cell(0, 1).text = 'Target'
        doc.tables[0].cell(1, 0).text = 'Leads'; doc.tables[0].cell(1, 1).text = '40'
        doc.save(src)
        payload = base64.b64encode(src.read_bytes()).decode('ascii')
        mission = self.engine.create_mission(
            'docx ingest', 'Extract the attached brief.', 'core_handoff', 'manual',
            inputs=[{'name': 'brief.docx', 'content': payload, 'encoding': 'base64'}],
        )
        rec = mission['ingestion'][0]
        self.assertEqual(rec['kind'], 'docx_text')
        text = (self.base / 'runs' / mission['id'] / 'workspace' / rec['sidecar_path']).read_text(encoding='utf-8')
        self.assertIn('forty qualified local leads', text)
        self.assertIn('Metric | Target', text)
        self.assertGreater(self.store.state['metrics']['extracted_chars'], 50)

    def test_xlsx_input_is_sheet_aware(self):
        from openpyxl import Workbook
        src = self.base / 'data.xlsx'
        wb = Workbook(); ws = wb.active; ws.title = 'Prospects'
        ws.append(['Business', 'Reviews']); ws.append(['Example Cafe', 83]); wb.save(src)
        payload = base64.b64encode(src.read_bytes()).decode('ascii')
        mission = self.engine.create_mission(
            'xlsx ingest', 'Read prospect data.', 'core_handoff', 'manual',
            inputs=[{'name': 'prospects.xlsx', 'content': payload, 'encoding': 'base64'}],
        )
        rec = mission['ingestion'][0]
        self.assertEqual(rec['kind'], 'xlsx_text')
        text = (self.base / 'runs' / mission['id'] / 'workspace' / rec['sidecar_path']).read_text(encoding='utf-8')
        self.assertIn('## Sheet: Prospects', text)
        self.assertIn('Example Cafe\t83', text)

    def test_verified_bundle_contains_host_lineage_approval_shipping_and_integrity_manifest(self):
        mission = self.engine.create_mission(
            'lineage bundle', 'Verify host-owned chain of custody.', 'core_handoff', 'auto',
            inputs=[{'name': 'evidence.txt', 'content': 'immutable evidence', 'encoding': 'utf-8'}],
        )
        mission = self.wait_status(mission['id'], 'AWAITING_APPROVAL')
        self.engine.approve(mission['id'])
        mission = self.wait_terminal(mission['id'])
        self.assertEqual(mission['host_quality']['decision'], 'PASS')
        workspace = self.base / 'runs' / mission['id'] / 'workspace'
        for rel in ('meta/evidence_baseline.json', 'meta/evidence_ledger.json', 'meta/lineage.json', 'meta/quality_report.json', 'meta/approval_receipt.json'):
            self.assertTrue((workspace / rel).exists(), rel)
        import zipfile
        with zipfile.ZipFile(self.base / 'outbox' / mission['outbox_file']) as zf:
            names = set(zf.namelist())
            for rel in ('meta/lineage.json', 'meta/quality_report.json', 'meta/approval_receipt.json', 'shipping/delivery_notes.md', 'integrity_manifest.json'):
                self.assertIn(rel, names)
            integrity = json.loads(zf.read('integrity_manifest.json'))
            self.assertTrue(any(x['path'] == 'output/deliverable.md' for x in integrity['files']))

    def test_host_quality_gate_downgrades_false_watchdog_pass(self):
        engine = WorkflowEngine(
            self.store, self.workflows, self.permissions, self.artifacts, self.workspace,
            FalsePassProvider(), 'simulation', memory=self.memory, evidence=self.evidence
        )
        mission = engine.create_mission('false pass', 'Do not trust reviewer alone.', 'core_handoff', 'manual')
        engine.step(mission['id']); engine.step(mission['id']); engine.step(mission['id'])
        result = engine.step(mission['id'])
        self.assertFalse(result['terminal'])
        mission = next(m for m in self.store.state['missions'] if m['id'] == mission['id'])
        qa = mission['steps'][-1]['qa']
        self.assertEqual(qa['semantic_decision'], 'PASS')
        self.assertEqual(qa['decision'], 'REVISE')
        self.assertIn('watchdog_output_coverage', qa['host_gate']['hard_failures'])
        self.assertGreaterEqual(self.store.state['metrics']['quality_downgrades'], 1)

    def test_stage_token_limit_stops_before_agent_writes_are_applied(self):
        engine = WorkflowEngine(
            self.store, self.workflows, self.permissions, self.artifacts, self.workspace,
            HighTokenProvider(), 'high-token', memory=self.memory, evidence=self.evidence
        )
        mission = engine.create_mission('budget guard', 'Do not overspend.', 'core_handoff', 'manual', stage_token_limit=100, token_budget=1000)
        result = engine.step(mission['id'])
        self.assertTrue(result['terminal'])
        mission = next(m for m in self.store.state['missions'] if m['id'] == mission['id'])
        self.assertEqual(mission['status'], 'FAILED')
        self.assertIn('stage token limit exceeded', mission['error'])
        self.assertFalse((self.base / 'runs' / mission['id'] / 'workspace' / 'intelligence' / 'should_not_exist.md').exists())
        self.assertEqual(self.store.state['metrics']['budget_failures'], 1)

    def test_restart_recovery_pauses_uncertain_inflight_stage_without_replay(self):
        mission = self.engine.create_mission('recover', 'Crash-safe mission.', 'core_handoff', 'manual')
        with self.store.lock:
            mission['status'] = 'RUNNING'; mission['run_mode'] = 'auto'; mission['step_in_progress'] = True; mission['active_agent'] = 'oracle'
            mission['steps'].append({
                'stage_id': 'recon', 'agent_id': 'oracle', 'agent': 'ORACLE', 'label': 'RECON / INTAKE',
                'attempt': 1, 'revision': 0, 'status': 'RUNNING', 'started_at': utcnow(), 'completed_at': None,
                'output': '', 'raw_output': '', 'artifact': None, 'tool_actions': [],
            })
            self.store.save()
        WorkflowEngine(self.store, self.workflows, self.permissions, self.artifacts, self.workspace, SimulationProvider(), 'simulation', memory=self.memory, evidence=self.evidence)
        recovered = next(m for m in self.store.state['missions'] if m['id'] == mission['id'])
        self.assertEqual(recovered['status'], 'PAUSED')
        self.assertEqual(recovered['run_mode'], 'manual')
        self.assertTrue(recovered['recovery_required'])
        self.assertEqual(recovered['steps'][-1]['status'], 'INTERRUPTED')

    def test_commander_rejection_returns_candidate_to_forge_without_shipping(self):
        mission = self.engine.create_mission('human reject', 'Need human signoff.', 'core_handoff', 'manual')
        mission = self.run_manual_to_approval(mission['id'])
        self.engine.reject_approval(mission['id'], note='Change the headline before delivery.')
        mission = next(m for m in self.store.state['missions'] if m['id'] == mission['id'])
        self.assertEqual(mission['status'], 'PAUSED')
        self.assertEqual(mission['next_stage_id'], 'build')
        self.assertEqual(mission['human_revision_count'], 1)
        self.assertIn('COMMANDER REVISION', mission['qa_feedback'])
        self.assertIsNone(mission['outbox_file'])

    def test_approved_snapshot_drift_blocks_shipping_and_requires_fresh_qa(self):
        mission = self.engine.create_mission('stale approval', 'Detect post-approval edits.', 'core_handoff', 'manual')
        mission = self.run_manual_to_approval(mission['id'])
        self.engine.approve(mission['id'], note='Approved this exact output.')
        output = self.base / 'runs' / mission['id'] / 'workspace' / 'output' / 'deliverable.md'
        output.write_text(output.read_text() + '\nUNAPPROVED EDIT\n', encoding='utf-8')
        result = self.engine.step(mission['id'])
        self.assertTrue(result.get('review_required'))
        mission = next(m for m in self.store.state['missions'] if m['id'] == mission['id'])
        self.assertEqual(mission['status'], 'PAUSED')
        self.assertEqual(mission['next_stage_id'], 'qa')
        self.assertEqual(mission['approval']['status'], 'STALE')
        self.assertFalse(any(s['agent_id'] == 'shipper' for s in mission['steps']))
        self.assertIsNone(mission['outbox_file'])

    def test_auto_worker_rechecks_state_after_terminal_gate_result(self):
        mission = self.engine.create_mission('gate handoff race', 'Exercise worker handoff.', 'core_handoff', 'manual')
        mid = mission['id']
        with self.store.lock:
            current = next(m for m in self.store.state['missions'] if m['id'] == mid)
            current['run_mode'] = 'auto'
            current['status'] = 'RUNNING'
            current['recovery_required'] = False
            self.store.save()

        original_step = self.engine.step
        calls = []

        def fake_step(mission_id):
            calls.append(mission_id)
            if len(calls) == 1:
                # Simulate a terminal result produced at an approval gate, followed by
                # approval changing durable state back to RUNNING before _auto_loop
                # gets a chance to exit.
                return {'terminal': True, 'mission': self.engine._mission(mission_id)}
            with self.store.lock:
                m = self.engine._mission(mission_id)
                m['status'] = 'COMPLETE'
                m['completed_at'] = utcnow()
                self.store.save()
            return {'terminal': True, 'mission': self.engine._mission(mission_id)}

        self.engine.step = fake_step
        try:
            self.engine._auto_loop(mid)
        finally:
            self.engine.step = original_step
        self.assertEqual(calls, [mid, mid])
        self.assertEqual(self.engine._mission(mid)['status'], 'COMPLETE')

    def test_memory_is_committed_only_after_approved_shipping_and_retrievable(self):
        mission = self.engine.create_mission('memory mission', 'Preserve good evidence and QA habits.', 'core_handoff', 'auto')
        mission = self.wait_status(mission['id'], 'AWAITING_APPROVAL')
        self.assertGreater(len(mission['memory_candidates']), 0)
        self.assertEqual(self.memory.stats()['total'], 0)
        self.engine.approve(mission['id'])
        mission = self.wait_terminal(mission['id'])
        self.assertGreater(self.memory.stats()['total'], 0)
        rows = self.memory.query('oracle', 'evidence local source files', limit=5)
        self.assertTrue(any('primary evidence' in r['text'] for r in rows))

    def test_memory_secret_candidates_are_rejected(self):
        self.assertIsNone(self.memory.normalize_candidate({'text': 'API key: sk-THISSHOULDNEVERPERSIST123456', 'confidence': 0.99}))
        self.assertIsNone(self.memory.normalize_candidate({'text': 'too short', 'confidence': 0.99}))

    def test_ollama_research_source_is_host_tool_backed_only_when_url_was_observed(self):
        mission = self.engine.create_mission(
            'ollama evidence',
            'Test host-observed web evidence.',
            'core_handoff',
            'manual',
        )
        observed = 'https://example.com/observed'
        unobserved = 'https://example.com/unobserved'
        payload = {
            'research_sources': [
                {
                    'url': observed,
                    'title': 'Observed',
                    'claim': 'Observed source claim.',
                    'evidence': 'Observed evidence.',
                    'tool': 'web.fetch',
                },
                {
                    'url': unobserved,
                    'title': 'Unobserved',
                    'claim': 'Unobserved source claim.',
                    'evidence': 'Unobserved evidence.',
                    'tool': 'web.fetch',
                },
            ]
        }
        step_rec = {
            'provider': 'ollama',
            'provider_events': [],
            'host_tool_results': [
                {
                    'tool': 'web.fetch',
                    'ok': True,
                    'url': observed,
                    'content': 'Observed evidence.',
                }
            ],
            'provider_metadata': {'model': 'qwen3:1.7b'},
        }
        ledger = self.evidence.capture_research(mission, payload, step_rec)
        web = {x['url']: x for x in ledger['sources'] if x.get('type') == 'web_research'}
        self.assertEqual(web[observed]['verification'], 'ultron_host_web_tool_backed_attestation')
        self.assertEqual(web[observed]['host_web_tools'], ['web.fetch'])
        self.assertEqual(web[unobserved]['verification'], 'agent_attestation_only')
        self.assertEqual(web[unobserved]['host_web_tools'], [])

    def test_ollama_search_result_url_can_be_bound_to_host_search_receipt(self):
        mission = self.engine.create_mission(
            'ollama search evidence',
            'Test host search evidence.',
            'core_handoff',
            'manual',
        )
        url = 'https://example.com/search-result'
        payload = {
            'research_sources': [{
                'url': url,
                'title': 'Search result',
                'claim': 'Search-backed source.',
                'evidence': 'Found by bounded host search.',
                'tool': 'web.search',
            }]
        }
        step_rec = {
            'provider': 'ollama',
            'provider_events': [],
            'host_tool_results': [{
                'tool': 'web.search',
                'ok': True,
                'query': 'example query',
                'results': [{'title': 'Search result', 'url': url}],
            }],
            'provider_metadata': {'model': 'qwen3:1.7b'},
        }
        ledger = self.evidence.capture_research(mission, payload, step_rec)
        web = [x for x in ledger['sources'] if x.get('type') == 'web_research']
        self.assertEqual(len(web), 1)
        self.assertEqual(web[0]['verification'], 'ultron_host_web_tool_backed_attestation')
        self.assertEqual(web[0]['host_web_tools'], ['web.search'])

    def test_oracle_research_sources_create_host_owned_tool_backed_evidence(self):
        engine = WorkflowEngine(
            self.store, self.workflows, self.permissions, self.artifacts, self.workspace,
            ResearchProvider(), 'starnet', memory=self.memory, evidence=self.evidence
        )
        mission = engine.create_mission('research', 'Find one public source.', 'core_handoff', 'manual')
        result = engine.step(mission['id'])
        self.assertFalse(result['terminal'])
        mission = next(m for m in self.store.state['missions'] if m['id'] == mission['id'])
        web = [x for x in mission['evidence_ledger']['sources'] if x.get('type') == 'web_research']
        self.assertEqual(len(web), 1)
        self.assertEqual(web[0]['verification'], 'starnet_web_tool_backed_attestation')
        ledger = self.base / 'runs' / mission['id'] / 'workspace' / 'meta' / 'evidence_ledger.json'
        self.assertTrue(ledger.exists())
        self.assertGreaterEqual(self.store.state['metrics']['tool_backed_sources'], 1)


if __name__ == '__main__':
    unittest.main()
