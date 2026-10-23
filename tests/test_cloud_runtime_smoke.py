import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

from tools.cloud_runtime_smoke import _CHILD, _child_environment, _prepare_copy, _reap_test_runtime


class CloudRuntimeSmokeIsolationTests(unittest.TestCase):
    def test_windows_child_uses_termination_and_is_reaped(self):
        child = Mock()
        child.poll.return_value = None
        with patch('tools.cloud_runtime_smoke.sys.platform', 'win32'):
            _reap_test_runtime(child)
        child.terminate.assert_called_once_with()
        child.send_signal.assert_not_called()
        child.kill.assert_not_called()
        child.wait.assert_called_with(timeout=3)

    def test_unavailable_interrupt_still_kills_and_reaps_owned_child(self):
        child = Mock()
        child.poll.return_value = None
        child.send_signal.side_effect = ValueError('fixture unsupported signal')
        with patch('tools.cloud_runtime_smoke.sys.platform', 'linux'):
            _reap_test_runtime(child)
        child.kill.assert_called_once_with()
        child.wait.assert_called_with(timeout=3)

    def test_windows_child_that_does_not_exit_is_killed_and_reaped(self):
        child = Mock()
        child.poll.return_value = None
        child.wait.side_effect = [subprocess.TimeoutExpired('fixture runtime', 3), 0]
        with patch('tools.cloud_runtime_smoke.sys.platform', 'win32'):
            _reap_test_runtime(child)
        child.terminate.assert_called_once_with()
        child.kill.assert_called_once_with()
        self.assertEqual(child.wait.call_count, 2)

    def test_copy_uses_current_working_bytes_without_touching_sources_or_state(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "source"
            config = source / "config"
            config.mkdir(parents=True)
            (source / "runtime.py").write_text("# current uncommitted runtime bytes\n")
            (source / ".env").write_text("APPLICATION_SECRET=do-not-copy\n")
            (source / "data").mkdir()
            (source / "data" / "state.json").write_text('{"missions":["real-work"]}')
            for name in ("etsy_demand_monitor.json", "service_demand_monitor.json"):
                (config / name).write_text(json.dumps({"monitor": {"enabled": True, "bootstrap_immediately": True}}))
            (config / "prospect_finder.json").write_text('{"autonomous_refill":{"enabled":true}}')
            (config / "morning_launch_queue.json").write_text('{"opportunities":[{"name":"real-work"}]}')
            for name in ("connectors.json", "social_connectors.json"):
                (config / name).write_text('{"connectors":[{"id":"external","enabled":true}]}')
            before = {p.relative_to(source): p.read_bytes() for p in source.rglob("*") if p.is_file()}

            copied = _prepare_copy(source, root / "copy")

            self.assertEqual((copied / "runtime.py").read_bytes(), before[Path("runtime.py")])
            self.assertFalse((copied / ".env").exists())
            self.assertEqual(list((copied / "data").iterdir()), [])
            self.assertEqual(json.loads((copied / "config/morning_launch_queue.json").read_text())["opportunities"], [])
            self.assertFalse(json.loads((copied / "config/prospect_finder.json").read_text())["autonomous_refill"]["enabled"])
            for name in ("etsy_demand_monitor.json", "service_demand_monitor.json"):
                monitor = json.loads((copied / "config" / name).read_text())["monitor"]
                self.assertFalse(monitor["enabled"])
                self.assertFalse(monitor["bootstrap_immediately"])
            for name in ("connectors.json", "social_connectors.json"):
                self.assertFalse(json.loads((copied / "config" / name).read_text())["connectors"][0]["enabled"])
            self.assertEqual({p.relative_to(source): p.read_bytes() for p in source.rglob("*") if p.is_file()}, before)

    def test_child_drops_application_credentials_and_forces_simulation(self):
        with patch.dict("os.environ", {
            "PATH": "/usr/bin", "HTTPS_PROXY": "http://session-proxy.invalid",
            "OPENAI_API_KEY": "do-not-inherit", "ULTRON_GITHUB_TOKEN": "do-not-inherit",
            "ULTRON_MODE": "openai", "PRIVATE_SECRET": "do-not-inherit",
        }, clear=True):
            env = _child_environment(8766, "synthetic-test-token")
        self.assertNotIn("OPENAI_API_KEY", env)
        self.assertNotIn("ULTRON_GITHUB_TOKEN", env)
        self.assertNotIn("PRIVATE_SECRET", env)
        self.assertEqual(env["HTTPS_PROXY"], "http://session-proxy.invalid")
        self.assertEqual(env["ULTRON_MODE"], "simulation")
        self.assertEqual(env["ULTRON_HOST"], "127.0.0.1")
        self.assertEqual(env["ULTRON_LOCAL_WEB_RESEARCH"], "0")

    def test_child_blocks_non_loopback_connection_before_connecting(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            runtime = root / "runtime.py"
            runtime.write_text(
                "import socket\nfrom pathlib import Path\n"
                "with socket.socket() as connection:\n"
                "    try:\n"
                "        connection.connect(('203.0.113.1', 443))\n"
                "    except PermissionError:\n"
                "        Path('blocked.txt').write_text('blocked-before-connect')\n"
                "    else:\n"
                "        raise AssertionError('non-loopback connection escaped')\n"
            )
            result = subprocess.run(
                [sys.executable, "-I", "-c", _CHILD, str(runtime)],
                cwd=root, env=_child_environment(8766, "synthetic-test-token"),
                capture_output=True, timeout=5,
            )
            self.assertEqual(result.returncode, 0)
            self.assertEqual((root / "blocked.txt").read_text(), "blocked-before-connect")


if __name__ == "__main__":
    unittest.main()
