"""Bounded, isolated HTTP proof of ULTRON's simulation execution line.

Run from a cloud checkout with ``python tools/cloud_runtime_smoke.py``. This
copies the current working files, never requires Windows or GitHub, and does
not establish live-model quality or permanent hosting.
"""
from __future__ import annotations

import argparse
from contextlib import closing
import json
import os
from pathlib import Path
import secrets
import shutil
import signal
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
from urllib.error import URLError
from urllib.request import ProxyHandler, Request, build_opener
import zipfile


ROOT = Path(__file__).resolve().parents[1]
_SKIP = {".git", ".venv", "venv", "node_modules", "__pycache__", ".pytest_cache", "backups"}
_MUTABLE = {"data", "runs", "outbox", "inbox", "publication_drafts"}
_CHILD = r"""
import ipaddress, runpy, socket, sys
from pathlib import Path

def guard(event, args):
    if event not in {'socket.connect', 'socket.bind', 'socket.getaddrinfo', 'socket.sendto'}:
        return
    address = args[1] if event != 'socket.getaddrinfo' else args[0]
    host = address[0] if isinstance(address, tuple) else address
    if host == 'localhost':
        return
    try:
        allowed = ipaddress.ip_address(str(host)).is_loopback
    except ValueError:
        allowed = False
    if not allowed:
        raise PermissionError('Cloud smoke test blocks non-loopback networking')

sys.addaudithook(guard)
runtime = Path(sys.argv[1])
sys.path.insert(0, str(runtime.parent))
runpy.run_path(str(runtime), run_name='__main__')
"""


class SmokeFailure(RuntimeError):
    pass


def _require(condition, reason):
    if not condition:
        raise SmokeFailure(reason)


def _prepare_copy(source: Path, destination: Path) -> Path:
    """Copy working bytes, excluding credentials and existing mutable runtime state."""
    source = source.resolve()
    _require((source / "runtime.py").is_file(), "source_runtime_missing")

    def ignore(directory, names):
        top = Path(directory) == source
        return [name for name in names if (
            name in _SKIP or (top and name in _MUTABLE)
            or name == ".env" or name.startswith(".env.")
            or name.endswith((".log", ".sqlite3", ".sqlite3-wal", ".sqlite3-shm"))
            or (Path(directory) / name).is_symlink()
        )]

    shutil.copytree(source, destination, ignore=ignore)
    config = destination / "config"
    for name in ("etsy_demand_monitor.json", "service_demand_monitor.json"):
        path = config / name
        data = json.loads(path.read_text(encoding="utf-8"))
        data.setdefault("monitor", {}).update(enabled=False, bootstrap_immediately=False)
        path.write_text(json.dumps(data), encoding="utf-8")
    path = config / "prospect_finder.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data.setdefault("autonomous_refill", {})["enabled"] = False
    path.write_text(json.dumps(data), encoding="utf-8")
    path = config / "morning_launch_queue.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data["opportunities"] = []
    path.write_text(json.dumps(data), encoding="utf-8")
    for name in ("connectors.json", "social_connectors.json"):
        path = config / name
        data = json.loads(path.read_text(encoding="utf-8"))
        for connector in data.get("connectors", []):
            connector["enabled"] = False
        path.write_text(json.dumps(data), encoding="utf-8")
    for name in _MUTABLE:
        (destination / name).mkdir(exist_ok=True)
    return destination


def _child_environment(port: int, token: str) -> dict[str, str]:
    # Keep platform/CA/proxy selectors; do not inherit model, social, financial,
    # SMTP, GitHub, or other application credential variables.
    keep = {
        "PATH", "SYSTEMROOT", "WINDIR", "COMSPEC", "PATHEXT", "TEMP", "TMP", "TMPDIR",
        "LANG", "LC_ALL", "SSL_CERT_FILE", "SSL_CERT_DIR", "REQUESTS_CA_BUNDLE",
        "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY",
        "http_proxy", "https_proxy", "all_proxy", "no_proxy",
    }
    env = {key: value for key, value in os.environ.items() if key in keep}
    env.update(
        ULTRON_MODE="simulation", ULTRON_HOST="127.0.0.1", ULTRON_PORT=str(port),
        ULTRON_API_TOKEN=token, ULTRON_LOCAL_WEB_RESEARCH="0",
        ULTRON_ALLOW_RAW_EXTERNAL_ACTIONS="0", ULTRON_AUTOMATION_CONCURRENCY="1",
        ULTRON_AGENT_SUPERVISOR_SECONDS="5",
    )
    return env


