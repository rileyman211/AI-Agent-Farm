"""Format a conservative progress report from structured evidence, no stale constants.

A report is an interpretation of supplied evidence flags, never independent proof
of native execution or payment. Missing evidence must not be promoted to PASS.
"""
from __future__ import annotations
import re
from typing import Any
from tools.ultron_gate_evaluator import decide

GATES = (
    ('gate_1_native_execution', 'Two independently verified native Windows jobs'),
    ('gate_2_excel_product', 'Independent native Excel product QA'),
    ('gate_3_three_products', 'Three reviewed products'),
    ('gate_4_repeatable_fulfillment', 'Repeatable native fulfillment'),
    ('gate_5_revenue', 'Matched paid order and verified customer delivery'),
)


def render(evidence: dict[str, Any], artifacts: list[dict[str, str]]) -> str:
    gates = decide(evidence)
    if not isinstance(artifacts, list):
        raise ValueError('Artifact evidence must be a list')
    for a in artifacts:
        if not isinstance(a, dict):
            raise ValueError('Artifact entries must be objects')
        for key in ('path', 'sha256', 'qa'):
            if not isinstance(a.get(key), str) or not a[key].strip():
                raise ValueError('Artifact evidence must include path, hash and QA result')
        if not re.fullmatch(r'[0-9a-fA-F]{64}', a['sha256']):
            raise ValueError('Artifact SHA-256 must contain exactly 64 hexadecimal digits')
        if a['qa'] not in ('PASS_ISOLATED', 'PASS_NATIVE', 'PARTIAL', 'BLOCKED', 'FAIL'):
            raise ValueError('Artifact QA must use a recognized status')
    lines = [
        '# ULTRON — evidence-based execution report', '',
        '**Scope:** reported evidence only. A file hash or agent response does not itself certify native Windows acceptance.',
        '', '## Source artifacts',
    ]
    if not artifacts:
        lines.append('No independently inspected file artifacts supplied.')
    for a in artifacts:
        lines.append(f"- `{a['path']}` — SHA-256 `{a['sha256'].lower()}`; QA: **{a['qa']}**")
    lines.extend(['', '## Five acceptance gates'])
    for key, title in GATES:
        lines.append(f"- {title}: **{gates[key]}**")
    lines.extend(['', '## Evidence limits',
                  '- Gate decisions rely on supplied flags; confirm underlying receipts and hashes independently.',
                  '- Source tests, bridge tool invocation and actual physical Windows output are different levels of evidence.',
                  '- Never replay an uncertain Windows job or claim a paid order without matching delivery evidence.'])
    lines.extend(['', '## Next action'])
    if gates[GATES[0][0]] != 'PASS':
        lines.append('- Obtain two distinct native Windows command/file verification receipts; do not replay old identities.')
    elif gates[GATES[1][0]] != 'PASS_NATIVE':
        lines.append('- Independently inspect the existing Windows Excel workbook, CSV partition, manifest and buyer ZIP using a fixed read-only QA route.')
    elif gates[GATES[2][0]] != 'PASS':
        lines.append('- Complete native PDF/DOCX QA and obtain creative approval for the existing original digital product assets.')
    elif gates[GATES[3][0]] != 'PASS':
        lines.append('- Verify two distinct native fulfillment runs and buyer ZIPs with independent QA.')
    elif gates[GATES[4][0]] != 'PASS':
        lines.append('- Obtain an approved real customer order; independently match payment and successful delivery.')
    else:
        lines.append('- Review ongoing product quality, runtime stability and customer support with owner approval.')
    lines.append('')
    lines.append('**Verified native receipts claimed in evidence:** '+str(gates['evidence']['approved_native_receipts']))
    lines.append('**Verified paid delivery gate:** '+gates['gate_5_revenue'])
    return '\n'.join(lines)+'\n'