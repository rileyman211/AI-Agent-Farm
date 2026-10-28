"""Complete catalog bodies in dependent offline passes, never runtime QA."""
from __future__ import annotations

import json
from pathlib import Path

from engine.policy_context import PolicyContext
from engine.provider_context import admit_ollama_prompt
from engine.runner import AGENT_PROMPTS
from tools.build_service_offer_review import EXPECTED, encoded, read, sha, sources
from tools.service_offer_policy_scope import json_policy_scopes


def compact_whitespace(data):
    """Remove only JSON whitespace outside strings; retain every token byte."""
    result = bytearray()
    quoted = escaped = False
    for byte in data:
        if quoted:
            result.append(byte)
            if escaped:
                escaped = False
            elif byte == 92:
                escaped = True
            elif byte == 34:
                quoted = False
        elif byte == 34:
            quoted = True
            result.append(byte)
        elif byte not in b' \r\n\t':
            result.append(byte)
    return bytes(result)


def catalog_units(data, source_path):
    """Global root members plus every complete service object, with raw spans.

    Global projection omits the services member, whose complete records are
    delivered separately. Cross-unit dependencies are deliberately unresolved:
    no individual pass, or imported collection, is a full-policy semantic verdict.
    """
    scopes = json_policy_scopes(data)  # Strict duplicates/nonfinite/size/depth checks.
    text = data.decode('utf-8-sig')
    value = json.loads(text)
    if (not isinstance(value, dict) or not isinstance(value.get('services'), list)
            or not value['services'] or any(not isinstance(s, dict) for s in value['services'])):
        raise ValueError('complete catalog units require nonempty service objects')
    decoder = json.JSONDecoder()
    bom = 3 if data.startswith(b'\xef\xbb\xbf') else 0
    offsets = [bom]
    for char in text:
        offsets.append(offsets[-1] + len(char.encode('utf-8')))

    def whitespace(pos):
        while pos < len(text) and text[pos] in ' \r\n\t':
            pos += 1
        return pos

    def span(pointer, start, end):
        return {'pointer': pointer, 'start_byte': start, 'end_byte': end,
                'sha256': sha(data[start:end])}

    cursor = whitespace(whitespace(0) + 1)
    globals_parts, global_spans = [], []
    for _ in value:
        start = cursor
        key, cursor = decoder.raw_decode(text, cursor)
        cursor = whitespace(cursor)
        if text[cursor] != ':':
            raise ValueError('catalog property position mismatch')
        _, end = decoder.raw_decode(text, whitespace(cursor + 1))
        if key != 'services':
            first, last = offsets[start], offsets[end]
            globals_parts.append(data[first:last])
            global_spans.append(span('/' + key.replace('~', '~0').replace('/', '~1'), first, last))
        cursor = whitespace(end)
        if cursor < len(text) and text[cursor] == ',':
            cursor = whitespace(cursor + 1)
    bodies = [('globals', b'{' + b','.join(globals_parts) + b'}', global_spans)]
    index = {row['pointer']: row for row in scopes}
    for i in range(len(value['services'])):
        pointer = f'/services/{i}'
        row = index[pointer]
        first, last = row['start_byte'], row['end_byte']
        bodies.append((f'service-{i}', data[first:last], [span(pointer, first, last)]))
    units = []
    for name, body, spans in bodies:
        body = compact_whitespace(body)
        units.append(({'id': name, 'source_path': source_path, 'source_sha256': sha(data),
                       'sha256': sha(body), 'source_spans': spans,
                       'encoding': 'json_whitespace_only_projection_v1'}, body))
    return units


