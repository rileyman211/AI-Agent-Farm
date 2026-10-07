#!/usr/bin/env python3
"""Queue/reuse ULTRON's first owned short-video batch through the local API.

This is intentionally conservative:
- it preserves an already-running ULTRON runtime;
- it never creates a duplicate open short-video job;
- it never approves, publishes, uploads, spends, or accepts terms;
- it can start the existing local Ollama launcher hidden on Windows if ULTRON is down.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
BASE_URL = os.environ.get("ULTRON_BASE_URL", "http://127.0.0.1:8765").rstrip("/")
PACK_ID = "short_video_media_farm"
OPEN_STATES = {"QUEUED", "STARTING", "RUNNING", "WAITING_HUMAN", "PAUSED"}
DEFAULT_PARAMS = {
    "channel_angle": "AI Agent Farm / build in public: AI agents, automations, useful workflows, transparent experiments",
    "platforms": "YouTube Shorts, TikTok, Instagram Reels, Facebook Reels",
    "batch_size": "7",
    "primary_cta": "Build toward an owned digital product or toolkit with approved direct checkout; use affiliate links only after program approval",
    "notes": "Validate config/short_video_seed_topics.json with fresh research before production. Start $0-upfront where practical. Optimize for originality, retention, useful information, and repeatable series. Do not auto-publish.",
}


class LaunchError(RuntimeError):
    pass


def _request_json(path: str, *, method: str = "GET", token: str | None = None, body: dict[str, Any] | None = None, timeout: float = 8.0) -> dict[str, Any]:
    headers = {"Accept": "application/json"}
    payload = None
    if token:
        headers["X-ULTRON-Token"] = token
    if body is not None:
        headers["Content-Type"] = "application/json"
        payload = json.dumps(body).encode("utf-8")
    req = urllib.request.Request(BASE_URL + path, data=payload, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
            return json.loads(raw.decode("utf-8") or "{}")
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:2000]
        raise LaunchError(f"ULTRON HTTP {exc.code} for {path}: {detail}") from exc
    except urllib.error.URLError as exc:
        raise LaunchError(f"ULTRON is unreachable at {BASE_URL}: {exc.reason}") from exc


def health() -> dict[str, Any] | None:
    try:
        result = _request_json("/api/health", timeout=3)
        return result if result.get("ok") else None
    except LaunchError:
        return None


def start_runtime_hidden() -> None:
    if sys.platform != "win32":
        raise LaunchError("ULTRON runtime is not reachable; automatic hidden start is only supported on Windows")
    script = ROOT / "launch_local_ollama_farm_windows.ps1"
    if not script.exists():
        raise LaunchError(f"missing supported ULTRON launcher: {script}")
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "DETACHED_PROCESS", 0)
    subprocess.Popen(
        [
            "powershell.exe", "-NoLogo", "-NoProfile", "-NonInteractive",
            "-WindowStyle", "Hidden", "-ExecutionPolicy", "Bypass",
            "-File", str(script),
        ],
        cwd=str(ROOT),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=creationflags,
        close_fds=True,
    )


def ensure_runtime(*, start_if_needed: bool = True, wait_seconds: int = 75) -> dict[str, Any]:
    current = health()
    if current:
        return current
    if not start_if_needed:
        raise LaunchError("ULTRON runtime is not reachable and auto-start was disabled")
    start_runtime_hidden()
    deadline = time.time() + max(5, wait_seconds)
    while time.time() < deadline:
        time.sleep(2)
        current = health()
        if current:
            return current
    raise LaunchError("ULTRON local launcher was started, but /api/health did not become ready")


def _token() -> str:
    data = _request_json("/api/bootstrap")
    token = str(data.get("token") or "")
    if len(token) < 16:
        raise LaunchError("ULTRON bootstrap returned no usable local API token")
    return token


def find_open_job(snapshot: dict[str, Any]) -> dict[str, Any] | None:
    for job in snapshot.get("jobs") or []:
        if job.get("pack_id") == PACK_ID and str(job.get("state") or "").upper() in OPEN_STATES:
            return job
    return None


def queue_first_batch(*, start_if_needed: bool = True, priority: int = 78) -> dict[str, Any]:
    runtime = ensure_runtime(start_if_needed=start_if_needed)
    token = _token()

    packs = _request_json("/api/packs", token=token)
    pack = next((p for p in packs.get("packs") or [] if p.get("id") == PACK_ID), None)
    if not pack:
        raise LaunchError(f"{PACK_ID} is not installed; pull the latest AI-Agent-Farm main branch")
    if not pack.get("enabled"):
        raise LaunchError(f"{PACK_ID} is installed but disabled")

    automation = _request_json("/api/automation", token=token)
    existing = find_open_job(automation)
    if existing:
        return {
            "ok": True,
            "action": "REUSED_OPEN_JOB",
            "runtime_mode": runtime.get("mode"),
            "model": runtime.get("model"),
            "job": existing,
            "note": "An open short-video batch already exists; no duplicate job was created.",
        }

    seed_path = ROOT / "config" / "short_video_seed_topics.json"
    if not seed_path.exists():
        raise LaunchError(f"missing seed queue: {seed_path}")
    seeds = json.loads(seed_path.read_text(encoding="utf-8"))
    topics = seeds.get("topics") or []
    if len(topics) < 1:
        raise LaunchError("short-video seed queue is empty")

    body = {
        "pack_id": PACK_ID,
        "params": dict(DEFAULT_PARAMS),
        "inputs": [],
        "priority": max(0, min(100, int(priority))),
    }
    job = _request_json("/api/automation/enqueue", method="POST", token=token, body=body, timeout=15)
    if not job.get("id"):
        raise LaunchError(f"ULTRON did not return a queued job: {job}")

    state_dir = ROOT / "data" / "short_video"
    state_dir.mkdir(parents=True, exist_ok=True)
    state = {
        "version": 1,
        "pack_id": PACK_ID,
        "job_id": job.get("id"),
        "mission_id": job.get("mission_id"),
        "state": job.get("state"),
        "seed_topic_count": len(topics),
        "truth_boundary": "queued != researched != rendered != published != monetized",
    }
    (state_dir / "first_batch_launch.json").write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")
    return {
        "ok": True,
        "action": "QUEUED_NEW_BATCH",
        "runtime_mode": runtime.get("mode"),
        "model": runtime.get("model"),
        "job": job,
        "seed_topic_count": len(topics),
        "state_file": str(state_dir / "first_batch_launch.json"),
        "note": "The farm may research/build/QA unattended until the existing Commander approval gate. No upload or publish action was added.",
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Queue or reuse ULTRON's first owned short-video batch")
    parser.add_argument("--no-start", action="store_true", help="Fail instead of starting the supported local ULTRON launcher when the runtime is down")
    parser.add_argument("--priority", type=int, default=78)
    args = parser.parse_args(argv)
    try:
        result = queue_first_batch(start_if_needed=not args.no_start, priority=args.priority)
        print(json.dumps(result, indent=2))
        return 0
    except (LaunchError, ValueError, OSError, json.JSONDecodeError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, indent=2), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
