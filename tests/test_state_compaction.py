import threading
import unittest
from types import SimpleNamespace

from engine.runner import WorkflowEngine


class TerminalStateCompactionTests(unittest.TestCase):
    def setUp(self):
        self.engine = WorkflowEngine.__new__(WorkflowEngine)

    def sample(self, status='FAILED'):
        return {
            'id': 'm1',
            'status': status,
            'steps': [{
                'stage_id': 'research',
                'worker_id': 'worker_01',
                'worker_pool': 'research',
                'worker_model': 'qwen3:8b',
                'status': 'COMPLETE',
                'raw_output': 'R' * 12000,
                'output': 'S' * 9000,
                'host_tool_results': [{'content': 'X' * 6000}],
                'provider_metadata': {'payload': 'Y' * 6000},
                'provider_events': list(range(30)),
                'qa': {
                    'decision': 'REVISE',
                    'semantic_decision': 'REVISE',
                    'reasons': ['reason ' + ('z' * 1000)] * 12,
                    'instructions': 'i' * 5000,
                    'inspected_paths': [f'path/{i}' for i in range(50)],
                    'host_gate': {'checks': [{'blob': 'g' * 5000}]},
                },
            }],
            'host_tool_audit': [{
                'ts': 'now', 'agent_id': 'oracle', 'tool': 'web.fetch', 'ok': True,
                'url': 'https://example.com', 'content': 'C' * 5000,
                'results': [{'title': str(i), 'url': f'https://example.com/{i}', 'body': 'B' * 2000} for i in range(12)],
            }] * 70,
            'provider_events': list(range(90)),
            'power_history': list(range(50)),
            'memory_candidates': list(range(20)),
        }

    def test_terminal_mission_drops_duplicate_heavy_payloads(self):
        mission = self.sample('FAILED')
        self.engine._compact_terminal_mission_state(mission)
        step = mission['steps'][0]
        self.assertTrue(mission['state_history_compacted'])
        self.assertNotIn('host_tool_results', step)
        self.assertNotIn('provider_metadata', step)
        self.assertLessEqual(len(step['raw_output']), 4100)
        self.assertLessEqual(len(step['output']), 6100)
        self.assertEqual(len(step['provider_events']), 10)
        self.assertEqual(step['qa']['decision'], 'REVISE')
        self.assertNotIn('host_gate', step['qa'])
        self.assertLessEqual(len(mission['host_tool_audit']), 60)
        self.assertLessEqual(len(mission['host_tool_audit'][0].get('results', [])), 8)
        self.assertLessEqual(len(mission['provider_events']), 40)
        self.assertLessEqual(len(mission['power_history']), 30)
        self.assertLessEqual(len(mission['memory_candidates']), 10)
        self.assertEqual(step['worker_id'], 'worker_01')
        self.assertEqual(step['worker_model'], 'qwen3:8b')

    def test_nonterminal_mission_is_untouched(self):
        mission = self.sample('PAUSED')
        before_raw = mission['steps'][0]['raw_output']
        before_audit = len(mission['host_tool_audit'])
        self.engine._compact_terminal_mission_state(mission)
        self.assertNotIn('state_history_compacted', mission)
        self.assertEqual(mission['steps'][0]['raw_output'], before_raw)
        self.assertEqual(len(mission['host_tool_audit']), before_audit)
        self.assertIn('host_tool_results', mission['steps'][0])

    def test_fail_closes_running_step_in_history(self):
        mission = self.sample('RUNNING')
        mission['steps'][0]['status'] = 'RUNNING'
        mission['steps'][0]['output'] = ''
        mission['steps'][0]['raw_output'] = ''
        mission['active_agent'] = 'forge'
        mission['active_worker'] = 'passive_build_06'
        mission['step_in_progress'] = True
        events = []

        class FakeStore:
            def __init__(self):
                self.lock = threading.RLock()
                self.state = {
                    'missions': [mission],
                    'agents': [],
                    'metrics': {'failed': 0, 'budget_failures': 0},
                }
            def save(self):
                return None
            def event(self, *args, **kwargs):
                events.append((args, kwargs))

        self.engine.store = FakeStore()
        self.engine.power = SimpleNamespace(expire_mission=lambda _mid: None)
        self.engine.artifacts = SimpleNamespace(write_manifest=lambda _mission: 'manifest.json')
        self.engine._fail('m1', RuntimeError('writes must be an array'))
        step = mission['steps'][0]
        self.assertEqual(mission['status'], 'FAILED')
        self.assertEqual(step['status'], 'FAILED')
        self.assertIsNotNone(step['completed_at'])
        self.assertIn('writes must be an array', step['output'])
        self.assertFalse(mission['step_in_progress'])
        self.assertIsNone(mission['active_worker'])
        self.assertTrue(events)


if __name__ == '__main__':
    unittest.main()