def compile_complete_unit_requests(*, root):
    # Late import keeps the legacy exporter byte-for-byte compatible and shares
    # its existing packet/count/readback bounds rather than inventing new limits.
    from tools import build_service_offer_qa_requests as requests

    root = Path(root).resolve()
    drafts, offer_manifest = sources(root)
    workflow = json.loads(read(root, 'config/workflows/service_offer_factory.json'))
    prepared = PolicyContext(root).prepare(workflow)
    if prepared is None or list(prepared.content) != ['config/service_demand_monitor.json']:
        raise ValueError('complete-unit protocol requires the supported pinned catalog only')
    source_path = 'config/service_demand_monitor.json'
    units = catalog_units(prepared.content[source_path], source_path)
    if len(units) * len(EXPECTED) > requests.MAX_REQUESTS:
        raise ValueError('complete unit/output coverage exceeds bounded request count')
    stage = next(row for row in workflow['stages'] if row['id'] == 'qa')
    binding = {'version': 2, 'request_mode': 'complete_units',
               'workflow_id': workflow['id'], 'stage_id': stage['id'],
               'policy_manifest': prepared.manifest, 'offer_manifest': offer_manifest,
               'watchdog_prompt_sha256': sha(AGENT_PROMPTS['watchdog'].encode()),
               'policy_scope_index': {source_path: {r['pointer']: r for r in json_policy_scopes(prepared.content[source_path])}},
               'policy_unit_index': {meta['id']: meta for meta, _ in units},
               'budget': admit_ollama_prompt('', 'UNEXECUTED_QA_REQUEST', env={})}
    binding_sha = sha(encoded(binding))
    payloads, rows = {}, []
    for output in EXPECTED:
        group = [f'requests/{len(rows) + i + 1:04d}.txt' for i in range(len(units))]
        for path, (meta, body) in zip(group, units):
            prompt = (AGENT_PROMPTS['watchdog'] + '\n' + stage['instructions'] + '\n'
                      'OFFLINE UNIT PASS; NOT RUNTIME QA. Findings/unknowns only, never PASS or approval. '
                      'All policy units for this output remain required. Do not infer absent rules, '
                      'mission evidence or cross-file consistency. Imported responses cannot certify QA.\n'
                      f'BINDING {binding_sha}\nUNIT {meta["id"]}\n'
                      'BEGIN COMPLETE POLICY UNIT\n' + body.decode('utf-8') +
                      '\nEND COMPLETE POLICY UNIT\n'
                      f'BEGIN COMPLETE OUTPUT {output}\n' + drafts[output].decode('utf-8') +
                      '\nEND COMPLETE OUTPUT\n')
            admission = admit_ollama_prompt(prompt, 'UNEXECUTED_QA_REQUEST', env={})
            data = prompt.encode('utf-8')
            payloads[path] = data
            rows.append({'path': path, 'policy_unit_id': meta['id'],
                         'source_path': source_path, 'source_sha256': meta['source_sha256'],
                         'policy_unit_sha256': meta['sha256'], 'output_path': output,
                         'output_sha256': sha(drafts[output]), 'output_bytes': len(drafts[output]),
                         'required_peer_requests': [peer for peer in group if peer != path],
                         'prompt_sha256': sha(data), 'admission': admission})
    manifest = {'version': 2, 'status': 'UNEXECUTED_COMPLETE_UNIT_REQUEST_CANDIDATES',
                'binding': binding, 'binding_sha256': binding_sha, 'requests': rows,
                'mechanical_policy_output_pair_coverage': True,
                'runtime_qa_eligible': False, 'semantic_qa_passed': False,
                'provider_called': False, 'owner_approved': False,
                'assurance': 'Complete catalog bodies in dependent offline passes only. '
                             'Global projection omits services; each complete service is a separate required pass. '
                             'Cross-unit dependencies, live source/mission evidence and cross-file semantics '
                             'remain unverified. No imported collection can establish runtime QA or approval.'}
    payloads[requests.MANIFEST] = (json.dumps(manifest, sort_keys=True, separators=(',', ':'),
                                             ensure_ascii=False, allow_nan=False) + '\n').encode()
    if any(len(data) > 131072 for data in payloads.values()):
        raise ValueError('request packet member exceeds the bounded readback limit')
    if sum(map(len, payloads.values())) > requests.MAX_PACKET_BYTES:
        raise ValueError('complete request packet exceeds bounded total bytes')
    return payloads, manifest
