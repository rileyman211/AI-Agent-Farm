"""Deterministic local quote package in DOCX and PDF from reviewed JSON input."""
from __future__ import annotations

import argparse
from decimal import Decimal, InvalidOperation
import hashlib
from html import escape
import json
import os
from pathlib import Path
import re
import shutil
import tempfile
import zipfile

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.shared import Inches, Pt, RGBColor
from docx.oxml.ns import qn
from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle


JOB_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}\Z")
MONEY = Decimal("0.01")


def _money(value: str) -> Decimal:
    try:
        amount = Decimal(value)
    except (InvalidOperation, TypeError) as exc:
        raise ValueError("Invalid money value") from exc
    if not amount.is_finite() or amount < 0 or amount.quantize(MONEY) != amount:
        raise ValueError("Invalid money value")
    return amount


def _text(value: object, limit: int) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > limit or any(ord(c) < 32 for c in value):
        raise ValueError("Invalid text field")
    return value.strip()


def _source(path: Path) -> dict:
    if not path.is_file() or path.is_symlink() or path.stat().st_size > 20_000:
        raise ValueError("Invalid source file")
    data = json.loads(path.read_text(encoding="utf-8"))
    if set(data) != {"provider", "recipient", "quote_id", "date", "scope", "items", "tax_rate", "note"}:
        raise ValueError("Source schema mismatch")
    for name in ("provider", "recipient", "quote_id", "date", "scope", "note"):
        data[name] = _text(data[name], 160 if name in ("scope", "note") else 80)
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", data["date"]):
        raise ValueError("Invalid date")
    from datetime import date
    date.fromisoformat(data["date"])
    if not isinstance(data["items"], list) or not (1 <= len(data["items"]) <= 8):
        raise ValueError("Invalid line items")
    lines = []
    for item in data["items"]:
        if not isinstance(item, dict) or set(item) != {"description", "quantity", "unit_price"}:
            raise ValueError("Invalid line item")
        description = _text(item["description"], 100)
        quantity = item["quantity"]
        if type(quantity) is not int or not (1 <= quantity <= 1000):
            raise ValueError("Invalid quantity")
        unit = _money(item["unit_price"])
        lines.append((description, quantity, unit, unit * quantity))
    try:
        tax_rate = Decimal(data["tax_rate"])
    except (InvalidOperation, TypeError) as exc:
        raise ValueError("Invalid tax rate") from exc
    if (not tax_rate.is_finite() or tax_rate < 0 or tax_rate > Decimal("0.30") or
            tax_rate.quantize(Decimal("0.0001")) != tax_rate):
        raise ValueError("Invalid tax rate")
    subtotal = sum((line[3] for line in lines), Decimal(0))
    tax = (subtotal * tax_rate).quantize(MONEY)
    total = subtotal + tax
    data["lines"] = lines
    data["totals"] = (subtotal, tax, total)
    return data


def _currency(amount: Decimal) -> str:
    return f"${amount:,.2f}"


def _docx(path: Path, data: dict) -> None:
    doc = Document()
    section = doc.sections[0]
    section.top_margin = Inches(0.7)
    section.bottom_margin = Inches(0.65)
    section.left_margin = section.right_margin = Inches(0.75)
    styles = doc.styles
    styles["Normal"].font.name = "Arial"
    styles["Normal"].font.size = Pt(10)
    styles["Normal"].paragraph_format.space_after = Pt(6)
    title = doc.add_paragraph(style="Title")
    title.add_run("Service Quote")
    title.style.font.color.rgb = RGBColor(0, 0, 0)
    title.style.font.name = "Arial"
    for ppr in (title.style.element.get_or_add_pPr(), title._p.get_or_add_pPr()):
        for node in list(ppr):
            if node.tag == qn("w:pBdr"):
                ppr.remove(node)
    doc.add_paragraph(f"{data['provider']} prepared this quote for {data['recipient']}. "
                      "Review the scope and line items before approving any work.")
    meta = doc.add_table(rows=2, cols=2)
    meta.style = "Light Shading Accent 1"
    meta.cell(0, 0).text, meta.cell(0, 1).text = "Quote ID", data["quote_id"]
    meta.cell(1, 0).text, meta.cell(1, 1).text = "Date", data["date"]
    doc.add_heading("Scope of work", level=1)
    doc.add_paragraph(data["scope"])
    doc.add_heading("Price details", level=1)
    table = doc.add_table(rows=1, cols=4)
    table.style = "Light Shading Accent 1"
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    for cell, label in zip(table.rows[0].cells, ("Item", "Qty", "Unit price", "Amount")):
        cell.text = label
    for description, quantity, unit, amount in data["lines"]:
        cells = table.add_row().cells
        for cell, value in zip(cells, (description, str(quantity), _currency(unit), _currency(amount))):
            cell.text = value
    subtotal, tax, total = data["totals"]
    doc.add_paragraph(f"Subtotal  {_currency(subtotal)}")
    doc.add_paragraph(f"Tax  {_currency(tax)}")
    total_line = doc.add_paragraph()
    total_line.add_run(f"Total  {_currency(total)}").bold = True
    doc.add_heading("Notes", level=1)
    doc.add_paragraph(data["note"])
    doc.add_paragraph("Sample document generated from synthetic data. No work or payment is authorized by this quote.")
    doc.save(path)


