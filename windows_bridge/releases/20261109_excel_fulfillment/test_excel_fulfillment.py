import json
from pathlib import Path
import shutil

import pytest

import trusted_jobs
from native_excel_pilot import _records, _write_csv


def test_envelope_is_fixed_and_rejects_issue_arguments():
    assert trusted_jobs.decode('ULTRON_JOB_V1\n{"kind":"excel_fulfillment"}') == 'excel_fulfillment'
    with pytest.raises(trusted_jobs.JobError):
        trusted_jobs.decode('ULTRON_JOB_V1\n{"kind":"excel_fulfillment","path":"C:/private.csv"}')


def test_native_fixed_job_produces_and_verifies_bytes(tmp_path):
    root = tmp_path
    (root / 'intake').mkdir()
    (root / 'output').mkdir()
    for name in ('native_excel_fulfillment.py', 'native_excel_fulfillment_qa.py',
                 'native_excel_pilot.py', 'native_excel_qa.py'):
        shutil.copyfile(Path(__file__).parent / name, root / name)
    _write_csv(root / 'intake' / 'issue-501.csv', _records())
    proof = trusted_jobs.execute('excel_fulfillment', output_dir=root / 'output', issue_number=501)
    assert proof['verified'] is True
    assert proof['tool_name'] == 'python'
    assert proof['metrics']['original_rows'] == 168
    archive = root / 'output' / proof['artifact_name']
    assert archive.stat().st_size == proof['artifact_bytes']
    receipt = json.loads((root / 'output' / 'issue-501-excel-fulfillment-receipt.json').read_text())
    assert receipt == proof
    with pytest.raises(trusted_jobs.JobError):
        trusted_jobs.execute('excel_fulfillment', output_dir=root / 'output', issue_number=501)


def test_missing_intake_does_not_run(tmp_path):
    (tmp_path / 'output').mkdir()
    with pytest.raises(trusted_jobs.JobError):
        trusted_jobs.execute('excel_fulfillment', output_dir=tmp_path / 'output', issue_number=502)
    assert list((tmp_path / 'output').iterdir()) == []
