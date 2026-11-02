"""Deterministic *quote-presence* preflight for WATCHDOG findings.

A quote is grounded only if its exact bytes, decoded as UTF-8, occur in the
specified current source. This is a narrow attribution check, NOT semantic QA:
it does not establish whether the criticism, inference, or cited fact is true.
Do not use a passing result alone to authorize QA PASS or SHIPPING.

Inputs must be host-owned, complete current file text and SHA256 digests. Model
supplied snippets, truncated previews, or claimed hashes are not trusted input.
"""
from __future__ import annotations

import hashlib
import re
from collections.abc import Mapping, Sequence
from pathlib import PurePosixPath

MAX_FINDINGS = 40
MAX_QUOTE_CHARS = 600
MAX_SOURCE_CHARS = 120_000
_ALLOWED_PREFIXES = ("input/", "intelligence/", "plans/", "output/")
_SHA256 = re.compile(r"[a-f0-9]{64}\Z")


def _safe_path(value: object) -> bool:
    if not isinstance(value, str) or not value.startswith(_ALLOWED_PREFIXES):
        return False
    if len(value) > 240 or any(ord(c) < 32 or c in '\\:<>"|?*' for c in value):
        return False
    path = PurePosixPath(value)
    return str(path) == value and '..' not in path.parts and len(path.parts) > 1


def verify_quote_attribution(sources: object, findings: object) -> dict:
    """Return a bounded, fail-closed attribution report for structured findings.

    sources: {relative_path: {"text": complete_text, "sha256": host_sha256}}
    findings: [{"path": relative_path, "quote": exact_source_excerpt,
                "sha256": host_sha256}, ...]

    All findings are checked against their *own* declared file, never against a
    combined context blob. Source text must match its host SHA256. Any malformed
    item fails the entire batch. This routine performs no filesystem I/O.
    """
    errors = []
    if not isinstance(sources, Mapping):
        return {"ok": False, "verified": 0, "checked": 0,
                "errors": ["sources must be a host-owned path mapping"]}
    if (not isinstance(findings, (list, tuple)) or not 1 <= len(findings) <= MAX_FINDINGS):
        return {"ok": False, "verified": 0, "checked": 0,
                "errors": [f"findings must contain 1..{MAX_FINDINGS} structured entries"]}

    verified = 0
    for index, finding in enumerate(findings):
        prefix = f"finding[{index}]"
        if not isinstance(finding, Mapping):
            errors.append(f"{prefix}: expected object")
            continue
        path = finding.get("path")
        quote = finding.get("quote")
        expected_hash = finding.get("sha256")
        if not _safe_path(path):
            errors.append(f"{prefix}: unsafe or invalid source path")
            continue
        if (not isinstance(quote, str) or not 12 <= len(quote) <= MAX_QUOTE_CHARS
                or not quote.strip() or '\x00' in quote):
            errors.append(f"{prefix}: quote must be 12..{MAX_QUOTE_CHARS} nonblank characters")
            continue
        if not isinstance(expected_hash, str) or not _SHA256.fullmatch(expected_hash):
            errors.append(f"{prefix}: missing or malformed source SHA256")
            continue
        source = sources.get(path)
        if not isinstance(source, Mapping):
            errors.append(f"{prefix}: declared source file was not supplied")
            continue
        text = source.get("text")
        host_hash = source.get("sha256")
        if (not isinstance(text, str) or not 0 < len(text) <= MAX_SOURCE_CHARS
                or '\x00' in text or not isinstance(host_hash, str)
                or not _SHA256.fullmatch(host_hash)):
            errors.append(f"{prefix}: source text is missing, incomplete, or invalid")
            continue
        if hashlib.sha256(text.encode("utf-8")).hexdigest() != host_hash:
            errors.append(f"{prefix}: source bytes do not match host SHA256")
            continue
        if expected_hash != host_hash:
            errors.append(f"{prefix}: finding cites a different source revision")
            continue
        if quote not in text:
            errors.append(f"{prefix}: quote absent from its declared source file")
            continue
        verified += 1
    return {"ok": not errors and verified == len(findings),
            "verified": verified, "checked": len(findings), "errors": errors[:MAX_FINDINGS]}
