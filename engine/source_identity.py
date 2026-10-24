"""Version the source/configuration a runtime must load before recovery work."""
from __future__ import annotations

import hashlib
from pathlib import Path


CONFIG_SOURCES = (
    "config/agents.json",
    "config/workflow_packs.json",
    "config/buyer_scout.json",
    "config/active_cash_offers.json",
    "config/swarm.json",
)


def source_fingerprint(root: Path, *, code_only: bool = False) -> str:
    """Hash recovery-affecting files, excluding mutable operator/runtime state.

    Unreadable source raises instead of silently treating partial bytes as an
    executable version. Missing/added/deleted files change the manifest hash.
    """
    root = Path(root).resolve()
    candidates = list((root / "engine").glob("*.py"))
    runtime = root / "runtime.py"
    if runtime.is_file():
        candidates.append(runtime)
    if not code_only:
        # The early code-only fingerprint must precede imports of execution
        # modules, otherwise changed bytes could certify an already cached module.
        from .policy_context import POLICY_SOURCES
        candidates.extend((root / "config" / "workflows").glob("*.json"))
        candidates.extend(root / rel for rel in (*CONFIG_SOURCES, *sorted(POLICY_SOURCES))
                          if (root / rel).is_file())

    digest = hashlib.sha256()
    for path in sorted({p.resolve() for p in candidates}, key=lambda p: str(p).lower()):
        relative = path.relative_to(root).as_posix()
        data = path.read_bytes()
        digest.update(relative.encode("utf-8"))
        digest.update(b"\0")
        digest.update(hashlib.sha256(data).digest())
        digest.update(b"\0")
    return digest.hexdigest()[:24]


def require_source_identity(root: Path, expected: str, *, code_only: bool = False) -> None:
    """Fail startup before workers run if files changed while imports/caches loaded."""
    if not expected or source_fingerprint(root, code_only=code_only) != expected:
        raise RuntimeError("ULTRON source/config changed during startup; restart with a stable source tree")
