"""Serve the verified desktop test package on loopback; no business jobs run."""
from __future__ import annotations

import argparse
import hashlib
import hmac
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import mimetypes
import os
from pathlib import Path, PurePosixPath, PureWindowsPath
import re
import socket
import stat
import sys
from urllib.parse import unquote, urlsplit
import webbrowser


APPLICATION_ID = "price-marketing-desktop-test"
DEFAULT_PORT = 8876
MAX_FILE_BYTES = 4 * 1024 * 1024
MAX_MANIFEST_BYTES = 256 * 1024
MAX_PACKAGE_BYTES = 20 * 1024 * 1024
PUBLIC_ROOT_FILES = {"index.html", "flow.html", "guide.html"}
PUBLIC_EXTENSIONS = {".html", ".css", ".js", ".svg", ".png", ".jpg", ".jpeg", ".webp", ".gif", ".ico", ".txt"}


class PackageError(ValueError):
    pass


def safe_relative(value: object) -> str:
    if not isinstance(value, str) or not value or "\\" in value or "%" in value:
        raise PackageError("Package contains an unsafe path.")
    parts = PurePosixPath(value).parts
    if (PurePosixPath(value).is_absolute() or PureWindowsPath(value).is_absolute()
            or not parts or "/".join(parts) != value
            or any(part in {".", ".."} or part.startswith(".") for part in parts)
            or any(ord(char) < 32 or ord(char) == 127 for char in value)
            or any(":" in part for part in parts)):
        raise PackageError("Package contains an unsafe path.")
    return value


def read_regular(root: Path, relative: str, limit: int) -> bytes:
    relative = safe_relative(relative)
    path = root
    try:
        for part in PurePosixPath(relative).parts:
            path = path / part
            if stat.S_ISLNK(path.lstat().st_mode):
                raise PackageError("Package aliases are not allowed: " + relative)
        before = path.lstat()
        if not stat.S_ISREG(before.st_mode) or before.st_nlink != 1:
            raise PackageError("Package requires a regular unlinked file: " + relative)
        if before.st_size > limit:
            raise PackageError("Package file is too large: " + relative)
        resolved = path.resolve(strict=True)
        if root not in resolved.parents or resolved != path:
            raise PackageError("Package path escaped its root.")
        flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
        with os.fdopen(os.open(path, flags), "rb") as handle:
            opened = os.fstat(handle.fileno())
            if (not stat.S_ISREG(opened.st_mode) or opened.st_nlink != 1
                    or (before.st_dev, before.st_ino) != (opened.st_dev, opened.st_ino)):
                raise PackageError("Package file changed while opening: " + relative)
            content = handle.read(limit + 1)
            after = os.fstat(handle.fileno())
        if len(content) > limit or (opened.st_size, opened.st_mtime_ns, opened.st_ctime_ns) != (after.st_size, after.st_mtime_ns, after.st_ctime_ns):
            raise PackageError("Package file changed while reading: " + relative)
        return content
    except PackageError:
        raise
    except (OSError, RuntimeError, ValueError) as exc:
        raise PackageError("Cannot read package file: " + relative) from exc


def validate_package(root: Path) -> dict:
    root = Path(root).resolve(strict=True)
    try:
        manifest = json.loads(read_regular(root, "package-manifest.json", MAX_MANIFEST_BYTES).decode("utf-8-sig"))
    except (UnicodeError, ValueError) as exc:
        raise PackageError("Package manifest is missing or invalid.") from exc
    if not isinstance(manifest, dict):
        raise PackageError("Package manifest must be an object.")
    package_id = manifest.get("package_id")
    if not isinstance(package_id, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,119}", package_id):
        raise PackageError("Package ID is missing or invalid.")
    rows = manifest.get("files")
    if not isinstance(rows, list) or not rows or len(rows) > 500:
        raise PackageError("Package inventory is missing or too large.")
    files, total = {}, 0
    for row in rows:
        if not isinstance(row, dict):
            raise PackageError("Package inventory contains an invalid record.")
        relative = safe_relative(row.get("path"))
        if relative == "package-manifest.json" or relative in files:
            raise PackageError("Package inventory contains a duplicate or recursive file.")
        digest, size = row.get("sha256"), row.get("size")
        if (not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest)
                or not isinstance(size, int) or isinstance(size, bool) or size < 0 or size > MAX_FILE_BYTES):
            raise PackageError("Package file metadata is invalid: " + relative)
        total += size
        if total > MAX_PACKAGE_BYTES:
            raise PackageError("Package exceeds the desktop test size limit.")
        content = read_regular(root, relative, MAX_FILE_BYTES)
        if len(content) != size or not hmac.compare_digest(hashlib.sha256(content).hexdigest(), digest):
            raise PackageError("Package integrity check failed: " + relative)
        files[relative] = {"sha256": digest, "size": size}
    if "index.html" not in files:
        raise PackageError("Desktop launch page index.html is missing from the inventory.")
    return {"root": root, "package_id": package_id, "files": files}


def public_path(relative: str) -> bool:
    parts = PurePosixPath(relative).parts
    internal = {"source", "src", "config", "configs", "state", "data", "secrets", "credentials", "node_modules"}
    if any(part.casefold() in internal for part in parts) or Path(relative).name.casefold() in {"config.js", "state.js"}:
        return False
    return relative in PUBLIC_ROOT_FILES or (relative.startswith("website/") and Path(relative).suffix.lower() in PUBLIC_EXTENSIONS)


