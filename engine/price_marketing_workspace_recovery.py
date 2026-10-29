"""Explicit private backup/restore of the isolated local Price Marketing workspace.

No app/store initialization, network, inference, sends or server startup. Restores
are new held copies, never replacements of existing data. Checksums detect change;
they are not proof of authenticity or encryption.
"""
from __future__ import annotations

from contextlib import closing
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import stat
import time

ROOT = Path(__file__).resolve().parents[1]
CONTRACT = ROOT / "business_setup/client_operations/workspace-schema.json"
MAX_BYTES = 64 * 1024 * 1024
MAX_MANIFEST = 256 * 1024
TIMEOUT_SECONDS = 10.0
DB_NAME = "workspace.sqlite3"
MANIFEST_NAME = "manifest.json"
SIDECARS = ("-wal", "-shm", "-journal")
TRUTH = "Private local preview recovery only. No live client, provider, send, agreement, payment, deployment, acceptance or measured outcome is verified. No external action or automatic startup is performed."


class RecoveryError(ValueError):
    pass


def _canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False).encode()


def _digest(value):
    return hashlib.sha256(_canonical(value)).hexdigest()


def _pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise RecoveryError("Repeated JSON fields are not accepted.")
        result[key] = value
    return result


def _path(value, *, workspace_data=True):
    try:
        path = Path(value).expanduser().absolute()
        resolved = path.resolve()
    except (TypeError, ValueError, RuntimeError, OSError):
        raise RecoveryError("Choose a supported ordinary local path.") from None
    if resolved != path or any(ord(ch) < 32 for ch in str(path)):
        raise RecoveryError("Use ordinary paths without aliases or parent traversal.")
    if (workspace_data and (ROOT / "package-manifest.json").is_file()
            and (ROOT / "connected_preview.py").is_file() and (path == ROOT or ROOT in path.parents)):
        raise RecoveryError("Keep workspace data and recovery artifacts outside the extracted desktop package.")
    for parent in (path, *path.parents):
        if parent.is_symlink():
            raise RecoveryError("Aliases are not accepted for recovery paths.")
    for public in (ROOT / "business_setup/website", ROOT / "frontend"):
        if path == public or public in path.parents:
            raise RecoveryError("Keep private recovery data outside website/UI assets.")
    if any(part.lower() in {"public", "static", "wwwroot", "htdocs"} for part in path.parts):
        raise RecoveryError("Keep recovery files outside public/static document directories.")
    return path


def _ordinary(path, *, maximum=MAX_BYTES):
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > maximum:
        raise RecoveryError("Choose a bounded ordinary file without hardlinks or aliases.")
    return info


def _sidecars(path, *, absent=False):
    for suffix in SIDECARS:
        sidecar = Path(str(path) + suffix)
        if sidecar.exists() or sidecar.is_symlink():
            if absent:
                raise RecoveryError("A destination or backup sidecar already exists; choose a new path.")
            _path(sidecar);_ordinary(sidecar)


def _database_path(value):
    path = _path(value)
    if path.suffix.lower() not in {".db", ".sqlite", ".sqlite3"}:
        raise RecoveryError("Select an explicit SQLite preview database, not a config or arbitrary file.")
    _ordinary(path);_sidecars(path)
    with path.open("rb") as handle:
        if handle.read(16) != b"SQLite format 3\x00":
            raise RecoveryError("The selected file is not a SQLite preview database.")
    return path


def _read_json(path):
    _ordinary(path, maximum=MAX_MANIFEST)
    with path.open("rb") as handle:
        raw = handle.read(MAX_MANIFEST + 1)
    if len(raw) > MAX_MANIFEST:
        raise RecoveryError("Recovery metadata is too large.")
    try:
        return json.loads(raw.decode("utf-8"), object_pairs_hook=_pairs)
    except (ValueError, UnicodeError, RecursionError):
        raise RecoveryError("Recovery metadata is not valid unique-field JSON.") from None


def _contract():
    value = _read_json(_path(CONTRACT, workspace_data=False))
    if (not isinstance(value, dict) or value.get("format") != "PRICE_MARKETING_PREVIEW_SCHEMA"
            or type(value.get("version")) is not int or value["version"] != 1
            or not isinstance(value.get("objects"), list) or _digest(value["objects"]) != value.get("schema_sha256")):
        raise RecoveryError("The current preview schema contract is unavailable or inconsistent.")
    return value


