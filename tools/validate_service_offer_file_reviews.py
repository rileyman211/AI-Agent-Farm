"""Bind untrusted per-file WATCHDOG proposals to current service-offer bytes.

This is an offline attribution check, not semantic QA or mission approval. Each
response reviews one named file in isolation. A quote's presence establishes
only where the proposed criticism points, not whether it is correct. Run from
the repository root with ``python -m tools.validate_service_offer_file_reviews``.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path

from engine.fs_safety import checked_path
from tools.build_service_offer_review import EXPECTED


FILES = ('plans/service_offer_plan.md', *EXPECTED)
MAX_SOURCE_BYTES = 131072
MAX_RESPONSE_BYTES = 16384
MAX_FINDINGS = 8
MAX_TEXT_CHARS = 2000
FIELDS = {'version', 'path', 'sha256', 'findings', 'unknowns'}


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('duplicate per-file review field')
        result[key] = value
    return result


def _invalid_constant(value):
    raise ValueError('nonfinite per-file review value')


def _text(value, *, max_chars=MAX_TEXT_CHARS):
    return (isinstance(value, str) and bool(value.strip()) and len(value) <= max_chars
            and not any(ord(char) < 32 and char not in '\n\t' for char in value))


def _source(workspace: Path, name: str) -> tuple[str, str]:
    path = checked_path(workspace, name)
    if not path.is_file():
        raise ValueError('required service-offer file is missing: ' + name)
    with path.open('rb') as stream:
        raw = stream.read(MAX_SOURCE_BYTES + 1)
    if not raw or len(raw) > MAX_SOURCE_BYTES:
        raise ValueError('required service-offer file is empty or oversized: ' + name)
    try:
        content = raw.decode('utf-8')
    except UnicodeDecodeError as error:
        raise ValueError('required service-offer file is not UTF-8: ' + name) from error
    if '\x00' in content:
        raise ValueError('required service-offer file contains NUL: ' + name)
    return content, _sha(raw)


def _response(raw: bytes, name: str, content: str, digest: str):
    try:
        value = json.loads(raw.decode('utf-8'), object_pairs_hook=_unique_pairs,
                           parse_constant=_invalid_constant)
    except UnicodeDecodeError as error:
        raise ValueError('per-file response is not UTF-8: ' + name) from error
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
        if (not isinstance(finding, dict) or set(finding) != {'quote', 'issue'}
                or not _text(finding['quote'], max_chars=500)
                or not _text(finding['issue'])):
            raise ValueError('per-file finding needs a bounded quote and issue: ' + name)
        if finding['quote'] not in content:
            raise ValueError('finding quote is absent from its named current file: ' + name)
    return value


def validate_reviews(workspace_root: Path, responses_dir: Path) -> dict:
    """Return attributed *proposals* only; refuse false file/quote bindings."""
    workspace = checked_path(Path(workspace_root).absolute(), '.')
    directory = checked_path(Path(responses_dir).absolute(), '.')
    if not workspace.is_dir() or not directory.is_dir():
        raise ValueError('service-offer workspace and responses must be ordinary directories')
    sources = {name: _source(workspace, name) for name in FILES}
    expected = {Path(name).stem + '.json': name for name in FILES}
    actual = {}
    with os.scandir(directory) as entries:
        for entry in entries:
            if entry.name not in expected or len(actual) >= len(expected):
                raise ValueError('unknown or replayed per-file response file')
            path = checked_path(directory, entry.name)
            if not path.is_file():
                raise ValueError('per-file responses must be ordinary files')
            actual[entry.name] = path
    proposals, response_hashes = [], {}
    for response_name in sorted(actual):
        with actual[response_name].open('rb') as stream:
            raw = stream.read(MAX_RESPONSE_BYTES + 1)
        if not raw or len(raw) > MAX_RESPONSE_BYTES:
            raise ValueError('per-file response is empty or oversized: ' + response_name)
        name = expected[response_name]
        content, digest = sources[name]
        value = _response(raw, name, content, digest)
        response_hashes[response_name] = _sha(raw)
        proposals.append({'path': name, 'sha256': digest, 'response_sha256': _sha(raw),
                          'findings': value['findings'], 'unknowns': value['unknowns']})
    # A concurrent source edit cannot make a previously grounded quote current.
    if {name: _source(workspace, name)[1] for name in FILES} != {
            name: digest for name, (_, digest) in sources.items()}:
        raise ValueError('service-offer file bytes changed during review validation')
    missing = sorted(set(expected) - set(actual))
    return {'version': 1,
            'status': 'INCOMPLETE_REVIEW' if missing else 'REQUIRES_SEMANTIC_REVIEW',
            'expected_files': list(FILES), 'file_sha256': {name: row[1] for name, row in sources.items()},
            'missing_response_files': missing, 'response_sha256': response_hashes,
            'proposals': proposals, 'semantic_qa_passed': False, 'runtime_qa_eligible': False,
            'owner_approved': False, 'provider_execution_verified': False,
            'assurance': 'Exact quote presence and current-file SHA-256 attribution only. '
                         'Criticism soundness, source truth, live model QA, revision and approval '
                         'require independent review.'}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--workspace', type=Path, required=True)
    parser.add_argument('--responses', type=Path, required=True)
    args = parser.parse_args(argv)
    print(json.dumps(validate_reviews(args.workspace, args.responses), sort_keys=True))


if __name__ == '__main__':
    main()
