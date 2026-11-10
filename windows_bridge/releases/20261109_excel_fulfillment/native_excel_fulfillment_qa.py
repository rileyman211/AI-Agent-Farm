"""Independent, read-only verification of one bounded CSV cleanup job."""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import csv
import hashlib
import json
from datetime import datetime
from pathlib import Path
import re
import sys
import zipfile

from native_excel_qa import FIELDS, VerificationError, _check, _normalized, _xlsx_rows, _xlsx_sheet_names


FILES = {"01_original.csv", "02_cleaned_records.csv", "03_needs_human_review.csv",
         "04_change_log.csv", "05_cleaned_workbook.xlsx", "06_QA.json", "README.txt"}
ALL = FILES | {"07_manifest.json", "BUYER_PACKAGE.zip"}
JOB_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}\Z")


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _rows(path: Path) -> list[dict[str, str]]:
    _check(path.stat().st_size <= 3_000_000, "CSV_TOO_LARGE")
    with path.open("r", encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        _check(tuple(reader.fieldnames or ()) == FIELDS, "CSV_HEADER_MISMATCH")
        rows = list(reader)
    _check(len(rows) <= 10_000 and all(None not in r and all(v is not None for v in r.values()) for r in rows),
           "CSV_MALFORMED")
    return rows


def verify(*, output_root: Path, job_id: str) -> dict:
    _check(bool(JOB_RE.fullmatch(job_id)), "INVALID_JOB_ID")
    _check(output_root.is_dir() and not output_root.is_symlink(), "INVALID_OUTPUT_ROOT")
    target = output_root / f"excel-{job_id}"
    _check(target.is_dir() and not target.is_symlink(), "OUTPUT_MISSING")
    _check({p.name for p in target.iterdir()} == ALL, "OUTPUT_FILE_SET")
    for name in ALL:
        p = target / name
        _check(p.is_file() and not p.is_symlink() and p.stat().st_size <= 30_000_000, "UNSAFE_FILE")
    original = _rows(target / "01_original.csv")
    clean = _rows(target / "02_cleaned_records.csv")
    review = _rows(target / "03_needs_human_review.csv")
    _check(bool(original), "EMPTY_INPUT")
    for row in original:
        _check(not any(v.lstrip().startswith(("=", "+", "-", "@")) for v in row.values()), "FORMULA_INPUT")
    counts = Counter(_normalized(r) for r in original)
    duplicates = sum(n - 1 for n in counts.values())
    groups: dict[str, list[tuple[str, ...]]] = defaultdict(list)
    for record in counts:
        groups[record[0]].append(record)
    expected_clean = {record for group in groups.values() if len(group) == 1 for record in group}
    expected_review = {record for group in groups.values() if len(group) > 1 for record in group}
    clean_data = list(map(_normalized, clean))
    review_data = list(map(_normalized, review))
    for record in clean_data + review_data:
        try:
            datetime.strptime(record[5], "%Y-%m-%d")
        except ValueError as exc:
            raise VerificationError("INVALID_DATE") from exc
    _check(len(clean_data) == len(expected_clean) and set(clean_data) == expected_clean, "CLEAN_PARTITION")
    _check(len(review_data) == len(expected_review) and set(review_data) == expected_review, "REVIEW_PARTITION")
    metrics = {"original_rows": len(original), "exact_duplicates": duplicates,
               "review_rows": len(review), "clean_rows": len(clean),
               "unaccounted_rows": len(original) - duplicates - len(review) - len(clean)}
    _check(metrics["unaccounted_rows"] == 0, "ROW_RECONCILIATION")
    book_path = target / "05_cleaned_workbook.xlsx"
    _check(zipfile.is_zipfile(book_path), "XLSX_INVALID")
    with zipfile.ZipFile(book_path) as book:
        _check(book.testzip() is None, "XLSX_CRC")
        _check(_xlsx_sheet_names(book) == ["QA Summary", "Cleaned Records", "Needs Review"], "SHEETS")
        _check(_xlsx_rows(book, 2) == [tuple(r[k] for k in FIELDS) for r in clean], "XLSX_CLEAN")
        _check(_xlsx_rows(book, 3) == [tuple(r[k] for k in FIELDS) for r in review], "XLSX_REVIEW")
    qa = json.loads((target / "06_QA.json").read_text(encoding="utf-8"))
    manifest = json.loads((target / "07_manifest.json").read_text(encoding="utf-8"))
    _check(qa == {"passed": True, "metrics": metrics}, "QA_METRICS")
    _check(manifest.get("job_id") == job_id and manifest.get("metrics") == metrics, "MANIFEST_METRICS")
    _check(set(manifest.get("files", {})) == FILES, "MANIFEST_FILE_SET")
    _check(manifest.get("source_sha256") == _sha((target / "01_original.csv").read_bytes()), "SOURCE_HASH")
    zpath = target / "BUYER_PACKAGE.zip"
    with zipfile.ZipFile(zpath) as package:
        names = package.namelist()
        _check(len(names) == len(set(names)) and set(names) == FILES | {"07_manifest.json"}, "ZIP_MEMBERS")
        _check(sum(i.file_size for i in package.infolist()) <= 30_000_000, "ZIP_TOO_LARGE")
        _check(package.testzip() is None, "ZIP_CRC")
        for name, info in manifest["files"].items():
            raw = (target / name).read_bytes()
            _check(len(raw) == info.get("bytes") and _sha(raw) == info.get("sha256"), "DISK_HASH")
            _check(_sha(package.read(name)) == info["sha256"], "ZIP_HASH")
        _check(package.read("07_manifest.json") == (target / "07_manifest.json").read_bytes(), "ZIP_MANIFEST")
    return {"passed": True, "job_id": job_id, "metrics": metrics,
            "buyer_zip_bytes": zpath.stat().st_size, "buyer_zip_sha256": _sha(zpath.read_bytes())}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output-root", required=True, type=Path)
    parser.add_argument("--job-id", required=True)
    args = parser.parse_args()
    try:
        print(json.dumps(verify(output_root=args.output_root, job_id=args.job_id), sort_keys=True))
    except (OSError, ValueError, KeyError, zipfile.BadZipFile) as exc:
        category = str(exc) if isinstance(exc, VerificationError) else type(exc).__name__
        print(json.dumps({"passed": False, "failure_category": category}))
        sys.exit(2)