def _readonly(path):
    db = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=2)
    try:
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA query_only=ON")
    except BaseException:
        db.close()
        raise
    return db


def _inventory(db):
    deadline = time.monotonic() + TIMEOUT_SECONDS
    db.set_progress_handler(lambda: int(time.monotonic() > deadline), 10000)
    contract = _contract()
    objects = [dict(type=r[0], name=r[1], table=r[2], sql=" ".join(r[3].split()) if r[3] else None)
        for r in db.execute("SELECT type,name,tbl_name,sql FROM sqlite_schema ORDER BY type,name")]
    supported = [contract['objects']]
    for legacy in contract.get('compatible_legacy', []):
        if not isinstance(legacy,dict) or not isinstance(legacy.get('objects'),list) or _digest(legacy['objects'])!=legacy.get('schema_sha256'):
            raise RecoveryError('Legacy preview schema contract is inconsistent.')
        supported.append(legacy['objects'])
    if objects not in supported:
        raise RecoveryError("Schema is not the current isolated Price Marketing preview. Extra/changed tables, views, triggers or indexes are not copied. Open a dedicated workspace with the current preview first.")
    if db.execute("PRAGMA page_count").fetchone()[0] * db.execute("PRAGMA page_size").fetchone()[0] > MAX_BYTES:
        raise RecoveryError("Workspace exceeds the local recovery size limit.")
    if db.execute("PRAGMA integrity_check(1)").fetchall() != [("ok",)] or db.execute("PRAGMA foreign_key_check").fetchone():
        raise RecoveryError("Workspace integrity or relationship check failed; preserve the original for manual recovery.")
    tables = []
    for item in objects:
        if item["type"] != "table":
            continue
        name = item["name"]
        quoted = '"' + name.replace('"', '""') + '"'
        columns = db.execute("PRAGMA table_info(" + quoted + ")").fetchall()
        keys = [row[1] for row in sorted(columns, key=lambda row: row[5]) if row[5]] or [row[1] for row in columns]
        order = ",".join('"' + key.replace('"', '""') + '"' for key in keys)
        digest = hashlib.sha256();count = 0
        for row in db.execute("SELECT * FROM " + quoted + " ORDER BY " + order):
            if any(value is not None and type(value) not in {int, str} for value in row):
                raise RecoveryError("Unexpected stored value type; inspect the original workspace before recovery.")
            digest.update(_canonical(list(row)));digest.update(b"\n");count += 1
        tables.append(dict(name=name, row_count=count, rows_sha256=digest.hexdigest()))
    control = db.execute("SELECT paused FROM price_enquiry_processing_control WHERE id=1").fetchone()
    if not control or control[0] not in (0, 1):
        raise RecoveryError("The workspace processing hold record is missing or invalid.")
    return dict(schema_sha256=_digest(objects), tables=tables, processing_paused=bool(control[0]))


def _copy_snapshot(source, target):
    deadline = time.monotonic() + TIMEOUT_SECONDS
    def progress(_status, _remaining, total):
        if time.monotonic() > deadline:
            raise RecoveryError("Snapshot copy was bounded out; source was not replaced. Check locks/size and retry explicitly.")
    source.backup(target, pages=128, progress=progress, sleep=.05)
    target.execute("PRAGMA journal_mode=DELETE")


def _hash_file(path):
    _ordinary(path)
    result = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            result.update(block)
    return result.hexdigest()


def _reserve(path):
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o600)
    os.close(descriptor)
    info = path.stat()
    return (info.st_dev, info.st_ino)


def _identity(path):
    info = path.stat()
    return info.st_dev, info.st_ino


def _remove_owned(path, identity):
    try:
        if not path.is_symlink() and _identity(path) == identity:
            path.unlink()
    except OSError:
        pass


def _assert_owned(path, identity):
    info = _ordinary(path)
    if (info.st_dev, info.st_ino) != identity:
        raise RecoveryError("An output path changed owner during recovery. Its replacement is preserved.")


def _write_reserved(path, value, identity):
    # Do not use O_TRUNC until the opened descriptor is confirmed as ours.
    descriptor = os.open(path, os.O_WRONLY | getattr(os, "O_NOFOLLOW", 0))
    try:
        info = os.fstat(descriptor)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or (info.st_dev, info.st_ino) != identity:
            raise RecoveryError("An output file changed owner before metadata write; the new file was not replaced.")
        with os.fdopen(descriptor, "w", encoding="utf-8", closefd=False) as handle:
            handle.truncate(0);json.dump(value, handle, indent=2);handle.write("\n");handle.flush();os.fsync(handle.fileno())
    finally:
        os.close(descriptor)
    _assert_owned(path, identity)


