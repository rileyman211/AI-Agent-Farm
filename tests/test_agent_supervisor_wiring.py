import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class AgentSupervisorWiringTests(unittest.TestCase):
    def test_runtime_wires_supervisor_once(self):
        text = (ROOT / "runtime.py").read_text(encoding="utf-8")
        self.assertIn("from engine.agent_supervisor import AgentSupervisor", text)
        self.assertIn("agent_supervisor = AgentSupervisor", text)
        self.assertIn("agent_supervisor.start()", text)
        self.assertIn("'/api/agent-supervisor'", text)
        self.assertIn("agent_supervisor.stop()", text)
        self.assertIn("loaded_source_fingerprint=RUNTIME_LOADED_SOURCE", text)
        self.assertEqual(text.count("'agent_supervisor': True"), 1)

    def test_chat_status_exposes_supervisor(self):
        text = (ROOT / "ULTRON_CHAT_CONTROL_WINDOWS.py").read_text(encoding="utf-8")
        self.assertIn('request_json("/api/agent-supervisor"', text)
        self.assertIn('"agent_supervisor": {', text)


class RuntimeSourceStartupTests(unittest.TestCase):
    def startup_probe(self, *, edit_during_capture):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            shutil.copytree(ROOT / "engine", root / "engine", ignore=shutil.ignore_patterns("__pycache__"))
            shutil.copytree(ROOT / "tools", root / "tools", ignore=shutil.ignore_patterns("__pycache__"))
            shutil.copytree(ROOT / "config", root / "config")
            shutil.copy2(ROOT / "runtime.py", root / "runtime.py")
            offers = root / "config" / "active_cash_offers.json"
            raw = json.loads(offers.read_text(encoding="utf-8"))
            raw["version"] = 0
            raw["policy"] = "needs intentional startup normalization"
            offers.write_text(json.dumps(raw), encoding="utf-8")
            driver = r'''
import json
import os
import runpy
from pathlib import Path
import engine.source_identity as identity
from engine.watcher import InboxWatcher

# Stop at the real runtime's first worker boundary, so no thread or server is
# started and this test cannot run business jobs or access an external account.
def worker_boundary(self):
    offers = json.loads(Path("config/active_cash_offers.json").read_text())
    print(json.dumps({"status": "ready", "normalized_version": offers["version"]}))
    raise SystemExit(0)
InboxWatcher.start = worker_boundary

original_fingerprint = identity.source_fingerprint
injected = False
def fingerprint(root, *, code_only=False):
    global injected
    if os.environ["ULTRON_TEST_EDIT_DURING_CAPTURE"] == "1" and not code_only and not injected:
        # Runtime has already imported its Python modules and checked the early
        # code pin. Change source precisely before its full config/source pin.
        path = Path(root) / "engine" / "runner.py"
        path.write_text(path.read_text(encoding="utf-8") + "\n# edit during startup\n", encoding="utf-8")
        injected = True
    return original_fingerprint(root, code_only=code_only)
identity.source_fingerprint = fingerprint

try:
    runpy.run_path("runtime.py", run_name="__main__")
except RuntimeError as exc:
    if "source/config changed during startup" not in str(exc):
        raise
    print(json.dumps({"status": "source_change_blocked"}))
'''
            env = dict(os.environ)
            env.update({
                "ULTRON_MODE": "simulation",
                "ULTRON_API_TOKEN": "ultron-startup-regression-token",
                "ULTRON_LOCAL_WEB_RESEARCH": "0",
                "ULTRON_TEST_EDIT_DURING_CAPTURE": "1" if edit_during_capture else "0",
                "PYTHONPATH": str(root),
            })
            result = subprocess.run(
                [sys.executable, "-c", driver], cwd=root, env=env,
                capture_output=True, text=True, timeout=30,
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            return json.loads(result.stdout.strip().splitlines()[-1])

    def test_clean_boot_pins_configuration_after_intentional_normalization(self):
        result = self.startup_probe(edit_during_capture=False)
        self.assertEqual(result["status"], "ready")
        self.assertGreaterEqual(result["normalized_version"], 6)

    def test_source_edit_between_import_check_and_full_capture_blocks_workers(self):
        result = self.startup_probe(edit_during_capture=True)
        self.assertEqual(result["status"], "source_change_blocked")


if __name__ == "__main__":
    unittest.main()
