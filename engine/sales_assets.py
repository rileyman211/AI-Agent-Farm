from __future__ import annotations

import hashlib
import json
import re
import shutil
from pathlib import Path
from typing import Any, Dict, List

import fitz
from PIL import Image, ImageOps
from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import BaseDocTemplate, Frame, PageTemplate, Paragraph, Spacer, Image as RLImage, KeepInFrame, Table, TableStyle


ASSETS = [
    ('asset_a_service_sheet.md', 'asset_a_service_sheet.pdf', 'asset_a_service_sheet.png', 'ASSET A', 'Owner Growth Proposal', 'Asset_A_Sales_Growth_Plan'),
    ('asset_b_media_concept.md', 'asset_b_media_concept.pdf', 'asset_b_media_concept.png', 'ASSET B', 'Customer Media Piece', 'Asset_B_Customer_Media'),
    ('asset_c_personalized_pitch.md', 'asset_c_personalized_pitch.pdf', 'asset_c_personalized_pitch.png', 'ASSET C', 'Personalized Pitch Sheet', 'Asset_C_Personalized_Pitch'),
]


def _sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def _clean(text: str) -> str:
    return (
        text.replace('**', '').replace('__', '').replace('—', '-').replace('–', '-')
        .replace('→', '->').replace('•', '-').replace('&', '&amp;')
        .replace('<', '&lt;').replace('>', '&gt;')
    )


def _safe_business_name(value: str) -> str:
    value = re.sub(r'[^A-Za-z0-9]+', '_', str(value or '').strip()).strip('_')
    return value[:90] or 'Prospect'


