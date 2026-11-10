"""Read-only independent acceptance of ULTRON's fixed synthetic Excel pilot.

This is an audited QA component, NOT a general-purpose remote command runner.
A trusted caller chooses the local output root and existing numeric issue ID.
It does not create, replace, repair or regenerate the workbook or buyer archive.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from decimal import Decimal, InvalidOperation
from pathlib import Path
import argparse
import csv
import hashlib
import json
import re
import sys
import zipfile
from xml.etree import ElementTree as ET

EXPECTED = {
    "original_rows": 168,
    "exact_duplicates": 10,
    "review_rows": 16,
    "clean_rows": 142,
    "unaccounted_rows": 0,
}
FIELDS = ("id", "customer_email", "phone", "service", "amount", "date", "notes")
FILES_IN_MANIFEST = {
    "01_original_messy.csv", "02_cleaned_records.csv", "03_needs_human_review.csv",
    "04_change_log.csv", "05_cleaned_workbook.xlsx", "06_independent_QA.json", "README.txt",
}
ALL_FILES = FILES_IN_MANIFEST | {"07_manifest.json", "BUYER_SAMPLE.zip"}
NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
SHEET_TAG = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"


class VerificationError(ValueError):
    """Safe, bounded failure without exposing customer data or arbitrary contents."""


def _check(cond: bool, category: str) -> None:
    if not cond:
        raise VerificationError(category)


def _hash(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _read_csv(path: Path, limit: int) -> list[dict[str, str]]:
    _check(path.stat().st_size <= 3_000_000, "CSV_TOO_LARGE")
    with path.open(encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        _check(tuple(reader.fieldnames or ()) == FIELDS, "CSV_HEADER_MISMATCH")
        rows = []
        for item in reader:
            _check(len(rows) < limit and None not in item and all(v is not None for v in item.values()), "CSV_MALFORMED")
            rows.append(item)
    return rows


def _normalized(row: dict[str, str]) -> tuple[str, ...]:
    d = {k: row[k].strip() for k in FIELDS}
    _check(bool(re.fullmatch(r"\d{6}", d["id"])), "ID_NOT_SIX_DIGITS")
    d["customer_email"] = d["customer_email"].lower()
    try:
        amount = Decimal(d["amount"].lstrip("$").replace(",", ""))
        _check(amount.is_finite() and amount >= 0, "INVALID_AMOUNT")
        d["amount"] = f"{amount.quantize(Decimal('0.01')):.2f}"
    except (InvalidOperation, ValueError) as exc:
        raise VerificationError("INVALID_AMOUNT") from exc
    d["date"] = d["date"].replace("/", "-")
    _check(bool(re.fullmatch(r"\d{4}-\d{2}-\d{2}", d["date"])), "INVALID_DATE_FORMAT")
    return tuple(d[k] for k in FIELDS)


def _xlsx_sheet_names(book: zipfile.ZipFile) -> list[str]:
    # Names are the exact source of truth; a workbook with renamed/missing sheets is rejected.
    root = ET.fromstring(book.read("xl/workbook.xml"))
    sheets = root.find("m:sheets", NS)
    _check(sheets is not None, "WORKBOOK_NO_SHEETS")
    return [item.attrib.get("name", "") for item in sheets]


def _xlsx_rows(book: zipfile.ZipFile, index: int) -> list[tuple[str, ...]]:
    # The verified producer writes inline strings for all source fields.  Reject any
    # alternative cell type rather than accidentally interpreting a numeric ID.
    root = ET.fromstring(book.read(f"xl/worksheets/sheet{index}.xml"))
    data = root.find("m:sheetData", NS)
    _check(data is not None, "WORKBOOK_NO_ROWS")
    rows: list[tuple[str, ...]] = []
    for row in data.findall("m:row", NS):
        mapped = {}
        for cell in row.findall("m:c", NS):
            ref = cell.attrib.get("r", "")
            col = re.match(r"[A-Z]+", ref)
            if col is None or col.group() not in "ABCDEFG" or len(col.group()) != 1:
                continue
            _check(cell.attrib.get("t") == "inlineStr", "CELL_NOT_TEXT")
            text = cell.find("m:is/m:t", NS)
            mapped[col.group()] = "" if text is None else text.text or ""
        rows.append(tuple(mapped.get(col, "") for col in "ABCDEFG"))
    _check(rows and rows[0] == FIELDS, "WORKBOOK_HEADER_MISMATCH")
    return rows[1:]


def verify(output_root: Path, issue_number: int) -> dict:
    _check(type(issue_number) is int and 0 < issue_number < 10_000_000, "INVALID_ISSUE")
    output_root = Path(output_root)
    _check(output_root.is_dir() and not output_root.is_symlink(), "INVALID_OUTPUT_ROOT")
    target = output_root / f"issue-{issue_number}-excel-demo"
    _check(target.is_dir() and not target.is_symlink(), "OUTPUT_FOLDER_MISSING")
    _check({p.name for p in target.iterdir()} == ALL_FILES, "OUTPUT_FILE_SET_MISMATCH")
    for name in ALL_FILES:
        p = target / name
        _check(p.is_file() and not p.is_symlink(), "UNSAFE_OUTPUT_FILE")
        _check(p.stat().st_size <= 30_000_000, "OUTPUT_TOO_LARGE")

    original = _read_csv(target / "01_original_messy.csv", 168)
    clean = _read_csv(target / "02_cleaned_records.csv", 142)
    review = _read_csv(target / "03_needs_human_review.csv", 16)
    counts = Counter(_normalized(r) for r in original)
    duplicates = sum(v - 1 for v in counts.values())
    grouped: dict[str, list[tuple[str, ...]]] = defaultdict(list)
    for record in counts:
        grouped[record[0]].append(record)
    expect_clean = {record for group in grouped.values() if len(group) == 1 for record in group}
    expect_review = {record for group in grouped.values() if len(group) > 1 for record in group}
    _check((len(original), duplicates, len(review), len(clean)) == (168, 10, 16, 142), "RECONCILIATION_COUNTS")
    _check(len([g for g in grouped.values() if len(g) > 1]) == 8, "CONFLICT_GROUPS")
    _check(set(map(_normalized, clean)) == expect_clean and len(expect_clean) == 142, "CLEAN_PARTITION_MISMATCH")
    _check(set(map(_normalized, review)) == expect_review and len(expect_review) == 16, "REVIEW_PARTITION_MISMATCH")
    _check(all(row[0].startswith("0") for row in expect_clean | expect_review), "LEADING_ZERO_ID")

    book_path = target / "05_cleaned_workbook.xlsx"
    _check(zipfile.is_zipfile(book_path), "XLSX_INVALID_ARCHIVE")
    with zipfile.ZipFile(book_path) as book:
        _check(book.testzip() is None, "XLSX_CRC")
        _check(_xlsx_sheet_names(book) == ["QA Summary", "Cleaned Records", "Needs Review"], "WORKBOOK_SHEETS")
        _check(_xlsx_rows(book, 2) == [tuple(row[k] for k in FIELDS) for row in clean], "WORKBOOK_CLEAN_MISMATCH")
        _check(_xlsx_rows(book, 3) == [tuple(row[k] for k in FIELDS) for row in review], "WORKBOOK_REVIEW_MISMATCH")

    # The producer's own QA is not sufficient; this verifier independently
    # recomputes all counts and file hashes from the physical files.
    qa = json.loads((target / "06_independent_QA.json").read_text(encoding="utf-8"))
    manifest = json.loads((target / "07_manifest.json").read_text(encoding="utf-8"))
    _check(qa.get("passed") is True and qa.get("metrics") == EXPECTED, "QA_REPORT_MISMATCH")
    _check(manifest.get("issue") == issue_number and manifest.get("qa") == EXPECTED, "MANIFEST_METRICS")
    _check(set(manifest.get("files", {})) == FILES_IN_MANIFEST, "MANIFEST_FILE_SET")
    zpath = target / "BUYER_SAMPLE.zip"
    with zipfile.ZipFile(zpath) as z:
        _check(z.testzip() is None, "BUYER_ZIP_CRC")
        names = z.namelist()
        _check(len(names) == len(set(names)) and set(names) == FILES_IN_MANIFEST | {"07_manifest.json"}, "BUYER_ZIP_MEMBERS")
        for name, info in manifest["files"].items():
            raw = (target / name).read_bytes()
            _check(len(raw) == info.get("bytes") and _hash(raw) == info.get("sha256"), "DISK_HASH_MISMATCH")
            _check(_hash(z.read(name)) == info["sha256"], "BUYER_ZIP_HASH_MISMATCH")
        _check(z.read("07_manifest.json") == (target / "07_manifest.json").read_bytes(), "ARCHIVE_MANIFEST_MISMATCH")
    return {"passed": True, "issue": issue_number, "counts": EXPECTED,
            "buyer_zip_bytes": zpath.stat().st_size, "buyer_zip_sha256": _hash(zpath.read_bytes()),
            "workbook_sheets": ["QA Summary", "Cleaned Records", "Needs Review"],
            "verification_method": "read-only independent native XLSX XML/CSV/ZIP and SHA256"}


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--output-root", type=Path, required=True)
    p.add_argument("--issue", type=int, required=True)
    args = p.parse_args()
    try:
        result = verify(args.output_root, args.issue)
    except (VerificationError, OSError, KeyError, ValueError, zipfile.BadZipFile, ET.ParseError) as exc:
        # Never print untrusted file contents, local user data or full tracebacks.
        category = str(exc) if isinstance(exc, VerificationError) else type(exc).__name__
        print(json.dumps({"passed": False, "failure_category": category}))
        return 2
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())