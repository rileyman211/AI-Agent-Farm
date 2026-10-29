"""Private local workspace backup, verify and restore-to-new-file commands."""
from __future__ import annotations

import argparse
import importlib
from importlib.machinery import ModuleSpec
import json
from pathlib import Path
import sys
from types import ModuleType

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = "_price_marketing_workspace_recovery_engine"
if PACKAGE not in sys.modules:
    namespace = ModuleType(PACKAGE)
    namespace.__package__ = PACKAGE
    namespace.__path__ = [str(ROOT / "engine")]
    namespace.__spec__ = ModuleSpec(PACKAGE, loader=None, is_package=True)
    sys.modules[PACKAGE] = namespace
recovery = importlib.import_module(PACKAGE + ".price_marketing_workspace_recovery")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    backup = commands.add_parser("backup", help="Consistent private snapshot of a current isolated preview DB.")
    backup.add_argument("--db", required=True, type=Path)
    backup.add_argument("--destination", required=True, type=Path, help="New private folder; its parent must exist.")
    verify = commands.add_parser("verify", help="Readback checksum/schema/inventory; no restore or app startup.")
    verify.add_argument("--backup", required=True, type=Path)
    restore = commands.add_parser("restore", help="Restore a new paused copy plus a private restore receipt.")
    restore.add_argument("--backup", required=True, type=Path)
    restore.add_argument("--destination", required=True, type=Path, help="New private SQLite file; never an existing workspace.")
    args = parser.parse_args(argv)
    try:
        if args.command == "backup":
            result = recovery.backup_workspace(args.db, args.destination)
        elif args.command == "verify":
            result = recovery.verify_backup(args.backup)
        else:
            result = recovery.restore_workspace(args.backup, args.destination)
        print(json.dumps(result, sort_keys=True))
        return 0
    except recovery.RecoveryError as exc:
        print(json.dumps(dict(error=str(exc), saved=False, external_actions=0, model_calls=0, servers_started=0)), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
