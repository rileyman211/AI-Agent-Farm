"""Partial findings must carry source-derived scope, without implying QA."""
import json
import random
import unittest
from unittest.mock import patch

from tools import build_service_offer_qa_requests as requests
from tools.service_offer_policy_scope import fragment_scopes, json_policy_scopes
from tests import test_service_offer_qa_requests as fixtures


class ServiceOfferPolicyScopeTests(unittest.TestCase):
    def fixture(self):
        case = fixtures.ServiceOfferQARequestTests(methodName='runTest')
        case.setUp()
        self.addCleanup(case.doCleanups)
        return case

    def test_actual_requests_include_every_overlapping_container_and_identity(self):
        case = self.fixture()
        payloads, manifest = requests.compile_requests(root=case.root)
        data = (case.root / 'config/service_demand_monitor.json').read_bytes()
        scopes = json_policy_scopes(data)
        self.assertLessEqual(len(manifest['requests']), 128)
        for row in manifest['requests']:
            expected = fragment_scopes(scopes, row['start_byte'], row['end_byte'])
            self.assertIn('policy_scope', row)
            index = manifest['binding']['policy_scope_index'][row['source_path']]
            self.assertEqual([index[p] for p in row['policy_scope']], expected)
            self.assertIn(b'"policy_scope":', payloads[row['path']])
            marker = 'HOST JSON CONTAINER SCOPE (source labels only; other rule bodies may be absent): '
            labels = next(line[len(marker):] for line in payloads[row['path']].decode().splitlines()
                          if line.startswith(marker))
            self.assertEqual(json.loads(labels), expected)
            self.assertLessEqual(len(payloads[row['path']]), 6912)
            self.assertLessEqual(row['end_byte'] - row['start_byte'], 1024)
        index = manifest['binding']['policy_scope_index']['config/service_demand_monitor.json']
        self.assertTrue(any(any(index[p].get('identity', {}).get('id') == 'local_promo_copy'
                                for p in row['policy_scope']) for row in manifest['requests']))
        self.assertFalse(manifest['runtime_qa_eligible'])
        self.assertFalse(manifest['semantic_qa_passed'])

    def test_unicode_bom_escaped_pointer_names_and_exact_source_spans(self):
        value = {'a~/界': [{'id': 'service-é', 'name': 'A "name"', 'rules': ['one', 'two']}]}
        data = b'\xef\xbb\xbf' + json.dumps(value, ensure_ascii=False, indent=2).encode() + b'\r\n'
        rows = json_policy_scopes(data)
        pointers = {row['pointer']: row for row in rows}
        self.assertIn('/a~0~1界/0/rules', pointers)
        item = pointers['/a~0~1界/0']
        self.assertEqual(json.loads(data[item['start_byte']:item['end_byte']]), value['a~/界'][0])
        self.assertEqual(item['identity'], {'id': 'service-é', 'name': 'A "name"'})
        root = pointers['']
        self.assertEqual(root['start_byte'], 3)
        self.assertEqual(json.loads(data[root['start_byte']:root['end_byte']]), value)
        self.assertNotIn('identity', pointers['/a~0~1界/0/rules'])
        self.assertNotIn(item, fragment_scopes(rows, item['end_byte'], len(data)))

    def test_mid_record_fragment_keeps_identity_absent_from_its_source_slice(self):
        case = self.fixture()
        payloads, manifest = requests.compile_requests(root=case.root)
        data = (case.root / 'config/service_demand_monitor.json').read_bytes()
        index = manifest['binding']['policy_scope_index']['config/service_demand_monitor.json']
        pointer = next(p for p, r in index.items() if r.get('identity', {}).get('id') == 'local_promo_copy')
        middle = [r for r in manifest['requests'] if pointer in r['policy_scope']
                  and b'local_promo_copy' not in data[r['start_byte']:r['end_byte']]]
        self.assertTrue(middle, 'actual policy must exercise identity absent from partial source text')
        for row in middle:
            self.assertIn(b'"id":"local_promo_copy"', payloads[row['path']])

    def test_scope_table_tampering_rejects_on_saved_packet_readback(self):
        case = self.fixture()
        requests.build_requests(case.target, root=case.root)
        path = case.target / requests.MANIFEST
        value = json.loads(path.read_text())
        table = value['binding']['policy_scope_index']['config/service_demand_monitor.json']
        item = next(r for r in table.values() if r.get('identity', {}).get('id') == 'local_promo_copy')
        item['identity']['id'] = 'wrong_service'
        path.write_text(json.dumps(value))
        with self.assertRaises(ValueError):
            requests.verify_requests(case.target, root=case.root)

    def test_adaptive_fragment_count_refuses_before_writing_at_unchanged_bound(self):
        case = self.fixture()
        # The original unsized line fragments need63requests. Scope-bearing
        # admission requires more, so this exercises the incremental guard.
        with patch('tools.build_service_offer_qa_requests.MAX_REQUESTS', 64):
            with self.assertRaisesRegex(ValueError, 'request count'):
                requests.build_requests(case.target, root=case.root)
        self.assertFalse(case.target.exists())

    def test_malformed_duplicate_nonfinite_or_unbounded_structure_refuses(self):
        for data in (b'{"id":1,"id":2}', b'{"v":NaN}', b'{} trailing', b'{', b'', b'[]' * 20000):
            with self.subTest(data=data[:30]), self.assertRaises(ValueError):
                json_policy_scopes(data)
        with patch('tools.service_offer_policy_scope.MAX_SCOPE_DEPTH', 1):
            with self.assertRaisesRegex(ValueError, 'structure'):
                json_policy_scopes(b'{"a":{"b":{}}}')
        with patch('tools.service_offer_policy_scope.MAX_SCOPE_NODES', 2):
            with self.assertRaisesRegex(ValueError, 'structure'):
                json_policy_scopes(b'[1,2]')

    def test_varied_nested_source_spans_match_independent_json_values(self):
        rng = random.Random(690)

        def value(depth):
            if depth == 0 or rng.randrange(3) == 0:
                return rng.choice([None, True, 17, 'é 界 " \\ \n'])
            if rng.randrange(2):
                return [value(depth - 1) for _ in range(rng.randrange(4))]
            return {key: value(depth - 1) for key in ['id', 'a~/界', '0'][:rng.randrange(4)]}

        for _ in range(40):
            original = {'root': value(4)}
            data = json.dumps(original, ensure_ascii=False, indent=2).encode()
            rows = json_policy_scopes(data)
            for row in rows:
                subtree = original
                for token in row['pointer'].split('/')[1:]:
                    token = token.replace('~1', '/').replace('~0', '~')
                    subtree = subtree[int(token)] if isinstance(subtree, list) else subtree[token]
                self.assertEqual(json.loads(data[row['start_byte']:row['end_byte']]), subtree)
                self.assertEqual(row['kind'], 'object' if isinstance(subtree, dict) else 'array')

    def test_minimum_scoped_line_refuses_before_any_packet_writes(self):
        case = self.fixture()
        with patch('tools.build_service_offer_qa_requests.fragment_scopes',
                   return_value=[{'pointer': 'x' * 8000}]):
            with self.assertRaises(requests.ProviderContextError):
                requests.build_requests(case.target, root=case.root)
        self.assertFalse(case.target.exists())


if __name__ == '__main__':
    unittest.main()
