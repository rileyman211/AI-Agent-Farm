"""An active ULTRON runtime must exclude a second state writer."""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from engine.runtime_lock import RuntimeSingletonLock


class SingletonTests(unittest.TestCase):
    def test_second_process_cannot_take_live_lock(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "runtime.lock"
            lock = RuntimeSingletonLock(path)
            try:
                result = subprocess.run([
                    sys.executable, "-c",
                    "import sys; from engine.runtime_lock import RuntimeSingletonLock; RuntimeSingletonLock(sys.argv[1])",
                    str(path)
                ], capture_output=True, text=True, timeout=10)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("singleton lock", result.stderr.lower())
            finally:
                lock.release()
            # Keeping the lock file on disk must not prevent a clean restart.
            restarted = RuntimeSingletonLock(path)
            restarted.release()


if __name__ == "__main__":
    unittest.main()