def _report(status, **values):
    return dict(status=status, scope="LOCAL_PREVIEW_ONLY", external_actions=0, model_calls=0,
        servers_started=0, live_acceptance_verified=False, truth_boundary=TRUTH, **values)


def backup_workspace(source_file, destination_dir):
    """Read a current preview via SQLite's consistent snapshot; publish a new folder."""
    owned = {};destination = None;created = False
    try:
        source = _database_path(source_file);source_id = _identity(source)
        destination = _path(destination_dir)
        if destination.exists() or not destination.parent.is_dir():
            raise RecoveryError("Choose a new private backup directory under an existing ordinary parent.")
        # Validate before creating any output. Read transaction pins the schema,
        # WAL data and logical inventory to the same committed point in time.
        with closing(_readonly(source)) as db:
            db.execute("BEGIN");inventory = _inventory(db)
            destination.mkdir(mode=0o700);created = True
            snapshot = destination / DB_NAME;owned[snapshot] = _reserve(snapshot)
            with closing(sqlite3.connect(snapshot, timeout=2)) as target:
                _assert_owned(snapshot, owned[snapshot])
                _copy_snapshot(db, target)
                if _inventory(target) != inventory:
                    raise RecoveryError("Snapshot readback did not match the pinned source records.")
            if _identity(source) != source_id:
                raise RecoveryError("Source path changed during backup; no snapshot is accepted.")
            _assert_owned(snapshot, owned[snapshot])
        manifest = dict(format="PRICE_MARKETING_PRIVATE_BACKUP", version=1, created_at_utc=datetime.now(timezone.utc).isoformat(),
            scope="LOCAL_PREVIEW_ONLY", database=dict(filename=DB_NAME, size_bytes=snapshot.stat().st_size, sha256=_hash_file(snapshot)),
            inventory=inventory, truth_boundary=TRUTH)
        metadata = destination / MANIFEST_NAME;owned[metadata] = _reserve(metadata);_write_reserved(metadata, manifest, owned[metadata])
        verify_backup(destination)
        return _report("LOCAL_SNAPSHOT_VERIFIED", database_sha256=manifest["database"]["sha256"], inventory=inventory)
    except BaseException as exc:
        for path, identity in reversed(list(owned.items())):
            _remove_owned(path, identity)
        if created:
            try:destination.rmdir()
            except OSError:pass
        if isinstance(exc, RecoveryError):raise
        if isinstance(exc, (sqlite3.Error, OSError, UnicodeError, ValueError)):
            raise RecoveryError("Backup could not be verified. Check the selected private paths, available space and database lock; existing source data was not replaced.") from None
        raise


def verify_backup(backup_dir):
    """Read only the two fixed files. Hashes are change detection, not authenticity."""
    try:
        directory = _path(backup_dir)
        if not directory.is_dir() or {item.name for item in directory.iterdir()} != {DB_NAME, MANIFEST_NAME}:
            raise RecoveryError("A backup must contain exactly workspace.sqlite3 and manifest.json.")
        manifest = _read_json(directory / MANIFEST_NAME)
        expected = {"format", "version", "created_at_utc", "scope", "database", "inventory", "truth_boundary"}
        if (not isinstance(manifest, dict) or set(manifest) != expected or manifest["format"] != "PRICE_MARKETING_PRIVATE_BACKUP"
                or type(manifest["version"]) is not int or manifest["version"] != 1 or manifest["scope"] != "LOCAL_PREVIEW_ONLY"
                or manifest["truth_boundary"] != TRUTH):
            raise RecoveryError("The selected metadata is not a supported local preview backup.")
        timestamp = manifest["created_at_utc"]
        if not isinstance(timestamp, str) or len(timestamp) > 64:
            raise RecoveryError("Backup metadata needs its bounded UTC creation timestamp.")
        try:
            if datetime.fromisoformat(timestamp).utcoffset() is None or datetime.fromisoformat(timestamp).utcoffset().total_seconds() != 0:
                raise ValueError()
        except ValueError:
            raise RecoveryError("Backup metadata needs a valid UTC creation timestamp.") from None
        record = manifest["database"]
        if not isinstance(record, dict) or set(record) != {"filename", "size_bytes", "sha256"} or record["filename"] != DB_NAME:
            raise RecoveryError("Only the fixed backup database filename is accepted; paths are not followed from metadata.")
        snapshot = _database_path(directory / DB_NAME);_sidecars(snapshot, absent=True)
        if type(record["size_bytes"]) is not int or record["size_bytes"] != snapshot.stat().st_size or record["sha256"] != _hash_file(snapshot):
            raise RecoveryError("Backup checksum/size changed; do not restore this copy.")
        with closing(_readonly(snapshot)) as db:
            db.execute("BEGIN");actual = _inventory(db)
        if _digest(actual) != _digest(manifest["inventory"]):
            raise RecoveryError("Backup logical inventory changed; do not restore this copy.")
        return _report("LOCAL_BACKUP_VERIFIED", database_sha256=record["sha256"], inventory=actual)
    except RecoveryError:raise
    except (sqlite3.Error, OSError, UnicodeError, ValueError, TypeError, RecursionError):
        raise RecoveryError("Backup verification failed. Preserve the copy and inspect its metadata/schema/integrity before recovery.") from None


