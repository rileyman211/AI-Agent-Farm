"""Read local one-time setup evidence without changing business or runtime state.

An artifact that exists is evidence of preparation, never of a customer sale,
deployment, accepted contract, payment, or completed business lifecycle gate.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path, PurePosixPath, PureWindowsPath
import stat
from typing import Iterable


MAX_ARTIFACT_BYTES = 2 * 1024 * 1024
MAX_MANIFEST_BYTES = 128 * 1024
MANIFEST_PATH = "business_setup/execution.json"


def _label(value: object, fallback: str = "", limit: int = 2000) -> str:
    return value.strip()[:limit] if isinstance(value, str) and value.strip() else fallback


def _read_bounded(root: Path, relative: object, limit: int) -> tuple[bytes | None, str, bool]:
    """Read only a bounded regular file physically inside business_setup.

    Reject aliases and compare the opened descriptor with the checked file before
    reading bytes. O_NONBLOCK prevents a raced special file from blocking open.
    """
    if (not isinstance(relative, str) or not relative or len(relative) > 600
            or relative != relative.strip() or "\\" in relative):
        return None, "UNSAFE_PATH", False
    path_parts = PurePosixPath(relative).parts
    if (PurePosixPath(relative).is_absolute() or PureWindowsPath(relative).is_absolute()
            or not path_parts or path_parts[0] != "business_setup"
            or len(path_parts) < 2 or any(part in {".", ".."} or part.startswith(".") for part in path_parts)):
        return None, "UNSAFE_PATH", False
    # Normalizing a path must not silently erase traversal or empty components.
    if "/".join(path_parts) != relative:
        return None, "UNSAFE_PATH", False
    root = root.resolve()
    candidate = root.joinpath(*path_parts)
    try:
        current = root
        for part in path_parts:
            current = current / part
            if stat.S_ISLNK(current.lstat().st_mode):
                return None, "UNSAFE_PATH", False
        expected = candidate.lstat()
        if not stat.S_ISREG(expected.st_mode) or expected.st_nlink != 1:
            return None, "UNSAFE_FILE", False
        base = root / "business_setup"
        resolved = candidate.resolve(strict=True)
        if base not in resolved.parents or resolved != candidate:
            return None, "UNSAFE_PATH", False
        if expected.st_size > limit:
            return None, "TOO_LARGE", True
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
        descriptor = os.open(candidate, flags)
        with os.fdopen(descriptor, "rb") as stream:
            observed = os.fstat(stream.fileno())
            if (not stat.S_ISREG(observed.st_mode) or observed.st_nlink != 1
                    or (expected.st_dev, expected.st_ino) != (observed.st_dev, observed.st_ino)):
                return None, "UNSAFE_FILE", False
            if observed.st_size > limit:
                return None, "TOO_LARGE", True
            content = stream.read(limit + 1)
            final = os.fstat(stream.fileno())
            if len(content) > limit:
                return None, "TOO_LARGE", True
            if ((observed.st_size, observed.st_mtime_ns, observed.st_ctime_ns)
                    != (final.st_size, final.st_mtime_ns, final.st_ctime_ns)):
                return None, "CHANGED_DURING_READ", True
            return content, "VERIFIED" if content else "EMPTY_FILE", True
    except FileNotFoundError:
        return None, "MISSING", False
    except (OSError, ValueError, RuntimeError):
        return None, "UNREADABLE", False


def _artifact(root: Path, item: object) -> dict:
    if not isinstance(item, dict):
        item = {}
    relative = item.get("path") if isinstance(item.get("path"), str) else ""
    content, state, exists = _read_bounded(root, relative, MAX_ARTIFACT_BYTES)
    verified = content is not None and bool(content) and state == "VERIFIED"
    return {
        "path": relative[:600],
        "label": _label(item.get("label"), relative[:300] or "Invalid artifact reference", 300),
        "exists": exists,
        "verified": verified,
        "sha256": hashlib.sha256(content).hexdigest() if verified else None,
        "size": len(content) if content is not None else None,
        "state": state,
    }


def load_execution(root: Path, stage_ids: Iterable[str]) -> dict:
    """Return checked file evidence for the supplied canonical stages.

    The manifest is a list of requested outputs, not an authority for completion.
    No caller-supplied hash or completion flag is trusted. This function performs
    no writes, network calls, scheduling, or runtime operations.
    """
    root = Path(root)
    canonical_ids = list(dict.fromkeys(value for value in stage_ids if isinstance(value, str) and value))
    raw, manifest_state, _ = _read_bounded(root, MANIFEST_PATH, MAX_MANIFEST_BYTES)
    manifest = {}
    if raw:
        try:
            parsed = json.loads(raw.decode("utf-8-sig"))
            if (isinstance(parsed, dict) and type(parsed.get("version")) is int and parsed.get("version") == 1
                    and parsed.get("mode") == "ONE_TIME" and parsed.get("scheduled") is False):
                manifest = parsed
            else:
                manifest_state = "INVALID_MANIFEST"
        except (UnicodeError, ValueError):
            manifest_state = "INVALID_MANIFEST"
    rows = manifest.get("stages")
    rows = rows if isinstance(rows, list) else []
    allowed = set(canonical_ids)
    by_stage = {}
    for row in rows[:200]:
        if (not isinstance(row, dict) or not isinstance(row.get("stage_id"), str)
                or row.get("stage_id") not in allowed):
            continue
        stage_id = row["stage_id"]
        if stage_id in by_stage:
            # A duplicate cannot replace a prior output requirement or hide it.
            by_stage[stage_id] = {"stage_id": stage_id, "outputs": [], "remaining": ["Resolve duplicate stage entries in the setup manifest."]}
            continue
        by_stage[stage_id] = row
    work = []
    for stage_id in canonical_ids:
        row = by_stage.get(stage_id, {})
        outputs = row.get("outputs")
        outputs = outputs if isinstance(outputs, list) else []
        artifacts = [_artifact(root, item) for item in outputs[:100]]
        remaining = row.get("remaining")
        remaining = [_label(value) for value in remaining[:50] if _label(value)] if isinstance(remaining, list) else []
        ready = bool(artifacts) and all(item["verified"] for item in artifacts) and len(outputs) <= 100
        status = "DELIVERABLES_READY" if ready else "IN_PROGRESS" if artifacts or row else "NOT_STARTED"
        work.append({
            "stage_id": stage_id, "status": status, "business_gate": "NOT_VERIFIED",
            "artifacts": artifacts, "remaining": remaining,
        })
    unique_files = {item["path"] for row in work for item in row["artifacts"] if item["verified"]}
    checks = []
    raw_checks = manifest.get("verified_checks")
    for check in (raw_checks[:100] if isinstance(raw_checks, list) else []):
        if not isinstance(check, dict):
            continue
        evidence = _artifact(root, {"path": check.get("evidence_path"), "label": check.get("name")})
        checks.append({
            "name": _label(check.get("name"), "Recorded check", 300),
            "reported_result": _label(check.get("result"), "NOT_RECORDED", 100),
            "evidence": evidence,
            "note": "The evidence file was checked; this view does not rerun or independently certify the reported test.",
        })
    return {
        "version": 1, "mode": "ONE_TIME", "scheduled": False,
        "available": bool(manifest), "manifest_state": manifest_state,
        "truth_boundary": "Verified local deliverables show setup work prepared. Customer validation, publication, signed agreements, payment and client outcomes require separate evidence.",
        "stage_work": work, "recorded_checks": checks,
        "summary": {"ready_stages": sum(row["status"] == "DELIVERABLES_READY" for row in work),
                    "total_stages": len(work), "artifact_count": len(unique_files)},
    }
