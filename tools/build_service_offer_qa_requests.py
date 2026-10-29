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
from tools.service_offer_policy_scope import json_policy_scopes, fragment_scopes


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


def compile_requests(*, root=ROOT, mode='line_fragments', mission_binding=None):
    """Recompute from trusted complete sources, not a claimed coverage record."""
    if mode == 'complete_units':
        from tools.service_offer_rule_requests import compile_complete_unit_requests
        return compile_complete_unit_requests(root=root)
    if mode == 'mission_complete_units':
        if mission_binding is None:
            raise ValueError('mission request mode requires a current host mission binding')
        from tools.service_offer_rule_requests import compile_complete_unit_requests
        return compile_complete_unit_requests(root=root, mission_binding=mission_binding)
    if mode != 'line_fragments':
        raise ValueError('unknown QA request mode')
    root = Path(root).resolve()
    drafts, offer_manifest = sources(root)
    workflow = json.loads(read(root, 'config/workflows/service_offer_factory.json'))
    prepared = PolicyContext(root).prepare(workflow)
    if prepared is None:
        raise ValueError('this request protocol requires pinned workflow policies')
    stage = next(row for row in workflow['stages'] if row['id'] == 'qa')
    documents = []
    for policy in prepared.manifest['files']:
        data = prepared.content[policy['source_path']]
        parts = split_policy(data, policy['source_path'])
        scopes = json_policy_scopes(data) if policy['source_path'].endswith('.json') else []
        documents.append((policy, data, parts, scopes))
    binding = {
        'version': 1, 'workflow_id': workflow['id'], 'stage_id': stage['id'],
        'policy_manifest': prepared.manifest, 'offer_manifest': offer_manifest,
        'watchdog_prompt_sha256': sha(AGENT_PROMPTS['watchdog'].encode()),
        'policy_part_bytes': POLICY_PART_BYTES,
        'policy_fragmentation': 'json_complete_lines_v1_other_utf8_v1',
        'policy_scope_protocol': 'overlapping_json_containers_v1',
        'policy_scope_index': {policy['source_path']: {r['pointer']: r for r in scopes}
                               for policy, _, _, scopes in documents},
        'budget': admit_ollama_prompt('', 'UNEXECUTED_QA_REQUEST', env={}),
    }
    binding_sha = sha(encoded(binding))
    payloads, rows = {}, []
    if sum(len(parts) for _, _, parts, _ in documents) * len(EXPECTED) > MAX_REQUESTS:
        raise ValueError('complete policy/output coverage exceeds bounded request count')
    for output in EXPECTED:
        for policy, policy_data, _, scope_index in documents:
            start = 0
            while start < len(policy_data):
                if len(rows) >= MAX_REQUESTS:
                    raise ValueError('complete policy/output coverage exceeds bounded request count')
                # Greedily keep the largest bounded whole-line fragment whose
                # complete labels and output fit. Neither labels nor source text
                # are truncated to rescue an otherwise oversized request.
                first = split_policy(policy_data[start:], policy['source_path'])[0][2]
                ends = [len(first)]
                if policy['source_path'].endswith('.json'):
                    ends = []
                    total = 0
                    for line in first.splitlines(keepends=True):
                        total += len(line)
                        ends.append(total)
                for relative_end in reversed(ends):
                    end = start + relative_end
                    fragment = policy_data[start:end]
                    scopes = fragment_scopes(scope_index, start, end) if scope_index else []
                    descriptor = {
                        'source_path': policy['source_path'], 'source_sha256': policy['sha256'],
                        'start_byte': start, 'end_byte': end, 'sha256': sha(fragment),
                        'policy_scope': [row['pointer'] for row in scopes],
                        'output_path': output, 'output_sha256': sha(drafts[output]),
                        'output_bytes': len(drafts[output]),
                    }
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
                        'HOST JSON CONTAINER SCOPE (source labels only; other rule bodies may be absent): '
                        + json.dumps(scopes, sort_keys=True, separators=(',', ':')) + '\n'
                        'BEGIN PARTIAL POLICY\n' + fragment.decode('utf-8') + '\nEND PARTIAL POLICY\n'
                        'BEGIN COMPLETE OUTPUT\n' + drafts[output].decode('utf-8') +
                        '\nEND COMPLETE OUTPUT\n'
                    )
                    try:
                        admission = admit_ollama_prompt(prompt, 'UNEXECUTED_QA_REQUEST', env={})
                    except ProviderContextError:
                        if relative_end == ends[0]:
                            raise
                        continue
                    break
                path = f'requests/{len(rows) + 1:04d}.txt'
                data = prompt.encode('utf-8')
                payloads[path] = data
                rows.append({**descriptor, 'path': path, 'prompt_sha256': sha(data),
                             'admission': admission})
                start = end
    manifest = {
        'version': 1, 'status': 'UNEXECUTED_PARTIAL_CONTEXT_REQUEST_CANDIDATES',
        'binding': binding, 'binding_sha256': binding_sha, 'requests': rows,
        'mechanical_policy_output_pair_coverage': True,
        'runtime_qa_eligible': False, 'semantic_qa_passed': False,
        'provider_called': False, 'owner_approved': False,
        'assurance': 'Exact pinned bytes and conservative prompt budgets only. Fragments may split rules. No model retention, semantic policy application, cross-file consistency, runtime review receipt, owner approval or sale is established.',
    }
    # Shared scope tables and compact deterministic JSON retain every fact
    # within the unchanged manifest readback limit, without repeating labels.
    payloads[MANIFEST] = (json.dumps(manifest, sort_keys=True, separators=(',', ':'),
                                     ensure_ascii=False, allow_nan=False) + '\n').encode()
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


def verify_requests(directory, *, root=ROOT, mode='line_fragments', mission_binding=None):
    payloads, manifest = compile_requests(root=root, mode=mode, mission_binding=mission_binding)
    directory = Path(directory).absolute()
    actual = {path.relative_to(directory).as_posix() for path in regular_tree(directory, '.')}
    if actual != set(payloads):
        raise ValueError('QA request inventory differs from current sources')
    for path, expected in payloads.items():
        if read(directory, path) != expected:
            raise ValueError('QA request bytes differ from current sources: ' + path)
    return report(payloads, manifest)


def build_requests(output_dir, *, root=ROOT, mode='line_fragments', mission_binding=None):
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
    payloads, _ = compile_requests(root=root, mode=mode, mission_binding=mission_binding)  # Refuse gaps before writing.
    target.mkdir()
    for path, data in payloads.items():
        destination = checked_path(target, path)
        destination.parent.mkdir(parents=True, exist_ok=True)
        with destination.open('xb') as stream:
            stream.write(data)
    return verify_requests(target, root=root, mode=mode, mission_binding=mission_binding)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output-dir', type=Path, required=True)
    parser.add_argument('--verify-only', action='store_true')
    parser.add_argument('--mode', choices=('line_fragments', 'complete_units'), default='line_fragments')
    args = parser.parse_args()
    try:
        result = (verify_requests(args.output_dir, mode=args.mode) if args.verify_only
                  else build_requests(args.output_dir, mode=args.mode))
        print(json.dumps(result, indent=2))
        return 0
    except (OSError, ValueError, RuntimeError, KeyError, TypeError, StopIteration,
            PolicyContextError, ProviderContextError) as exc:
        print(json.dumps({'ok': False, 'error': str(exc), 'runtime_qa_eligible': False}))
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
