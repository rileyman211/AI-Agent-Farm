from __future__ import annotations

import json
import os
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Optional


def utcnow() -> str:
    return datetime.now(timezone.utc).isoformat()


class StateStore:
    def __init__(self, path: Path, default_factory):
        self.path = path
        self.default_factory = default_factory
        self.lock = threading.RLock()
        self.condition = threading.Condition(self.lock)
        self.state = self._load()
        self._ensure_event_sequence()

    def _load(self) -> Dict[str, Any]:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if not self.path.exists():
            state = self.default_factory()
            self._save_unlocked(state)
            return state
        last_error: Exception | None = None
        # A large Windows state file may briefly be unavailable to a reader while an
        # atomic directory-entry replacement completes. Retry before deciding the file
        # is actually damaged. Never silently replace an existing unreadable production
        # state with a fresh default; that can erase durable mission history.
        for attempt in range(12):
            try:
                return json.loads(self.path.read_text(encoding="utf-8"))
            except (OSError, UnicodeError, json.JSONDecodeError) as exc:
                last_error = exc
                time.sleep(min(0.02 * (attempt + 1), 0.15))
        # A fully-written temp from an interrupted atomic save is a safer recovery source
        # than resetting to defaults. Return the newest valid candidate in memory; a later
        # normal save will publish it atomically.
        candidates = sorted(
            self.path.parent.glob(f".{self.path.name}.*.tmp"),
            key=lambda p: p.stat().st_mtime if p.exists() else 0,
            reverse=True,
        )
        for candidate in candidates[:12]:
            try:
                return json.loads(candidate.read_text(encoding="utf-8"))
            except (OSError, UnicodeError, json.JSONDecodeError):
                continue
        raise RuntimeError(
            f"refusing to reset unreadable durable state at {self.path}: {last_error}"
        ) from last_error

    def _ensure_event_sequence(self) -> None:
        events = self.state.setdefault("events", [])
        max_seq = 0
        for idx, event in enumerate(reversed(events), start=1):
            if not isinstance(event.get("seq"), int):
                event["seq"] = idx
            max_seq = max(max_seq, int(event.get("seq", 0)))
        self.state["event_seq"] = max(int(self.state.get("event_seq", 0)), max_seq)
        self.save()

    def _save_unlocked(self, state: Optional[Dict[str, Any]] = None) -> None:
        state = state if state is not None else self.state
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name(
            f".{self.path.name}.{os.getpid()}.{threading.get_ident()}.{uuid.uuid4().hex}.tmp"
        )
        payload = json.dumps(state, indent=2)
        tmp.write_text(payload, encoding="utf-8")
        last_error: Optional[OSError] = None
        try:
            for attempt in range(32):
                try:
                    os.replace(tmp, self.path)
                    return
                except OSError as exc:
                    last_error = exc
                    if getattr(exc, "winerror", None) not in {5, 32} and not isinstance(exc, PermissionError):
                        raise
                    # Readers that omit FILE_SHARE_DELETE can briefly block replacement.
                    # Wait longer than the old eight-attempt window, but never truncate the
                    # live state as a fallback. Keeping the previous valid snapshot is safer
                    # than exposing an empty/partial JSON file to another process.
                    time.sleep(min(0.025 * (attempt + 1), 0.20))
            if last_error is not None:
                raise last_error
        finally:
            # Failed publication leaves the existing state.json untouched. The temp payload
            # is disposable because self.state remains in memory and a later save will retry.
            try:
                if tmp.exists():
                    tmp.unlink()
            except OSError:
                pass

    def save(self) -> None:
        with self.lock:
            self._save_unlocked()

    def reset(self) -> Dict[str, Any]:
        with self.lock:
            self.state = self.default_factory()
            self._save_unlocked()
            self.condition.notify_all()
            return self.state

    def event(self, kind: str, message: str, mission_id: Optional[str] = None, **extra) -> Dict[str, Any]:
        with self.lock:
            seq = int(self.state.get("event_seq", 0)) + 1
            self.state["event_seq"] = seq
            event = {"seq": seq, "ts": utcnow(), "kind": kind, "message": message}
            if mission_id:
                event["mission_id"] = mission_id
            event.update(extra)
            self.state.setdefault("events", []).insert(0, event)
            self.state["events"] = self.state["events"][:500]
            self._save_unlocked()
            self.condition.notify_all()
            return event

    def wait_for_events_after(self, seq: int, timeout: float = 15.0):
        with self.condition:
            latest = int(self.state.get("event_seq", 0))
            if latest <= seq:
                self.condition.wait(timeout=timeout)
            events = [e for e in self.state.get("events", []) if int(e.get("seq", 0)) > seq]
            return sorted(events, key=lambda e: int(e.get("seq", 0)))