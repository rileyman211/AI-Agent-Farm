"""Project finite recorded local test facts into public HTML; never raw reports.

This is build-time preparation, not fresh test execution, independent assurance,
real AI, client proof or publication. No network, database or customer actions.
"""
from __future__ import annotations

import argparse
import hashlib
from html import escape
import json
import os
from pathlib import Path
import stat
import sys

ROOT=Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from price_marketing_proof import MAX_BYTES, SOURCES, _ordinary, _read, snapshot
BEGIN='<!-- PRICE_MARKETING_LOCAL_PROOF_BEGIN -->'
END='<!-- PRICE_MARKETING_LOCAL_PROOF_END -->'
COPY={
    'website-capture': ('An enquiry with an owner',
        'A fictional website enquiry reached a saved owner-review queue. The original request, owner decision and reopening the records were checked locally.',
        'A real website connection, CRM handoff and customer response still need their own acceptance tests.',
        'website','Discuss your enquiry path'),
    'website-checks': ('A website you can test',
        'Generated fictional pages were checked for desktop and mobile layout, form controls and a local enquiry handoff.',
        'Your content, agreed pages, accessibility needs and launch need review on your actual website. This is not a complete accessibility audit.',
        'website','Discuss your website'),
    'ai-rehearsal': ('A workflow with review and fallback',
        'Nine scripted exercises checked normal and missing details, uncertainty, duplicates, opt-out, outages, reopening records and pause controls.',
        'AI responses and owner decisions were scripted fixtures. Real model quality, account connections and client acceptance remain untested.',
        'ai','Discuss one workflow'),
}


def render(root, *, _rows=None):
    rows=snapshot(root) if _rows is None else _rows
    parts=[BEGIN,'<section class="section wrap proof-section" id="tested-workflows" aria-labelledby="tested-workflows-title">',
        '<div class="section-intro wide"><p class="eyebrow">LOCAL PROTOTYPES · CLEAR LIMITS</p><h2 id="tested-workflows-title">What we have tested.<br>What still needs proving.</h2>',
        '<p>These recorded checks used fictional inputs in a local test workspace. They are not customer results, a live AI demonstration or a connected client service. The sample above is prewritten.</p></div>',
        '<div class="proof-grid">']
    for row in rows:
        title,checked,limit,service,cta=COPY[row['id']]
        parts.append('<article class="proof-card" data-proof="'+row['id']+'" data-proof-state="'+row['state']+'" data-record-sha256="'+row['record_sha256']+'">')
        parts.append('<p class="proof-label">'+('Recorded local test · fictional inputs' if row['state']=='RECORDED_LOCAL_TESTS' else 'Local record unavailable')+'</p><h3>'+escape(title)+'</h3>')
        if row['state']=='RECORDED_LOCAL_TESTS':
            parts.append('<p>'+escape(checked)+'</p><p class="proof-date">Evidence recorded '+row['recorded_date']+' (UTC). A historical record, not a fresh live-system check.</p>')
        else:
            parts.append('<p>The local record cannot be confirmed from this build. Ask us to agree and demonstrate a test plan before relying on this capability.</p>')
        parts.append('<p class="proof-limit">'+escape(limit)+'</p><a class="text-link" href="index.html?service='+service+'#contact">'+escape(cta)+'</a></article>')
    parts.extend(['</div><p class="proof-footer">Start with one problem and an agreed test plan. Real account access, permitted data and actions, client acceptance and publication are separate steps. No AI price or client outcome is established by these examples.</p></section>',END])
    return '\n'.join(parts)


def _bounds(content):
    if content.count(BEGIN)!=1 or content.count(END)!=1:raise ValueError('Exactly one owned proof block is required; no source was replaced.')
    begin=content.index(BEGIN);end=content.index(END)
    if end<begin:raise ValueError('Proof block markers are out of order.')
    return begin,end+len(END)


def verify(root):
    root=_ordinary(root);content=_read(root/'business_setup/website/index.html').decode('utf-8');start,end=_bounds(content)
    rows=snapshot(root);expected=render(root,_rows=rows)
    if content[start:end]!=expected:raise ValueError('Website local proof is stale/changed. Review records and explicitly rebuild the proof block before packaging.')
    return dict(verified=True,scope='HISTORICAL_LOCAL_TEST_PROJECTION_ONLY',records=rows,
                block_sha256=hashlib.sha256(expected.encode()).hexdigest(),publication_authorized=False,real_ai_verified=False)


def build(root):
    root=_ordinary(root);path=_ordinary(root/'business_setup/website/index.html');identity=path.stat()
    raw=_read(path);content=raw.decode('utf-8');start,end=_bounds(content)
    replacement=(content[:start]+render(root)+content[end:]).encode('utf-8')
    if len(replacement)>MAX_BYTES:raise ValueError('Homepage exceeds its source size limit.')
    if replacement!=raw:
        _ordinary(path)
        descriptor=os.open(path,os.O_RDWR|getattr(os,'O_NOFOLLOW',0)|getattr(os,'O_NONBLOCK',0))
        with os.fdopen(descriptor,'r+b') as handle:
            opened=os.fstat(handle.fileno())
            if not stat.S_ISREG(opened.st_mode) or (opened.st_dev,opened.st_ino)!=(identity.st_dev,identity.st_ino) or opened.st_nlink!=1 or handle.read(MAX_BYTES+1)!=raw:
                raise ValueError('Homepage changed during preparation; unrelated changes were preserved.')
            handle.seek(0);handle.write(replacement);handle.truncate();handle.flush();os.fsync(handle.fileno())
    return verify(root)


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('command',choices=['build','verify']);parser.add_argument('--root',type=Path,default=ROOT)
    args=parser.parse_args(argv)
    try:
        print(json.dumps((build if args.command=='build' else verify)(args.root),indent=2));return 0
    except (ValueError,OSError) as error:
        print(json.dumps(dict(error=str(error),publication_authorized=False)),file=sys.stderr);return 2


if __name__=='__main__':raise SystemExit(main())
