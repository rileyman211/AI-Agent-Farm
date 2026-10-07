import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

from engine.runtime_lock import RuntimeSingletonLock


class RuntimeSingletonTests(unittest.TestCase):
    def test_second_process_cannot_acquire_same_runtime_lock(self):
        with tempfile.TemporaryDirectory() as td:
            lock_path = Path(td) / 'runtime.lock'
            parent = RuntimeSingletonLock(lock_path)
            try:
                code = textwrap.dedent(f'''
                    from pathlib import Path
                    from engine.runtime_lock import RuntimeSingletonLock, RuntimeAlreadyRunningError
                    try:
                        RuntimeSingletonLock(Path(r"{lock_path}"))
                    except RuntimeAlreadyRunningError:
                        raise SystemExit(23)
                    raise SystemExit(0)
                ''')
                child = subprocess.run(
                    [sys.executable, '-c', code],
                    cwd=str(Path(__file__).resolve().parents[1]),
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    text=True,
                    timeout=10,
                )
                self.assertEqual(child.returncode, 23, child.stderr)
            finally:
                parent.release()

            code = textwrap.dedent(f'''
                from pathlib import Path
                from engine.runtime_lock import RuntimeSingletonLock
                lock = RuntimeSingletonLock(Path(r"{lock_path}"))
                lock.release()
            ''')
            child = subprocess.run(
                [sys.executable, '-c', code],
                cwd=str(Path(__file__).resolve().parents[1]),
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                timeout=10,
            )
            self.assertEqual(child.returncode, 0, child.stderr)


if __name__ == '__main__':
    unittest.main()
