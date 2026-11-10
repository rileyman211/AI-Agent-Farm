"""ULTRON fixed, offline Excel cleanup demo (synthetic data only).

No user-provided paths, commands, network calls or customer data. The only runtime
input is a bridge-validated numeric issue ID and a trusted local output directory.
"""
from __future__ import annotations

import csv
import hashlib
import json
import os
from pathlib import Path
import random
import re
import shutil
import tempfile
import zipfile
from collections import defaultdict
from datetime import datetime
from decimal import Decimal, InvalidOperation

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill

HEADERS = ('id', 'customer_email', 'phone', 'service', 'amount', 'date', 'notes')
EXPECTED = {'original_rows': 168, 'exact_duplicates': 10, 'review_rows': 16,
            'clean_rows': 142, 'unaccounted_rows': 0}


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _write_csv(path: Path, rows: list[dict], headings=HEADERS) -> None:
    with path.open('w', encoding='utf-8', newline='') as f:
        w = csv.DictWriter(f, fieldnames=headings, lineterminator='\n')
        w.writeheader()
        w.writerows(rows)


def _records() -> list[dict]:
    rows = []
    for i in range(1, 143):
        date = f'2026-11-{1 + i % 25:02d}'
        if i % 3 == 0:
            date = date.replace('-', '/')
        email = f'client{i:03d}@example.invalid'
        if i % 7 == 0:
            email = email.upper()
        rows.append({'id': f'{i:06d}', 'customer_email': f' {email} ' if i % 9 == 0 else email,
                     'phone': f'555-01{i % 100:02d}', 'service': ' Maintenance ' if i % 4 == 0 else 'Repair',
                     'amount': f'${120 + i % 40}.50' if i % 5 == 0 else f'{120 + i % 40}.50',
                     'date': date, 'notes': f'Synthetic service #{i}'})
    for i in range(143, 151):
        base = {'id': f'{i:06d}', 'customer_email': f'client{i:03d}@example.invalid',
                'phone': f'555-01{i % 100:02d}', 'service': 'Repair', 'date': '2026-11-08'}
        rows.append({**base, 'amount': '145.00', 'notes': 'Conflicting price A'})
        rows.append({**base, 'amount': '175.00', 'notes': 'Conflicting price B'})
    rows.extend(dict(row) for row in rows[:10])
    random.Random(314159).shuffle(rows)
    assert len(rows) == 168
    return rows


def _normalize(row: dict) -> dict:
    out = {name: str(row.get(name, '')).strip() for name in HEADERS}
    if not re.fullmatch(r'\d{6}', out['id']):
        raise ValueError('ID must be exactly six digits (string preserved)')
    out['customer_email'] = out['customer_email'].lower()
    amount = out['amount'].lstrip('$').replace(',', '')
    try:
        value = Decimal(amount).quantize(Decimal('0.01'))
    except InvalidOperation as exc:
        raise ValueError('Invalid amount') from exc
    if not value.is_finite() or value < 0:
        raise ValueError('Invalid amount')
    out['amount'] = f'{value:.2f}'
    for fmt in ('%Y-%m-%d', '%Y/%m/%d'):
        try:
            out['date'] = datetime.strptime(out['date'], fmt).strftime('%Y-%m-%d')
            break
        except ValueError:
            pass
    else:
        raise ValueError('Invalid service date')
    return out


def clean(rows: list[dict]) -> tuple[list[dict], list[dict], list[dict], int]:
    unique: dict[tuple, dict] = {}
    changes = []
    duplicates = 0
    for index, original in enumerate(rows, start=2):
        normalized = _normalize(original)
        for field in HEADERS:
            if original[field] != normalized[field]:
                changes.append({'source_row': index, 'id': original['id'], 'field': field,
                                'before': original[field], 'after': normalized[field]})
        key = tuple(normalized[h] for h in HEADERS)
        if key in unique:
            duplicates += 1
        else:
            unique[key] = normalized
    grouped = defaultdict(list)
    for row in unique.values():
        grouped[row['id']].append(row)
    accepted, review = [], []
    for id_, candidates in sorted(grouped.items()):
        if len(candidates) != 1:
            review.extend(candidates)
        else:
            accepted.append(candidates[0])
    review.sort(key=lambda row: (row['id'], row['amount']))
    assert len(rows) == len(accepted) + len(review) + duplicates
    return accepted, review, changes, duplicates


def _add_sheet(workbook: Workbook, title: str, rows: list[dict]):
    ws = workbook.create_sheet(title)
    ws.append(HEADERS)
    for row in rows:
        ws.append([row[x] for x in HEADERS])
    ws.freeze_panes = 'A2'
    ws.auto_filter.ref = f'A1:G{max(2, len(rows) + 1)}'
    for cell in ws[1]:
        cell.fill = PatternFill('solid', fgColor='17324D')
        cell.font = Font(bold=True, color='FFFFFF')
        cell.alignment = Alignment(vertical='center')
    widths = {'A': 15, 'B': 31, 'C': 16, 'D': 21, 'E': 15, 'F': 16, 'G': 35}
    for col, width in widths.items():
        ws.column_dimensions[col].width = width
    for row in ws.iter_rows(min_row=2):
        row[0].number_format = '@'  # ID is stored as a literal zero-padded string.
        row[4].number_format = '@'  # Decimal source text, no float conversion.
    return ws


