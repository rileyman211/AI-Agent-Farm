"""Truthful compact status formatter fed by evidence-based gate evaluator."""
from __future__ import annotations
from typing import Any
from tools.ultron_gate_evaluator import decide


def render(evidence: dict[str, Any], artifacts: list[dict[str,str]]) -> str:
    gates=decide(evidence)
    if any('path' not in a or 'sha256' not in a or 'qa' not in a for a in artifacts):
        raise ValueError('Artifact evidence must include path, hash and QA result')
    lines=[
        '# ULTRON — evidence-based execution report',
        '',
        '**Scope:** isolated source/artifact validation; native Windows bridge upgrade not yet deployed.',
        '',
        '## Actual artifacts',
    ]
    for a in artifacts:
        lines.append(f"- {a['path']} — SHA-256 `{a['sha256']}`; independent check: {a['qa']}")
    lines.extend(['','## Five acceptance gates'])
    for n,title in enumerate(('Native Windows execution (two distinct jobs)','Excel sample','Three products with owner approval','Repeatable fulfillment','Verified customer payment and delivery'),1):
        lines.append(f"- {n}. {title}: **{gates['gate_'+str(n)+'_'+('native_execution','excel_product','three_products','repeatable_fulfillment','revenue')[n-1]]}**")
    lines.extend(['','## What is next',
                  '- Review and explicitly install the tested v2.2 bridge candidate on Windows without replaying prior issues.',
                  '- Only then approve new fixed-probe issue #132. Check actual Windows receipt and file SHA independently.',
                  '- Keep PDF/Etsy store publication and all buyer outreach behind owner approval.',
                  '- Do not report any ULTRON revenue until an independent paid order and delivery are verified.',
                  '',f"**Verified native receipts:** {gates['evidence']['approved_native_receipts']}; **verified revenue:** none."])
    return '\n'.join(lines)+'\n'
