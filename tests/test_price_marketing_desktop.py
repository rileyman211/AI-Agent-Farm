"""Actual loopback acceptance for the isolated desktop preview, no Windows claim."""
import hashlib
import http.client
import importlib.util
import json
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "business_setup" / "desktop" / "desktop_preview.py"
spec = importlib.util.spec_from_file_location("price_marketing_desktop_preview", SCRIPT)
desktop = importlib.util.module_from_spec(spec)
spec.loader.exec_module(desktop)


class DesktopPreviewTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.files = {"index.html": b"<html>Local launch</html>", "flow.html": b"<html>Business flow</html>",
                      "website/index.html": b"<html>Website</html>", "website/styles.css": b"body{color:green}",
                      "desktop_preview.py": b"print('not public')", "private.json": b'{"internal":true}',
                      "website/config.js": b"const privateConfig=true;", "website/source/module.js": b"const sourceOnly=true;"}
        self.write_package()

    def write_package(self):
        rows = []
        for relative, content in self.files.items():
            path = self.root / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
            rows.append({"path": relative, "sha256": hashlib.sha256(content).hexdigest(), "size": len(content)})
        self.manifest = {"package_id": "desktop-fixture-v1", "files": rows}
        self.save_manifest()

    def save_manifest(self):
        (self.root / "package-manifest.json").write_text(json.dumps(self.manifest), encoding="utf-8")

    def serve(self):
        server = desktop.create_server(desktop.validate_package(self.root), 0)
        thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
        thread.start()
        def cleanup():
            server.shutdown()
            server.server_close()
            thread.join(2)
        self.addCleanup(cleanup)
        return server

    def request(self, server, path, *, method="GET", headers=None):
        connection = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=2)
        try:
            connection.request(method, path, headers=headers or {})
            response = connection.getresponse()
            return response.status, response.read(), dict(response.getheaders())
        finally:
            connection.close()

    def test_actual_http_health_and_declared_static_content(self):
        server = self.serve()
        status, body, headers = self.request(server, "/health")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body), {"ok": True, "application": desktop.APPLICATION_ID,
                         "package_id": "desktop-fixture-v1", "mode": "LOCAL_DESKTOP_TEST", "scheduled": False})
        self.assertEqual(headers["Cache-Control"], "no-store")
        for path, expected in (("/", self.files["index.html"]), ("/website/", self.files["website/index.html"]),
                               ("/website/styles.css?v=1", self.files["website/styles.css"])):
            with self.subTest(path=path):
                self.assertEqual(self.request(server, path)[:2], (200, expected))
        self.assertEqual(self.request(server, "/flow.html", method="HEAD")[:2], (200, b""))

    def test_internal_paths_traversal_and_directory_listing_are_unavailable(self):
        server = self.serve()
        for path in ("/desktop_preview.py", "/private.json", "/package-manifest.json", "/website", "/website/missing.js",
                     "/website/config.js", "/website/source/module.js",
                     "/website/%2e%2e/private.json", "/%252e%252e/private.json", "/website/../private.json",
                     "/website/./styles.css", "/website//styles.css", "/website/%5cprivate.json", "/.env"):
            with self.subTest(path=path):
                self.assertEqual(self.request(server, path)[0], 404)
        self.assertEqual(self.request(server, "/", method="POST")[0], 405)

    def test_remote_hosts_and_cross_origin_requests_are_rejected(self):
        server = self.serve()
        self.assertEqual(self.request(server, "/health", headers={"Host": "evil.example"})[0], 403)
        self.assertEqual(self.request(server, "/health", headers={"Origin": "https://evil.example"})[0], 403)

    def test_tampered_inventory_and_changed_served_file_fail_closed(self):
        server = self.serve()
        (self.root / "index.html").write_bytes(b"changed")
        self.assertEqual(self.request(server, "/")[0], 409)
        with self.assertRaises(desktop.PackageError):
            desktop.validate_package(self.root)

    def test_manifest_aliases_and_invalid_records_are_rejected(self):
        for row in ({"path": "../outside", "sha256": "a" * 64, "size": 1},
                    {"path": "C:/outside", "sha256": "a" * 64, "size": 1},
                    {"path": "index.html", "sha256": "wrong", "size": 1},
                    {"path": "website/.secret", "sha256": "a" * 64, "size": 1},
                    {"path": "index.html", "sha256": "a" * 64, "size": True}):
            with self.subTest(row=row):
                self.write_package()
                self.manifest["files"].append(row)
                self.save_manifest()
                with self.assertRaises(desktop.PackageError):
                    desktop.validate_package(self.root)

    def test_symlink_and_hardlink_files_do_not_pass_package_checks(self):
        index = self.root / "index.html"
        original = self.root / "original.html"
        index.rename(original)
        try:
            index.symlink_to(original)
        except (OSError, NotImplementedError):
            self.skipTest("Symlinks unavailable on this executor")
        with self.assertRaises(desktop.PackageError):
            desktop.validate_package(self.root)
        index.unlink()
        index.hardlink_to(original)
        with self.assertRaises(desktop.PackageError):
            desktop.validate_package(self.root)

    def test_occupied_port_is_refused_without_changing_existing_listener(self):
        with socket.socket() as existing:
            existing.bind(("127.0.0.1", 0))
            existing.listen(1)
            port = existing.getsockname()[1]
            with self.assertRaises(OSError):
                desktop.create_server(desktop.validate_package(self.root), port)
            self.assertEqual(existing.getsockname()[1], port)

    def test_bounded_check_and_smoke_exit_without_a_browser_or_leftover_listener(self):
        with patch.object(desktop.webbrowser, "open", side_effect=AssertionError("No browser in checks")):
            self.assertEqual(desktop.main(["--root", str(self.root), "--check"]), 0)
            self.assertEqual(desktop.main(["--root", str(self.root), "--smoke", "--port", "0"]), 0)
        run = subprocess.run([sys.executable, str(SCRIPT), "--root", str(self.root), "--smoke", "--port", "0"],
                             capture_output=True, text=True, timeout=5)
        self.assertEqual(run.returncode, 0, run.stderr)
        report = json.loads(run.stdout)
        self.assertEqual(report["mode"], "BOUNDED_LOOPBACK_SMOKE")
        self.assertFalse(report["scheduled"])
        self.assertEqual(len(report["checks"]), 4)

    def test_no_browser_launch_mode_keeps_browser_untouched(self):
        class StoppedServer:
            server_port = 8876
            closed = False
            def serve_forever(self, **_kwargs):
                raise KeyboardInterrupt
            def server_close(self):
                self.closed = True
        server = StoppedServer()
        with patch.object(desktop, "create_server", return_value=server), patch.object(desktop.webbrowser, "open") as opening:
            self.assertEqual(desktop.main(["--root", str(self.root), "--no-browser"]), 0)
        opening.assert_not_called()
        self.assertTrue(server.closed)


if __name__ == "__main__":
    unittest.main()
