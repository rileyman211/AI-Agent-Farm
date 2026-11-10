import json
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from native_document_fulfillment import build
from native_document_qa import verify


def _source(path: Path):
    path.write_text(json.dumps({
        "provider": "Sample Service Company", "recipient": "Example Property Manager",
        "quote_id": "SYN-001", "date": "2026-11-09", "scope": "Inspect one system.",
        "items": [{"description": "Diagnostic visit", "quantity": 1, "unit_price": "85.00"},
                  {"description": "Filter", "quantity": 2, "unit_price": "18.50"}],
        "tax_rate": "0.075", "note": "Synthetic sample for review."
    }), encoding="utf-8")


def test_native_package_and_independent_qa(tmp_path):
    source = tmp_path / "source.json"
    _source(source)
    output = tmp_path / "out"
    output.mkdir()
    produced = build(source=source, output_root=output, job_id="doc-A")
    checked = verify(output_root=output, job_id="doc-A")
    assert checked["passed"] and produced["archive_sha256"] == checked["archive_sha256"]
    assert checked["total"] == "131.15"
    with pytest.raises(FileExistsError):
        build(source=source, output_root=output, job_id="doc-A")


def test_tampered_pdf_rejected(tmp_path):
    source = tmp_path / "source.json"
    _source(source)
    output = tmp_path / "out"
    output.mkdir()
    build(source=source, output_root=output, job_id="doc-B")
    (output / "document-doc-B" / "03_service_quote.pdf").write_bytes(b"bad")
    with pytest.raises(Exception):
        verify(output_root=output, job_id="doc-B")
