"""Mechanical multipart delivery is lossless and bounded, never runtime QA proof."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from engine.policy_context import PolicyContext
from engine.provider_context import ProviderContextError, admit_ollama_prompt, workflow_context_floors
from engine.runner import AGENT_PROMPTS
from tools.build_service_offer_review import EXPECTED, PACKET, ROOT, sha
from tools.build_service_offer_qa_requests import (MANIFEST, build_requests, compile_requests,
                                                  split_utf8, verify_requests)


class ServiceOfferQARequestTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.root = self.base / 'project'
        shutil.copytree(ROOT / PACKET, self.root / PACKET)
        for name in ('service_demand_monitor.json', 'workflows/service_offer_factory.json'):
            destination = self.root / 'config' / name
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ROOT / 'config' / name, destination)
        self.target = self.base / 'requests'

    def test_real_complete_policy_still_fails_but_every_exact_request_is_admitted(self):
        workflow = json.loads((self.root / 'config/workflows/service_offer_factory.json').read_text())
        prepared = PolicyContext(self.root).prepare(workflow)
        qa_floor = dict(workflow_context_floors(workflow, prepared, AGENT_PROMPTS))['qa']
        with self.assertRaises(ProviderContextError):
            admit_ollama_prompt(qa_floor, 'fixture', env={})
        payloads, manifest = compile_requests(root=self.root)
        self.assertGreater(len(manifest['requests']), 0)
        self.assertLessEqual(len(manifest['requests']), 128)
        policy = prepared.content['config/service_demand_monitor.json']
        for output in EXPECTED:
            rows = [row for row in manifest['requests'] if row['output_path'] == output]
            self.assertEqual(rows[0]['start_byte'], 0)
            self.assertEqual(rows[-1]['end_byte'], len(policy))
            prior = 0
            reconstructed = b''
            for row in rows:
                self.assertEqual(row['start_byte'], prior)
                part = policy[row['start_byte']:row['end_byte']]
                reconstructed += part
                prior = row['end_byte']
                prompt = payloads[row['path']]
                self.assertEqual(row['sha256'], sha(part))
                self.assertEqual(row['prompt_sha256'], sha(prompt))
                self.assertIn(b'BEGIN PARTIAL POLICY\n' + part + b'\nEND PARTIAL POLICY', prompt)
                complete = (self.root / PACKET / output).read_bytes()
                self.assertIn(b'BEGIN COMPLETE OUTPUT\n' + complete + b'\nEND COMPLETE OUTPUT', prompt)
                admission = admit_ollama_prompt(prompt.decode(), 'UNEXECUTED_QA_REQUEST', env={})
                self.assertEqual(row['admission'], admission)
                self.assertLessEqual(len(prompt), 6912)
                self.assertIn(AGENT_PROMPTS['watchdog'].encode(), prompt)
            self.assertEqual(reconstructed, policy)
        for key in ('runtime_qa_eligible', 'semantic_qa_passed', 'provider_called', 'owner_approved'):
            self.assertIs(manifest[key], False)

    def test_utf8_byte_parts_reconstruct_multilingual_text_at_every_boundary(self):
        data = ('€ café 😀 漢字\r\n' * 400).encode()
        for bound in (4, 5, 17, 1024):
            with self.subTest(bound=bound):
                parts = split_utf8(data, bound)
                self.assertEqual(b''.join(part for _, _, part in parts), data)
                for start, end, part in parts:
                    self.assertEqual(data[start:end], part)
                    self.assertLessEqual(len(part), bound)
                    part.decode('utf-8', errors='strict')
        with self.assertRaises(UnicodeDecodeError):
            split_utf8(b'\xff')
        for bound in (True, 0, 3):
            with self.assertRaises(ValueError):
                split_utf8(data, bound)

    def test_restart_verification_recomputes_current_sources_and_exact_inventory(self):
        first = build_requests(self.target, root=self.root)
        self.assertEqual(first, verify_requests(self.target, root=self.root))
        second = build_requests(self.base / 'again', root=self.root)
        self.assertEqual(first, second)
        manifest_path = self.target / MANIFEST
        original = manifest_path.read_bytes()
        manifest = json.loads(original)
        manifest['runtime_qa_eligible'] = True
        manifest_path.write_text(json.dumps(manifest))
        with self.assertRaisesRegex(ValueError, 'bytes differ|inventory'):
            verify_requests(self.target, root=self.root)
        manifest_path.write_bytes(original)
        request = next((self.target / 'requests').glob('*.txt'))
        prompt = request.read_bytes()
        request.write_bytes(prompt.replace(b'PARTIAL POLICY', b'WHOLE POLICY'))
        with self.assertRaisesRegex(ValueError, 'bytes differ'):
            verify_requests(self.target, root=self.root)
        request.write_bytes(prompt)
        request.unlink()
        with self.assertRaisesRegex(ValueError, 'inventory'):
            verify_requests(self.target, root=self.root)

    def test_any_policy_workflow_role_or_reviewed_output_drift_invalidates_all_saved_requests(self):
        build_requests(self.target, root=self.root)
        policy_path = self.root / 'config/service_demand_monitor.json'
        original = policy_path.read_bytes()
        policy = json.loads(original)
        policy['qa_packet_drift_fixture'] = True
        policy_path.write_text(json.dumps(policy, indent=2))
        # Non-offer catalog fields still change full pinned policy coverage.
        with self.assertRaisesRegex(ValueError, 'bytes differ|inventory'):
            verify_requests(self.target, root=self.root)
        policy_path.write_bytes(original)
        workflow_path = self.root / 'config/workflows/service_offer_factory.json'
        workflow_bytes = workflow_path.read_bytes()
        workflow = json.loads(workflow_bytes)
        workflow['description'] += ' Reviewed changed workflow.'
        workflow_path.write_text(json.dumps(workflow))
        with self.assertRaisesRegex(ValueError, 'bytes differ'):
            verify_requests(self.target, root=self.root)
        workflow_path.write_bytes(workflow_bytes)
        with patch.dict(AGENT_PROMPTS, watchdog=AGENT_PROMPTS['watchdog'] + ' Changed role.'):
            with self.assertRaisesRegex(ValueError, 'bytes differ|inventory'):
                verify_requests(self.target, root=self.root)
        output_path = self.root / PACKET / EXPECTED[-1]
        output_path.write_bytes(output_path.read_bytes() + b'\nReviewed local-only clarification.\n')
        metadata_path = self.root / PACKET / 'packet.json'
        metadata = json.loads(metadata_path.read_text())
        metadata['source_files_sha256'][EXPECTED[-1]] = sha(output_path.read_bytes())
        metadata_path.write_text(json.dumps(metadata))
        with self.assertRaisesRegex(ValueError, 'bytes differ|inventory'):
            verify_requests(self.target, root=self.root)

    def test_oversized_output_or_excessive_part_count_refuses_before_writing(self):
        output_path = self.root / PACKET / EXPECTED[-1]
        output_path.write_bytes(output_path.read_bytes() + b'\n' + b'A' * 7000)
        metadata_path = self.root / PACKET / 'packet.json'
        metadata = json.loads(metadata_path.read_text())
        metadata['source_files_sha256'][EXPECTED[-1]] = sha(output_path.read_bytes())
        metadata_path.write_text(json.dumps(metadata))
        with self.assertRaises(ProviderContextError):
            build_requests(self.target, root=self.root)
        self.assertFalse(self.target.exists())
        shutil.copy2(ROOT / PACKET / EXPECTED[-1], output_path)
        shutil.copy2(ROOT / PACKET / 'packet.json', metadata_path)
        with patch('tools.build_service_offer_qa_requests.MAX_REQUESTS', 55):
            with self.assertRaisesRegex(ValueError, 'request count'):
                build_requests(self.target, root=self.root)
        self.assertFalse(self.target.exists())
        with patch('tools.build_service_offer_qa_requests.MAX_PACKET_BYTES', 1024):
            with self.assertRaisesRegex(ValueError, 'total bytes'):
                build_requests(self.target, root=self.root)
        self.assertFalse(self.target.exists())
        policy_path = self.root / 'config/service_demand_monitor.json'
        policy = json.loads(policy_path.read_text())
        policy['large_but_valid_policy_fixture'] = 'A' * 11000
        policy_path.write_text(json.dumps(policy))
        with self.assertRaisesRegex(ValueError, 'JSON policy line'):
            build_requests(self.target, root=self.root)
        self.assertFalse(self.target.exists())

    def test_preserves_existing_source_and_redirected_destinations(self):
        self.target.mkdir()
        marker = self.target / 'my-file.txt'
        marker.write_text('preserve')
        for destination in (self.target, self.root / 'new', Path('relative')):
            with self.assertRaises(ValueError):
                build_requests(destination, root=self.root)
        self.assertEqual(marker.read_text(), 'preserve')
        link = self.base / 'link'
        try:
            link.symlink_to(self.base / 'do-not-create', target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest('host symlink creation unavailable')
        with self.assertRaises(ValueError):
            build_requests(link, root=self.root)
        self.assertFalse((self.base / 'do-not-create').exists())
        parent = self.base / 'aliased-parent'
        parent.symlink_to(self.target, target_is_directory=True)
        with self.assertRaises(ValueError):
            build_requests(parent / 'child', root=self.root)
        self.assertFalse((self.target / 'child').exists())

    def test_bounded_terminal_build_and_verify_use_identical_current_bytes(self):
        command = [sys.executable, '-m', 'tools.build_service_offer_qa_requests',
                   '--output-dir', str(self.target)]
        built = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, timeout=20)
        self.assertEqual(built.returncode, 0, built.stdout + built.stderr)
        verified = subprocess.run(command + ['--verify-only'], cwd=ROOT,
                                  capture_output=True, text=True, timeout=20)
        self.assertEqual(verified.returncode, 0, verified.stdout + verified.stderr)
        self.assertEqual(json.loads(built.stdout), json.loads(verified.stdout))


if __name__ == '__main__':
    unittest.main()
