"""Cross-platform singleton acquired before ULTRON's state-writing workers start.

An existing lock file isn't an error: OS file locking is released on process exit.
"""
from __future__ import annotations

import atexit
import os
from pathlib import Path

UPDATE_MARKER_NAME = "update_transaction.json"


class RuntimeSingletonLock:
    def __init__(self, path: str | Path, *, allow_update_marker=False):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._file = self.path.open("a+b")
        self._released = False
        try:
            self._file.seek(0)
            if os.name == "nt":
                import msvcrt
                if self.path.stat().st_size == 0:
                    self._file.write(b" ")
                    self._file.flush()
                self._file.seek(0)
                msvcrt.locking(self._file.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(self._file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            self._file.close()
            raise RuntimeError("ULTRON singleton lock unavailable: " + str(self.path)) from exc
        if not allow_update_marker and (self.path.parent / UPDATE_MARKER_NAME).exists():
            self.release()
            raise RuntimeError("ULTRON has an unfinished update; recover maintenance before startup")
        atexit.register(self.release)

    def release(self):
        if self._released:
            return
        self._released = True
        try:
            if os.name == "nt":
                import msvcrt
                self._file.seek(0)
                msvcrt.locking(self._file.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(self._file.fileno(), fcntl.LOCK_UN)
        finally:
            self._file.close()
