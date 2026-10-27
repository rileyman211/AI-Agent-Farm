"""Source-derived JSON container labels, never complete-rule or QA evidence."""
from __future__ import annotations

import json
from engine.policy_context import MAX_POLICY_FILE_BYTES, PolicyContext


MAX_SCOPE_DEPTH = 32
MAX_SCOPE_NODES = 4096


def json_policy_scopes(data):
    """Index exact source container spans and JSON pointers without rewriting.

    Container identity labels are copied from string id/name fields only. They
    describe the full source object, not facts reviewed in a partial fragment.
    """
    if not data or len(data) > MAX_POLICY_FILE_BYTES:
        raise ValueError('JSON scope source exceeds the bounded policy file size')
    text = data.decode('utf-8')
    offsets = [0]
    for char in text:
        offsets.append(offsets[-1] + len(char.encode('utf-8')))

    def invalid(value):
        raise ValueError('nonfinite JSON scope source')

    decoder = json.JSONDecoder(object_pairs_hook=PolicyContext._json_pairs, parse_constant=invalid)
    records = []
    nodes = 0

    def whitespace(pos):
        while pos < len(text) and text[pos] in ' \t\r\n':
            pos += 1
        return pos

    def pointer(path):
        return ''.join('/' + str(part).replace('~', '~0').replace('/', '~1') for part in path)

    def walk(pos, path, depth):
        nonlocal nodes
        nodes += 1
        if depth > MAX_SCOPE_DEPTH or nodes > MAX_SCOPE_NODES:
            raise ValueError('JSON scope source exceeds bounded structure limits')
        pos = whitespace(pos)
        value, end = decoder.raw_decode(text, pos)
        if isinstance(value, (dict, list)):
            row = {'pointer': pointer(path), 'kind': 'object' if isinstance(value, dict) else 'array',
                   'start_byte': offsets[pos], 'end_byte': offsets[end]}
            if isinstance(value, dict):
                labels = {key: value[key] for key in ('id', 'name') if isinstance(value.get(key), str)}
                if labels:
                    row['identity'] = labels
            records.append(row)
            cursor = whitespace(pos + 1)
            if isinstance(value, dict):
                for index in range(len(value)):
                    key, cursor = decoder.raw_decode(text, cursor)
                    cursor = whitespace(cursor)
                    if text[cursor] != ':':
                        raise ValueError('JSON scope property position mismatch')
                    cursor = whitespace(walk(cursor + 1, (*path, key), depth + 1))
                    if index + 1 < len(value):
                        if text[cursor] != ',':
                            raise ValueError('JSON scope member position mismatch')
                        cursor = whitespace(cursor + 1)
            else:
                for index in range(len(value)):
                    cursor = whitespace(walk(cursor, (*path, index), depth + 1))
                    if index + 1 < len(value):
                        if text[cursor] != ',':
                            raise ValueError('JSON scope element position mismatch')
                        cursor = whitespace(cursor + 1)
            if cursor + 1 != end:
                raise ValueError('JSON scope container position mismatch')
        return end

    try:
        start = len(text) - len(text.lstrip('\ufeff'))
        end = walk(start, (), 0)
        if whitespace(end) != len(text):
            raise ValueError('JSON scope source has trailing data')
    except (RecursionError, IndexError) as exc:
        raise ValueError('JSON scope source cannot be indexed within structural bounds') from exc
    return records


def fragment_scopes(records, start, end):
    """Return every container intersecting a half-open exact source fragment."""
    if type(start) is not int or type(end) is not int or start < 0 or end <= start:
        raise ValueError('invalid JSON scope fragment byte range')
    return [row for row in records if row['start_byte'] < end and row['end_byte'] > start]