def _reap_test_runtime(process):
    """End only our disposable child, including Windows and signal failures."""
    if process.poll() is None:
        try:
            if sys.platform == "win32":
                process.terminate()
            else:
                process.send_signal(signal.SIGINT)
        except (OSError, ValueError):
            if process.poll() is None:
                process.kill()
        try:
            process.wait(timeout=3)
        except subprocess.TimeoutExpired:
            process.kill()
    process.wait(timeout=3)


def run_smoke(source: Path = ROOT, *, timeout: float = 60.0, shipping: bool = True) -> dict:
    timeout = max(15.0, min(float(timeout), 120.0))
    started = time.monotonic()
    result = {
        "ok": False, "mode": "simulation", "bounded_runtime": True,
        "live_model_quality_verified": False, "permanent_hosting_verified": False,
        "windows_required": False, "github_calls": 0,
        "external_python_network": "loopback_only", "checks": {},
    }
    phase = "copy"
    process = None
    temporary_path = None
    try:
        with tempfile.TemporaryDirectory(prefix="ultron-cloud-smoke-") as temporary:
            temporary_path = Path(temporary)
            project = _prepare_copy(Path(source), temporary_path / "project")
            with socket.socket() as reserve:
                reserve.bind(("127.0.0.1", 0))
                port = reserve.getsockname()[1]
            token = secrets.token_hex(24)
            opener = build_opener(ProxyHandler({}))
            deadline = time.monotonic() + timeout

            def request(path, payload=None):
                remaining = deadline - time.monotonic()
                _require(remaining > 0, "runtime_deadline_exceeded")
                headers = {"X-ULTRON-Token": token}
                body = None
                if payload is not None:
                    headers["Content-Type"] = "application/json"
                    body = json.dumps(payload).encode()
                req = Request(f"http://127.0.0.1:{port}{path}", data=body, headers=headers)
                with opener.open(req, timeout=min(2.0, remaining)) as response:
                    return json.load(response)

            def wait_for(probe):
                while time.monotonic() < deadline:
                    _require(process.poll() is None, "runtime_exited_before_completion")
                    found = probe()
                    if found:
                        return found
                    time.sleep(0.05)
                raise SmokeFailure("runtime_deadline_exceeded")

            with (temporary_path / "runtime.log").open("wb") as log:
                try:
                    phase = "startup"
                    process = subprocess.Popen(
                        [sys.executable, "-I", "-u", "-c", _CHILD, str(project / "runtime.py")],
                        cwd=project, env=_child_environment(port, token), stdout=log,
                        stderr=subprocess.STDOUT,
                    )

                    def health_probe():
                        try:
                            return request("/api/health")
                        except (URLError, ConnectionError, TimeoutError):
                            return None

                    health = wait_for(health_probe)
                    _require(health.get("mode") == "simulation" and health.get("provider_bridge") == "simulation", "provider_not_simulation")
                    _require(not health.get("live_research") and not health.get("local_web_research"), "live_research_not_disabled")
                    result["checks"]["simulation_health"] = True
                    queue = request("/api/automation")
                    supervisor = request("/api/agent-supervisor")
                    _require(queue.get("active") and supervisor.get("active"), "background_loops_not_active")
                    _require(not queue.get("jobs") and not queue.get("schedules"), "unrequested_startup_work_present")
                    result["checks"].update(queue_active=True, supervisor_active=True, isolated_startup_empty=True)
                    phase = "approval_gate"
                    job = request("/api/automation/enqueue", {
                        "pack_id": "verified_production", "params": {
                            "subject": "Cloud simulation smoke proof",
                            "instructions": "Build one local test artifact from this synthetic brief. No outside facts or actions.",
                        }, "inputs": [],
                    })

                    def mission_probe(target):
                        state = request("/api/state")
                        linked = [m for m in state.get("missions", []) if m.get("queue_job_id") == job["id"]]
                        if not linked:
                            return None
                        mission = linked[0]
                        _require(mission.get("status") not in {"FAILED", "CANCELLED"}, "test_mission_failed")
                        return mission if mission.get("status") == target else None

                    mission = wait_for(lambda: mission_probe("AWAITING_APPROVAL"))
                    roles = [s.get("agent_id") for s in mission.get("steps", []) if s.get("status") == "COMPLETE"]
                    _require(all(role in roles for role in ("oracle", "vector", "forge", "watchdog")), "role_handoff_incomplete")
                    _require((mission.get("host_quality") or {}).get("decision") == "PASS", "host_quality_not_passed")
                    _require(not mission.get("outbox_file") and not list((project / "outbox").glob("*.zip")), "outbox_created_before_approval")
                    result["checks"].update(core_role_handoff=True, host_qa_pass=True, approval_gate_observed=True)
                    result["qa_revision_count"] = mission.get("revision_count", 0)
                    phase = "queue_totals"
                    # Seed only terminal history in our disposable database.
                    # The real held job must remain counted after it leaves the
                    # HTTP endpoint's newest-100 detail window.
                    with closing(sqlite3.connect(project / "data/automation.sqlite3", timeout=2)) as db:
                        with db:
                            db.executemany(
                                """INSERT INTO jobs(id,pack_id,params_json,inputs_json,state,created_at,updated_at)
                                   VALUES(?,'verified_production','{}','[]','COMPLETE','2999-01-01','2999-01-01')""",
                                [(f"smoke-history-{i}",) for i in range(105)],
                            )
                    queue = request("/api/automation")
                    _require(len(queue.get("jobs", [])) == 100
                             and all(item.get("id") != job["id"] for item in queue["jobs"]),
                             "queue_history_not_capped")
                    _require(queue.get("counts_scope") == "all_jobs"
                             and queue.get("job_total") == 106
                             and queue.get("jobs_truncated") is True
                             and queue.get("counts", {}).get("WAITING_HUMAN") == 1
                             and queue.get("counts", {}).get("COMPLETE") == 105,
                             "queue_totals_hide_held_job")
                    result["checks"]["queue_totals_cover_omitted_history"] = True
                    phase = "provider_reconciliation"
                    lifecycle = request(f"/api/missions/{mission['id']}/provider-reconcile", {})
                    _require(lifecycle.get("read_only") is True and lifecycle.get("results") == []
                             and lifecycle.get("remaining_pending") == 0, "provider_reconciliation_contract_failed")
                    result["checks"]["provider_reconciliation_read_only"] = True
                    if shipping:
                        phase = "local_shipping"
                        request(f"/api/missions/{mission['id']}/approve", {"note": "Explicit approval of this isolated simulated local test artifact only."})
                        mission = wait_for(lambda: mission_probe("COMPLETE"))
                        roles = [s.get("agent_id") for s in mission.get("steps", []) if s.get("status") == "COMPLETE"]
                        _require("shipper" in roles, "shipping_role_not_complete")
                        archive = project / "outbox" / str(mission.get("outbox_file") or "")
                        _require(archive.is_file(), "local_outbox_archive_missing")
                        with zipfile.ZipFile(archive) as bundle:
                            _require(bundle.testzip() is None, "local_outbox_archive_corrupt")
                            _require("integrity_manifest.json" in bundle.namelist() and "output/deliverable.md" in bundle.namelist(), "local_outbox_evidence_missing")
                        result["checks"]["approved_local_shipping"] = True
                    result["roles_exercised"] = list(dict.fromkeys(roles))
                    result["ok"] = True
                finally:
                    if process is not None:
                        _reap_test_runtime(process)
                        result["runtime_reaped"] = process.poll() is not None
    except Exception as exc:
        result["ok"] = False
        result["failure"] = {"phase": phase, "type": type(exc).__name__, "reason": str(exc)[:200] if isinstance(exc, SmokeFailure) else "smoke_test_operation_failed"}
    result["temporary_state_removed"] = temporary_path is not None and not temporary_path.exists()
    result["duration_seconds"] = round(time.monotonic() - started, 3)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT, help="Current working checkout to copy")
    parser.add_argument("--timeout", type=float, default=60, help="Maximum runtime seconds (15–120)")
    parser.add_argument("--no-shipping", action="store_true", help="Stop after observing the approval gate")
    args = parser.parse_args()
    result = run_smoke(args.root, timeout=args.timeout, shipping=not args.no_shipping)
    print(json.dumps(result, sort_keys=True))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
