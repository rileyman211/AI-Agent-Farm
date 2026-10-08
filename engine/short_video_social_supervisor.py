from __future__ import annotations

import threading
import time
from typing import Any


class ShortVideoSocialSupervisor:
    """Bounded background maintenance for social connector credentials/receipts.

    It may refresh OAuth credentials and poll platform status for already-dispatched
    receipts. It never creates a publish plan, grants approval, or dispatches a new upload.
    """

    def __init__(
        self,
        desk,
        *,
        store=None,
        tick_seconds: float = 60.0,
        min_receipt_age_seconds: int = 45,
    ):
        self.desk = desk
        self.store = store
        self.tick_seconds = max(15.0, min(float(tick_seconds), 900.0))
        self.min_receipt_age_seconds = max(15, min(int(min_receipt_age_seconds), 900))
        self.stop_event = threading.Event()
        self.thread: threading.Thread | None = None
        self.lock = threading.RLock()
        self.state: dict[str, Any] = {
            "running": False,
            "ticks": 0,
            "last_tick_at": None,
            "last_error": None,
            "last_credentials": None,
            "last_reconcile": None,
            "new_publish_dispatches": 0,
        }

    def start(self) -> None:
        with self.lock:
            if self.thread and self.thread.is_alive():
                return
            self.stop_event.clear()
            self.thread = threading.Thread(
                target=self._loop,
                name="short-video-social-supervisor",
                daemon=True,
            )
            self.thread.start()
            self.state["running"] = True

    def stop(self) -> None:
        self.stop_event.set()
        thread = self.thread
        if thread and thread.is_alive():
            thread.join(timeout=2.0)
        with self.lock:
            self.state["running"] = False

    def run_once(self) -> dict[str, Any]:
        credentials = self.desk.refresh_credentials()
        reconcile = self.desk.reconcile_pending(
            min_age_seconds=self.min_receipt_age_seconds,
            limit=8,
        )
        now = time.time()
        with self.lock:
            self.state["ticks"] += 1
            self.state["last_tick_at"] = now
            self.state["last_error"] = None
            self.state["last_credentials"] = credentials
            self.state["last_reconcile"] = reconcile
            self.state["new_publish_dispatches"] = 0
            snap = dict(self.state)
        return snap

    def _loop(self) -> None:
        while not self.stop_event.is_set():
            try:
                self.run_once()
            except Exception as exc:
                with self.lock:
                    self.state["last_error"] = str(exc)[:1000]
                if self.store is not None:
                    try:
                        self.store.event(
                            "SHORT_VIDEO_SOCIAL_SUPERVISOR",
                            f"maintenance deferred: {str(exc)[:500]}",
                        )
                    except Exception:
                        pass
            self.stop_event.wait(self.tick_seconds)
        with self.lock:
            self.state["running"] = False

    def snapshot(self) -> dict[str, Any]:
        with self.lock:
            out = dict(self.state)
        out["running"] = bool(self.thread and self.thread.is_alive())
        out["policy"] = (
            "credential refresh + status polling only; supervisor cannot plan, approve, "
            "or dispatch a new social upload"
        )
        return out
