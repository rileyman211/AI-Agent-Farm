import threading
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from engine.runner import WorkflowEngine


class _Store:
    def __init__(self):
        self.lock = threading.RLock()
        self.state = {'metrics': {}}
        self.saved = 0
        self.events = []
    def save(self):
        self.saved += 1
    def event(self, *args, **kwargs):
        self.events.append((args, kwargs))


class WorkerThreadStartGuardTests(unittest.TestCase):
    def test_thread_start_failure_pauses_for_recovery(self):
        engine = WorkflowEngine.__new__(WorkflowEngine)
        mission = {
            'id': 'm1',
            'status': 'RUNNING',
            'run_mode': 'auto',
            'active_agent': None,
            'active_worker': None,
            'step_in_progress': False,
        }
        engine.store = _Store()
        state_dir = tempfile.TemporaryDirectory()
        self.addCleanup(state_dir.cleanup)
        engine.store.path = Path(state_dir.name) / 'state.json'
        engine.store.state['missions'] = [mission]
        engine._workers = {}
        engine._mission = lambda mission_id: mission if mission_id == 'm1' else None

        class _FakeThread:
            def is_alive(self):
                return False
            def start(self):
                raise RuntimeError("can't start new thread")

        with patch('engine.runner.threading.Thread', return_value=_FakeThread()):
            engine.start_auto('m1')

        self.assertEqual(mission['status'], 'PAUSED')
        self.assertTrue(mission['recovery_required'])
        self.assertIn("can't start new thread", mission['last_worker_start_error'])
        self.assertNotIn('m1', engine._workers)
        self.assertEqual(engine.store.state['metrics']['worker_thread_start_failures'], 1)


if __name__ == '__main__':
    unittest.main()
