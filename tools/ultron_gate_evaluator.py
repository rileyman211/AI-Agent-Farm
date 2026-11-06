"""Evidence-based, side-effect-free revenue ultimatum gate assessment.

Reject a 'complete' claim without separate native receipts, physical files,
independent QA, owner approvals and independently proven commercial payment.
"""
from __future__ import annotations
import json
from pathlib import Path
from typing import Any


def decide(evidence: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(evidence, dict):
        raise ValueError('Expected evidence object')
    native=evidence.get('native_runs', [])
    if not isinstance(native,list):
        raise ValueError('native_runs must be list')
    passing={r['issue'] for r in native if isinstance(r,dict) and type(r.get('issue')) is int
             and r.get('approved') is True and r.get('command_exit_code') == 0
             and r.get('file_sha256_verified') is True and r.get('independent_qa') is True}
    products=evidence.get('products',{})
    if not isinstance(products,dict):raise ValueError('products must be dict')
    def valid(name):
        p=products.get(name,{})
        return isinstance(p,dict) and p.get('actual_files') is True and p.get('independent_qa') is True
    excel=valid('excel');pdf=valid('pdf');etsy=valid('etsy')
    etsy_owner=products.get('etsy',{}).get('owner_creative_approval') is True if isinstance(products.get('etsy',{}),dict) else False
    repeat=evidence.get('repeatable_fulfillment') is True
    commercial=evidence.get('commercial',{})
    if not isinstance(commercial,dict):raise ValueError('commercial must be dict')
    paid=evidence.get('commercial',{}).get('independent_paid_order_receipt') is True
    shipped=commercial.get('customer_delivery_verified') is True
    return {
        'gate_1_native_execution':'PASS' if len(passing)>=2 else 'BLOCKED',
        'gate_2_excel_product':'PASS_ISOLATED' if excel else 'BLOCKED',
        'gate_3_three_products':'PASS' if all((excel,pdf,etsy,etsy_owner)) else 'BLOCKED',
        'gate_4_repeatable_fulfillment':'PASS' if repeat else 'BLOCKED',
        'gate_5_revenue':'PASS' if paid and shipped else 'BLOCKED',
        'evidence':{'approved_native_receipts':len(passing),'excel_qa':excel,'pdf_qa':pdf,
                    'etsy_files_qa':etsy,'etsy_owner_approval':etsy_owner,
                    'repeatable_fulfillment':repeat,'paid_receipt':paid,'delivery_verified':shipped},
        'warning':'Isolated products are not proof that the installed ULTRON or OpenClaw ran them.'
    }


def main():
    import argparse
    a=argparse.ArgumentParser();a.add_argument('evidence',type=Path);args=a.parse_args()
    print(json.dumps(decide(json.loads(args.evidence.read_text(encoding='utf-8'))),indent=2))


if __name__=='__main__':main()
