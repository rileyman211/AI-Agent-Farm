"""Bounded local CSV cleanup job. The caller supplies a reviewed local intake file.

This CLI is not a GitHub issue executor. A future bridge route must bind paths in
trusted configuration rather than accept them from an issue body.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import tempfile
import zipfile

from openpyxl import load_workbook

from native_excel_pilot import HEADERS, _workbook, _write_csv, clean


MAX_INPUT_BYTES = 3_000_000
MAX_ROWS = 10_000
JOB_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}\Z")
CHANGE_HEADERS = ("source_row", "id", "field", "before", "after")


def _hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _read_input(path: Path) -> list[dict[str, str]]:
    if not path.is_file() or path.is_symlink() or path.stat().st_size > MAX_INPUT_BYTES:
        raise ValueError("Invalid input file")
    with path.open("r", encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        if tuple(reader.fieldnames or ()) != HEADERS:
            raise ValueError("Input schema mismatch")
        rows: list[dict[str, str]] = []
        for row in reader:
            if len(rows) >= MAX_ROWS or None in row or any(v is None for v in row.values()):
                raise ValueError("Malformed or oversized CSV")
            # Force all workbook cells to remain harmless text. The current
            # fixed-schema service rejects formula-like input rather than
            # making a promise about every spreadsheet consumer.
            if any(v.lstrip().startswith(("=", "+", "-", "@")) for v in row.values()):
                raise ValueError("Formula-like input not accepted")
            rows.append(row)
    if not rows:
        raise ValueError("Empty input")
    return rows


def build(*, input_csv: Path, output_root: Path, job_id: str) -> dict:
    if not JOB_RE.fullmatch(job_id):
        raise ValueError("Invalid job ID")
    output_root = Path(output_root)
    if not output_root.is_dir() or output_root.is_symlink():
        raise ValueError("Invalid output directory")
    target = output_root / f"excel-{job_id}"
    if target.exists():
        raise FileExistsError("Job already exists; no replay")
    rows = _read_input(Path(input_csv))
    # clean() rejects invalid dates, amounts and IDs before any output is made.
    accepted, review, changes, duplicates = clean(rows)
    metrics = {"original_rows": len(rows), "exact_duplicates": duplicates,
               "review_rows": len(review), "clean_rows": len(accepted),
               "unaccounted_rows": len(rows) - duplicates - len(review) - len(accepted)}
    if metrics["unaccounted_rows"] != 0:
        raise AssertionError("Row reconciliation failed")
    stage = Path(tempfile.mkdtemp(prefix=f".excel-{job_id}-", dir=output_root))
    try:
        shutil.copyfile(input_csv, stage / "01_original.csv")
        if _read_input(stage / "01_original.csv") != rows:
            raise ValueError("Input changed during intake")
        _write_csv(stage / "02_cleaned_records.csv", accepted)
        _write_csv(stage / "03_needs_human_review.csv", review)
        _write_csv(stage / "04_change_log.csv", changes, CHANGE_HEADERS)
        workbook_path = stage / "05_cleaned_workbook.xlsx"
        _workbook(workbook_path, accepted, review, metrics)
        book = load_workbook(workbook_path, read_only=True, data_only=True)
        try:
            if book.sheetnames != ["QA Summary", "Cleaned Records", "Needs Review"]:
                raise AssertionError("Workbook sheets mismatch")
            for sheet, expected in (("Cleaned Records", accepted), ("Needs Review", review)):
                actual = list(book[sheet].iter_rows(min_row=2, values_only=True))
                if actual != [tuple(r[h] for h in HEADERS) for r in expected]:
                    raise AssertionError("Workbook data mismatch")
        finally:
            book.close()
        (stage / "06_QA.json").write_text(json.dumps({"passed": True, "metrics": metrics}, indent=2), encoding="utf-8")
        (stage / "README.txt").write_text(
            "CSV cleanup job. Review 03_needs_human_review.csv before using conflicting IDs.\n"
            "All source records are accounted for; exact duplicate records are listed by count in 06_QA.json.\n",
            encoding="utf-8")
        files = sorted(p for p in stage.iterdir() if p.is_file())
        manifest = {"job_id": job_id, "source_sha256": _hash(stage / "01_original.csv"),
                    "metrics": metrics,
                    "files": {p.name: {"bytes": p.stat().st_size, "sha256": _hash(p)} for p in files}}
        (stage / "07_manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        archive = stage / "BUYER_PACKAGE.zip"
        with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as out:
            for file in sorted(p for p in stage.iterdir() if p.is_file() and p != archive):
                out.write(file, file.name)
        with zipfile.ZipFile(archive) as check:
            if check.testzip() is not None:
                raise AssertionError("Buyer package CRC failed")
        os.replace(stage, target)
        return {"job_id": job_id, "exit_code": 0, "metrics": metrics,
                "buyer_zip_sha256": _hash(target / "BUYER_PACKAGE.zip"),
                "buyer_zip_bytes": (target / "BUYER_PACKAGE.zip").stat().st_size,
                "output": str(target)}
    except Exception:
        shutil.rmtree(stage, ignore_errors=True)
        raise


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--input-csv", required=True, type=Path)
    parser.add_argument("--output-root", required=True, type=Path)
    parser.add_argument("--job-id", required=True)
    args = parser.parse_args()
    print(json.dumps(build(input_csv=args.input_csv, output_root=args.output_root, job_id=args.job_id), sort_keys=True))
