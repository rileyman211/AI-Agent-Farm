"""Conservative five-gate ULTRON acceptance from explicit, structured evidence.

Source-only gate calculation: it does not inspect the Windows PC, sign receipts,
validate real bank payments or authorize customer delivery. Reporters must back
input booleans with independent source receipts; missing evidence never passes.
"""
from __future__ import annotations
import json
from pathlib import Path
from typing import Any


def _bool(obj: dict, field: str) -> bool:
    return isinstance(obj, dict) and obj.get(field) is True


def _product(products: dict, name: str) -> dict:
    p = products.get(name)
    return p if isinstance(p, dict) else {}


def _files_qa(p: dict) -> bool:
    return _bool(p, 'actual_files') and _bool(p, 'independent_qa')


def _native_product(p: dict) -> bool:
    return (_files_qa(p) and _bool(p, 'native_windows_verified')
            and _bool(p, 'physical_hash_verified'))


def _native_receipts(items: list) -> set[int]:
    ids: set[int] = set()
    for row in items:
        if (isinstance(row, dict) and type(row.get('issue')) is int
                and 0 < row['issue'] < 10_000_000 and _bool(row, 'approved')
                and type(row.get('command_exit_code')) is int
                and row['command_exit_code'] == 0
                and _bool(row, 'file_sha256_verified')
                and _bool(row, 'independent_qa')):
            ids.add(row['issue'])
    return ids


def _fulfillment_evidence(evidence: dict) -> bool:
    if not _bool(evidence, 'repeatable_fulfillment'):
        return False
    rows = evidence.get('fulfillment_runs', [])
    if not isinstance(rows, list):
        return False
    good_ids = set()
    for run in rows:
        if (isinstance(run, dict) and type(run.get('job_id')) is int
                and _bool(run, 'native_execution') and _bool(run, 'buyer_zip_verified')
                and _bool(run, 'independent_qa')):
            good_ids.add(run['job_id'])
    return len(good_ids) >= 2


def decide(evidence: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(evidence, dict):
        raise ValueError('Expected evidence object')
    native = evidence.get('native_runs', [])
    if not isinstance(native, list):
        raise ValueError('native_runs must be list')
    receipts = _native_receipts(native)
    products = evidence.get('products', {})
    if not isinstance(products, dict):
        raise ValueError('products must be dict')
    excel = _product(products, 'excel')
    pdf = _product(products, 'pdf')
    etsy = _product(products, 'etsy')
    excel_files = _files_qa(excel)
    excel_native = _native_product(excel)
    pdf_native = _native_product(pdf)
    etsy_qa = _files_qa(etsy)
    etsy_owner = _bool(etsy, 'owner_creative_approval')
    etsy_source = _bool(etsy, 'source_assets_reviewed')
    repeat = _fulfillment_evidence(evidence)
    commercial = evidence.get('commercial', {})
    if not isinstance(commercial, dict):
        raise ValueError('commercial must be dict')
    paid = _bool(commercial, 'independent_paid_order_receipt')
    delivered = _bool(commercial, 'customer_delivery_verified')
    linked = _bool(commercial, 'same_order_receipt_delivery_match')
    return {
        'gate_1_native_execution': 'PASS' if len(receipts) >= 2 else 'BLOCKED',
        'gate_2_excel_product': ('PASS_NATIVE' if excel_native else
                                 'PASS_ISOLATED' if excel_files else 'BLOCKED'),
        'gate_3_three_products': ('PASS' if excel_native and pdf_native and
                                  etsy_qa and etsy_owner and etsy_source else 'BLOCKED'),
        'gate_4_repeatable_fulfillment': 'PASS' if repeat else 'BLOCKED',
        'gate_5_revenue': 'PASS' if paid and delivered and linked else 'BLOCKED',
        'evidence': {
            'approved_native_receipts': len(receipts),
            'excel_files_qa': excel_files, 'excel_native_qa': excel_native,
            'pdf_native_qa': pdf_native, 'etsy_files_qa': etsy_qa,
            'etsy_owner_approval': etsy_owner, 'etsy_source_reviewed': etsy_source,
            'repeatable_fulfillment': repeat, 'paid_receipt': paid,
            'delivery_verified': delivered, 'same_order_match': linked,
        },
        'warning': ('This evaluates reported evidence flags, not the underlying proof. '
                    'Verify physical Windows files, payment and customer delivery independently.'),
    }


def main() -> None:
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument('evidence', type=Path)
    args = parser.parse_args()
    print(json.dumps(decide(json.loads(args.evidence.read_text(encoding='utf-8'))), indent=2))


if __name__ == '__main__':
    main()