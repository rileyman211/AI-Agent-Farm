from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from native_excel_pilot import _records, _write_csv
from native_excel_fulfillment import build
from native_excel_fulfillment_qa import verify, VerificationError


def test_native_job_and_independent_qa(tmp_path):
    source = tmp_path / "intake.csv"
    _write_csv(source, _records())
    output = tmp_path / "out"
    output.mkdir()
    result = build(input_csv=source, output_root=output, job_id="pilot-A")
    receipt = verify(output_root=output, job_id="pilot-A")
    assert result["metrics"] == receipt["metrics"]
    assert receipt["metrics"] == {"original_rows": 168, "exact_duplicates": 10,
                                  "review_rows": 16, "clean_rows": 142, "unaccounted_rows": 0}
    assert result["buyer_zip_sha256"] == receipt["buyer_zip_sha256"]
    with pytest.raises(FileExistsError):
        build(input_csv=source, output_root=output, job_id="pilot-A")


def test_tampering_rejected(tmp_path):
    source = tmp_path / "intake.csv"
    _write_csv(source, _records())
    output = tmp_path / "out"
    output.mkdir()
    build(input_csv=source, output_root=output, job_id="pilot-B")
    (output / "excel-pilot-B" / "02_cleaned_records.csv").write_text("corrupted", encoding="utf-8")
    with pytest.raises(VerificationError):
        verify(output_root=output, job_id="pilot-B")


def test_formula_input_rejected_without_artifact(tmp_path):
    source = tmp_path / "intake.csv"
    rows = _records()
    rows[0]["notes"] = "=HYPERLINK(\"https://example.invalid\")"
    _write_csv(source, rows)
    output = tmp_path / "out"
    output.mkdir()
    with pytest.raises(ValueError, match="Formula-like"):
        build(input_csv=source, output_root=output, job_id="pilot-C")
    assert list(output.iterdir()) == []


def test_distinct_small_input(tmp_path):
    source = tmp_path / "intake.csv"
    _write_csv(source, _records()[:5])
    output = tmp_path / "out"
    output.mkdir()
    result = build(input_csv=source, output_root=output, job_id="small-job")
    assert verify(output_root=output, job_id="small-job")["buyer_zip_sha256"] == result["buyer_zip_sha256"]
    assert result["metrics"]["original_rows"] == 5
