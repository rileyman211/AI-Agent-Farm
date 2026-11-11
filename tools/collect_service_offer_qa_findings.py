"""Collect untrusted findings proposals; never certify semantic or runtime QA.

Mechanical response coverage is only a prerequisite. Policy fragments can split
rules, and the request packet omits live mission/source evidence. Even a complete
set of NO_FINDINGS responses still requires a complete semantic review.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

from engine.fs_safety import checked_path
from engine.service_offer_file_reviews import _unsupported_live_price_allegation
from tools.build_service_offer_qa_requests import compile_requests, verify_requests, MANIFEST
from tools.build_service_offer_review import ROOT, encoded, read, sha


MAX_RESPONSE_BYTES = 16384
MAX_RESPONSE_TOTAL_BYTES = 1048576
MAX_ITEMS = 8
MAX_TEXT_CHARS = 2000
FIELDS = {'version', 'request_path', 'binding_sha256', 'prompt_sha256',
          'outcome', 'findings', 'unknowns'}


def unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('duplicate findings response field')
        result[key] = value
    return result


def mission_evidence(packet_dir, row):
    """Only files actually delivered in this request can ground its findings."""
    paths = [row['output_path'], *row.get('source_paths', [])]
    evidence = {path: read(Path(packet_dir), 'mission_files/' + path).decode('utf-8')
                for path in paths}
    if 'policy_unit_id' in row:
        prompt = read(Path(packet_dir), row['path']).decode('utf-8')
        start = 'BEGIN COMPLETE POLICY UNIT\n'
        end = '\nEND COMPLETE POLICY UNIT\n'
        if prompt.count(start) != 1 or prompt.count(end) != 1:
            raise ValueError('current policy unit evidence boundary is missing')
        evidence[row['source_path']] = prompt.split(start, 1)[1].split(end, 1)[0]
    return evidence


def parse_response(raw, row, binding, *, evidence=None):
    def invalid_constant(value):
        raise ValueError('nonfinite findings response value')

    value = json.loads(raw.decode('utf-8'), object_pairs_hook=unique_pairs,
                       parse_constant=invalid_constant)
    if not isinstance(value, dict) or set(value) != FIELDS:
        raise ValueError('findings response fields differ from the proposal contract')
    if (type(value['version']) is not int or value['version'] != 1
            or value['request_path'] != row['path']
            or value['binding_sha256'] != binding
            or value['prompt_sha256'] != row['prompt_sha256']):
        raise ValueError('findings response does not bind the exact current request')
    def valid_text(item):
        return (isinstance(item, str) and bool(item.strip())
                and len(item) <= MAX_TEXT_CHARS
                and not any(ord(c) < 32 and c not in '\n\t' for c in item))

    for key in ('findings', 'unknowns'):
        items = value[key]
        if not isinstance(items, list) or len(items) > MAX_ITEMS:
            raise ValueError('findings response text is empty, invalid or oversized')
        for item in items:
            if key == 'findings' and evidence is not None:
                if (not isinstance(item, dict)
                        or set(item) != {'evidence_path', 'evidence_quote', 'text'}
                        or not valid_text(item['text'])
                        or not valid_text(item['evidence_quote'])
                        or len(item['evidence_quote']) > 500
                        or not isinstance(item['evidence_path'], str)
                        or item['evidence_path'] not in evidence
                        or item['evidence_quote'] not in evidence[item['evidence_path']]):
                    raise ValueError('mission finding lacks an exact quote from its named current file')
                if _unsupported_live_price_allegation(item['evidence_quote'], item['text']):
                    raise ValueError('live-price allegation lacks supporting quotation')
            elif not valid_text(item):
                raise ValueError('findings response text is empty, invalid or oversized')
    expected = ('FINDINGS' if value['findings'] else
                'UNKNOWN' if value['unknowns'] else 'NO_FINDINGS')
    if value['outcome'] != expected:
        raise ValueError('findings outcome contradicts its contents or claims an unsupported verdict')
    return value


def collect_findings(packet_dir, responses_dir, *, root=ROOT, mode='line_fragments',
                     mission_binding=None):
    # Recompute against trusted source, rather than trusting a claimed manifest.
    mission_mode = mode == 'mission_complete_units'
    packet = verify_requests(packet_dir, root=root, mode=mode, mission_binding=mission_binding)
    payloads, manifest = compile_requests(root=root, mode=mode, mission_binding=mission_binding)
    scope_index = manifest['binding']['policy_scope_index']
    if read(Path(packet_dir), MANIFEST) != payloads[MANIFEST]:
        raise ValueError('QA request sources changed during collection')
    expected = {Path(row['path']).stem + '.json': row for row in manifest['requests']}
    directory = checked_path(Path(responses_dir).absolute(), '.')
    if not directory.is_dir():
        raise ValueError('findings responses require an existing ordinary directory')
    actual = {}
    # Flat and bounded: never recursively scan an arbitrary response tree.
    with os.scandir(directory) as entries:
        for entry in entries:
            if entry.name not in expected or len(actual) >= len(expected):
                raise ValueError('unknown or replayed findings response file')
            path = checked_path(directory, entry.name)
            if not path.is_file():
                raise ValueError('findings responses must be ordinary files')
            actual[entry.name] = path
    accepted, digests, total = [], {}, 0
    for name in sorted(actual):
        with actual[name].open('rb') as stream:
            raw = stream.read(MAX_RESPONSE_BYTES + 1)
        total += len(raw)
        if not raw or len(raw) > MAX_RESPONSE_BYTES or total > MAX_RESPONSE_TOTAL_BYTES:
            raise ValueError('findings response byte limit exceeded')
        row = expected[name]
        value = parse_response(raw, row, manifest['binding_sha256'],
                               **({'evidence': mission_evidence(packet_dir, row)}
                                  if mission_mode else {}))
        digests[name] = sha(raw)
        if mission_mode and row.get('request_kind') == 'source_review':
            materials = manifest['binding']['mission_materials']
            policy_receipt = {
                'request_kind': 'source_review', 'mission_id': materials['mission_id'],
                'brief_sha256': row['brief_sha256'],
                'required_source_files': {path: materials['files'][path]
                                          for path in row['source_paths']}}
        elif mode in ('complete_units', 'mission_complete_units'):
            policy_receipt = {'request_kind': 'policy_unit',
                              'policy_unit_id': row['policy_unit_id'],
                              'policy_unit_sha256': row['policy_unit_sha256'],
                              'required_peer_requests': list(row['required_peer_requests'])}
            if mission_mode:
                policy_receipt['required_source_request'] = row['required_source_request']
        else:
            policy_receipt = {'policy_fragment_sha256': row['sha256'],
                              'policy_start_byte': row['start_byte'], 'policy_end_byte': row['end_byte'],
                              'policy_scope': list(row['policy_scope'])}
        accepted.append({'request_path': row['path'], 'output_path': row['output_path'],
                         'request_prompt_sha256': row['prompt_sha256'],
                         'response_sha256': digests[name], 'output_sha256': row['output_sha256'],
                         **({'policy_source_path': row['source_path'],
                             'policy_source_sha256': row['source_sha256']}
                            if 'source_path' in row else {}),
                         **policy_receipt,
                         'outcome': value['outcome'], 'findings': value['findings'],
                         'unknowns': value['unknowns']})
    # A response cannot launder a packet/source change during the read.
    if verify_requests(packet_dir, root=root, mode=mode, mission_binding=mission_binding) != packet:
        raise ValueError('QA request sources changed during collection')
    missing = sorted(set(expected) - set(actual))
    findings = sum(len(row['findings']) for row in accepted)
    unknowns = sum(len(row['unknowns']) for row in accepted)
    # A grounded finding is still provisional until every current source and
    # policy peer has responded and all unknowns are resolved. In particular,
    # one early finding must not look like a correction ready for FORGE.
    if mission_mode and (missing or unknowns):
        status = 'INCOMPLETE_PROPOSALS'
    elif findings:
        status = 'REVISION_PROPOSED'
    elif missing or unknowns:
        status = 'INCOMPLETE_PROPOSALS'
    else:
        status = 'REQUIRES_FINAL_SEMANTIC_REVIEW'
    report = {'version': 1, 'status': status, 'binding_sha256': manifest['binding_sha256'],
            'scope_binding_version': 4 if mission_mode else 2 if mode == 'complete_units' else 1,
            'policy_scope_index': scope_index,
            **({'policy_unit_index': manifest['binding']['policy_unit_index']}
               if mode in ('complete_units', 'mission_complete_units') else {}),
            'policy_scope_index_sha256': sha(encoded(scope_index)),
            'request_packet_sha256': packet['packet_sha256'],
            'response_inventory_sha256': sha(encoded(digests)),
            'expected_responses': len(expected), 'collected_responses': len(accepted),
            'missing_response_files': missing, 'finding_count': findings, 'unknown_count': unknowns,
            'proposals': accepted, 'runtime_qa_eligible': False, 'semantic_qa_passed': False,
            'provider_called_by_collector': False, 'provider_execution_verified': False,
            'owner_approved': False,
            'assurance': ('Current mission source and policy responses are untrusted separate proposals; '
                          'host compilation supplies missing peers and verifies each finding quote against '
                          'its named current output or delivered source, not the criticism or combined '
                          'semantic judgment. ' if mission_mode else
                          'Complete-unit bodies and required peer passes remain offline request context; '
                          'cross-unit dependency application is not verified. '
                          if mode == 'complete_units' else '') +
                         'Scope labels and content bindings are host-derived request context, '
                         'not model inspection or verification of a proposal. '
                         'Imported text is untrusted findings proposals, not observed provider execution '
                         'or semantic review. Mechanical completeness cannot certify rule dependencies, '
                         'cross-file consistency, mission evidence, runtime QA, shipping or owner approval.'}
    if mission_mode:
        materials = manifest['binding']['mission_materials']
        by_path = {row['request_path']: row for row in accepted}
        corrections = []
        for source_row in (row for row in manifest['requests']
                           if row.get('request_kind') == 'source_review'):
            output = source_row['output_path']
            policy_rows = [row for row in manifest['requests']
                           if row['output_path'] == output and 'policy_unit_id' in row]
            peers = [source_row, *policy_rows]
            corrections.append({
                'mission_id': materials['mission_id'], 'output_path': output,
                'output_sha256': source_row['output_sha256'],
                'source_request_path': source_row['path'],
                'brief_sha256': materials['brief_sha256'],
                'required_source_files': {path: materials['files'][path]
                                          for path in source_row['source_paths']},
                'required_policy_request_paths': [row['path'] for row in policy_rows],
                'missing_source_request_path': (source_row['path']
                                                if source_row['path'] not in by_path else None),
                'missing_policy_request_paths': [row['path'] for row in policy_rows
                                                 if row['path'] not in by_path],
                'missing_peer_request_paths': [row['path'] for row in peers
                                               if row['path'] not in by_path],
                'findings': [{'request_path': row['path'],
                              'request_kind': 'source_review' if row is source_row else 'policy_unit',
                              **item}
                             for row in peers if row['path'] in by_path
                             for item in by_path[row['path']]['findings']],
                'unknowns': [{'request_path': row['path'],
                              'request_kind': 'source_review' if row is source_row else 'policy_unit',
                              'text': item}
                             for row in peers if row['path'] in by_path
                             for item in by_path[row['path']]['unknowns']],
            })
        report['mission_review_coverage'] = corrections
        report['mission_corrections'] = corrections if status == 'REVISION_PROPOSED' else []
        report['corrections_ready'] = status == 'REVISION_PROPOSED'
        report['mission_id'] = materials['mission_id']
        report['mission_files'] = materials['files']
        report['mission_brief_sha256'] = materials['brief_sha256']
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--packet-dir', type=Path, required=True)
    parser.add_argument('--responses-dir', type=Path, required=True)
    parser.add_argument('--mode', choices=('line_fragments', 'complete_units'), default='line_fragments')
    args = parser.parse_args(argv)
    try:
        print(json.dumps(collect_findings(args.packet_dir, args.responses_dir, mode=args.mode), indent=2, allow_nan=False))
        return 0  # A readable collection, never a QA PASS.
    except (OSError, ValueError, RuntimeError, KeyError, TypeError) as exc:
        # Response bodies and parser error details may contain private text.
        print(json.dumps({'status': 'COLLECTION_REFUSED', 'error_kind': type(exc).__name__,
                          'runtime_qa_eligible': False, 'semantic_qa_passed': False,
                          'owner_approved': False}))
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