def _pdf(path: Path, data: dict) -> None:
    styles = getSampleStyleSheet()
    provider, recipient, quote_id, date_text, scope, note = [escape(data[k]) for k in
        ("provider", "recipient", "quote_id", "date", "scope", "note")]
    story = [Paragraph("Service Quote", styles["Title"]), Spacer(1, 10),
             Paragraph(f"{provider} prepared this quote for {recipient}. Review the scope and line items before approving any work.", styles["BodyText"]),
             Spacer(1, 12), Paragraph(f"Quote ID: {quote_id} &nbsp;&nbsp; Date: {date_text}", styles["BodyText"]),
             Spacer(1, 12), Paragraph("Scope of work", styles["Heading2"]),
             Paragraph(scope, styles["BodyText"]), Spacer(1, 12),
             Paragraph("Price details", styles["Heading2"])]
    rows = [["Item", "Qty", "Unit price", "Amount"]]
    rows += [[description, str(quantity), _currency(unit), _currency(amount)]
             for description, quantity, unit, amount in data["lines"]]
    table = Table(rows, colWidths=[245, 50, 95, 90], repeatRows=1)
    table.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#17324D")),
                               ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                               ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#C5D1D9")),
                               ("VALIGN", (0, 0), (-1, -1), "TOP"),
                               ("TOPPADDING", (0, 0), (-1, -1), 7),
                               ("BOTTOMPADDING", (0, 0), (-1, -1), 7)]))
    story += [table, Spacer(1, 15)]
    subtotal, tax, total = data["totals"]
    for label, amount in (("Subtotal", subtotal), ("Tax", tax), ("Total", total)):
        story.append(Paragraph(f"{label}: <b>{_currency(amount)}</b>", styles["BodyText"]))
    story += [Spacer(1, 12), Paragraph("Notes", styles["Heading2"]),
              Paragraph(note, styles["BodyText"]), Spacer(1, 12),
              Paragraph("Sample document generated from synthetic data. No work or payment is authorized by this quote.", styles["Italic"])]
    SimpleDocTemplate(str(path), pagesize=letter, leftMargin=54, rightMargin=54,
                      topMargin=52, bottomMargin=50).build(story)


def build(*, source: Path, output_root: Path, job_id: str) -> dict:
    if not JOB_RE.fullmatch(job_id) or not output_root.is_dir() or output_root.is_symlink():
        raise ValueError("Invalid job or output root")
    target = output_root / f"document-{job_id}"
    if target.exists():
        raise FileExistsError("Job already exists; no replay")
    data = _source(source)
    stage = Path(tempfile.mkdtemp(prefix=f".document-{job_id}-", dir=output_root))
    try:
        shutil.copyfile(source, stage / "01_source.json")
        if _source(stage / "01_source.json")["totals"] != data["totals"]:
            raise ValueError("Source changed during intake")
        _docx(stage / "02_service_quote.docx", data)
        _pdf(stage / "03_service_quote.pdf", data)
        subtotal, tax, total = data["totals"]
        qa = {"subtotal": str(subtotal), "tax": str(tax), "total": str(total), "line_count": len(data["lines"])}
        (stage / "04_calculations.json").write_text(json.dumps(qa, indent=2), encoding="utf-8")
        files = sorted(stage.iterdir())
        manifest = {"job_id": job_id, "files": {p.name: {"bytes": p.stat().st_size,
                                                         "sha256": hashlib.sha256(p.read_bytes()).hexdigest()} for p in files}}
        (stage / "05_manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        with zipfile.ZipFile(stage / "BUYER_PACKAGE.zip", "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for p in sorted(stage.iterdir()):
                if p.is_file() and p.name != "BUYER_PACKAGE.zip":
                    archive.write(p, p.name)
        os.replace(stage, target)
        zpath = target / "BUYER_PACKAGE.zip"
        return {"job_id": job_id, "total": str(total), "archive_bytes": zpath.stat().st_size,
                "archive_sha256": hashlib.sha256(zpath.read_bytes()).hexdigest(), "output": str(target)}
    except Exception:
        shutil.rmtree(stage, ignore_errors=True)
        raise


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", required=True, type=Path)
    parser.add_argument("--output-root", required=True, type=Path)
    parser.add_argument("--job-id", required=True)
    args = parser.parse_args()
    print(json.dumps(build(source=args.source, output_root=args.output_root, job_id=args.job_id), sort_keys=True))
