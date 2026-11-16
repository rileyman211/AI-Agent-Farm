"""Rebuild the deterministic Etsy buyer download from version-controlled source files.

This keeps generated binaries out of Git while ensuring CI and fresh clones exercise
exactly the same structural package contract as the local ULTRON marketplace desk.
"""
from __future__ import annotations

import runpy
import shutil
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = ROOT / "digital_product_sample"
LAUNCH = ROOT / "digital_product_launch"
DESIGNS = ("catering_menu", "office_lunch_flyer", "order_sign", "social_post", "social_story")


def build() -> Path:
    target = LAUNCH / "BUYER_DOWNLOAD.zip"
    target.parent.mkdir(parents=True, exist_ok=True)

    # The generator writes SVG/PDF/PNG files beside its script. Local test
    # preparation must never run it over the developer's tracked source assets.
    # A unique directory also avoids deleting or racing another build's staging.
    with tempfile.TemporaryDirectory(prefix=".buyer-build-", dir=LAUNCH) as directory:
        temporary = Path(directory)
        sample = temporary / "sample"
        shutil.copytree(SAMPLE, sample)
        runpy.run_path(str(sample / "generate_kit.py"), run_name="__main__")

        staging = temporary / "buyer"
        (staging / "editable_sources").mkdir(parents=True)
        (staging / "pdf_samples").mkdir(parents=True)

        for name in DESIGNS:
            shutil.copy2(sample / f"{name}.svg", staging / "editable_sources" / f"{name}.svg")
            shutil.copy2(sample / f"{name}.pdf", staging / "pdf_samples" / f"{name}.pdf")

        instructions = (sample / "buyer_instructions.md").read_text(encoding="utf-8")
        license_text = (sample / "license.md").read_text(encoding="utf-8")
        (staging / "buyer_instructions.txt").write_text(instructions, encoding="utf-8")
        (staging / "license.txt").write_text(license_text, encoding="utf-8")

        archive = temporary / target.name
        with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for path in sorted(staging.rglob("*")):
                if path.is_file():
                    # Staging paths are new on every build. ZipFile.write would
                    # record their wall-clock mtimes and vary the buyer bytes.
                    member = zipfile.ZipInfo(path.relative_to(staging).as_posix(),
                                             date_time=(1980, 1, 1, 0, 0, 0))
                    member.compress_type = zipfile.ZIP_DEFLATED
                    member.create_system = 3
                    member.external_attr = 0o100644 << 16
                    zf.writestr(member, path.read_bytes())

        # Staging shares the destination filesystem, so replacement is atomic and
        # a failed generation/package leaves the previous download untouched.
        archive.replace(target)
    return target


if __name__ == "__main__":
    path = build()
    print(path)
