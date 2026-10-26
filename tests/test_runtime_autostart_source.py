"""Use the delivered package initializer, never one invented by a fixture."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
import unittest
from unittest.mock import patch

from tools import runtime_autostart as auto


class RuntimeAutostartSourceTests(unittest.TestCase):
    def source_initializer(self):
        path = auto.ROOT / 'engine/__init__.py'
        self.assertTrue(path.is_file(), 'Delivered source lacks the package file required by its startup guard')
        return path

    def fixture(self, root):
        (root / 'engine').mkdir(parents=True)
        # Unlike the older controller fixture, copy the actual delivered file.
        shutil.copyfile(self.source_initializer(), root / 'engine/__init__.py')
        shutil.copyfile(auto.ROOT / 'engine/runtime_lock.py', root / 'engine/runtime_lock.py')
        (root / 'runtime.py').write_text(
            'from pathlib import Path\n'
            'from engine.runtime_lock import RuntimeSingletonLock\n' + auto.FENCE + '\n'
            'import time\n'
            '(Path(__file__).parent / "data/started.txt").write_text("owned synthetic child")\n'
            'time.sleep(30)\n'
        )
        (root / 'config').mkdir()
        (root / 'config/local.json').write_bytes(b'{"preserve":true}\n')

    def test_delivered_source_satisfies_its_own_executable_fence_without_runtime_effects(self):
        self.assertEqual(self.source_initializer().read_bytes(), b'')
        # Source inspection loads only the pinned lock helper, not runtime.py.
        lock = auto.require_fence(auto.ROOT)
        self.assertEqual(lock.__name__, 'RuntimeSingletonLock')

    def test_delivered_initializer_bootstraps_one_owned_child_and_preserves_live_work(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve() / 'installed with spaces'
            self.fixture(root)
            local = root / 'config/local.json'
            original = local.read_bytes()
            guard = auto.RuntimeGuard(root, 'fixture:small', original_env={
                **{key: os.environ[key] for key in ('PATH', 'SYSTEMROOT', 'WINDIR', 'TEMP', 'TMP', 'TMPDIR') if key in os.environ},
                'ULTRON_PORT': '8765',
            })
            child = None
            try:
                with patch.object(auto, 'listener_present', return_value=False):
                    self.assertEqual(guard.tick(), 'RUNTIME_START_REQUESTED')
                child = guard.child
                deadline = time.monotonic() + 5
                while not (root / 'data/started.txt').exists() and time.monotonic() < deadline:
                    self.assertIsNone(child.poll(), 'Owned source fixture exited before starting')
                    time.sleep(0.02)
                self.assertEqual((root / 'data/started.txt').read_text(), 'owned synthetic child')
                self.assertEqual(guard.tick(), 'OWNED_RUNTIME_ALIVE')
                self.assertIs(guard.child, child)
                guard.close()
                self.assertIsNone(child.poll(), 'Guard close must preserve its live child')
                self.assertEqual(local.read_bytes(), original)
            finally:
                guard.close()
                if child is not None:
                    if child.poll() is None:
                        child.terminate()  # Only this test's synthetic child.
                    child.wait(timeout=5)

    def test_nonempty_or_missing_initializer_still_refuses_before_execution(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve() / 'installed with spaces'
            self.fixture(root)
            init = root / 'engine/__init__.py'
            init.write_text('raise AssertionError("initializer must never execute")\n')
            with patch.object(auto.subprocess, 'Popen') as launch:
                with self.assertRaisesRegex(RuntimeError, 'singleton/maintenance protocol'):
                    auto.RuntimeGuard(root, 'fixture:small', original_env={})
                init.unlink()
                with self.assertRaises(FileNotFoundError):
                    auto.RuntimeGuard(root, 'fixture:small', original_env={})
            launch.assert_not_called()
            self.assertFalse((root / 'data/started.txt').exists())
            self.assertEqual((root / 'config/local.json').read_bytes(), b'{"preserve":true}\n')


if __name__ == '__main__':
    unittest.main()
