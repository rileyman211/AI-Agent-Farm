"""Complete policy bodies fit in separate dependent passes, never runtime QA."""
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from engine.runner import AGENT_PROMPTS
from tests import test_service_offer_qa_requests as fixtures
from tools import build_service_offer_qa_requests as requests
from tools.build_service_offer_review import EXPECTED, sha
from tools.collect_service_offer_qa_findings import collect_findings


MODE = 'complete_units'


class ServiceOfferRuleUnitTests(unittest.TestCase):
    def setUp(self):
        self.fixture = fixtures.ServiceOfferQARequestTests(methodName='runTest')
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.root, self.target = self.fixture.root, self.fixture.target

    def test_compact_role_prompt_retains_review_and_approval_guards(self):
        prompt = AGENT_PROMPTS['watchdog']
        for required in (
            'PHYSICAL workspace', 'required stage source', 'unreviewed required text forbids PASS',
            'PDF/PNG/ZIP bytes or metadata', 'openability and archive consistency',
            'factual support and customer usefulness', 'observed evidence',
            'explicit human approval precede SHIPPING',
        ):
            self.assertIn(required, prompt)

    def test_actual_all_global_fields_and_five_complete_services_fit_with_dependencies(self):
        payloads, manifest = requests.compile_requests(root=self.root, mode=MODE)
        source = (self.root / 'config/service_demand_monitor.json').read_bytes()
        catalog = json.loads(source)
        units = manifest['binding']['policy_unit_index']
        self.assertEqual(len(units), 6)
        self.assertEqual(len(manifest['requests']), 6 * len(EXPECTED))
        for output in EXPECTED:
            rows = [r for r in manifest['requests'] if r['output_path'] == output]
            self.assertEqual(len(rows), 6)
            bodies = []
            for row in rows:
                prompt = payloads[row['path']]
                body = prompt.split(b'BEGIN COMPLETE POLICY UNIT\n', 1)[1].split(b'\nEND COMPLETE POLICY UNIT', 1)[0]
                bodies.append(json.loads(body))
                unit = units[row['policy_unit_id']]
                self.assertEqual(sha(body), unit['sha256'])
                for span in unit['source_spans']:
                    self.assertEqual(sha(source[span['start_byte']:span['end_byte']]), span['sha256'])
                self.assertEqual(set(row['required_peer_requests']), {r['path'] for r in rows} - {row['path']})
                self.assertIn(AGENT_PROMPTS['watchdog'].encode(), prompt)
                self.assertIn((self.root / fixtures.PACKET / output).read_bytes(), prompt)
                self.assertLessEqual(len(prompt), 6912)
            self.assertEqual(bodies[0], {k:v for k,v in catalog.items() if k != 'services'})
            self.assertEqual(bodies[1:], catalog['services'])
        self.assertFalse(manifest['runtime_qa_eligible'])
        self.assertFalse(manifest['semantic_qa_passed'])

    def test_saved_packet_readback_rejects_dependency_body_and_source_drift(self):
        requests.build_requests(self.target, root=self.root, mode=MODE)
        self.assertFalse(requests.verify_requests(self.target, root=self.root, mode=MODE)['provider_called'])
        path = self.target / requests.MANIFEST
        original = path.read_bytes()
        value = json.loads(original); value['requests'][0]['required_peer_requests'] = []
        path.write_text(json.dumps(value))
        with self.assertRaises(ValueError): requests.verify_requests(self.target, root=self.root, mode=MODE)
        path.write_bytes(original)
        prompt = self.target / 'requests/0001.txt'; data = prompt.read_bytes()
        prompt.write_bytes(data.replace(b'production_rules', b'production_rulez'))
        with self.assertRaises(ValueError): requests.verify_requests(self.target, root=self.root, mode=MODE)
        prompt.write_bytes(data)
        policy = self.root / 'config/service_demand_monitor.json'
        policy.write_bytes(policy.read_bytes() + b'\n')
        with self.assertRaises(ValueError): requests.verify_requests(self.target, root=self.root, mode=MODE)

    def test_all_no_findings_still_cannot_approve_and_missing_peer_is_incomplete(self):
        requests.build_requests(self.target, root=self.root, mode=MODE)
        _, manifest = requests.compile_requests(root=self.root, mode=MODE)
        responses = self.fixture.base / 'responses'; responses.mkdir()
        for row in manifest['requests']:
            value = {'version':1, 'request_path':row['path'], 'binding_sha256':manifest['binding_sha256'],
                     'prompt_sha256':row['prompt_sha256'], 'outcome':'NO_FINDINGS', 'findings':[], 'unknowns':[]}
            (responses / (Path(row['path']).stem + '.json')).write_text(json.dumps(value))
        report = collect_findings(self.target, responses, root=self.root, mode=MODE)
        self.assertEqual(report['status'], 'REQUIRES_FINAL_SEMANTIC_REVIEW')
        self.assertEqual(report['policy_unit_index'], manifest['binding']['policy_unit_index'])
        self.assertEqual(report['proposals'][0]['required_peer_requests'], manifest['requests'][0]['required_peer_requests'])
        for k in ['runtime_qa_eligible','semantic_qa_passed','provider_execution_verified','owner_approved']:
            self.assertFalse(report[k])
        (responses / '0002.json').unlink()
        self.assertEqual(collect_findings(self.target, responses, root=self.root, mode=MODE)['status'], 'INCOMPLETE_PROPOSALS')
        path = responses / '0001.json'; value = json.loads(path.read_text()); value['outcome'] = 'PASS'; path.write_text(json.dumps(value))
        with self.assertRaises(ValueError): collect_findings(self.target, responses, root=self.root, mode=MODE)

    def test_oversized_complete_unit_and_request_count_refuse_before_writes(self):
        with patch.dict(AGENT_PROMPTS, watchdog=AGENT_PROMPTS['watchdog'] + 'x' * 7000):
            with self.assertRaises(requests.ProviderContextError):
                requests.build_requests(self.target, root=self.root, mode=MODE)
        self.assertFalse(self.target.exists())
        with patch.object(requests, 'MAX_REQUESTS', 40):
            with self.assertRaisesRegex(ValueError, 'request count'):
                requests.build_requests(self.target, root=self.root, mode=MODE)
        self.assertFalse(self.target.exists())

    def test_unit_extraction_preserves_escaped_strings_and_number_lexemes(self):
        from tools.service_offer_rule_requests import catalog_units
        # Use json.dumps for a quoted-string edge case alongside raw numeric tokens.
        data = b'{"limit":1e+03,"text":' + json.dumps('a " \\ \u00e9').encode() + b',"services":[{"id":"one","n":-0.00}]}'
        units = catalog_units(data, 'config/service_demand_monitor.json')
        self.assertIn(b'1e+03', units[0][1]); self.assertIn(b'-0.00', units[1][1])
        self.assertEqual(json.loads(units[0][1])['text'], 'a " \\ \u00e9')
        for invalid in [b'{"services":[],"x":1,"x":2}', b'{"services":[1]}', b'{"services":null}']:
            with self.assertRaises(ValueError): catalog_units(invalid, 'config/service_demand_monitor.json')


if __name__ == '__main__':
    unittest.main()
