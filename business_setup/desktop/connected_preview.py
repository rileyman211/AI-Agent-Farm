"""Isolated connected desktop preview. No farm, inference, send or schedule."""
from __future__ import annotations

import argparse
import http.client
import json
import os
from pathlib import Path
import sys
import threading
import webbrowser
import zoneinfo

sys.dont_write_bytecode = True
PACKAGE_ROOT = Path(__file__).resolve().parent
if str(PACKAGE_ROOT) not in sys.path:
    sys.path.insert(0, str(PACKAGE_ROOT))
from desktop_preview import PackageError, validate_package

WEBSITE_PORT = 8878
REVIEW_PORT = 8877


def default_data_dir():
    base = Path(os.environ["LOCALAPPDATA"]) if os.name == "nt" and os.environ.get("LOCALAPPDATA") else Path.home()/".local"/"share"
    return base/"PriceMarketing"/"LocalPreview"


def validate_connected_package(root):
    package = validate_package(root)
    required = {"connected_preview.py", "engine/price_marketing_website.py", "engine/price_marketing_review.py",
                "business_setup/website/websites.html", "business_setup/website/ai-workflows.html",
                "timezone/America/New_York"}
    if not required <= set(package["files"]):
        raise PackageError("This is not the current connected desktop package. Extract the current ZIP into a separate folder.")
    try:
        with (package["root"]/"timezone/America/New_York").open("rb") as handle:
            zoneinfo.ZoneInfo.from_file(handle, key="America/New_York")
    except (OSError, ValueError) as exc:
        raise PackageError("The packaged business timezone is unavailable or invalid.") from exc
    return package


