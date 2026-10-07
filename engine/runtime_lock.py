from __future__ import annotations

import atexit
import json
import os
import socket
from datetime import datetime, timezone
from pathlib import Path


class RuntimeAlreadyRunningError(RuntimeError):
    pass


class RuntimeSingletonLock:
    """Cross-process singleton lock held for the lifetime of the ULTRON runtime.

    This must be acquired before StateStore or AutomationQueue are constructed.
    A TCP port check is too late because a second runtime can mutate durable state
    before it reaches the HTTP bind at the bottom of runtime.py.
    """

    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.handle = self.path.open("a+b")
        self._locked = False
        try:
            self._ensure_lock_byte()
            self._acquire_nonblocking()
            self._locked = True
            self._write_owner_metadata()
            atexit.register(self.release)
        except Exception:
            try:
                self.handle.close()
            except Exception:
                pass
            raise

    def _ensure_lock_byte(self) -> None:
        self.handle.seek(0, os.SEEK_END)
        if self.handle.tell() < 1:
            self.handle.write(b"0")
            self.handle.flush()
            os.fsync(self.handle.fileno())
        self.handle.seek(0)

    def _owner_hint(self) -> str:
        try:
            raw = self.path.read_bytes()[1:].decode("utf-8", errors="replace").strip()
            if raw:
                return raw[:800]
        except Exception:
            pass
        return "owner metadata unavailable"

    def _acquire_nonblocking(self) -> None:
        self.handle.seek(0)
        if os.name == "nt":
            import msvcrt
            try:
                msvcrt.locking(self.handle.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError as exc:
                raise RuntimeAlreadyRunningError(
                    f"another ULTRON runtime already owns {self.path}; {self._owner_hint()}"
                ) from exc
        else:
            import fcntl
            try:
                fcntl.flock(self.handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError as exc:
                raise RuntimeAlreadyRunningError(
                    f"another ULTRON runtime already owns {self.path}; {self._owner_hint()}"
                ) from exc

    def _write_owner_metadata(self) -> None:
        owner = {
            "pid": os.getpid(),
            "host": socket.gethostname(),
            "started_at": datetime.now(timezone.utc).isoformat(),
        }
        payload = json.dumps(owner, sort_keys=True).encode("utf-8")
        self.handle.seek(1)
        self.handle.truncate()
        self.handle.write(payload)
        self.handle.flush()
        os.fsync(self.handle.fileno())
        self.handle.seek(0)

    def release(self) -> None:
        if not self._locked:
            return
        try:
            self.handle.seek(0)
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(self.handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.handle.fileno(), fcntl.LOCK_UN)
        finally:
            self._locked = False
            try:
                self.handle.close()
            except Exception:
                pass

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        self.release()
