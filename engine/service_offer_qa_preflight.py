"""Bounded host facts for service-offer QA; never a semantic or client-proof verdict."""
from __future__ import annotations

import hashlib
import re

from .workspace import WorkspaceError


PLAN = 'plans/service_offer_plan.md'
SAMPLE = 'output/sample_deliverable.md'
OUTPUTS = frozenset({
    'output/offer_sheet.md', 'output/listing_or_sales_page_draft.md',
    'output/faq_and_requirements.md', SAMPLE, 'output/fulfillment_checklist.md',
    'output/pricing_test_note.md', 'output/channel_launch_packet.md',
})
MAX_TEXT_CHARS = 12000
SOURCE_PATH = re.compile(r'input/[A-Za-z0-9_./-]+\Z')


def _matches_snapshot(text, row):
    """Bind a second workspace read to the bytes listed for this preflight."""
    return (len(text) == row['text_chars']
            and hashlib.sha256(text.encode('utf-8')).hexdigest() == row['sha256'])


def inspect_service_offer(workspace, mission_id, stage):
    """Check current bytes before WATCHDOG's model request, without approving them."""
    current = {row['path']: row for row in workspace.list_files(
        mission_id, agent_id='watchdog', include_preview=False)}
    required = [PLAN, *sorted(OUTPUTS)]
    issues, hashes, texts = [], {}, {}
    if set(stage.get('required_text_outputs') or ()) != OUTPUTS:
        issues.append('service offer QA output contract differs from the seven required files')
    for path in required:
        row = current.get(path)
        if row is None:
            issues.append(path + ': missing required file')
            continue
        hashes[path] = row['sha256']
        if row['kind'] != 'text' or not row['text_chars'] or row['text_chars'] > MAX_TEXT_CHARS:
            issues.append(path + ': requires complete readable bounded text')
            continue
        try:
            text = workspace.read_text(mission_id, 'watchdog', path, limit=MAX_TEXT_CHARS + 1)
        except (WorkspaceError, OSError):
            issues.append(path + ': missing or unreadable since preflight file snapshot')
            continue
        if not _matches_snapshot(text, row):
            issues.append(path + ': changed since preflight file snapshot')
            continue
        first, _, body = text.partition('\n')
        if not first.startswith('PROVENANCE:') or not first[11:].strip() or not body.strip():
            issues.append(path + ': requires first-line source provenance and a nonempty body')
        texts[path] = text

    def evidence_path(text, owner):
        lines = text.splitlines()[:12]
        named = [line.partition(':')[2].strip() for line in lines
                 if line.startswith('SOURCE EVIDENCE:')]
        if (len(named) != 1 or not SOURCE_PATH.fullmatch(named[0])
                or '..' in named[0].split('/') or named[0] == 'input/_manifest.json'):
            issues.append(owner + ': requires one canonical input/ source evidence path')
            return
        path = named[0]
        row = current.get(path)
        if not row or row['kind'] != 'text' or not row['text_chars'] or row['text_chars'] > MAX_TEXT_CHARS:
            issues.append(owner + ': named source evidence is missing or unreadable: ' + path)
            return
        hashes[path] = row['sha256']
        quotes = [line.partition(':')[2].strip() for line in lines
                  if line.startswith('SOURCE QUOTE:')]
        if len(quotes) != 1 or not 16 <= len(quotes[0]) <= 512:
            issues.append(owner + ': requires one nontrivial SOURCE QUOTE from the named current input')
            return
        try:
            source_text = workspace.read_text(mission_id, 'watchdog', path, limit=MAX_TEXT_CHARS + 1)
        except (WorkspaceError, OSError):
            issues.append(owner + ': named source evidence missing or unreadable since preflight file snapshot: ' + path)
            return
        if not _matches_snapshot(source_text, row):
            issues.append(owner + ': named source evidence changed since preflight file snapshot: ' + path)
            return
        if quotes[0] not in source_text:
            issues.append(owner + ': source quote does not occur exactly in the named current input: ' + path)

    plan_status = None
    if PLAN in texts:
        status = [line.partition(':')[2].strip() for line in texts[PLAN].splitlines()[:12]
                  if line.startswith('EVIDENCE STATUS:')]
        if len(status) != 1 or status[0] not in ('DEMO_ONLY', 'SOURCED'):
            issues.append(PLAN + ': evidence status must be DEMO_ONLY or SOURCED')
        else:
            plan_status = status[0]
        if plan_status == 'SOURCED':
            evidence_path(texts[PLAN], PLAN)
    if SAMPLE in texts:
        lines = texts[SAMPLE].splitlines()[:12]
        status = [line.partition(':')[2].strip() for line in lines
                  if line.startswith('SAMPLE STATUS:')]
        basis = [line.partition(':')[2].strip() for line in lines
                 if line.startswith('SAMPLE BASIS:')]
        # The existing physical review packet uses this explicit legacy label.
        # A bare occurrence of "fictional" could be a negated real-client claim.
        first_line = lines[0].lower() if lines else ''
        fictional_provenance = (first_line.startswith('provenance:')
                                and 'fictional brief' in first_line
                                and 'not a real client' in first_line)
        legacy_demo = bool(lines and 'SAMPLE / DEMO' in lines[0])
        if not status and legacy_demo:
            status = ['DEMO']
        if len(status) != 1 or status[0] not in ('DEMO', 'REAL_CLIENT'):
            issues.append(SAMPLE + ': sample status must be explicit DEMO or REAL_CLIENT')
        elif status[0] == 'DEMO':
            if basis != ['FICTIONAL'] and not (not basis and fictional_provenance):
                issues.append(SAMPLE + ': DEMO requires an explicit fictional sample label')
        elif status[0] == 'REAL_CLIENT':
            if basis or fictional_provenance:
                issues.append(SAMPLE + ': REAL_CLIENT cannot declare a fictional sample basis')
            evidence_path(texts[SAMPLE], SAMPLE)
            if plan_status == 'DEMO_ONLY':
                issues.append(SAMPLE + ': REAL_CLIENT contradicts DEMO_ONLY plan evidence status')
    return {'version': 1, 'ok': not issues, 'required_paths': required,
            'file_sha256': dict(sorted(hashes.items())), 'issues': issues[:16],
            'assurance': 'Host checks current file presence, declarations and exact quotes in named source files; '
                         'claims, real-client rights and semantic quality still require independent review.'}
