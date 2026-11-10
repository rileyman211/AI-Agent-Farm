"""Bounded deterministic jobs for the ULTRON bridge.

This module NEVER evaluates task-provided shell, paths, scripts or arguments.
Only fixed allowlisted local jobs are accepted. A Windows install and native
probe have to be verified separately: offline mocks are not Windows evidence.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import subprocess

PREFIX = 'ULTRON_JOB_V1\n'
ALLOWED_KINDS = frozenset({'powershell_probe', 'excel_fulfillment'})
EXPECTED = 'ULTRON_POWERSHELL_PROBE_OK'
PYTHON_EXE = Path(r'F:\Documents\Ultron\_tools\Python312\python.exe')


class JobError(ValueError):
    pass


def decode(body: str) -> str:
    if not isinstance(body, str) or not body.startswith(PREFIX):
        raise JobError('Not a trusted job envelope')
    try:
        job = json.loads(body[len(PREFIX):])
    except (ValueError, TypeError) as exc:
        raise JobError('Invalid JSON envelope') from exc
    if not isinstance(job, dict) or set(job) != {'kind'} or type(job['kind']) is not str:
        raise JobError('Envelope must contain only kind')
    if job['kind'] not in ALLOWED_KINDS:
        raise JobError('Job kind not allowlisted')
    return job['kind']


def execute(kind: str, *, output_dir: Path, issue_number: int, runner=None) -> dict:
    if kind not in ALLOWED_KINDS or not (type(issue_number) is int and 0 < issue_number < 10_000_000):
        raise JobError('Invalid or unauthorized job')
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    if kind == 'excel_fulfillment':
        return _excel_fulfillment(output_dir=output_dir, issue_number=issue_number, runner=runner)
    destination = output_dir / f'issue-{issue_number}-powershell-proof.txt'
    # Call is fixed. No issue-controlled shell bytes, paths, flags or arguments.
    args = ['powershell.exe', '-NoProfile', '-NonInteractive', '-Command',
            "Write-Output 'ULTRON_POWERSHELL_PROBE_OK'"]
    cmd = runner or subprocess.run
    completed = cmd(args, capture_output=True, text=True, timeout=20, check=False,
                    creationflags=(getattr(subprocess, 'CREATE_NO_WINDOW', 0) if os.name == 'nt' else 0))
    if completed.returncode != 0 or completed.stdout.strip() != EXPECTED:
        raise JobError('Native PowerShell fixed probe failed; no verified output')
    # Atomic file output after command success. Preserve any earlier proof file.
    with destination.open('xb') as f:
        f.write((EXPECTED + '\n').encode('utf-8'))
        f.flush()
        os.fsync(f.fileno())
    data = destination.read_bytes()
    if data != (EXPECTED + '\n').encode('utf-8'):
        raise JobError('Proof file changed before readback')
    return {'job_kind': kind, 'exit_code': completed.returncode,
            'artifact_name': destination.name, 'artifact_bytes': len(data),
            'sha256': hashlib.sha256(data).hexdigest(), 'verified': True,
            'tool_name': 'powershell'}


def _excel_fulfillment(*, output_dir: Path, issue_number: int, runner=None) -> dict:
    """Run one fixed local intake through deterministic producer and independent QA."""
    root = output_dir.parent
    source = root / 'intake' / f'issue-{issue_number}.csv'
    job_id = f'bridge-{issue_number}'
    folder = output_dir / f'excel-{job_id}'
    receipt = output_dir / f'issue-{issue_number}-excel-fulfillment-receipt.json'
    if not source.is_file() or source.is_symlink() or folder.exists() or receipt.exists():
        raise JobError('Missing intake or existing job; no replay')
    if not PYTHON_EXE.is_file() or PYTHON_EXE.is_symlink():
        raise JobError('Reviewed Python runtime unavailable')
    producer = root / 'native_excel_fulfillment.py'
    verifier = root / 'native_excel_fulfillment_qa.py'
    for script in (producer, verifier, root / 'native_excel_pilot.py', root / 'native_excel_qa.py'):
        if not script.is_file() or script.is_symlink():
            raise JobError('Reviewed fixed job script unavailable')
    cmd = runner or subprocess.run
    flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0) if os.name == 'nt' else 0
    operations = (
        [str(PYTHON_EXE), str(producer), '--input-csv', str(source), '--output-root', str(output_dir), '--job-id', job_id],
        [str(PYTHON_EXE), str(verifier), '--output-root', str(output_dir), '--job-id', job_id],
    )
    results = []
    for args in operations:
        completed = cmd(args, capture_output=True, text=True, timeout=120, check=False, creationflags=flags)
        if completed.returncode != 0:
            raise JobError('Fixed Excel job failed; inspect local output before any new task')
        try:
            results.append(json.loads(completed.stdout))
        except (TypeError, ValueError) as exc:
            raise JobError('Fixed Excel job returned invalid JSON') from exc
    produced, checked = results
    archive = folder / 'BUYER_PACKAGE.zip'
    if (not archive.is_file() or produced.get('exit_code') != 0 or
            produced.get('metrics') != checked.get('metrics') or
            produced.get('buyer_zip_sha256') != checked.get('buyer_zip_sha256') or
            checked.get('passed') is not True):
        raise JobError('Fixed Excel job QA mismatch')
    raw = archive.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    if digest != checked['buyer_zip_sha256'] or len(raw) != checked['buyer_zip_bytes']:
        raise JobError('Fixed Excel archive changed after QA')
    proof = {'job_kind': 'excel_fulfillment', 'tool_name': 'python', 'exit_code': 0,
             'artifact_name': f'{folder.name}/{archive.name}', 'artifact_bytes': len(raw),
             'sha256': digest, 'verified': True, 'metrics': checked['metrics']}
    with receipt.open('x', encoding='utf-8') as stream:
        json.dump(proof, stream, sort_keys=True)
    return proof
