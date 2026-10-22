"""Static filesystem boundaries for host-managed mission files.

Configured bases are resolved once by callers. Descendant aliases are refused;
this is not an OS sandbox against an arbitrary concurrent filesystem editor.
"""
from __future__ import annotations

import stat
from pathlib import Path, PurePath


def checked_path(base: Path, relative: str | PurePath) -> Path:
    base = Path(base).absolute()
    raw = relative.as_posix() if isinstance(relative, PurePath) else str(relative)
    rel = Path(raw)
    if rel.is_absolute() or '..' in rel.parts or '\\' in raw or ':' in raw:
        raise RuntimeError('unsafe managed file path')
    if base.is_symlink() or base.resolve() != base:
        raise RuntimeError('managed file base became an alias')
    path = base
    for node in [base, *(base.joinpath(*rel.parts[:i]) for i in range(1, len(rel.parts) + 1))]:
        path = node
        try:
            info = node.lstat()
        except FileNotFoundError:
            continue
        if stat.S_ISLNK(info.st_mode) or getattr(info, 'st_file_attributes', 0) & 0x400:
            raise RuntimeError('symlink or reparse point in managed file path: ' + str(node))
        if not (stat.S_ISDIR(info.st_mode) or stat.S_ISREG(info.st_mode)):
            raise RuntimeError('nonregular managed file: ' + str(node))
        if stat.S_ISREG(info.st_mode) and info.st_nlink > 1:
            raise RuntimeError('hardlink in managed file path: ' + str(node))
    return path


def regular_tree(base: Path, relative: str | Path) -> list[Path]:
    tree = checked_path(base, relative)
    if not tree.exists():
        return []
    if not tree.is_dir():
        raise RuntimeError('managed file tree must be a directory: ' + str(tree))
    files = []
    for path in sorted(tree.rglob('*')):
        checked_path(base, path.relative_to(base))
        if path.is_file():
            files.append(path)
    return files