def restore_workspace(backup_dir, destination_file):
    """Restore to a new file and append a processing hold; never starts the app."""
    owned = {}
    try:
        verified = verify_backup(backup_dir);directory = _path(backup_dir);snapshot = directory / DB_NAME
        destination = _path(destination_file)
        if destination == directory or directory in destination.parents:
            raise RecoveryError("Restore beside the backup, never inside or over its immutable files.")
        if destination.suffix.lower() not in {".db", ".sqlite", ".sqlite3"} or destination.exists() or not destination.parent.is_dir():
            raise RecoveryError("Choose a new SQLite file under an existing private parent. Existing destinations are never replaced.")
        _sidecars(destination, absent=True)
        receipt = _path(str(destination) + ".restore.json")
        if receipt.exists():
            raise RecoveryError("A restore receipt already exists. Choose a new destination.")
        owned[destination] = _reserve(destination);owned[receipt] = _reserve(receipt)
        with closing(_readonly(snapshot)) as source, closing(sqlite3.connect(destination, timeout=2)) as target:
            _assert_owned(destination, owned[destination])
            source.execute("BEGIN");before = _inventory(source)
            if before != verified["inventory"] or _hash_file(snapshot) != verified["database_sha256"]:
                raise RecoveryError("Backup changed during restoration; no restored copy is accepted.")
            _copy_snapshot(source, target)
            if _inventory(target) != before:
                raise RecoveryError("Restored readback did not match the saved records.")
            target.execute("BEGIN IMMEDIATE")
            control = target.execute("SELECT version FROM price_enquiry_processing_control WHERE id=1").fetchone()
            now = datetime.now(timezone.utc).isoformat();version = control[0] + 1
            note = "Restored local copy is paused. Reconcile prior attempts and obtain applicable authority before explicitly changing this hold. No action was restarted."
            target.execute("UPDATE price_enquiry_processing_control SET paused=1,version=?,owner='Workspace restore',note=?,updated_at=? WHERE id=1", (version, note, now))
            target.execute("INSERT INTO price_enquiry_control_events(version,paused,owner,note,created_at) VALUES(?,1,'Workspace restore',?,?)", (version, note, now))
            target.commit();after = _inventory(target)
        untouched_before = [row for row in before["tables"] if row["name"] not in {"price_enquiry_processing_control", "price_enquiry_control_events"}]
        untouched_after = [row for row in after["tables"] if row["name"] not in {"price_enquiry_processing_control", "price_enquiry_control_events"}]
        if untouched_before != untouched_after or not after["processing_paused"]:
            raise RecoveryError("Restored records/hold failed verification; no copy is accepted.")
        _assert_owned(destination, owned[destination])
        result = _report("LOCAL_RESTORED_COPY_HELD", backup_database_sha256=verified["database_sha256"],
            restored_database_sha256=_hash_file(destination), processing_paused=True, hold_version=version,
            preserved_inventory=before, restored_inventory=after)
        _write_reserved(receipt, result, owned[receipt])
        return result
    except BaseException as exc:
        for path, identity in reversed(list(owned.items())):
            _remove_owned(path, identity)
        if isinstance(exc, RecoveryError):raise
        if isinstance(exc, (sqlite3.Error, OSError, UnicodeError, ValueError, TypeError)):
            raise RecoveryError("Restore could not be verified. Existing files were not replaced; inspect locks, paths and free space before explicitly trying a new destination.") from None
        raise
