"""Physical workspace permission boundaries, exercised with real filesystem aliases."""
import json
import os
import tempfile
import unittest
from pathlib import Path

from engine.permissions import CapabilityRegistry
from engine.workspace import WorkspaceError, WorkspaceManager


ROOT = Path(__file__).resolve().parents[1]


class WorkspaceSymlinkBoundariesTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='ultron-workspace-boundary-')
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name).resolve()
        self.permissions = CapabilityRegistry(ROOT / 'config/agents.json')
        self.workspace = WorkspaceManager(self.base / 'runs', self.permissions)
        self.root = self.workspace.root('fixture')
        self.outside = self.base / 'outside'
        self.outside.mkdir()

    def symlink(self, destination, target, *, directory=False):
        try:
            destination.symlink_to(target, target_is_directory=directory)
        except (OSError, NotImplementedError) as exc:
            self.skipTest('filesystem symlinks unavailable: ' + str(exc))

    def hardlink(self, destination, target):
        try:
            os.link(target, destination)
        except (OSError, NotImplementedError) as exc:
            self.skipTest('filesystem hardlinks unavailable: ' + str(exc))

    def test_oracle_symlink_cannot_overwrite_host_metadata(self):
        target = self.root / 'meta/quality_report.json'
        target.write_text('{"decision":"REVISE"}')
        self.symlink(self.root / 'intelligence/report.json', target)
        self.assertFalse(self.permissions.path_allowed('oracle', 'meta/quality_report.json', 'write'))
        with self.assertRaises(WorkspaceError):
            self.workspace.write_text('fixture', 'oracle', 'intelligence/report.json', '{"decision":"PASS"}')
        self.assertEqual(target.read_text(), '{"decision":"REVISE"}')

    def test_read_alias_cannot_expose_another_role_or_host_metadata(self):
        target = self.root / 'meta/private_receipt.json'
        target.write_text('HOST_ONLY_FIXTURE')
        self.symlink(self.root / 'intelligence/receipt.json', target)
        with self.assertRaises(WorkspaceError):
            self.workspace.read_text('fixture', 'oracle', 'intelligence/receipt.json')

    def test_nested_directory_alias_cannot_cross_role_write_boundaries(self):
        self.symlink(self.root / 'intelligence/other_role', self.root / 'output', directory=True)
        with self.assertRaises(WorkspaceError):
            self.workspace.write_text('fixture', 'oracle', 'intelligence/other_role/forged.md', 'forged')
        self.assertFalse((self.root / 'output/forged.md').exists())

    def test_dangling_symlink_is_refused_without_creating_its_target(self):
        target = self.root / 'meta/not-created.json'
        self.symlink(self.root / 'intelligence/dangling.json', target)
        with self.assertRaises(WorkspaceError):
            self.workspace.write_text('fixture', 'oracle', 'intelligence/dangling.json', 'must not create')
        self.assertFalse(target.exists())

    def test_external_symlink_is_refused_and_outside_bytes_are_preserved(self):
        target = self.outside / 'local-fixture.txt'
        target.write_text('PRESERVE_EXTERNAL_BYTES')
        self.symlink(self.root / 'intelligence/external.txt', target)
        for operation in (
            lambda: self.workspace.read_text('fixture', 'oracle', 'intelligence/external.txt'),
            lambda: self.workspace.write_text('fixture', 'oracle', 'intelligence/external.txt', 'replace'),
        ):
            with self.assertRaises(WorkspaceError):
                operation()
        self.assertEqual(target.read_text(), 'PRESERVE_EXTERNAL_BYTES')

    def test_hardlinked_role_file_cannot_read_or_overwrite_host_metadata(self):
        target = self.root / 'meta/quality_report.json'
        target.write_text('{"decision":"REVISE"}')
        self.hardlink(self.root / 'intelligence/report.json', target)
        for operation in (
            lambda: self.workspace.read_text('fixture', 'oracle', 'intelligence/report.json'),
            lambda: self.workspace.write_text('fixture', 'oracle', 'intelligence/report.json', '{"decision":"PASS"}'),
        ):
            with self.assertRaises(WorkspaceError):
                operation()
        self.assertEqual(target.read_text(), '{"decision":"REVISE"}')

    def test_runtime_metadata_write_cannot_mutate_a_linked_output(self):
        target = self.root / 'output/reviewed.md'
        target.write_text('REVIEWED_OUTPUT')
        self.symlink(self.root / 'meta/quality_report.json', target)
        with self.assertRaises(WorkspaceError):
            self.workspace.runtime_write_json('fixture', 'meta/quality_report.json', {'decision': 'PASS'})
        self.assertEqual(target.read_text(), 'REVIEWED_OUTPUT')

    def test_runtime_metadata_write_refuses_hardlinked_targets(self):
        target = self.root / 'output/reviewed.md'
        target.write_text('REVIEWED_OUTPUT')
        self.hardlink(self.root / 'meta/quality_report.json', target)
        with self.assertRaises(WorkspaceError):
            self.workspace.runtime_write_json('fixture', 'meta/quality_report.json', {'decision': 'PASS'})
        self.assertEqual(target.read_text(), 'REVIEWED_OUTPUT')

    def test_root_preflights_role_alias_before_creating_any_directories(self):
        mission = self.workspace.runs_dir / 'new-mission/workspace'
        mission.mkdir(parents=True)
        self.symlink(mission / 'meta', self.outside, directory=True)
        with self.assertRaises(WorkspaceError):
            self.workspace.root('new-mission')
        self.assertEqual(list(self.outside.iterdir()), [])
        self.assertEqual([path.name for path in mission.iterdir()], ['meta'])

    def test_mission_alias_cannot_create_a_workspace_outside_runs(self):
        self.symlink(self.workspace.runs_dir / 'alias', self.outside, directory=True)
        with self.assertRaises(WorkspaceError):
            self.workspace.root('alias')
        self.assertEqual(list(self.outside.iterdir()), [])

    def test_workspace_root_alias_cannot_create_role_directories(self):
        mission = self.workspace.runs_dir / 'new-mission'
        mission.mkdir()
        self.symlink(mission / 'workspace', self.outside, directory=True)
        with self.assertRaises(WorkspaceError):
            self.workspace.root('new-mission')
        self.assertEqual(list(self.outside.iterdir()), [])

    def test_changed_configured_base_alias_is_not_adopted_after_construction(self):
        self.workspace.runs_dir.rename(self.base / 'original-runs')
        self.symlink(self.base / 'runs', self.outside, directory=True)
        with self.assertRaises(WorkspaceError):
            self.workspace.root('fixture')
        self.assertEqual(list(self.outside.iterdir()), [])

    def test_trusted_configured_base_is_resolved_once_at_construction(self):
        alias = self.base / 'trusted-configured-alias'
        self.symlink(alias, self.workspace.runs_dir, directory=True)
        workspace = WorkspaceManager(alias, self.permissions)
        self.assertEqual(workspace.runs_dir, self.workspace.runs_dir)
        workspace.write_text('fixture', 'oracle', 'intelligence/normal.md', 'regular bytes')
        self.assertEqual((self.root / 'intelligence/normal.md').read_text(), 'regular bytes')

    def test_listing_and_snapshot_refuse_hidden_symlinks_instead_of_omitting_them(self):
        target = self.outside / 'unapproved.txt'
        target.write_text('UNAPPROVED')
        self.symlink(self.root / 'output/hidden.txt', target)
        for operation in (
            lambda: self.workspace.list_files('fixture', include_preview=False),
            lambda: self.workspace.snapshot('fixture', 'oracle'),
        ):
            with self.assertRaises(WorkspaceError):
                operation()

    def test_listing_refuses_hardlinked_output_before_reading_any_preview(self):
        target = self.outside / 'unapproved.txt'
        target.write_text('UNAPPROVED')
        self.hardlink(self.root / 'output/hidden.txt', target)
        with self.assertRaises(WorkspaceError):
            self.workspace.list_files('fixture', include_preview=True)

    def test_input_staging_and_hashing_refuse_linked_destinations(self):
        target = self.outside / 'input-fixture.txt'
        target.write_text('PRESERVED_INPUT_TARGET')
        self.symlink(self.root / 'input/source.txt', target)
        with self.assertRaises(WorkspaceError):
            self.workspace.stage_inputs('fixture', [{'name': 'source.txt', 'content': 'replace'}])
        with self.assertRaises(WorkspaceError):
            self.workspace.current_hash('fixture', 'input/source.txt')
        self.assertEqual(target.read_text(), 'PRESERVED_INPUT_TARGET')

    def test_nonregular_fifo_is_refused_without_reading_or_blocking(self):
        if not hasattr(os, 'mkfifo'):
            self.skipTest('FIFO unavailable')
        os.mkfifo(self.root / 'intelligence/pipe')
        with self.assertRaises(WorkspaceError):
            self.workspace.read_text('fixture', 'oracle', 'intelligence/pipe')
        with self.assertRaises(WorkspaceError):
            self.workspace.list_files('fixture')

    def test_regular_role_writes_reads_inputs_metadata_and_snapshots_remain_compatible(self):
        roles = {'oracle': 'intelligence', 'vector': 'plans', 'forge': 'output', 'watchdog': 'qa', 'shipper': 'shipping'}
        for role, directory in roles.items():
            with self.subTest(role=role):
                rel = directory + '/regular.md'
                receipt = self.workspace.write_text('fixture', role, rel, role + ' physical bytes')
                self.assertEqual(receipt['path'], rel)
                self.assertEqual(self.workspace.read_text('fixture', role, rel), role + ' physical bytes')
                self.assertIn(rel, self.workspace.snapshot('fixture', role))
        staged = self.workspace.stage_inputs('fixture', [{'name': 'source.txt', 'content': 'source bytes'}])
        self.assertTrue(self.workspace.verify_inputs('fixture', staged)[0]['ok'])
        receipt = self.workspace.runtime_write_json('fixture', 'meta/host.json', {'decision': 'PASS'})
        self.assertTrue(receipt['host_owned'])
        self.assertEqual(json.loads((self.root / 'meta/host.json').read_text()), {'decision': 'PASS'})
        self.assertEqual(len(self.workspace.list_files('fixture', include_preview=False)), 7)


if __name__ == '__main__':
    unittest.main()
