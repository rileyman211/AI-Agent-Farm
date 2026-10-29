"""Open the local AI Solutions website with durable enquiry capture. No farm startup."""
from __future__ import annotations

import argparse
import sqlite3
import sys
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine.price_marketing_website import DEFAULT_PORT, create_server


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=ROOT / "data/price_marketing_enquiries.sqlite3")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args(argv)
    try:
        server = create_server(args.db, args.port)
    except (OSError, ValueError, sqlite3.Error):
        print("Cannot open the local website. Check the database/assets and choose a free port.", file=sys.stderr)
        return 2
    print("Local website preview: " + server.local_url, flush=True)
    print("Submissions persist to the selected local database. No AI, email, CRM, payment or public deployment. Keep this terminal open; Ctrl+C stops it.", flush=True)
    if not args.no_browser:
        try:
            webbrowser.open(server.local_url)
        except webbrowser.Error:
            pass
    try:
        server.serve_forever(poll_interval=0.25)
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
