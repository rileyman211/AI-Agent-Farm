import unittest
from types import SimpleNamespace

from engine.runner import WorkflowEngine


class ContentResearchRoutingTests(unittest.TestCase):
    def setUp(self):
        self.engine = WorkflowEngine.__new__(WorkflowEngine)
        self.engine.provider = SimpleNamespace(name='ollama')
        self.engine.host_tools = SimpleNamespace(web_enabled=True)
        self.workflow = {
            'stages': [
                {'id': 'research'},
                {'id': 'strategy'},
                {'id': 'drafts'},
                {'id': 'qa', 'on_revise': 'drafts'},
                {'id': 'ship'},
            ]
        }
        self.mission = {'workflow_id': 'content_affiliate_pilot', 'workflow_pack': {'pack_id': 'content_affiliate_pilot'}}

    def test_content_research_requires_host_web_evidence_on_ollama(self):
        self.assertTrue(self.engine._requires_ollama_host_web_evidence(self.mission, 'oracle', {'id': 'research'}))
        self.assertFalse(self.engine._requires_ollama_host_web_evidence(self.mission, 'oracle', {'id': 'strategy'}))

    def test_content_research_auto_deep_reads_search_results(self):
        self.assertTrue(self.engine._should_auto_deep_read(self.mission, {'id': 'research'}))
        self.assertFalse(self.engine._should_auto_deep_read(self.mission, {'id': 'strategy'}))
        passive = {'workflow_id': 'passive_income_factory'}
        self.assertTrue(self.engine._should_auto_deep_read(passive, {'id': 'research'}))
        self.assertFalse(self.engine._should_auto_deep_read(passive, {'id': 'production'}))

    def test_missing_citations_route_qa_back_to_research(self):
        decision = {
            'decision': 'REVISE',
            'reasons': ['Unsupported claims lack indexed sources.'],
            'instructions': 'Add citations and validate statistics with current evidence.',
        }
        route = self.engine._revision_route(self.mission, self.workflow, self.workflow['stages'][3], decision)
        self.assertEqual(route, 'research')

    def test_cta_only_problem_routes_to_strategy(self):
        decision = {
            'decision': 'REVISE',
            'reasons': ['Primary CTA remains unresolved.'],
            'instructions': 'Choose exactly one primary CTA.',
        }
        route = self.engine._revision_route(self.mission, self.workflow, self.workflow['stages'][3], decision)
        self.assertEqual(route, 'strategy')

    def test_formatting_problem_keeps_default_drafts_route(self):
        decision = {
            'decision': 'REVISE',
            'reasons': ['One required output file is missing provenance formatting.'],
            'instructions': 'Fix the missing output and provenance line.',
        }
        route = self.engine._revision_route(self.mission, self.workflow, self.workflow['stages'][3], decision)
        self.assertEqual(route, 'drafts')


if __name__ == '__main__':
    unittest.main()
