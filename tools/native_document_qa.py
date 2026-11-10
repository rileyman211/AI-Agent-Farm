"""Read-only QA for a local service quote package."""
from __future__ import annotations

import argparse
from decimal import Decimal
import hashlib
import json
from pathlib import Path
import re
import sys
import zipfile

from docx import Document
from pypdf import PdfReader


FILES = {"01_source.json", "02_service_quote.docx", "03_service_quote.pdf", "04_calculations.json"}
ALL = FILES | {"05_manifest.json", "BUYER_PACKAGE.zip"}
JOB_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}\Z")


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def verify(*, output_root: Path, job_id: str) -> dict:
    if not JOB_RE.fullmatch(job_id) or not output_root.is_dir() or output_root.is_symlink():
        raise ValueError("Invalid job")
    target = output_root / f"document-{job_id}"
    if not target.is_dir() or target.is_symlink() or {p.name for p in target.iterdir()} != ALL:
        raise ValueError("Output file set mismatch")
    for name in ALL:
        p = target / name
        if not p.is_file() or p.is_symlink() or p.stat().st_size > 30_000_000:
            raise ValueError("Unsafe output file")
    source = json.loads((target / "01_source.json").read_text(encoding="utf-8"))
    values = [(Decimal(str(item["unit_price"])), item["quantity"]) for item in source["items"]]
    if not values or any(type(qty) is not int or qty <= 0 or unit < 0 for unit, qty in values):
        raise ValueError("Invalid source amounts")
    subtotal = sum((unit * qty for unit, qty in values), Decimal(0))
    tax = (subtotal * Decimal(str(source["tax_rate"]))).quantize(Decimal("0.01"))
    total = subtotal + tax
    expected = {"subtotal": str(subtotal), "tax": str(tax), "total": str(total),
                "line_count": len(values)}
    if json.loads((target / "04_calculations.json").read_text(encoding="utf-8")) != expected:
        raise ValueError("Calculation mismatch")
    money = f"${total:,.2f}"
    doc = Document(target / "02_service_quote.docx")
    doc_text = "\n".join([p.text for p in doc.paragraphs] +
                         [cell.text for table in doc.tables for row in table.rows for cell in row.cells])
    pdf = PdfReader(target / "03_service_quote.pdf")
    if len(pdf.pages) != 1:
        raise ValueError("PDF page count mismatch")
    pdf_text = re.sub(r"\s+", " ", pdf.pages[0].extract_text())
    for value in (source["provider"], source["recipient"], source["quote_id"],
                  source["scope"], source["note"], money):
        if value not in doc_text or re.sub(r"\s+", " ", value) not in pdf_text:
            raise ValueError("Document content incomplete")
    for item in source["items"]:
        if item["description"] not in doc_text or item["description"] not in pdf_text:
            raise ValueError("Line item missing")
    manifest = json.loads((target / "05_manifest.json").read_text(encoding="utf-8"))
    if manifest.get("job_id") != job_id or set(manifest.get("files", {})) != FILES:
        raise ValueError("Manifest mismatch")
    archive = target / "BUYER_PACKAGE.zip"
    with zipfile.ZipFile(archive) as package:
        names = package.namelist()
        if len(names) != len(set(names)) or set(names) != FILES | {"05_manifest.json"}:
            raise ValueError("Archive members mismatch")
        if sum(item.file_size for item in package.infolist()) > 30_000_000 or package.testzip() is not None:
            raise ValueError("Archive integrity failure")
        for name, info in manifest["files"].items():
            raw = (target / name).read_bytes()
            if len(raw) != info.get("bytes") or _sha(raw) != info.get("sha256") or _sha(package.read(name)) != info.get("sha256"):
                raise ValueError("Artifact hash mismatch")
        if package.read("05_manifest.json") != (target / "05_manifest.json").read_bytes():
            raise ValueError("Archive manifest mismatch")
    return {"passed": True, "job_id": job_id, "total": str(total), "pages": 1,
            "archive_bytes": archive.stat().st_size, "archive_sha256": _sha(archive.read_bytes())}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output-root", required=True, type=Path)
    parser.add_argument("--job-id", required=True)
    args = parser.parse_args()
    try:
        print(json.dumps(verify(output_root=args.output_root, job_id=args.job_id), sort_keys=True))
    except Exception as exc:
        print(json.dumps({"passed": False, "failure_category": type(exc).__name__}))
        sys.exit(2)
