"""Offline proposals cannot become semantic/runtime approval through coverage."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from tools.build_service_offer_qa_requests import build_requests, compile_requests
from tools.build_service_offer_review import ROOT, PACKET
from tools.build_service_offer_review import sha, encoded
from tools.collect_service_offer_qa_findings import collect_findings
from tools.collect_service_offer_qa_findings import parse_response


class ServiceOfferQAFindingTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.root = self.base / 'project'
        shutil.copytree(ROOT / PACKET, self.root / PACKET)
        for name in ('service_demand_monitor.json', 'workflows/service_offer_factory.json'):
            target = self.root / 'config' / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ROOT / 'config' / name, target)
        self.packet = self.base / 'requests'
        build_requests(self.packet, root=self.root)
        _, self.manifest = compile_requests(root=self.root)
        self.responses = self.base / 'responses'
        self.responses.mkdir()

    def response(self, index=0, *, findings=None, unknowns=None):
        row = self.manifest['requests'][index]
        findings, unknowns = findings or [], unknowns or []
        value = {'version': 1, 'request_path': row['path'],
                 'binding_sha256': self.manifest['binding_sha256'],
                 'prompt_sha256': row['prompt_sha256'], 'findings': findings, 'unknowns': unknowns,
                 'outcome': 'FINDINGS' if findings else 'UNKNOWN' if unknowns else 'NO_FINDINGS'}
        path = self.responses / (Path(row['path']).stem + '.json')
        path.write_text(json.dumps(value))
        return path, value

    def collect(self):
        return collect_findings(self.packet, self.responses, root=self.root)

    def assert_no_approval(self, report):
        for key in ('runtime_qa_eligible', 'semantic_qa_passed', 'provider_called_by_collector',
                    'provider_execution_verified', 'owner_approved'):
            self.assertIs(report[key], False)

    def test_missing_unknown_and_findings_stay_actionable_but_unapproved(self):
        report = self.collect()
        self.assertEqual(report['status'], 'INCOMPLETE_PROPOSALS')
        self.assertEqual(len(report['missing_response_files']), len(self.manifest['requests']))
        self.response(unknowns=['This fragment omits the referenced exception.'])
        report = self.collect()
        self.assertEqual(report['status'], 'INCOMPLETE_PROPOSALS')
        self.assertEqual(report['unknown_count'], 1)
        self.response(1, findings=['Correct the sample CTA to match the proposed offer.'])
        report = self.collect()
        self.assertEqual(report['status'], 'REVISION_PROPOSED')
        self.assertEqual(report['finding_count'], 1)
        self.assertEqual(report['collected_responses'], 2)
        self.assertEqual(report['proposals'][1]['output_path'], self.manifest['requests'][1]['output_path'])
        self.assert_no_approval(report)

    def test_complete_no_findings_after_restart_still_requires_semantic_review(self):
        for index in range(len(self.manifest['requests'])):
            self.response(index)
        first = self.collect()
        self.assertEqual(first['collected_responses'], len(self.manifest['requests']))
        self.assertEqual(first['missing_response_files'], [])
        self.assertEqual(first['status'], 'REQUIRES_FINAL_SEMANTIC_REVIEW')
        self.assertEqual(first['policy_scope_index'], self.manifest['binding']['policy_scope_index'])
        self.assertEqual(first['policy_scope_index_sha256'], sha(encoded(first['policy_scope_index'])))
        self.assert_no_approval(first)
        code = ('import json,sys; from tools.collect_service_offer_qa_findings import collect_findings; '
                'print(json.dumps(collect_findings(sys.argv[1],sys.argv[2],root=sys.argv[3]),sort_keys=True))')
        result = subprocess.run([sys.executable, '-c', code, str(self.packet), str(self.responses),
                                 str(self.root)], cwd=ROOT, capture_output=True, text=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), first)
        path, value = self.response()
        value['unknowns'] = ['Cross-file consistency is not established.']
        value['outcome'] = 'UNKNOWN'
        path.write_text(json.dumps(value))
        second = self.collect()
        self.assertNotEqual(first['response_inventory_sha256'], second['response_inventory_sha256'])
        self.assertEqual(second['status'], 'INCOMPLETE_PROPOSALS')

    def test_pass_forgery_replay_wrong_request_or_contradictory_outcome_refuses(self):
        path, original = self.response()
        variants = [dict(original, outcome='PASS'), dict(original, version=True),
                    dict(original, request_path=self.manifest['requests'][1]['path']),
                    dict(original, binding_sha256='0' * 64), dict(original, prompt_sha256='0' * 64),
                    dict(original, policy_scope=['/wrong_service']),
                    dict(original, policy_scope_index={'forged': {}}),
                    dict(original, request_prompt_sha256='0' * 64),
                    dict(original, response_sha256='0' * 64),
                    dict(original, outcome='NO_FINDINGS', findings=['Needs a correction.']),
                    dict(original, owner_approved=True), dict(original, findings='not an array'),
                    dict(original, unknowns=['']), dict(original, findings=['x'] * 9),
                    dict(original, findings=['x' * 2001]), dict(original, findings=['bad\x00text'])]
        for value in variants:
            with self.subTest(value=value):
                path.write_text(json.dumps(value))
                with self.assertRaises(ValueError):
                    self.collect()
        for raw in ('[]', '{broken', json.dumps(original)[:-1] + ',"outcome":"NO_FINDINGS"}',
                    json.dumps(original).replace('"version": 1', '"version": NaN')):
            path.write_text(raw)
            with self.assertRaises(ValueError):
                self.collect()

    def test_mid_record_findings_keep_host_scope_and_exact_content_bindings(self):
        table = self.manifest['binding']['policy_scope_index']['config/service_demand_monitor.json']
        pointer = next(p for p, row in table.items() if row.get('identity', {}).get('id') == 'local_promo_copy')
        source = (self.root / 'config/service_demand_monitor.json').read_bytes()
        index, row = next((i, row) for i, row in enumerate(self.manifest['requests'])
                          if pointer in row['policy_scope']
                          and b'local_promo_copy' not in source[row['start_byte']:row['end_byte']])
        path, _ = self.response(index, findings=['Fixture correction proposal; requires semantic review.'])
        report = self.collect()
        proposal = report['proposals'][0]
        self.assertIn('policy_scope', proposal)
        self.assertEqual(proposal['policy_scope'], row['policy_scope'])
        self.assertEqual(report['policy_scope_index'], self.manifest['binding']['policy_scope_index'])
        self.assertEqual(report['policy_scope_index'][row['source_path']][pointer]['identity']['id'], 'local_promo_copy')
        self.assertEqual(proposal['policy_source_sha256'], sha(source))
        self.assertEqual(proposal['policy_fragment_sha256'], sha(source[row['start_byte']:row['end_byte']]))
        self.assertEqual(proposal['request_prompt_sha256'], sha((self.packet / row['path']).read_bytes()))
        self.assertEqual(proposal['response_sha256'], sha(path.read_bytes()))
        self.assertEqual(proposal['output_sha256'], sha((self.root / PACKET / row['output_path']).read_bytes()))
        self.assertEqual(report['policy_scope_index_sha256'], sha(encoded(report['policy_scope_index'])))
        self.assert_no_approval(report)

    def test_source_drift_and_forged_packet_refuse_without_trusting_response_bindings(self):
        self.response()
        source = self.root / 'config/service_demand_monitor.json'
        original = source.read_bytes()
        value = json.loads(original)
        value['non_offer_policy_drift'] = True
        source.write_text(json.dumps(value))
        with self.assertRaises(ValueError):
            self.collect()
        source.write_bytes(original)
        row = self.manifest['requests'][0]
        request = self.packet / row['path']
        request.write_bytes(request.read_bytes() + b'\nUnreviewed request changes.')
        with self.assertRaises(ValueError):
            self.collect()

    def test_unknown_nested_aliased_and_oversized_response_inputs_refuse(self):
        path, _ = self.response()
        original = path.read_bytes()
        with patch('tools.collect_service_offer_qa_findings.MAX_RESPONSE_TOTAL_BYTES', 1):
            with self.assertRaisesRegex(ValueError, 'byte limit'):
                self.collect()
        path.write_bytes(b'x' * 16385)
        with self.assertRaisesRegex(ValueError, 'byte limit'):
            self.collect()
        path.write_bytes(original)
        extra = self.responses / 'unrequested.json'
        extra.write_bytes(original)
        with self.assertRaisesRegex(ValueError, 'unknown'):
            self.collect()
        extra.unlink()
        path.unlink()
        path.mkdir()
        with self.assertRaises(ValueError):
            self.collect()
        path.rmdir()
        outside = self.base / 'outside.json'
        outside.write_bytes(original)
        try:
            path.symlink_to(outside)
        except (OSError, NotImplementedError):
            self.skipTest('host symlink creation unavailable')
        with self.assertRaises(RuntimeError):
            self.collect()
        self.assertEqual(outside.read_bytes(), original)

    def test_source_change_during_response_read_refuses_instead_of_emitting_old_coverage(self):
        self.response()
        workflow = self.root / 'config/workflows/service_offer_factory.json'
        def change_source(raw, row, binding):
            value = parse_response(raw, row, binding)
            changed = json.loads(workflow.read_text())
            changed['description'] += ' Source changed during findings collection.'
            workflow.write_text(json.dumps(changed))
            return value
        with patch('tools.collect_service_offer_qa_findings.parse_response', side_effect=change_source):
            with self.assertRaises(ValueError):
                self.collect()

    def test_cli_refusal_is_bounded_and_does_not_emit_private_response_bodies(self):
        path, value = self.response()
        marker = 'PRIVATE_RESPONSE_BODY_MUST_NOT_BE_EXPORTED'
        value['findings'] = [marker]
        value['outcome'] = 'PASS'
        path.write_text(json.dumps(value))
        # CLI uses repository source. Build that exact current packet separately.
        packet = self.base / 'cli-packet'
        build_requests(packet)
        command = [sys.executable, '-m', 'tools.collect_service_offer_qa_findings',
                   '--packet-dir', str(packet), '--responses-dir', str(self.responses)]
        before = path.read_bytes()
        result = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, timeout=20)
        self.assertEqual(result.returncode, 1)
        self.assertNotIn(marker, result.stdout + result.stderr)
        self.assertEqual(json.loads(result.stdout)['status'], 'COLLECTION_REFUSED')
        self.assertEqual(path.read_bytes(), before)


if __name__ == '__main__':
    unittest.main()
