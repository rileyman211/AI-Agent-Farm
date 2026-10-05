from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
REMOTE_URL = "https://raw.githubusercontent.com/rileyman211/AI-Agent-Farm/main/config/remote_command.json"
STATE_PATH = ROOT / "data" / "github_remote_control_state.json"
LOG_PATH = ROOT / "data" / "github_remote_control.log"
CONTROL = ROOT / "ULTRON_CHAT_CONTROL_WINDOWS.py"

SAFE_ACTIONS = {
    "status",
    "logs",
    "buyer scout",
    "money scout",
    "passive",
    "vacation on",
    "vacation off",
    "vacation status",
    "start",
    "commander",
}


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def log(message: str) -> None:
    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    with LOG_PATH.open("a", encoding="utf-8") as handle:
        handle.write(f"{now()}  {message}\n")


def read_state() -> dict:
    if not STATE_PATH.is_file():
        return {}
    try:
        return json.loads(STATE_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {}


def write_state(value: dict) -> None:
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    STATE_PATH.write_text(json.dumps(value, indent=2), encoding="utf-8")


def fetch_command() -> dict:
    req = urllib.request.Request(
        REMOTE_URL + f"?ts={int(time.time())}",
        headers={"User-Agent": "ULTRON-GitHub-Remote-Control/1.0", "Cache-Control": "no-cache"},
    )
    with urllib.request.urlopen(req, timeout=20) as response:
        return json.loads(response.read().decode("utf-8"))


def normalized_command(payload: dict) -> tuple[str, str, str]:
    command_id = str(payload.get("command_id") or "").strip()
    action = str(payload.get("action") or "").strip().lower()
    prompt = " ".join(str(payload.get("prompt") or "").split()).strip()
    if not command_id:
        raise ValueError("remote command is missing command_id")
    if action not in SAFE_ACTIONS:
        raise ValueError(f"remote action is not allowlisted: {action!r}")
    if action == "commander":
        if not prompt:
            raise ValueError("commander remote command requires a prompt")
        if len(prompt) > 1200:
            raise ValueError("commander prompt exceeds 1200 characters")
    else:
        prompt = ""
    return command_id, action, prompt


def execute(action: str, prompt: str = "") -> tuple[int, str]:
    if not CONTROL.is_file():
        raise RuntimeError(f"chat control script missing: {CONTROL}")
    command = action if action != "commander" else f"commander {prompt}"
    proc = subprocess.run(
        [sys.executable, str(CONTROL), command, "--json"],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        timeout=180,
    )
    output = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()
    return proc.returncode, output[-8000:]


def run_once() -> int:
    state = read_state()
    try:
        payload = fetch_command()
        command_id, action, prompt = normalized_command(payload)
    except Exception as exc:
        state["last_poll_at"] = now()
        state["last_poll_error"] = str(exc)[:1000]
        write_state(state)
        log(f"poll error: {exc}")
        return 2

    state["last_poll_at"] = now()
    state["last_seen_command_id"] = command_id
    state["last_seen_action"] = action
    state["last_seen_prompt"] = prompt

    if command_id == str(state.get("last_completed_command_id") or ""):
        write_state(state)
        return 0

    state["last_started_command_id"] = command_id
    state["last_started_action"] = action
    state["last_started_at"] = now()
    write_state(state)
    log(f"executing command_id={command_id} action={action}")

    try:
        code, output = execute(action, prompt)
        state = read_state()
        state["last_completed_command_id"] = command_id
        state["last_completed_action"] = action
        state["last_completed_at"] = now()
        state["last_exit_code"] = code
        state["last_output"] = output
        state["last_poll_error"] = ""
        write_state(state)
        log(f"completed command_id={command_id} action={action} exit={code}")
        return 0 if code == 0 else 1
    except Exception as exc:
        state = read_state()
        state["last_failed_command_id"] = command_id
        state["last_failed_action"] = action
        state["last_failed_at"] = now()
        state["last_error"] = str(exc)[:2000]
        write_state(state)
        log(f"command failed command_id={command_id} action={action}: {exc}")
        return 1


def main() -> int:
    return run_once()


if __name__ == "__main__":
    raise SystemExit(main())
