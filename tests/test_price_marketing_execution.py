"""Local preparation evidence must never become a business completion claim."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from engine.price_marketing_execution import MAX_ARTIFACT_BYTES, load_execution


class PriceMarketingExecutionTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.setup = self.root / 'business_setup'
        self.setup.mkdir()

    def manifest(self, outputs, **extra):
        data = {'version': 1, 'mode': 'ONE_TIME', 'scheduled': False, 'stages': [
            {'stage_id': 'offer', 'outputs': outputs, 'remaining': ['Validate demand with a customer.']}
        ]}
        data.update(extra)
        (self.setup / 'execution.json').write_text(json.dumps(data), encoding='utf-8')

    def test_real_file_bytes_determine_evidence_and_business_gate_stays_open(self):
        path = self.setup / 'offer.md'
        path.write_bytes(b'A concrete offer')
        self.manifest([{'path': 'business_setup/offer.md', 'label': 'Offer scope', 'sha256': 'invented'}])
        before = {str(p): p.read_bytes() for p in self.setup.iterdir()}
        result = load_execution(self.root, ['offer', 'payment'])
        row = result['stage_work'][0]
        self.assertEqual(row['status'], 'DELIVERABLES_READY')
        self.assertEqual(row['business_gate'], 'NOT_VERIFIED')
        self.assertEqual(row['artifacts'][0]['sha256'], hashlib.sha256(b'A concrete offer').hexdigest())
        self.assertEqual(result['stage_work'][1]['status'], 'NOT_STARTED')
        self.assertEqual(result['summary']['ready_stages'], 1)
        self.assertEqual(result['summary']['artifact_count'], 1)
        self.assertEqual(before, {str(p): p.read_bytes() for p in self.setup.iterdir()})
        path.write_bytes(b'Updated concrete offer')
        updated = load_execution(self.root, ['offer'])
        self.assertNotEqual(updated['stage_work'][0]['artifacts'][0]['sha256'], row['artifacts'][0]['sha256'])

    def test_missing_or_empty_outputs_do_not_complete_preparation(self):
        (self.setup / 'empty.md').write_bytes(b'')
        self.manifest([{'path': 'business_setup/missing.md'}, {'path': 'business_setup/empty.md'}])
        row = load_execution(self.root, ['offer'])['stage_work'][0]
        self.assertEqual(row['status'], 'IN_PROGRESS')
        self.assertFalse(any(item['verified'] for item in row['artifacts']))
        self.assertEqual([item['state'] for item in row['artifacts']], ['MISSING', 'EMPTY_FILE'])

    def test_path_traversal_and_absolute_paths_are_rejected(self):
        secret = self.root / 'secret.txt'
        secret.write_text('private', encoding='utf-8')
        bad = ['business_setup/../secret.txt', str(secret), 'business_setup//offer.md',
               'business_setup/./offer.md', 'business_setup\\offer.md', 'C:/secret.txt', 'config/price_marketing.json',
               ' business_setup/offer.md', 'business_setup/' + 'x' * 601]
        self.manifest([{'path': value} for value in bad])
        rows = load_execution(self.root, ['offer'])['stage_work'][0]['artifacts']
        self.assertTrue(all(row['state'] == 'UNSAFE_PATH' for row in rows))
        self.assertTrue(all(row['sha256'] is None for row in rows))

    def test_symlinks_to_files_or_parent_directories_are_not_read(self):
        outside = self.root / 'outside'
        outside.mkdir()
        (outside / 'private.md').write_text('private', encoding='utf-8')
        try:
            (self.setup / 'file.md').symlink_to(outside / 'private.md')
            (self.setup / 'linked').symlink_to(outside, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest('Symlinks unavailable')
        self.manifest([{'path': 'business_setup/file.md'}, {'path': 'business_setup/linked/private.md'}])
        artifacts = load_execution(self.root, ['offer'])['stage_work'][0]['artifacts']
        self.assertTrue(all(row['state'] == 'UNSAFE_PATH' and not row['verified'] for row in artifacts))

    def test_oversized_files_and_nonfiles_do_not_become_evidence(self):
        (self.setup / 'large.md').write_bytes(b'x' * (MAX_ARTIFACT_BYTES + 1))
        (self.setup / 'directory').mkdir()
        self.manifest([{'path': 'business_setup/large.md'}, {'path': 'business_setup/directory'}])
        artifacts = load_execution(self.root, ['offer'])['stage_work'][0]['artifacts']
        self.assertEqual([row['state'] for row in artifacts], ['TOO_LARGE', 'UNSAFE_FILE'])
        self.assertTrue(all(not row['verified'] for row in artifacts))

    def test_hardlink_alias_and_symlink_manifest_are_not_read(self):
        secret = self.root / 'private.md'
        secret.write_text('private', encoding='utf-8')
        try:
            os.link(secret, self.setup / 'alias.md')
        except OSError:
            self.skipTest('Hardlinks unavailable')
        self.manifest([{'path': 'business_setup/alias.md'}])
        row = load_execution(self.root, ['offer'])['stage_work'][0]['artifacts'][0]
        self.assertEqual(row['state'], 'UNSAFE_FILE')
        self.assertFalse(row['verified'])
        (self.setup / 'execution.json').unlink()
        try:
            (self.setup / 'execution.json').symlink_to(secret)
        except (OSError, NotImplementedError):
            self.skipTest('Symlinks unavailable')
        result = load_execution(self.root, ['offer'])
        self.assertEqual(result['manifest_state'], 'UNSAFE_PATH')
        self.assertFalse(result['available'])

    def test_manifest_cannot_enable_scheduling_or_invent_ready_outputs(self):
        self.manifest([], scheduled=True, status='COMPLETE')
        result = load_execution(self.root, ['offer'])
        self.assertFalse(result['available'])
        self.assertFalse(result['scheduled'])
        self.assertEqual(result['mode'], 'ONE_TIME')
        self.assertEqual(result['stage_work'][0]['status'], 'NOT_STARTED')
        (self.setup / 'execution.json').write_text('{malformed', encoding='utf-8')
        self.assertEqual(load_execution(self.root, ['offer'])['manifest_state'], 'INVALID_MANIFEST')
        self.manifest([], version=999)
        self.assertFalse(load_execution(self.root, ['offer'])['available'])

    def test_malformed_and_unknown_stage_records_cannot_replace_canonical_stages(self):
        self.manifest([], stages=[{'stage_id': []}, {'stage_id': 'invented', 'status': 'COMPLETE'}, 'invalid'])
        result = load_execution(self.root, ['offer'])
        self.assertEqual([row['stage_id'] for row in result['stage_work']], ['offer'])
        self.assertEqual(result['stage_work'][0]['status'], 'NOT_STARTED')

    def test_recorded_check_is_separate_from_evidence_verification(self):
        (self.setup / 'result.json').write_text('{"ok":true}', encoding='utf-8')
        self.manifest([], verified_checks=[{'name': 'Offline demo', 'result': 'PASS', 'evidence_path': 'business_setup/result.json'}])
        check = load_execution(self.root, ['offer'])['recorded_checks'][0]
        self.assertEqual(check['reported_result'], 'PASS')
        self.assertTrue(check['evidence']['verified'])
        self.assertIn('does not rerun', check['note'])

    @unittest.skipUnless(shutil.which('node'), 'Node unavailable')
    def test_ui_shows_file_evidence_and_preserves_planned_business_gate(self):
        source = Path(__file__).resolve().parents[1] / 'frontend' / 'price-marketing-plan.js'
        marker = '<img src=x onerror="globalThis.pwned=true">'
        plan = {
            'business': {'name': 'Synthetic'}, 'stages': [{
                'id': 'offer', 'title': 'Define offer', 'phase': 'Foundation', 'owner': 'Owner',
                'status': 'PLANNED', 'tasks': [], 'inputs': [], 'outputs': [], 'links': [],
            }], 'edges': [], 'offers': [],
            'execution': {'available': True, 'summary': {'ready_stages': 1, 'total_stages': 1, 'artifact_count': 1},
                          'stage_work': [{'stage_id': 'offer', 'status': 'DELIVERABLES_READY',
                                          'artifacts': [{'label': marker, 'path': 'business_setup/offer.md',
                                                         'verified': True, 'size': 10, 'sha256': 'a' * 64}],
                                          'remaining': ['Validate with a customer.']}]},
        }
        script = r'''
const fs=require('node:fs'), vm=require('node:vm'), assert=require('node:assert/strict');
const context={console,URL,Blob,setTimeout,clearTimeout,localStorage:{getItem(){return null;}}};
context.window=context;
vm.runInNewContext(fs.readFileSync(process.argv[1],'utf8'),context);
const plan=JSON.parse(fs.readFileSync(0,'utf8')), before=JSON.stringify(plan);
const html=context.PriceMarketingPlan.render(plan);
assert.match(html,/ONE-TIME SETUP/);
assert.match(html,/SETUP FILES READY/);
assert.match(html,/business_setup\/offer\.md/);
assert.match(html,/Validate with a customer/);
assert.match(html,/business exit gate remains unverified/);
assert.match(html,/PLANNED/);
assert.ok(!html.includes('<img src=x'));
assert.ok(html.includes('&lt;img'));
assert.equal(JSON.stringify(plan),before);
'''
        result = subprocess.run(['node', '-e', script, str(source)], input=json.dumps(plan), text=True, capture_output=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == '__main__':
    unittest.main()
