"""Named public website sources shared by the local package builders."""
from pathlib import Path

PUBLIC_ASSETS = ("index.html", "websites.html", "ai-workflows.html", "privacy.html", "styles.css", "app.js")


def source_file(root: Path, relative: str) -> Path:
    path = root / relative
    if path.is_symlink() or not path.is_file() or path.stat().st_nlink != 1 or path.resolve() != path:
        raise RuntimeError('A required package source is missing or is an alias: ' + relative)
    return path
