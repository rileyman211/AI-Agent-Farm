"""Export lossless, bounded QA request candidates; never execute or approve them.

Fragments are partial policy context. Even complete mechanical coverage cannot
prove semantic policy application or cross-file consistency. Runtime delivery,
aggregation, cancellation/recovery and QA approval integration remain required.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import stat

from engine.fs_safety import checked_path, regular_tree
from engine.policy_context import PolicyContext, PolicyContextError
from engine.provider_context import admit_ollama_prompt, ProviderContextError
from engine.runner import AGENT_PROMPTS
from tools.build_service_offer_review import ROOT, EXPECTED, encoded, read, sha, sources


MANIFEST = 'QA_REQUEST_MANIFEST.json'
POLICY_PART_BYTES = 1024
MAX_REQUESTS = 128
MAX_PACKET_BYTES = 1048576


def split_utf8(data, limit=POLICY_PART_BYTES):
    """Return contiguous exact byte slices; never bisect a UTF-8 codepoint."""
    data.decode('utf-8')
    if type(limit) is not int or limit < 4:
        raise ValueError('fragment byte bound must be an integer >= 4')
    offset = 0
    parts = []
    while offset < len(data):
        end = min(offset + limit, len(data))
        while end < len(data) and data[end] & 0xC0 == 0x80:
            end -= 1
        fragment = data[offset:end]
        parts.append((offset, end, fragment))
        offset = end
    return parts


def split_policy(data, source_path, limit=POLICY_PART_BYTES):
    """Keep validated JSON physical lines intact, with exact byte offsets.

    Legal JSON cannot contain literal newlines inside a string. Preserving
    whole lines therefore prevents quoted instructions from being cut in half.
    These remain partial documents: object scope and rule dependencies can
    cross fragments, so lexical integrity never establishes semantic QA.
    """
    if not source_path.endswith('.json'):
        return split_utf8(data, limit)
    data.decode('utf-8')
    if type(limit) is not int or limit < 4:
        raise ValueError('fragment byte bound must be an integer >= 4')
    parts = []
    start = end = 0
    for line in data.splitlines(keepends=True):
        if len(line) > limit:
            raise ValueError('JSON policy line exceeds the fragment byte bound; '
                             'review source formatting or decompose the rule before export')
        if end - start + len(line) > limit:
            parts.append((start, end, data[start:end]))
            start = end
        end += len(line)
    if end > start:
        parts.append((start, end, data[start:end]))
    return parts


def compile_requests(*, root=ROOT):
    """Recompute from trusted complete sources, not a claimed coverage record."""
    root = Path(root).resolve()
    drafts, offer_manifest = sources(root)
    workflow = json.loads(read(root, 'config/workflows/service_offer_factory.json'))
    prepared = PolicyContext(root).prepare(workflow)
    if prepared is None:
        raise ValueError('this request protocol requires pinned workflow policies')
    stage = next(row for row in workflow['stages'] if row['id'] == 'qa')
    binding = {
        'version': 1, 'workflow_id': workflow['id'], 'stage_id': stage['id'],
        'policy_manifest': prepared.manifest, 'offer_manifest': offer_manifest,
        'watchdog_prompt_sha256': sha(AGENT_PROMPTS['watchdog'].encode()),
        'policy_part_bytes': POLICY_PART_BYTES,
        'policy_fragmentation': 'json_complete_lines_v1_other_utf8_v1',
        'budget': admit_ollama_prompt('', 'UNEXECUTED_QA_REQUEST', env={}),
    }
    binding_sha = sha(encoded(binding))
    payloads, rows, fragments = {}, [], []
    for policy in prepared.manifest['files']:
        data = prepared.content[policy['source_path']]
        for start, end, fragment in split_policy(data, policy['source_path']):
            fragments.append({
                'source_path': policy['source_path'], 'source_sha256': policy['sha256'],
                'start_byte': start, 'end_byte': end, 'sha256': sha(fragment),
                'text': fragment.decode('utf-8'),
            })
    if len(fragments) * len(EXPECTED) > MAX_REQUESTS:
        raise ValueError('complete policy/output coverage exceeds bounded request count')
    for output in EXPECTED:
        for fragment in fragments:
            path = f'requests/{len(rows) + 1:04d}.txt'
            descriptor = {key: value for key, value in fragment.items() if key != 'text'}
            descriptor.update(output_path=output, output_sha256=sha(drafts[output]),
                              output_bytes=len(drafts[output]))
            prompt = (
                AGENT_PROMPTS['watchdog'] + '\n\n' + stage['instructions'] +
                '\n\nOFFLINE REQUEST CANDIDATE: NOT A RUNTIME QA ATTEMPT.\n'
                'The policy below is PARTIAL, not an independently complete rule set. '
                'Record only specific supported findings or unknowns. Do not return PASS, '
                'approve delivery, infer missing policy, or claim cross-file consistency. '
                'Full-policy semantic aggregation and supplied-evidence review remain unimplemented.\n'
                f'SNAPSHOT BINDING: {binding_sha}\n'
                f'REQUIRED OUTPUT SET: {json.dumps(list(EXPECTED))}\n'
                f'EXACT BYTE DESCRIPTOR: {json.dumps(descriptor, sort_keys=True)}\n'
                'BEGIN PARTIAL POLICY\n' + fragment['text'] + '\nEND PARTIAL POLICY\n'
                'BEGIN COMPLETE OUTPUT\n' + drafts[output].decode('utf-8') +
                '\nEND COMPLETE OUTPUT\n'
            )
            admission = admit_ollama_prompt(prompt, 'UNEXECUTED_QA_REQUEST', env={})
            data = prompt.encode('utf-8')
            payloads[path] = data
            rows.append({**descriptor, 'path': path, 'prompt_sha256': sha(data),
                         'admission': admission})
    manifest = {
        'version': 1, 'status': 'UNEXECUTED_PARTIAL_CONTEXT_REQUEST_CANDIDATES',
        'binding': binding, 'binding_sha256': binding_sha, 'requests': rows,
        'mechanical_policy_output_pair_coverage': True,
        'runtime_qa_eligible': False, 'semantic_qa_passed': False,
        'provider_called': False, 'owner_approved': False,
        'assurance': 'Exact pinned bytes and conservative prompt budgets only. Fragments may split rules. No model retention, semantic policy application, cross-file consistency, runtime review receipt, owner approval or sale is established.',
    }
    payloads[MANIFEST] = encoded(manifest)
    if any(len(data) > 131072 for data in payloads.values()):
        raise ValueError('request packet member exceeds the bounded readback limit')
    if sum(map(len, payloads.values())) > MAX_PACKET_BYTES:
        raise ValueError('complete request packet exceeds bounded total bytes')
    return payloads, manifest


def report(payloads, manifest):
    return {
        'status': manifest['status'], 'binding_sha256': manifest['binding_sha256'],
        'request_count': len(manifest['requests']),
        'max_prompt_utf8_bytes': max(row['admission']['prompt_utf8_bytes'] for row in manifest['requests']),
        'input_allowance_utf8_bytes': manifest['binding']['budget']['max_prompt_utf8_bytes'],
        'packet_sha256': sha(encoded({path: sha(data) for path, data in sorted(payloads.items())})),
        'runtime_qa_eligible': False, 'semantic_qa_passed': False,
        'provider_called': False, 'owner_approved': False,
    }


def verify_requests(directory, *, root=ROOT):
    payloads, manifest = compile_requests(root=root)
    directory = Path(directory).absolute()
    actual = {path.relative_to(directory).as_posix() for path in regular_tree(directory, '.')}
    if actual != set(payloads):
        raise ValueError('QA request inventory differs from current sources')
    for path, expected in payloads.items():
        if read(directory, path) != expected:
            raise ValueError('QA request bytes differ from current sources: ' + path)
    return report(payloads, manifest)


def build_requests(output_dir, *, root=ROOT):
    root = Path(root).resolve()
    target = Path(output_dir)
    if not target.is_absolute():
        raise ValueError('output must be a new absolute directory')
    try:
        target.lstat()
    except FileNotFoundError:
        pass
    else:
        raise ValueError('output destination already exists; it will not be overwritten')
    for parent in target.parents:
        info = parent.lstat()
        if not stat.S_ISDIR(info.st_mode) or getattr(info, 'st_file_attributes', 0) & 0x400:
            raise ValueError('output parents must be ordinary existing directories')
    target = target.resolve()
    if target == root or root in target.parents or target in root.parents:
        raise ValueError('QA request output must be separate from source')
    payloads, _ = compile_requests(root=root)  # Refuse all budget/coverage gaps before writing.
    target.mkdir()
    for path, data in payloads.items():
        destination = target / path
        destination.parent.mkdir(exist_ok=True)
        with destination.open('xb') as stream:
            stream.write(data)
    return verify_requests(target, root=root)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output-dir', type=Path, required=True)
    parser.add_argument('--verify-only', action='store_true')
    args = parser.parse_args()
    try:
        result = verify_requests(args.output_dir) if args.verify_only else build_requests(args.output_dir)
        print(json.dumps(result, indent=2))
        return 0
    except (OSError, ValueError, RuntimeError, KeyError, TypeError, StopIteration,
            PolicyContextError, ProviderContextError) as exc:
        print(json.dumps({'ok': False, 'error': str(exc), 'runtime_qa_eligible': False}))
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
