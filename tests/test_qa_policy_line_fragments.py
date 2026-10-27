"""Partial JSON review requests preserve lexical values without claiming QA."""
import json
import unittest
from unittest.mock import patch

from tools import build_service_offer_qa_requests as requests
from tools.build_service_offer_review import EXPECTED
from tests import test_service_offer_qa_requests as fixtures


def quoted_cuts(data, boundaries):
    quoted = escaped = False
    bad = []
    for index, byte in enumerate(data):
        if index in boundaries and quoted:
            bad.append(index)
        if escaped:
            escaped = False
        elif byte == 92 and quoted:
            escaped = True
        elif byte == 34:
            quoted = not quoted
    return bad


class QAPolicyLineFragmentTests(unittest.TestCase):
    def fixture(self):
        case = fixtures.ServiceOfferQARequestTests(methodName='runTest')
        case.setUp()
        self.addCleanup(case.doCleanups)
        return case

    def test_current_catalog_never_cuts_a_quoted_json_value(self):
        case = self.fixture()
        payloads, manifest = requests.compile_requests(root=case.root)
        data = (case.root / 'config/service_demand_monitor.json').read_bytes()
        for output in EXPECTED:
            rows = [r for r in manifest['requests'] if r['output_path'] == output]
            self.assertEqual(b''.join(data[r['start_byte']:r['end_byte']] for r in rows), data)
            cuts = {r['end_byte'] for r in rows[:-1]}
            self.assertEqual(quoted_cuts(data, cuts), [])
            for row in rows:
                self.assertLessEqual(row['end_byte'] - row['start_byte'], requests.POLICY_PART_BYTES)
                self.assertLessEqual(len(payloads[row['path']]), 6912)
        self.assertFalse(manifest['runtime_qa_eligible'])
        self.assertFalse(manifest['semantic_qa_passed'])
        self.assertFalse(manifest['provider_called'])

    def test_crlf_unicode_escaped_quotes_and_eof_are_lossless(self):
        value = {'rules': ['Café 界 with "quotes" and a \\ path', 'Two\nlogical lines', 'END']}
        data = json.dumps(value, ensure_ascii=False, indent=2).replace('\n', '\r\n').encode()
        bound = max(map(len, data.splitlines(keepends=True)))
        parts = requests.split_policy(data, 'config/fixture.json', bound)
        self.assertGreater(len(parts), 1)
        self.assertEqual(b''.join(part for _, _, part in parts), data)
        self.assertEqual(quoted_cuts(data, {end for _, end, _ in parts[:-1]}), [])
        prior = 0
        for start, end, part in parts:
            self.assertEqual(start, prior)
            self.assertEqual(data[start:end], part)
            self.assertLessEqual(len(part), bound)
            part.decode('utf-8')
            prior = end

    def test_oversized_json_line_refuses_without_splitting_or_reformatting(self):
        for data in (json.dumps({'rule': 'x' * 1200}).encode(),
                     json.dumps({'rule': '界' * 400}, ensure_ascii=False, indent=2).encode()):
            with self.subTest(bytes=len(data)):
                with self.assertRaisesRegex(ValueError, 'JSON policy line'):
                    requests.split_policy(data, 'config/fixture.json')
        for bound in (True, 0, 3):
            with self.assertRaises(ValueError):
                requests.split_policy(b'{}', 'config/fixture.json', bound)
        with self.assertRaises(UnicodeDecodeError):
            requests.split_policy(b'\xff', 'config/fixture.json')

    def test_non_json_policy_keeps_explicit_partial_utf8_contract(self):
        data = ('partial prose 界 ' * 200).encode()
        self.assertEqual(requests.split_policy(data, 'docs/fixture.md', 101), requests.split_utf8(data, 101))

    def test_oversized_current_source_line_refuses_before_packet_writes(self):
        case = self.fixture()
        source = case.root / 'config/service_demand_monitor.json'
        compact = json.dumps(json.loads(source.read_text()), separators=(',', ':')).encode()
        source.write_bytes(compact)
        with self.assertRaisesRegex(ValueError, 'JSON policy line'):
            requests.build_requests(case.target, root=case.root)
        self.assertFalse(case.target.exists())
        self.assertEqual(source.read_bytes(), compact)

    def test_old_byte_split_packet_cannot_be_replayed_as_current(self):
        case = self.fixture()
        with patch.object(requests, 'split_policy', side_effect=lambda data, path, limit=1024: requests.split_utf8(data, limit)):
            old = requests.build_requests(case.target, root=case.root)
        with self.assertRaises(ValueError):
            requests.verify_requests(case.target, root=case.root)
        current = requests.build_requests(case.base / 'current', root=case.root)
        self.assertNotEqual(old['packet_sha256'], current['packet_sha256'])
        self.assertFalse(current['runtime_qa_eligible'])


if __name__ == '__main__':
    unittest.main()