class ConnectedPreview:
    """Own only the two local listeners created by this preview."""
    def __init__(self, root, data_dir, website_port=WEBSITE_PORT, review_port=REVIEW_PORT):
        self.package = validate_connected_package(root)
        self.root = self.package["root"]
        for port in (website_port, review_port):
            if type(port) is not int or not 0 <= port <= 65535:
                raise ValueError("Ports must be integers from 0 to 65535.")
        if website_port and website_port == review_port:
            raise ValueError("Website and private review require different ports.")
        self.data_dir = Path(data_dir).expanduser().resolve()
        if self.data_dir == self.root or self.root in self.data_dir.parents:
            raise ValueError("Choose a data directory outside the extracted package. Data must stay separate from package files.")
        self.db_path = self.data_dir/"price_marketing_preview.sqlite3"
        if self.db_path.is_symlink() or (self.db_path.exists() and (not self.db_path.is_file() or self.db_path.stat().st_nlink != 1)):
            raise ValueError("The selected database path is not an ordinary file.")
        self.website_port, self.review_port = website_port, review_port
        self.servers, self.threads = [], []
        self.website = self.review = None

    def start(self):
        if self.servers:
            raise ValueError("This preview has already started.")
        # A single packaged IANA file makes the New York business calendar work
        # on Windows without pip, downloads, or changes to the installed farm.
        zoneinfo.reset_tzpath([str(self.root/"timezone")])
        zoneinfo.ZoneInfo.clear_cache()
        if str(self.root) not in sys.path:
            sys.path.insert(0, str(self.root))
        from engine import price_marketing_website as website_module
        from engine import price_marketing_review as review_module
        if os.name != "nt":
            # POSIX SO_REUSEADDR permits immediate restart after our own closed
            # connections; it cannot replace an existing listening socket.
            # Windows retains the constructors' exclusive-address behavior.
            website_module.WebsiteServer.allow_reuse_address = True
            review_module.ReviewServer.allow_reuse_address = True
        self.data_dir.mkdir(parents=True, exist_ok=True)
        try:
            self.website = website_module.create_server(self.db_path, self.website_port)
            self.servers.append(self.website)
            self.review = review_module.create_server(self.db_path, self.review_port)
            self.servers.append(self.review)
            # Bind both listeners before serving either. On a port collision we
            # close only our newly owned socket; existing services are untouched.
            for server in self.servers:
                thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval":0.05}, daemon=True)
                thread.start()
                self.threads.append(thread)
        except BaseException:
            self.close()
            raise
        return self

    @property
    def website_url(self):
        return f"http://127.0.0.1:{self.website.server_port}/"

    @property
    def review_url(self):
        return self.review.session_url

    def close(self):
        for index, server in enumerate(self.servers):
            if index < len(self.threads) and self.threads[index].is_alive():
                server.shutdown()
            server.server_close()
        for thread in self.threads:
            thread.join(timeout=3)
        self.servers.clear(); self.threads.clear()

    def smoke(self):
        checks = []
        for server, paths, headers in (
            (self.website, ["/api/capture-status", "/", "/websites.html", "/ai-workflows.html", "/privacy.html", "/app.js", "/styles.css"], {}),
            (self.review, ["/api/enquiries", "/", "/review.js", "/readiness.js", "/onboarding.js", "/economics.js", "/qualification.js", "/messages.js", "/support.js", "/review.css"], {"X-Review-Token":self.review.session_token}),
        ):
            for path in paths:
                client = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=3)
                try:
                    client.request("GET", path, headers=headers)
                    response = client.getresponse(); body = response.read()
                    if response.status != 200 or not body:
                        raise PackageError("Connected desktop check failed: " + path)
                    checks.append(dict(path=path, status=200))
                finally:
                    client.close()
        return dict(ok=True, mode="CONNECTED_LOCAL_SMOKE", scheduled=False, model_calls=0, external_actions=0, checks=checks)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parent)
    parser.add_argument("--data-dir", type=Path, default=default_data_dir())
    parser.add_argument("--website-port", type=int, default=WEBSITE_PORT)
    parser.add_argument("--review-port", type=int, default=REVIEW_PORT)
    parser.add_argument("--no-browser", action="store_true")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--check", action="store_true", help="Verify package inventory and timezone, then exit without creating a database.")
    modes.add_argument("--smoke", action="store_true", help="Run bounded local read checks and stop; no records are created.")
    args = parser.parse_args(argv)
    app = None
    try:
        if args.check:
            package = validate_connected_package(args.root)
            print(json.dumps(dict(ok=True, mode="CONNECTED_PACKAGE_CHECK", package_id=package["package_id"], files=len(package["files"]), scheduled=False)))
            return 0
        app = ConnectedPreview(args.root, args.data_dir, args.website_port, args.review_port).start()
        if args.smoke:
            print(json.dumps(app.smoke()))
            return 0
        print("Price Marketing — connected local desktop preview", flush=True)
        print("Website: " + app.website_url, flush=True)
        print("Owner review (private): " + app.review_url, flush=True)
        print("Data directory: " + str(app.data_dir), flush=True)
        print("Keep the owner link private. Use fictional test enquiries. Ctrl+C stops these two preview servers.", flush=True)
        print("No model, farm, schedule, message, charge or public deployment is started.", flush=True)
        if not args.no_browser:
            for url in (app.website_url, app.review_url):
                try:
                    webbrowser.open(url, new=2)
                except (OSError, webbrowser.Error):
                    pass  # Printed URLs remain usable when no browser handler exists.
        while all(thread.is_alive() for thread in app.threads):
            threading.Event().wait(0.5)
        raise RuntimeError("A preview listener stopped. Restart the launcher after inspecting the console.")
    except KeyboardInterrupt:
        print("Preview stopped. Saved records remain in the selected data directory.")
        return 0
    except (OSError, ValueError, RuntimeError) as exc:
        print("Desktop preview could not start: " + str(exc), file=sys.stderr)
        print("No other process was stopped. Keep the existing service or choose different --website-port / --review-port values.", file=sys.stderr)
        return 2
    finally:
        if app is not None:
            app.close()


if __name__ == "__main__":
    raise SystemExit(main())
