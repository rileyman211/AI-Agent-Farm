from __future__ import annotations

import json
import mimetypes
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List

MAX_EXTRACTED_CHARS = 180_000
MAX_PDF_PAGES = 80
MAX_DOCX_PARAGRAPHS = 5000
MAX_XLSX_SHEETS = 25
MAX_XLSX_ROWS_PER_SHEET = 1000
MAX_XLSX_COLS = 80
MAX_PPTX_SLIDES = 150
MAX_ZIP_ENTRIES = 500


@dataclass
class Extraction:
    kind: str
    text: str
    metadata: Dict[str, Any]
    warning: str | None = None


def _clip(text: str, limit: int = MAX_EXTRACTED_CHARS) -> tuple[str, bool]:
    text = str(text or '')
    if len(text) <= limit:
        return text, False
    return text[:limit] + '\n\n[EXTRACTION TRUNCATED BY ULTRON INGEST LIMIT]\n', True


class InputIngestor:
    """Deterministic local file-to-evidence extraction. Never executes embedded content."""

    def extract(self, path: Path) -> Extraction:
        path = Path(path)
        ext = path.suffix.lower()
        mime = mimetypes.guess_type(path.name)[0] or 'application/octet-stream'
        base = {'name': path.name, 'extension': ext, 'mime': mime, 'bytes': path.stat().st_size}
        try:
            if ext == '.pdf':
                return self._pdf(path, base)
            if ext == '.docx':
                return self._docx(path, base)
            if ext == '.xlsx':
                return self._xlsx(path, base)
            if ext == '.pptx':
                return self._pptx(path, base)
            if ext in {'.png', '.jpg', '.jpeg', '.gif', '.webp', '.bmp', '.tif', '.tiff'}:
                return self._image(path, base)
            if ext in {'.zip'}:
                return self._zip(path, base)
            return Extraction('native', '', base)
        except Exception as exc:
            return Extraction('error', '', base, warning=f'{type(exc).__name__}: {exc}')

    def _pdf(self, path: Path, base: Dict[str, Any]) -> Extraction:
        from pypdf import PdfReader

        reader = PdfReader(str(path), strict=False)
        chunks: List[str] = [f'# EXTRACTED PDF: {path.name}', '']
        page_count = len(reader.pages)
        pages_with_text = 0
        for idx, page in enumerate(reader.pages[:MAX_PDF_PAGES], start=1):
            try:
                txt = page.extract_text() or ''
            except Exception as exc:
                txt = f'[page text extraction failed: {type(exc).__name__}]'
            if txt.strip():
                pages_with_text += 1
            chunks += [f'## Page {idx}', '', txt.strip() or '[no extractable text]', '']
        if page_count > MAX_PDF_PAGES:
            chunks += [f'[Only first {MAX_PDF_PAGES} of {page_count} pages were extracted.]', '']
        text, truncated = _clip('\n'.join(chunks))
        meta = dict(base, pages=page_count, extracted_pages=min(page_count, MAX_PDF_PAGES), pages_with_text=pages_with_text, truncated=truncated)
        warning = None if pages_with_text else 'PDF contains little or no extractable text; OCR is not performed locally.'
        return Extraction('pdf_text', text, meta, warning=warning)

    def _docx(self, path: Path, base: Dict[str, Any]) -> Extraction:
        from docx import Document

        doc = Document(str(path))
        chunks: List[str] = [f'# EXTRACTED DOCX: {path.name}', '']
        p_count = 0
        for p in doc.paragraphs:
            if p_count >= MAX_DOCX_PARAGRAPHS:
                break
            txt = (p.text or '').strip()
            if txt:
                chunks.append(txt)
                p_count += 1
        table_cells = 0
        if doc.tables:
            chunks += ['', '# Tables', '']
        for ti, table in enumerate(doc.tables, start=1):
            chunks.append(f'## Table {ti}')
            for row in table.rows:
                vals = [(c.text or '').replace('\n', ' ').strip() for c in row.cells]
                table_cells += len(vals)
                chunks.append(' | '.join(vals))
            chunks.append('')
        text, truncated = _clip('\n'.join(chunks))
        return Extraction('docx_text', text, dict(base, paragraphs=p_count, tables=len(doc.tables), table_cells=table_cells, truncated=truncated))

    def _xlsx(self, path: Path, base: Dict[str, Any]) -> Extraction:
        from openpyxl import load_workbook

        wb = load_workbook(str(path), read_only=True, data_only=True)
        sheet_count = len(wb.sheetnames)
        chunks: List[str] = [f'# EXTRACTED XLSX: {path.name}', '']
        sheet_meta = []
        try:
            for ws in wb.worksheets[:MAX_XLSX_SHEETS]:
                chunks += [f'## Sheet: {ws.title}', '']
                rows = 0
                for row in ws.iter_rows(values_only=True):
                    if rows >= MAX_XLSX_ROWS_PER_SHEET:
                        break
                    vals = list(row[:MAX_XLSX_COLS])
                    if not any(v is not None and str(v).strip() for v in vals):
                        continue
                    chunks.append('\t'.join('' if v is None else str(v) for v in vals))
                    rows += 1
                if ws.max_row and ws.max_row > MAX_XLSX_ROWS_PER_SHEET:
                    chunks.append(f'[Sheet truncated after {MAX_XLSX_ROWS_PER_SHEET} non-empty rows.]')
                chunks.append('')
                sheet_meta.append({'name': ws.title, 'rows_extracted': rows, 'max_row': ws.max_row, 'max_column': ws.max_column})
        finally:
            wb.close()
        text, truncated = _clip('\n'.join(chunks))
        return Extraction('xlsx_text', text, dict(base, sheets=sheet_count, extracted_sheets=len(sheet_meta), sheet_summary=sheet_meta, truncated=truncated))

    def _pptx(self, path: Path, base: Dict[str, Any]) -> Extraction:
        from pptx import Presentation

        prs = Presentation(str(path))
        chunks: List[str] = [f'# EXTRACTED PPTX: {path.name}', '']
        for idx, slide in enumerate(prs.slides[:MAX_PPTX_SLIDES], start=1):
            chunks += [f'## Slide {idx}', '']
            slide_text = []
            for shape in slide.shapes:
                txt = getattr(shape, 'text', None)
                if txt and str(txt).strip():
                    slide_text.append(str(txt).strip())
            chunks.append('\n'.join(slide_text) if slide_text else '[no extractable text]')
            chunks.append('')
        if len(prs.slides) > MAX_PPTX_SLIDES:
            chunks.append(f'[Only first {MAX_PPTX_SLIDES} of {len(prs.slides)} slides were extracted.]')
        text, truncated = _clip('\n'.join(chunks))
        return Extraction('pptx_text', text, dict(base, slides=len(prs.slides), extracted_slides=min(len(prs.slides), MAX_PPTX_SLIDES), truncated=truncated))

    def _image(self, path: Path, base: Dict[str, Any]) -> Extraction:
        from PIL import Image

        with Image.open(path) as im:
            meta = dict(base, width=im.width, height=im.height, format=im.format, mode=im.mode, frames=getattr(im, 'n_frames', 1))
        text = (
            f'# IMAGE INPUT: {path.name}\n\n'
            f'- Dimensions: {meta["width"]} × {meta["height"]}\n'
            f'- Format: {meta.get("format") or "unknown"}\n'
            f'- Mode: {meta.get("mode") or "unknown"}\n'
            '- Local OCR/vision extraction: not performed in V0.5.\n'
            '- The original binary remains in workspace/input/ for a vision-capable connected runtime.\n'
        )
        return Extraction('image_metadata', text, meta, warning='Image content is not semantically read by the local extractor; only metadata is available unless the connected agent runtime has vision/file tools.')

    def _zip(self, path: Path, base: Dict[str, Any]) -> Extraction:
        chunks = [f'# ZIP MANIFEST: {path.name}', '', 'ULTRON does not extract archives automatically.', '']
        entries = []
        with zipfile.ZipFile(path, 'r') as zf:
            for info in zf.infolist()[:MAX_ZIP_ENTRIES]:
                if info.is_dir():
                    continue
                name = str(info.filename).replace('\\', '/')
                entries.append({'name': name, 'bytes': info.file_size, 'compressed_bytes': info.compress_size})
                chunks.append(f'- {name} ({info.file_size} bytes)')
            if len(zf.infolist()) > MAX_ZIP_ENTRIES:
                chunks.append(f'- [manifest truncated after {MAX_ZIP_ENTRIES} entries]')
        text, truncated = _clip('\n'.join(chunks))
        return Extraction('zip_manifest', text, dict(base, entries=len(entries), entry_summary=entries[:100], truncated=truncated), warning='Archive contents are listed but not extracted or executed.')

    @staticmethod
    def sidecar_name(original_name: str) -> str:
        safe = Path(original_name).name.replace(' ', '_')
        return safe + '.extracted.md'

    @staticmethod
    def manifest_entry(path: str, extraction: Extraction, sidecar: str | None) -> Dict[str, Any]:
        return {
            'source_path': path,
            'kind': extraction.kind,
            'sidecar_path': sidecar,
            'warning': extraction.warning,
            'metadata': extraction.metadata,
            'extracted_chars': len(extraction.text or ''),
        }

    @staticmethod
    def manifest_text(entries: List[Dict[str, Any]]) -> str:
        return json.dumps({'version': 1, 'entries': entries}, indent=2, ensure_ascii=False)