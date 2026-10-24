"""Run one local enquiry intake or review action, then exit. No farm startup."""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine.price_marketing_enquiries import EnquiryError, EnquiryStore, STATUSES


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=ROOT / "data/price_marketing_enquiries.sqlite3")
    commands = parser.add_subparsers(dest="command", required=True)
    ingest = commands.add_parser("ingest", help="Record one JSON enquiry or return its existing record")
    ingest.add_argument("--input", type=Path, required=True)
    ingest.add_argument("--owner", default="Riley / Price Marketing")
    queue = commands.add_parser("queue", help="Read the persistent owner-review queue")
    queue.add_argument("--include-closed", action="store_true")
    queue.add_argument("--limit", type=int, default=100)
    show = commands.add_parser("show", help="Read one enquiry and its audit history")
    show.add_argument("id", type=int)
    review = commands.add_parser("review", help="Record a local review decision; never sends a message")
    review.add_argument("id", type=int)
    review.add_argument("--version", type=int, required=True)
    review.add_argument("--disposition", choices=sorted(STATUSES), required=True)
    review.add_argument("--owner", required=True)
    review.add_argument("--note", required=True)
    process = commands.add_parser("process", help="Explicitly extract evidence with an existing local model")
    process.add_argument("id", type=int)
    process.add_argument("--model", required=True)
    process.add_argument("--allow-local-model", action="store_true")
    runs = commands.add_parser("model-runs", help="Read attributed model history without calling a provider")
    runs.add_argument("id", type=int)
    commands.add_parser("recover-model-runs", help="Hold expired processing claims without retrying inference")
    args = parser.parse_args(argv)
    try:
        payload = None
        if args.command == "ingest":
            with args.input.open("rb") as source:
                raw = source.read(65537)
            if len(raw) > 65536:
                raise EnquiryError("input exceeds 64 KiB")
            payload = json.loads(raw.decode("utf-8-sig"))
        store = EnquiryStore(args.db)
        if args.command == "ingest":
            result = store.ingest(payload, owner=args.owner)
        elif args.command == "queue":
            result = {"records": store.queue(include_closed=args.include_closed, limit=args.limit)}
        elif args.command == "show":
            result = {"record": store.get(args.id), "history": store.history(args.id)}
        elif args.command == "review":
            result = {"record": store.review(args.id, expected_version=args.version,
                      disposition=args.disposition, owner=args.owner, note=args.note)}
        else:
            from engine.price_marketing_enquiry_model import EnquiryModelProcessor, local_ollama_provider

            processor = EnquiryModelProcessor(store)
            if args.command == "process":
                if not args.allow_local_model:
                    raise EnquiryError("process requires --allow-local-model; no provider was called")
                result = {"run": processor.process(args.id, local_ollama_provider(args.model))}
            elif args.command == "model-runs":
                result = {"runs": processor.runs(args.id)}
            else:
                result = {"recovered": processor.recover_expired()}
        print(json.dumps(result, indent=2, ensure_ascii=False))
    except (EnquiryError, UnicodeError, OSError, json.JSONDecodeError, sqlite3.Error) as exc:
        print("Local enquiry action failed: " + str(exc), file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