class SalesAssetRenderer:
    """Host-owned deterministic renderer for Price Marketing prospect collateral.

    The model owns researched copy and source selection. The host owns deterministic PDF/PNG
    materialization, business-specific filenames, one-page render measurements, and the
    internal A|B|C contact sheet used by the mandatory design-review pass.
    """

    def __init__(self, config_path: Path):
        if not config_path.exists():
            config_path = Path(__file__).resolve().parents[1] / 'config' / 'price_marketing.json'
        self.config = json.loads(config_path.read_text(encoding='utf-8'))

    def render(self, workspace_root: Path, *, business_name: str = '') -> List[Dict[str, Any]]:
        output = workspace_root / 'output'
        output.mkdir(parents=True, exist_ok=True)
        rendered: List[Dict[str, Any]] = []
        business = _safe_business_name(business_name)
        contact_inputs: List[Path] = []
        media_paths = self._media_paths(workspace_root)

        for md_name, pdf_name, png_name, kicker, subtitle, final_suffix in ASSETS:
            src = output / md_name
            if not src.exists():
                continue
            dst = output / pdf_name
            png = output / png_name
            self._render_one(src, dst, kicker, subtitle, media_paths)
            page_count, width_px, height_px = self._render_png(dst, png)

            named_pdf = output / f'{business}_{final_suffix}.pdf'
            named_png = output / f'{business}_{final_suffix}_QA.png'
            shutil.copy2(dst, named_pdf)
            shutil.copy2(png, named_png)
            contact_inputs.append(named_png)

            rendered.append({
                'source': f'output/{md_name}',
                'source_sha256': _sha(src),
                'pdf': f'output/{pdf_name}',
                'pdf_sha256': _sha(dst),
                'pdf_size': dst.stat().st_size,
                'png': f'output/{png_name}',
                'png_sha256': _sha(png),
                'png_size': png.stat().st_size,
                'named_pdf': f'output/{named_pdf.name}',
                'named_pdf_sha256': _sha(named_pdf),
                'named_png': f'output/{named_png.name}',
                'named_png_sha256': _sha(named_png),
                'page_count': page_count,
                'png_width': width_px,
                'png_height': height_px,
                'dpi': 300,
            })

        if len(contact_inputs) == 3:
            sheet = output / f'{business}_ABC_Contact_Sheet_QA.png'
            self._contact_sheet(contact_inputs, sheet)
            rendered.append({
                'kind': 'qa_contact_sheet',
                'contact_sheet': f'output/{sheet.name}',
                'contact_sheet_sha256': _sha(sheet),
                'contact_sheet_size': sheet.stat().st_size,
                'internal_only': True,
            })

        return rendered

    @staticmethod
    def _render_png(pdf_path: Path, png_path: Path):
        doc = fitz.open(pdf_path)
        try:
            if len(doc) < 1:
                raise RuntimeError('rendered PDF has no pages')
            page = doc[0]
            matrix = fitz.Matrix(300 / 72.0, 300 / 72.0)
            pix = page.get_pixmap(matrix=matrix, alpha=False)
            pix.save(str(png_path))
            return len(doc), pix.width, pix.height
        finally:
            doc.close()

    @staticmethod
    def _contact_sheet(paths: List[Path], out: Path):
        opened = []
        try:
            for path in paths:
                img = Image.open(path).convert('RGB')
                target_w = 850
                target_h = max(1, int(img.height * (target_w / img.width)))
                opened.append(img.resize((target_w, target_h)))
            height = max(x.height for x in opened)
            padded = [ImageOps.pad(x, (850, height), color='white') for x in opened]
            sheet = Image.new('RGB', (850 * 3, height), 'white')
            for idx, image in enumerate(padded):
                sheet.paste(image, (idx * 850, 0))
            sheet.save(out, format='PNG', optimize=True)
        finally:
            for image in opened:
                try:
                    image.close()
                except Exception:
                    pass

    @staticmethod
    def _media_paths(workspace_root: Path) -> List[Path]:
        root = workspace_root.resolve()
        rows = []
        manifest = root / 'intelligence' / 'asset_source_manifest.json'
        if manifest.is_file():
            try:
                raw = json.loads(manifest.read_text(encoding='utf-8'))
                rows = raw.get('sources') if isinstance(raw, dict) else []
                rows = rows if isinstance(rows, list) else []
            except Exception:
                rows = []

        found: List[Path] = []
        for row in rows:
            if not isinstance(row, dict):
                continue
            raw_path = str(row.get('local_path_if_downloaded') or '').strip()
            if not raw_path:
                continue
            if raw_path.startswith('workspace:'):
                path = (root / raw_path.split(':', 1)[1].lstrip('/\\')).resolve()
            else:
                path = Path(raw_path)
                path = path.resolve() if path.is_absolute() else (root / path).resolve()
            if path != root and root not in path.parents:
                continue
            if path.is_file() and path.suffix.lower() in {'.jpg', '.jpeg', '.png', '.webp'} and path.stat().st_size > 1000:
                if path not in found:
                    found.append(path)

        media_dir = root / 'media'
        if media_dir.is_dir():
            for path in sorted(media_dir.iterdir(), key=lambda p: p.name.lower()):
                if path.is_file() and path.suffix.lower() in {'.jpg', '.jpeg', '.png', '.webp'} and path.stat().st_size > 1000:
                    if path not in found:
                        found.append(path)
        return found[:8]

    @staticmethod
    def _cropped_image(path: Path, cache_dir: Path, *, name: str, width_px: int, height_px: int) -> Path:
        cache_dir.mkdir(parents=True, exist_ok=True)
        out = cache_dir / f'{name}.jpg'
        with Image.open(path) as image:
            image = image.convert('RGB')
            fitted = ImageOps.fit(image, (width_px, height_px), method=Image.Resampling.LANCZOS, centering=(0.5, 0.5))
            fitted.save(out, format='JPEG', quality=90, optimize=True)
        return out

    def _visual_flowables(self, workspace_root: Path, media_paths: List[Path], kicker: str):
        if not media_paths or kicker == 'ASSET C':
            return []
        cache = workspace_root / 'meta' / 'sales_render_media'
        if kicker == 'ASSET A':
            selected = media_paths[:3]
            cells = []
            for idx, path in enumerate(selected):
                crop = self._cropped_image(path, cache, name=f'a_{idx}', width_px=700, height_px=390)
                cells.append(RLImage(str(crop), width=2.15 * inch, height=1.20 * inch))
            table = Table([cells], colWidths=[2.22 * inch] * len(cells), hAlign='LEFT')
            table.setStyle(TableStyle([
                ('LEFTPADDING', (0, 0), (-1, -1), 0),
                ('RIGHTPADDING', (0, 0), (-1, -1), 6),
                ('TOPPADDING', (0, 0), (-1, -1), 0),
                ('BOTTOMPADDING', (0, 0), (-1, -1), 5),
                ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
            ]))
            return [table]

        hero = self._cropped_image(media_paths[0], cache, name='b_hero', width_px=1600, height_px=790)
        flow = [RLImage(str(hero), width=6.80 * inch, height=3.35 * inch), Spacer(1, 4)]
        supports = media_paths[1:4]
        if supports:
            cells = []
            for idx, path in enumerate(supports):
                crop = self._cropped_image(path, cache, name=f'b_support_{idx}', width_px=650, height_px=440)
                cells.append(RLImage(str(crop), width=2.12 * inch, height=1.43 * inch))
            table = Table([cells], colWidths=[2.20 * inch] * len(cells), hAlign='LEFT')
            table.setStyle(TableStyle([
                ('LEFTPADDING', (0, 0), (-1, -1), 0),
                ('RIGHTPADDING', (0, 0), (-1, -1), 6),
                ('TOPPADDING', (0, 0), (-1, -1), 0),
                ('BOTTOMPADDING', (0, 0), (-1, -1), 3),
            ]))
            flow.append(table)
        return flow

    def _render_one(self, src: Path, dst: Path, kicker: str, subtitle: str, media_paths: List[Path]):
        brand = self.config.get('brand', {})
        text = src.read_text(encoding='utf-8', errors='replace')
        is_media = kicker == 'ASSET B'
        compact = kicker in {'ASSET A', 'ASSET C'}
        first_h2 = next((ln.strip()[3:].strip() for ln in text.splitlines() if ln.strip().startswith('## ')), '')
        display_brand = first_h2 if kicker in {'ASSET A', 'ASSET B'} and first_h2 else brand.get('name', 'Price Marketing')
        styles = getSampleStyleSheet()
        title_style = ParagraphStyle(
            'PMTitle', parent=styles['Title'], fontName='Helvetica-Bold',
            fontSize=(18.5 if compact else 23), leading=(21 if compact else 27),
            spaceAfter=(7 if compact else 12), textColor='#0F172A', alignment=TA_LEFT,
        )
        h2 = ParagraphStyle(
            'PMH2', parent=styles['Heading2'], fontName='Helvetica-Bold',
            fontSize=(10.1 if compact else 12.5), leading=(11.6 if compact else 15),
            spaceBefore=(4.2 if compact else 10), spaceAfter=(2 if compact else 5),
            textColor='#0F172A',
        )
        body = ParagraphStyle(
            'PMBody', parent=styles['BodyText'], fontName='Helvetica',
            fontSize=(7.65 if compact else 9.4), leading=(9.05 if compact else 13.2),
            spaceAfter=(1.6 if compact else 6), textColor='#1E293B',
        )
        small = ParagraphStyle(
            'PMSmall', parent=body, fontSize=(6.3 if compact else 7.7),
            leading=(7.4 if compact else 10), textColor='#475569',
        )
        doc = BaseDocTemplate(
            str(dst), pagesize=letter,
            leftMargin=(.50 if compact else .65) * inch,
            rightMargin=(.50 if compact else .65) * inch,
            topMargin=(.61 if compact else .78) * inch,
            bottomMargin=(.48 if compact else .65) * inch,
            title=f'{display_brand} - {subtitle}', author=brand.get('name', 'Price Marketing'),
        )
        frame = Frame(doc.leftMargin, doc.bottomMargin, doc.width, doc.height, id='normal')

        def on_page(canvas, doc):
            w, h = letter
            canvas.saveState()
            canvas.setFillColor('#0F172A')
            canvas.rect(0, h - .42 * inch, w, .42 * inch, fill=1, stroke=0)
            canvas.setFillColor('#FFFFFF')
            canvas.setFont('Helvetica-Bold', 10)
            canvas.drawString(.65 * inch, h - .27 * inch, _clean(display_brand))
            if not is_media:
                canvas.setFont('Helvetica', 7.5)
                canvas.drawRightString(
                    w - .65 * inch, h - .27 * inch,
                    _clean(f"{brand.get('phone', '')}  |  {brand.get('email', '')}"),
                )
            canvas.setStrokeColor('#CBD5E1')
            canvas.line(.65 * inch, .42 * inch, w - .65 * inch, .42 * inch)
            canvas.setFillColor('#64748B')
            canvas.setFont('Helvetica', 7)
            if not is_media:
                canvas.drawString(.65 * inch, .25 * inch, 'Prepared for prospect review - verify business facts before presenting.')
            canvas.drawRightString(w - .65 * inch, .25 * inch, f'Page {doc.page}')
            canvas.restoreState()

        doc.addPageTemplates(PageTemplate(id='main', frames=[frame], onPage=on_page))
        story = [
            Paragraph(
                _clean('LOCAL BUSINESS' if is_media else kicker),
                ParagraphStyle('Kick', parent=small, fontName='Helvetica-Bold', textColor='#0EA5E9', fontSize=8, leading=10, spaceAfter=5),
            ),
            Paragraph(_clean(display_brand if is_media else subtitle), title_style),
        ]
        story.extend(self._visual_flowables(src.parents[1], media_paths, kicker))
        skipped_media_business_h2 = False
        for raw in text.splitlines():
            line = raw.strip()
            if not line:
                story.append(Spacer(1, 1.2 if compact else 4))
                continue
            if line.startswith('# '):
                continue
            if line.startswith('## '):
                heading = line[3:].strip()
                if is_media and not skipped_media_business_h2 and heading == first_h2:
                    skipped_media_business_h2 = True
                    continue
                story.append(Paragraph(_clean(heading), h2))
            elif line.startswith('### '):
                story.append(Paragraph(_clean(line[4:]), ParagraphStyle('H3', parent=h2, fontSize=10.5)))
            elif line.startswith('- '):
                story.append(Paragraph('&#8226; ' + _clean(line[2:]), body))
            elif line.startswith('PROVENANCE:'):
                continue
            else:
                story.append(Paragraph(_clean(line), body))
        # Current master requires one-page assets. FORGE is instructed to keep copy concise;
        # KeepInFrame is only a deterministic last-resort guard against a spill to page two.
        doc.build([KeepInFrame(max(1, doc.width - 12), max(1, doc.height - 12), story, mode='shrink')])
