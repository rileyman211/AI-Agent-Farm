"""Pure host validation of untrusted per-file service-offer QA claims."""
from __future__ import annotations

import json
import re


FILES = (
    'plans/service_offer_plan.md',
    'output/offer_sheet.md', 'output/listing_or_sales_page_draft.md',
    'output/faq_and_requirements.md', 'output/sample_deliverable.md',
    'output/fulfillment_checklist.md', 'output/pricing_test_note.md',
    'output/channel_launch_packet.md',
)
FIELDS = {'version', 'path', 'sha256', 'findings', 'unknowns'}
MAX_FINDINGS = 8
MAX_TEXT_CHARS = 2000
MAX_TOTAL_BYTES = 16384


def _unsupported_live_price_allegation(quote, issue):
    """Catch a known unsupported criticism, without judging the whole offer.

    A quotation saying only that a test price is unvalidated cannot support a
    finding that the file presents it as already live. The reviewer can supply
    a different exact quotation if the file really makes that claim.
    """
    alleges_live = re.search(
        r'\b(?:claims?|states?|presents?|labels?)\b[^.!?]{0,160}'
        r'\b(?:price|pricing|rate|fee)\b[^.!?]{0,120}'
        r'\b(?:already|currently)\s+live\b', issue, re.I)
    quote_is_cautionary = re.search(r'\bunvalidated\b|\bnot\s+(?:yet\s+)?live\b', quote, re.I)
    quote_says_live = re.search(r'\b(?:is|already|currently)\s+(?:already\s+|currently\s+)?live\b'
                                r'|\b(?:charges?|charging)\b', quote, re.I)
    return bool(alleges_live and quote_is_cautionary and not quote_says_live)


def _text(value, max_chars=MAX_TEXT_CHARS):
    return (isinstance(value, str) and bool(value.strip()) and len(value) <= max_chars
            and not any(ord(char) < 32 and char not in '\n\t' for char in value))


def validate_record(value, name, content, digest, evidence_sources=None):
    if not isinstance(value, dict) or set(value) != FIELDS:
        raise ValueError('per-file response fields differ from the review contract: ' + name)
    if (type(value['version']) is not int or value['version'] != 1
            or value['path'] != name or value['sha256'] != digest):
        raise ValueError('per-file response is not bound to current file bytes: ' + name)
    findings, unknowns = value['findings'], value['unknowns']
    if (not isinstance(findings, list) or len(findings) > MAX_FINDINGS
            or not isinstance(unknowns, list) or len(unknowns) > MAX_FINDINGS
            or any(not _text(item) for item in unknowns)):
        raise ValueError('per-file response items are invalid or oversized: ' + name)
    for finding in findings:
        if not isinstance(finding, dict) or not _text(finding.get('issue')):
            raise ValueError('per-file finding needs a bounded issue: ' + name)
        if set(finding) == {'quote', 'issue'}:
            if not _text(finding['quote'], 500):
                raise ValueError('per-file finding needs a bounded quote: ' + name)
            if finding['quote'] not in content:
                raise ValueError('finding quote is absent from its named current file: ' + name)
            if _unsupported_live_price_allegation(finding['quote'], finding['issue']):
                raise ValueError('live-price allegation lacks supporting quotation: ' + name)
        elif set(finding) == {'evidence_path', 'evidence_quote', 'issue'}:
            path = finding['evidence_path']
            if (not name.startswith('output/') or not isinstance(path, str) or path == name
                    or path not in (evidence_sources or {})
                    or not _text(finding['evidence_quote'], 500)):
                raise ValueError('per-file finding needs current delivered source or brief evidence: ' + name)
            if finding['evidence_quote'] not in evidence_sources[path]:
                raise ValueError('evidence quote is absent from its named current source: ' + path)
        else:
            raise ValueError('per-file finding fields differ from the review contract: ' + name)
    return value


def validate_records(records, sources, evidence_sources=None):
    """Require one byte-bound record per current file; return bounded counts.

    ``sources`` maps each relative file path to (complete UTF-8 text, SHA-256).
    This check establishes attribution, never criticism soundness or QA approval.
    """
    if not isinstance(records, list) or len(records) != len(FILES):
        raise ValueError('service-offer QA requires one review record for each of eight files')
    if set(sources) != set(FILES):
        raise ValueError('service-offer QA source set differs from the eight-file contract')
    found = {}
    for record in records:
        if not isinstance(record, dict):
            raise ValueError('service-offer QA record must be an object')
        name = record.get('path')
        if name not in sources or name in found:
            raise ValueError('service-offer QA record is unknown or duplicated: ' + str(name)[:100])
        text, digest = sources[name]
        found[name] = validate_record(record, name, text, digest, evidence_sources)
    if set(found) != set(FILES):
        raise ValueError('service-offer QA file review coverage is incomplete')
    ordered = [found[name] for name in FILES]
    if len(json.dumps(ordered, ensure_ascii=False, separators=(',', ':'),
                      allow_nan=False).encode('utf-8')) > MAX_TOTAL_BYTES:
        raise ValueError('service-offer QA file reviews exceed the bounded response size')
    return ordered, sum(len(row['findings']) for row in ordered), sum(len(row['unknowns']) for row in ordered)