class PreviewServer(HTTPServer):
    allow_reuse_address = False

    def server_bind(self):
        # Windows SO_REUSEADDR can share an existing port. Claim this listener
        # exclusively instead; never replace or stop another process.
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


def create_server(package: dict, port: int = DEFAULT_PORT) -> PreviewServer:
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            pass

        def reply(self, status_code: int, body: bytes, content_type: str):
            self.send_response(status_code)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def deny(self, status_code: int = 404):
            self.reply(status_code, b'{"error":"This preview path is unavailable."}', "application/json; charset=utf-8")

        def get(self):
            address, actual_port = self.server.server_address
            hosts = {"127.0.0.1:" + str(actual_port), "localhost:" + str(actual_port)}
            if self.headers.get("Host", "") not in hosts:
                return self.deny(403)
            origin = self.headers.get("Origin")
            if origin and origin not in {"http://" + host for host in hosts}:
                return self.deny(403)
            try:
                parsed = urlsplit(self.path)
                if parsed.scheme or parsed.netloc:
                    return self.deny()
                decoded = unquote(parsed.path, errors="strict")
                if decoded == "/health":
                    payload = {"ok": True, "application": APPLICATION_ID, "package_id": package["package_id"], "mode": "LOCAL_DESKTOP_TEST", "scheduled": False}
                    return self.reply(200, json.dumps(payload, sort_keys=True).encode("utf-8"), "application/json; charset=utf-8")
                relative = "index.html" if decoded == "/" else "website/index.html" if decoded == "/website/" else decoded.removeprefix("/")
                relative = safe_relative(relative)
                if not public_path(relative) or relative not in package["files"]:
                    return self.deny()
                content = read_regular(package["root"], relative, MAX_FILE_BYTES)
                expected = package["files"][relative]
                if len(content) != expected["size"] or not hmac.compare_digest(hashlib.sha256(content).hexdigest(), expected["sha256"]):
                    return self.deny(409)
                content_type = mimetypes.guess_type(relative)[0] or "application/octet-stream"
                if Path(relative).suffix.lower() in {".html", ".css", ".js", ".txt", ".svg"}:
                    content_type += "; charset=utf-8"
                return self.reply(200, content, content_type)
            except (UnicodeError, ValueError, PackageError):
                return self.deny()

        do_GET = get
        do_HEAD = get

        def do_POST(self):
            self.deny(405)

    return PreviewServer(("127.0.0.1", port), Handler)


def smoke(package: dict, port: int) -> dict:
    # A bounded loopback-only client checks this same-process server. It is not
    # used by the desktop page and cannot send a business message or payment.
    import http.client
    import threading

    server = create_server(package, port)
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
    thread.start()
    checks = []
    try:
        for path in ["/health", "/"] + (["/website/index.html"] if "website/index.html" in package["files"] else []) + (["/flow.html"] if "flow.html" in package["files"] else []):
            connection = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=3)
            try:
                connection.request("GET", path)
                response = connection.getresponse()
                body = response.read(MAX_FILE_BYTES + 1)
                if response.status != 200 or not body:
                    raise PackageError("Desktop HTTP check failed: " + path)
                if path == "/health" and json.loads(body).get("package_id") != package["package_id"]:
                    raise PackageError("Desktop HTTP package identity differs.")
                checks.append({"path": path, "status": response.status, "bytes": len(body)})
            finally:
                connection.close()
        return {"ok": True, "mode": "BOUNDED_LOOPBACK_SMOKE", "package_id": package["package_id"], "scheduled": False, "checks": checks}
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parent)
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--no-browser", action="store_true")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--check", action="store_true", help="Verify package files and exit.")
    modes.add_argument("--smoke", action="store_true", help="Run bounded loopback HTTP checks and exit.")
    args = parser.parse_args(argv)
    if not 0 <= args.port <= 65535:
        parser.error("port must be between 0 and 65535")
    try:
        package = validate_package(args.root)
        if args.check:
            print(json.dumps({"ok": True, "mode": "PACKAGE_CHECK", "package_id": package["package_id"], "files_verified": len(package["files"]), "scheduled": False}))
            return 0
        if args.smoke:
            print(json.dumps(smoke(package, args.port)))
            return 0
        server = create_server(package, args.port)
    except (OSError, PackageError) as exc:
        print("Desktop test did not start: " + str(exc), file=sys.stderr)
        print("No existing process or installation was changed.", file=sys.stderr)
        return 2
    url = "http://127.0.0.1:" + str(server.server_port) + "/"
    print("Price Marketing desktop test: " + url, flush=True)
    print("Keep this window open. Press Ctrl+C to stop. No hourly job or business worker is running.", flush=True)
    if not args.no_browser:
        try:
            if not webbrowser.open(url, new=2):
                print("The browser did not confirm opening. Open the URL above manually.", flush=True)
        except Exception:
            print("The browser could not be opened. Open the URL above manually.", flush=True)
    try:
        server.serve_forever(poll_interval=0.2)
    except KeyboardInterrupt:
        print("\nDesktop test stopped.", flush=True)
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
