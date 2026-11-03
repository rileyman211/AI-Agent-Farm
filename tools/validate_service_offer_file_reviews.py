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
from pathlib import Path, PurePosixPath

from engine.fs_safety import checked_path
from engine.service_offer_file_reviews import FILES, validate_record
from engine.policy_context import POLICY_INPUT_PREFIX


MAX_SOURCE_BYTES = 131072
MAX_RESPONSE_BYTES = 16384
MAX_EVIDENCE_FILES = 24
MAX_EVIDENCE_CHARS = 12000
MAX_EVIDENCE_TOTAL_CHARS = 120000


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


def _response(raw: bytes, name: str, content: str, digest: str, evidence):
    try:
        value = json.loads(raw.decode('utf-8'), object_pairs_hook=_unique_pairs,
                           parse_constant=_invalid_constant)
    except UnicodeDecodeError as error:
        raise ValueError('per-file response is not UTF-8: ' + name) from error
    return validate_record(value, name, content, digest, evidence)


def _evidence(workspace: Path, names) -> tuple[dict[str, str], dict[str, str]]:
    if isinstance(names, (str, bytes)) or not isinstance(names, (list, tuple)) or len(names) > MAX_EVIDENCE_FILES:
        raise ValueError('explicit evidence source list is invalid or oversized')
    texts, hashes = {}, {}
    total = 0
    for name in names:
        if (not isinstance(name, str) or not name
                or str(PurePosixPath(name)) != name or '\\' in name
                or '..' in PurePosixPath(name).parts or len(name) > 240
                or not name.startswith(('input/', 'intelligence/', 'plans/'))
                or name == 'input/_manifest.json' or name.startswith(POLICY_INPUT_PREFIX)
                or name in texts):
            raise ValueError('evidence source must be a distinct canonical mission source path')
        content, digest = _source(workspace, name)
        total += len(content)
        if len(content) > MAX_EVIDENCE_CHARS or total > MAX_EVIDENCE_TOTAL_CHARS:
            raise ValueError('explicit evidence source text exceeds bounded review input')
        texts[name], hashes[name] = content, digest
    return texts, hashes


def validate_reviews(workspace_root: Path, responses_dir: Path, *, evidence_sources=()) -> dict:
    """Return attributed *proposals* only; refuse false file/quote bindings."""
    workspace = checked_path(Path(workspace_root).absolute(), '.')
    directory = checked_path(Path(responses_dir).absolute(), '.')
    if not workspace.is_dir() or not directory.is_dir():
        raise ValueError('service-offer workspace and responses must be ordinary directories')
    sources = {name: _source(workspace, name) for name in FILES}
    evidence, evidence_hashes = _evidence(workspace, evidence_sources)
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
        value = _response(raw, name, content, digest, evidence)
        response_hashes[response_name] = _sha(raw)
        proposals.append({'path': name, 'sha256': digest, 'response_sha256': _sha(raw),
                          'findings': value['findings'], 'unknowns': value['unknowns']})
    # A concurrent source edit cannot make a previously grounded quote current.
    if {name: _source(workspace, name)[1] for name in FILES} != {
            name: digest for name, (_, digest) in sources.items()}:
        raise ValueError('service-offer file bytes changed during review validation')
    if {name: _source(workspace, name)[1] for name in evidence} != evidence_hashes:
        raise ValueError('evidence source bytes changed during review validation')
    missing = sorted(set(expected) - set(actual))
    return {'version': 1,
            'status': 'INCOMPLETE_REVIEW' if missing else 'REQUIRES_SEMANTIC_REVIEW',
            'expected_files': list(FILES), 'file_sha256': {name: row[1] for name, row in sources.items()},
            'evidence_source_sha256': evidence_hashes, 'mission_brief_verified': False,
            'missing_response_files': missing, 'response_sha256': response_hashes,
            'proposals': proposals, 'semantic_qa_passed': False, 'runtime_qa_eligible': False,
            'owner_approved': False, 'provider_execution_verified': False,
            'assurance': 'Exact quote presence and current-file SHA-256 attribution only. '
                         'Criticism soundness, source truth, live model QA, revision and approval '
                         'require independent review. Mission brief and policy context are not '
                         'available to this standalone check.'}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--workspace', type=Path, required=True)
    parser.add_argument('--responses', type=Path, required=True)
    parser.add_argument('--evidence-source', action='append', default=[],
                        help='Explicit current mission input/intelligence/plan path within --workspace; repeat as needed')
    args = parser.parse_args(argv)
    print(json.dumps(validate_reviews(args.workspace, args.responses,
                                      evidence_sources=args.evidence_source), sort_keys=True))


if __name__ == '__main__':
    main()
