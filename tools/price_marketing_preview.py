"""Start the source website and private owner workspace together. Local testing only."""
from __future__ import annotations

import argparse
import http.client
import importlib
from importlib.machinery import ModuleSpec
import json
import os
from pathlib import Path
import signal
import sqlite3
import sys
import threading
from types import ModuleType
import webbrowser
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

ROOT = Path(__file__).resolve().parents[1]
# The checkout's engine is a namespace directory. A regular installed package
# named engine would win even with ROOT first on sys.path. Load only this source
# dependency closure under a private namespace; never initialize a farm package.
_ENGINE = "_price_marketing_connected_preview_engine"
if _ENGINE not in sys.modules:
    namespace = ModuleType(_ENGINE)
    namespace.__package__ = _ENGINE
    namespace.__path__ = [str(ROOT / "engine")]
    namespace.__spec__ = ModuleSpec(_ENGINE, loader=None, is_package=True)
    sys.modules[_ENGINE] = namespace
review = importlib.import_module(_ENGINE + ".price_marketing_review")
website = importlib.import_module(_ENGINE + ".price_marketing_website")


class ConnectedPreview:
    """One database and two owned loopback listeners; no model or outbound action."""

    def __init__(self, db_path, website_port=8878, review_port=8877):
        for port in (website_port, review_port):
            if type(port) is not int or not 0 <= port <= 65535:
                raise ValueError("Ports must be integers from 0 to 65535.")
        if website_port and website_port == review_port:
            raise ValueError("Website and private owner review need different ports.")
        self.db_path = Path(db_path).expanduser().absolute()
        if (self.db_path.resolve() != self.db_path or self.db_path.is_symlink()
                or (self.db_path.exists() and
                    (not self.db_path.is_file() or self.db_path.stat().st_nlink != 1))):
            raise ValueError("Choose an ordinary database file without aliases.")
        for public in (website.ASSETS, review.ASSETS):
            if self.db_path == public or public in self.db_path.parents:
                raise ValueError("The database must stay outside website/UI assets.")
        self.ports = (website_port, review_port)
        self.servers, self.threads = [], []
        self.website = self.review = None

    def start(self):
        if self.servers:
            raise ValueError("This preview is already running.")
        # Date-dependent sales actions must work before advertising a ready UI.
        ZoneInfo("America/New_York")
        if os.name != "nt":
            website.WebsiteServer.allow_reuse_address = True
            review.ReviewServer.allow_reuse_address = True
        try:
            self.website = website.create_server(self.db_path, self.ports[0])
            self.servers.append(self.website)
            self.review = review.create_server(self.db_path, self.ports[1])
            self.servers.append(self.review)
            # Bind both before serving either; a collision never leaves half a UI.
            for server in self.servers:
                worker = threading.Thread(target=server.serve_forever,
                    kwargs={"poll_interval": 0.05}, daemon=True)
                worker.start()
                self.threads.append(worker)
        except BaseException:
            self.close()
            raise
        return self

    @property
    def website_url(self):
        return self.website.local_url

    @property
    def review_url(self):
        return self.review.session_url

    def close(self):
        for index, server in enumerate(self.servers):
            if index < len(self.threads) and self.threads[index].is_alive():
                server.shutdown()
            server.server_close()
        for worker in self.threads:
            worker.join(timeout=3)
        self.servers.clear()
        self.threads.clear()

    def smoke(self):
        checks = []
        for server, paths, headers in (
            (self.website, ("/", "/websites.html", "/ai-workflows.html", "/privacy.html",
                            "/styles.css", "/app.js", "/api/capture-status"), {}),
            (self.review, ("/", "/review.js", "/readiness.js", "/onboarding.js", "/economics.js", "/qualification.js", "/messages.js", "/support.js",
                           "/review.css", "/health", "/api/enquiries"),
             {"X-Review-Token": self.review.session_token}),
        ):
            for path in paths:
                client = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=5)
                try:
                    client.request("GET", path, headers=headers)
                    response = client.getresponse()
                    body = response.read()
                    if response.status != 200 or not body:
                        raise RuntimeError("Connected preview check failed: " + path)
                    checks.append({"path": path, "status": 200})
                finally:
                    client.close()
        return dict(ok=True, mode="SOURCE_CONNECTED_LOCAL_SMOKE", checks=checks,
                    model_calls=0, customer_messages_sent=0, public_deployments=0)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=ROOT / "data/price_marketing_desktop_test.sqlite3")
    parser.add_argument("--website-port", type=int, default=8878)
    parser.add_argument("--review-port", type=int, default=8877)
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--smoke", action="store_true", help="Check local reads, then stop; creates no enquiries.")
    args = parser.parse_args(argv)
    app = None
    previous_term = None
    try:
        app = ConnectedPreview(args.db, args.website_port, args.review_port).start()
        if args.smoke:
            print(json.dumps(app.smoke()))
            return 0
        if threading.current_thread() is threading.main_thread():
            def stop(_signal, _frame):
                raise KeyboardInterrupt()
            previous_term = signal.signal(signal.SIGTERM, stop)
        print("Price Marketing — connected source test servers", flush=True)
        print("Website: " + app.website_url, flush=True)
        print("Owner review (private): " + app.review_url, flush=True)
        print("Database: " + str(app.db_path), flush=True)
        print("These links work on this computer only. Keep the owner link private.", flush=True)
        print("Use fictional enquiries. No model, farm, messages, charges, deployment or new schedule is started.", flush=True)
        print("Keep this terminal open. Ctrl+C stops both servers; saved records remain.", flush=True)
        if not args.no_browser:
            for url in (app.website_url, app.review_url):
                try:
                    webbrowser.open(url, new=2)
                except (OSError, webbrowser.Error):
                    pass
        while all(worker.is_alive() for worker in app.threads):
            threading.Event().wait(0.5)
        raise RuntimeError("A listener stopped. Inspect this terminal before restarting.")
    except KeyboardInterrupt:
        print("Test servers stopped. Saved records remain in the selected database.")
        return 0
    except ZoneInfoNotFoundError:
        print("Business timezone unavailable. Use the connected desktop ZIP, which includes it.", file=sys.stderr)
        return 2
    except (OSError, ValueError, RuntimeError, sqlite3.Error) as exc:
        print("Test servers could not start: " + str(exc), file=sys.stderr)
        print("No other process was stopped. Use free --website-port / --review-port values.", file=sys.stderr)
        return 2
    finally:
        if previous_term is not None:
            signal.signal(signal.SIGTERM, previous_term)
        if app is not None:
            app.close()


if __name__ == "__main__":
    raise SystemExit(main())
