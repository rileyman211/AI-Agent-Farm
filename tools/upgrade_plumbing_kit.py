"""Add a CSV of the existing PDF captions to the original plumbing kit.

The original ZIP and artwork are read only. This is a review candidate, not a
publication tool or a source of new marketing claims.
"""
from __future__ import annotations

import argparse
import csv
from hashlib import sha256
from io import BytesIO, StringIO
import json
from pathlib import Path, PurePosixPath
import re
import zipfile

from PIL import Image
from pypdf import PdfReader


PDF_NAME = "CAPTION_LIBRARY_AND_EDITING_GUIDE.pdf"


def _sha(data: bytes) -> str:
    return sha256(data).hexdigest()


def _captions(raw_pdf: bytes) -> bytes:
    pages = PdfReader(BytesIO(raw_pdf)).pages
    if len(pages) != 4:
        raise ValueError("Expected four-page original guide")
    content = "\n".join(page.extract_text() for page in pages[1:3])
    blocks = re.findall(r"(?ms)^(\d{2})\n([^\n]+)\n(.*?)(?=^\d{2}\n|^Replace |\Z)", content)
    if [number for number, _, _ in blocks] != [f"{i:02d}" for i in range(1, 13)]:
        raise ValueError("Caption sequence incomplete")
    stream = StringIO(newline="")
    writer = csv.writer(stream, lineterminator="\n")
    writer.writerow(("template", "topic", "caption_draft"))
    for number, topic, caption in blocks:
        cleaned = re.sub(r"\s+", " ", caption.strip()).replace("�", "—")
        if "[BUSINESS NAME]" not in cleaned or "[SERVICE AREA]" not in cleaned:
            raise ValueError("Original caption placeholders missing")
        writer.writerow((number, topic, cleaned))
    return stream.getvalue().encode("utf-8")


def build(*, original_zip: Path, output_dir: Path) -> dict:
    if not original_zip.is_file() or original_zip.is_symlink() or original_zip.stat().st_size > 20_000_000:
        raise ValueError("Invalid original ZIP")
    if not output_dir.is_dir() or output_dir.is_symlink():
        raise ValueError("Invalid output directory")
    target = output_dir / "Plumbing_BUYER_DOWNLOAD_REVISED.zip"
    qa_path = output_dir / "Plumbing_Kit_QA.json"
    if target.exists() or qa_path.exists():
        raise FileExistsError("Review package already exists; no overwrite")
    with zipfile.ZipFile(original_zip) as source:
        names = source.namelist()
        if len(names) != len(set(names)) or source.testzip() is not None:
            raise ValueError("Original ZIP corrupt or duplicated")
        if len(names) != 49 or PDF_NAME not in names:
            raise ValueError("Original member set changed")
        svg_names = [n for n in names if n.startswith("EDITABLE_SVG/") and n.endswith(".svg")]
        png_names = [n for n in names if n.startswith("PREVIEW_PNG/") and n.endswith(".png")]
        if len(svg_names) != 24 or len(png_names) != 24:
            raise ValueError("Original design count mismatch")
        for name in names:
            path = PurePosixPath(name)
            if path.is_absolute() or ".." in path.parts or "\\" in name or source.getinfo(name).file_size > 3_000_000:
                raise ValueError("Unsafe original ZIP member")
        for name in png_names:
            expected = (1080, 1920) if name.endswith("_story.png") else (1080, 1080)
            with Image.open(BytesIO(source.read(name))) as image:
                if image.size != expected or image.format != "PNG":
                    raise ValueError("Preview dimension mismatch")
        for name in svg_names:
            expected = 'width="1080" height="1920"' if name.endswith("_story.svg") else 'width="1080" height="1080"'
            if expected.encode("ascii") not in source.read(name):
                raise ValueError("Editable SVG dimension mismatch")
        captions = _captions(source.read(PDF_NAME))
        members = {name: source.read(name) for name in names}
    with zipfile.ZipFile(target, "x", compression=zipfile.ZIP_DEFLATED) as revised:
        for name in sorted(members):
            revised.writestr(name, members[name])
        revised.writestr("CAPTIONS.csv", captions)
    with zipfile.ZipFile(target) as check:
        if check.testzip() is not None or len(check.namelist()) != 50:
            raise ValueError("Revised ZIP failed integrity check")
        if any(check.read(name) != data for name, data in members.items()):
            raise ValueError("Original artwork or guide changed")
    result = {"passed": True, "source_zip_sha256": _sha(original_zip.read_bytes()),
              "revised_zip_sha256": _sha(target.read_bytes()), "revised_zip_bytes": target.stat().st_size,
              "original_members_preserved": len(members), "captions_csv_rows": 12,
              "svg_designs": 24, "png_previews": 24,
              "source_guide_sha256": _sha(members[PDF_NAME]), "publication_approved": False}
    qa_path.write_text(json.dumps(result, indent=2), encoding="utf-8")
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--original-zip", required=True, type=Path)
    parser.add_argument("--output-dir", required=True, type=Path)
    args = parser.parse_args()
    print(json.dumps(build(original_zip=args.original_zip, output_dir=args.output_dir), sort_keys=True))