def _workbook(path: Path, accepted: list[dict], review: list[dict], metrics: dict):
    wb = Workbook()
    wb.remove(wb.active)
    _add_sheet(wb, 'Cleaned Records', accepted)
    _add_sheet(wb, 'Needs Review', review)
    summary = wb.create_sheet('QA Summary', 0)
    summary.append(['ULTRON DATA CLEANUP DEMO', 'RECONCILIATION'])
    for key, value in metrics.items():
        summary.append([key.replace('_', ' ').title(), value])
    summary.column_dimensions['A'].width = 33
    summary.column_dimensions['B'].width = 25
    for c in summary[1]:
        c.fill = PatternFill('solid', fgColor='17324D')
        c.font = Font(bold=True, color='FFFFFF')
    summary.freeze_panes = 'A2'
    wb.save(path)


def build(*, output_root: Path, issue_number: int) -> dict:
    if type(issue_number) is not int or not (0 < issue_number < 10_000_000):
        raise ValueError('Invalid fixed-task issue number')
    output_root = Path(output_root)
    if not output_root.is_dir():
        raise ValueError('Trusted output directory does not exist')
    final = output_root / f'issue-{issue_number}-excel-demo'
    if final.exists():
        raise FileExistsError('No replay or overwrite of finished pilot')
    stage = Path(tempfile.mkdtemp(prefix=f'.issue-{issue_number}-excel-stage-', dir=output_root))
    try:
        rows = _records()
        original = stage / '01_original_messy.csv'
        _write_csv(original, rows)
        accepted, review, changes, duplicates = clean(rows)
        metrics = {'original_rows': len(rows), 'exact_duplicates': duplicates,
                   'review_rows': len(review), 'clean_rows': len(accepted),
                   'unaccounted_rows': len(rows) - duplicates - len(review) - len(accepted)}
        if metrics != EXPECTED:
            raise AssertionError(f'Reconciliation failed: {metrics}')
        clean_csv = stage / '02_cleaned_records.csv'
        review_csv = stage / '03_needs_human_review.csv'
        _write_csv(clean_csv, accepted)
        _write_csv(review_csv, review)
        _write_csv(stage / '04_change_log.csv', changes,
                   ('source_row', 'id', 'field', 'before', 'after'))
        workbook_path = stage / '05_cleaned_workbook.xlsx'
        _workbook(workbook_path, accepted, review, metrics)
        check = load_workbook(workbook_path, read_only=True, data_only=True)
        try:
            actual = list(check['Cleaned Records'].iter_rows(min_row=2, values_only=True))
            needs = list(check['Needs Review'].iter_rows(min_row=2, values_only=True))
            if len(actual) != 142 or len(needs) != 16:
                raise AssertionError('Workbook row totals incorrect')
            if any(type(r[0]) is not str or not re.fullmatch(r'\d{6}', r[0])
                   for r in actual + needs):
                raise AssertionError('Leading-zero IDs were not retained as text')
            if len({r[0] for r in actual}) != 142:
                raise AssertionError('Unexpected duplicate IDs in accepted data')
        finally:
            check.close()
        with clean_csv.open(encoding='utf-8', newline='') as f:
            reread = list(csv.DictReader(f))
        if reread != accepted:
            raise AssertionError('CSV reread mismatch')
        qa = {'passed': True, 'metrics': metrics,
              'checks': ['reconciled all 168 source rows', 'accepted rows have unique IDs',
                         'review queue captures 8 conflicting IDs',
                         'verified exact duplicates only', 'reopened XLSX',
                         'leading-zero IDs retained as strings', 'reopened CSV']}
        (stage / '06_independent_QA.json').write_text(json.dumps(qa, indent=2), encoding='utf-8')
        (stage / 'README.txt').write_text(
            'ULTRON EXCEL/CVS CLEANUP DEMO - ALL RECORDS SYNTHETIC\n'
            '142 accepted, 16 flagged for human review, 10 true duplicates, 168 input.\n'
            'No real clients, sales, private data, or guarantees are represented.\n'
            'Review conflicting IDs before any customer-facing use.\n', encoding='utf-8')
        files = sorted(f for f in stage.iterdir() if f.is_file())
        manifest = {'job': 'excel_demo', 'issue': issue_number,
                    'files': {f.name: {'sha256': _sha(f), 'bytes': f.stat().st_size} for f in files},
                    'qa': metrics}
        (stage / '07_manifest.json').write_text(json.dumps(manifest, indent=2), encoding='utf-8')
        archive = stage / 'BUYER_SAMPLE.zip'
        with zipfile.ZipFile(archive, 'w', compression=zipfile.ZIP_DEFLATED) as zipout:
            for f in sorted(stage.iterdir()):
                if f.is_file() and f != archive:
                    zipout.write(f, f.name)
        with zipfile.ZipFile(archive) as testzip:
            if testzip.testzip() is not None:
                raise AssertionError('Buyer archive failed CRC check')
            for name, item in manifest['files'].items():
                if hashlib.sha256(testzip.read(name)).hexdigest() != item['sha256']:
                    raise AssertionError(f'Buyer ZIP member hash mismatch: {name}')
        os.replace(stage, final)
        archive = final / archive.name
        return {'job_kind': 'excel_demo', 'tool_name': 'python', 'exit_code': 0,
                'artifact_name': f'{final.name}/{archive.name}',
                'artifact_bytes': archive.stat().st_size,
                'sha256': _sha(archive), 'verified': True,
                'file_count': len(files) + 1, 'metrics': metrics}
    except Exception:
        shutil.rmtree(stage, ignore_errors=True)
        raise


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument('--output-root', required=True, type=Path)
    parser.add_argument('--issue', required=True, type=int)
    args = parser.parse_args()
    print(json.dumps(build(output_root=args.output_root, issue_number=args.issue), indent=2))
