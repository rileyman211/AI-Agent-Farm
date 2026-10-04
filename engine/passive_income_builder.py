from __future__ import annotations

import hashlib
import html
import re
import zipfile
from pathlib import Path
from typing import Any, Dict, List

from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer


PDF_SOURCES = (
    ('product_1.md', 'product_1.pdf'),
    ('product_1_quick_start.md', 'product_1_quick_start.pdf'),
    ('product_2.md', 'product_2.pdf'),
    ('product_2_quick_start.md', 'product_2_quick_start.pdf'),
    ('lead_magnet.md', 'lead_magnet.pdf'),
)

CUSTOMER_ZIPS = {
    'PRODUCT_1_DOWNLOAD.zip': (
        ('product_1.pdf', 'product_1.pdf'),
        ('quick_start.pdf', 'product_1_quick_start.pdf'),
    ),
    'PRODUCT_2_DOWNLOAD.zip': (
        ('product_2.pdf', 'product_2.pdf'),
        ('quick_start.pdf', 'product_2_quick_start.pdf'),
    ),
    'LEAD_MAGNET_DOWNLOAD.zip': (
        ('lead_magnet.pdf', 'lead_magnet.pdf'),
    ),
}


def _sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def _clean_inline(text: str) -> str:
    text = text.replace('**', '').replace('__', '').replace(chr(96), '')
    text = text.replace('—', '-').replace('–', '-').replace('→', '->')
    return html.escape(text, quote=False)


def _render_markdown_pdf(src: Path, dst: Path):
    text = src.read_text(encoding='utf-8', errors='replace')
    styles = getSampleStyleSheet()
    title = ParagraphStyle('PassiveTitle', parent=styles['Title'], fontName='Helvetica-Bold', fontSize=20, leading=24, spaceAfter=12)
    h2 = ParagraphStyle('PassiveH2', parent=styles['Heading2'], fontName='Helvetica-Bold', fontSize=13, leading=16, spaceBefore=8, spaceAfter=5)
    h3 = ParagraphStyle('PassiveH3', parent=styles['Heading3'], fontName='Helvetica-Bold', fontSize=11, leading=14, spaceBefore=6, spaceAfter=3)
    body = ParagraphStyle('PassiveBody', parent=styles['BodyText'], fontName='Helvetica', fontSize=9.5, leading=13, spaceAfter=5)
    bullet = ParagraphStyle('PassiveBullet', parent=body, leftIndent=12, firstLineIndent=-8)

    story = []
    first_title = False
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            story.append(Spacer(1, 4))
            continue
        if line.startswith('PROVENANCE:'):
            continue
        if line.startswith('# '):
            story.append(Paragraph(_clean_inline(line[2:].strip()), title))
            first_title = True
        elif line.startswith('## '):
            story.append(Paragraph(_clean_inline(line[3:].strip()), h2))
        elif line.startswith('### '):
            story.append(Paragraph(_clean_inline(line[4:].strip()), h3))
        elif re.match(r'^[-*]\s+', line):
            story.append(Paragraph('&#8226; ' + _clean_inline(re.sub(r'^[-*]\s+', '', line)), bullet))
        elif re.match(r'^\d+[.)]\s+', line):
            story.append(Paragraph(_clean_inline(line), bullet))
        else:
            story.append(Paragraph(_clean_inline(line), body))

    if not first_title:
        story.insert(0, Paragraph(_clean_inline(src.stem.replace('_', ' ').title()), title))

    doc = SimpleDocTemplate(
        str(dst), pagesize=letter,
        leftMargin=0.7 * inch, rightMargin=0.7 * inch,
        topMargin=0.7 * inch, bottomMargin=0.7 * inch,
        author='ULTRON Passive Income Factory',
        title=src.stem.replace('_', ' ').title(),
    )
    doc.build(story)


def _write_zip(path: Path, members: List[tuple[str, Path]]):
    with zipfile.ZipFile(path, 'w', compression=zipfile.ZIP_DEFLATED) as zf:
        for arcname, src in sorted(members, key=lambda x: x[0]):
            if not src.is_file():
                raise FileNotFoundError(src)
            info = zipfile.ZipInfo(arcname, date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            zf.writestr(info, src.read_bytes())


def build_passive_income_workspace(workspace_root: Path, mission: Dict[str, Any] | None = None) -> List[Dict[str, Any]]:
    output = Path(workspace_root) / 'output'
    output.mkdir(parents=True, exist_ok=True)
    records: List[Dict[str, Any]] = []

    for src_name, pdf_name in PDF_SOURCES:
        src = output / src_name
        if not src.is_file():
            continue
        dst = output / pdf_name
        _render_markdown_pdf(src, dst)
        records.append({
            'kind': 'pdf',
            'source': f'output/{src_name}',
            'source_sha256': _sha(src),
            'path': f'output/{pdf_name}',
            'sha256': _sha(dst),
            'size': dst.stat().st_size,
        })

    for zip_name, spec in CUSTOMER_ZIPS.items():
        members = [(arc, output / src) for arc, src in spec]
        if not all(src.is_file() for _, src in members):
            continue
        dst = output / zip_name
        _write_zip(dst, members)
        records.append({
            'kind': 'customer_zip',
            'path': f'output/{zip_name}',
            'sha256': _sha(dst),
            'size': dst.stat().st_size,
            'members': [arc for arc, _ in members],
        })

    seller_required = [
        output / 'PRODUCT_1_DOWNLOAD.zip',
        output / 'PRODUCT_2_DOWNLOAD.zip',
        output / 'LEAD_MAGNET_DOWNLOAD.zip',
        output / 'product_1_sales_page.md',
        output / 'product_2_sales_page.md',
        output / 'storefront_bundle.md',
        output / 'content_cluster.md',
        output / 'fulfillment_plan.md',
    ]
    strategy = Path(workspace_root) / 'plans' / 'passive_catalog_strategy.md'
    if all(p.is_file() for p in seller_required) and strategy.is_file():
        seller_members = [
            ('downloads/PRODUCT_1_DOWNLOAD.zip', output / 'PRODUCT_1_DOWNLOAD.zip'),
            ('downloads/PRODUCT_2_DOWNLOAD.zip', output / 'PRODUCT_2_DOWNLOAD.zip'),
            ('downloads/LEAD_MAGNET_DOWNLOAD.zip', output / 'LEAD_MAGNET_DOWNLOAD.zip'),
            ('seller/product_1_sales_page.md', output / 'product_1_sales_page.md'),
            ('seller/product_2_sales_page.md', output / 'product_2_sales_page.md'),
            ('seller/storefront_bundle.md', output / 'storefront_bundle.md'),
            ('seller/content_cluster.md', output / 'content_cluster.md'),
            ('seller/fulfillment_plan.md', output / 'fulfillment_plan.md'),
            ('seller/passive_catalog_strategy.md', strategy),
        ]
        dst = output / 'PASSIVE_SELLER_LAUNCH.zip'
        _write_zip(dst, seller_members)
        records.append({
            'kind': 'seller_zip',
            'path': 'output/PASSIVE_SELLER_LAUNCH.zip',
            'sha256': _sha(dst),
            'size': dst.stat().st_size,
            'members': [arc for arc, _ in seller_members],
        })

    return records
