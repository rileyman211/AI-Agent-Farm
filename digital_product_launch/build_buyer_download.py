"""Rebuild the deterministic Etsy buyer download from version-controlled source files.

This keeps generated binaries out of Git while ensuring CI and fresh clones exercise
exactly the same structural package contract as the local ULTRON marketplace desk.
"""
from __future__ import annotations

import runpy
import shutil
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = ROOT / "digital_product_sample"
LAUNCH = ROOT / "digital_product_launch"
DESIGNS = ("catering_menu", "office_lunch_flyer", "order_sign", "social_post", "social_story")


def build() -> Path:
    runpy.run_path(str(SAMPLE / "generate_kit.py"), run_name="__main__")
    target = LAUNCH / "BUYER_DOWNLOAD.zip"
    target.parent.mkdir(parents=True, exist_ok=True)

    instructions = (SAMPLE / "buyer_instructions.md").read_text(encoding="utf-8")
    license_text = (SAMPLE / "license.md").read_text(encoding="utf-8")

    staging = LAUNCH / ".buyer_build"
    if staging.exists():
        shutil.rmtree(staging)
    (staging / "editable_sources").mkdir(parents=True)
    (staging / "pdf_samples").mkdir(parents=True)

    for name in DESIGNS:
        shutil.copy2(SAMPLE / f"{name}.svg", staging / "editable_sources" / f"{name}.svg")
        shutil.copy2(SAMPLE / f"{name}.pdf", staging / "pdf_samples" / f"{name}.pdf")

    (staging / "buyer_instructions.txt").write_text(instructions, encoding="utf-8")
    (staging / "license.txt").write_text(license_text, encoding="utf-8")

    with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for path in sorted(staging.rglob("*")):
            if path.is_file():
                zf.write(path, path.relative_to(staging).as_posix())

    shutil.rmtree(staging)
    return target


if __name__ == "__main__":
    path = build()
    print(path)
