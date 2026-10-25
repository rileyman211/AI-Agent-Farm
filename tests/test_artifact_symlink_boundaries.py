"""Local filesystem acceptance for verified artifact publication boundaries."""
import hashlib
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path, PureWindowsPath
from unittest import mock
from zipfile import ZipFile
import struct
import warnings

from engine.artifacts import ArtifactStore, safe_slug
from engine.fs_safety import checked_path
from tests import test_engine


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def regular_bytes(root):
    return {
        path.relative_to(root).as_posix(): path.read_bytes()
        for path in root.rglob("*") if path.is_file() and not path.is_symlink()
    }


class ArtifactFilesystemBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.runs = self.base / "runs"
        self.outbox = self.base / "outbox"
        self.store = ArtifactStore(self.runs, self.outbox)
        self.mission = {
            "id": "mission-safety-123456", "title": "Verified local fixture",
            "workflow_id": "core_handoff",
            "steps": [
                {"agent_id": "watchdog", "status": "COMPLETE", "qa": {"decision": "PASS"}},
                {"agent_id": "shipper", "status": "COMPLETE"},
            ],
            "host_quality": {"decision": "PASS"},
            "approval": {"status": "APPROVED"},
        }
        self.mission_dir = self.store.mission_dir(self.mission["id"])
        self.workspace = self.mission_dir / "workspace"
        self.payloads = {
            "output/nested/payload.bin": b"\x00\x01verified nested physical payload\xff",
            "output/readme.txt": b"Approved physical deliverable.\n",
            "qa/report.md": b"WATCHDOG accepted the deliverable.\n",
            "shipping/handoff.md": b"Local bundle preparation only.\n",
            "meta/quality_report.json": b'{"decision":"PASS"}',
            "meta/lineage.json": b'{"host_owned":true}',
        }
        for relative, raw in self.payloads.items():
            path = self.workspace / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(raw)
        self.bind_snapshot()
        self.bundle = self.mission_dir / "verified_bundle"
        self.zip_name = self.mission["id"][:8] + "_" + safe_slug(self.mission["title"]) + "_verified.zip"
        self.zip_path = self.outbox / self.zip_name

    def bind_snapshot(self):
        self.mission["approval"]["snapshot"] = {
            "outputs": sorted([
                {"path": relative, "size": len(raw), "sha256": digest(raw)}
                for relative, raw in self.payloads.items() if relative.startswith("output/")
            ], key=lambda row: row["path"]),
            "quality_report_sha256": digest(self.payloads["meta/quality_report.json"]),
            "lineage_sha256": digest(self.payloads["meta/lineage.json"]),
        }

    def previous_artifacts(self):
        self.bundle.mkdir(exist_ok=True)
        (self.bundle / "previous.txt").write_bytes(b"previous accepted bundle")
        self.zip_path.write_bytes(b"previous accepted zip")
        return regular_bytes(self.bundle), self.zip_path.read_bytes()

    def assert_preserved(self, before):
        self.assertEqual(regular_bytes(self.bundle), before[0])
        self.assertEqual(self.zip_path.read_bytes(), before[1])
        self.assertFalse(list(self.mission_dir.glob(".bundle-stage-*")))
        self.assertFalse(list(self.outbox.glob("*.tmp")))

    def test_normal_nested_zip_covers_every_member_with_actual_integrity_hashes(self):
        name = self.store.ship(self.mission)
        self.assertEqual(name, self.zip_name)
        with ZipFile(self.zip_path) as archive:
            self.assertIsNone(archive.testzip())
            members = {name: archive.read(name) for name in archive.namelist()}
        for relative, raw in self.payloads.items():
            self.assertEqual(members[relative], raw)
        integrity = json.loads(members["integrity_manifest.json"])
        rows = integrity["files"]
        self.assertEqual(len(rows), len({row["path"] for row in rows}))
        self.assertEqual({row["path"] for row in rows}, set(members) - {"integrity_manifest.json"})
        for row in rows:
            self.assertEqual(row["bytes"], len(members[row["path"]]))
            self.assertEqual(row["sha256"], digest(members[row["path"]]))
        self.assertEqual(regular_bytes(self.bundle), members)
        self.assertNotIn("input", {name.split("/")[0] for name in members})

    def test_internal_windows_relative_paths_are_accepted_without_raw_path_ambiguity(self):
        self.assertEqual(
            checked_path(self.runs, PureWindowsPath("mission-safety-123456/workspace/output/readme.txt")),
            self.workspace / "output" / "readme.txt",
        )
        for relative in (r"output\readme.txt", PureWindowsPath("C:/outside.txt"), "../outside.txt"):
            with self.subTest(relative=relative):
                with self.assertRaises(RuntimeError):
                    checked_path(self.runs, relative)

    def test_same_size_changed_archive_bytes_refuse_before_replacing_previous_artifacts(self):
        before = self.previous_artifacts()
        original = ZipFile.write
        def changed(archive, filename, arcname=None, *args, **kwargs):
            if str(arcname) == 'output/readme.txt':
                raw = Path(filename).read_bytes()
                return archive.writestr(str(arcname), bytes([raw[0] ^ 1]) + raw[1:])
            return original(archive, filename, arcname, *args, **kwargs)
        with mock.patch.object(ZipFile, 'write', new=changed):
            with self.assertRaisesRegex(RuntimeError, 'archive.*bytes'):
                self.store.ship(self.mission)
        self.assert_preserved(before)

    def test_missing_duplicate_extra_and_unsafe_archive_members_refuse(self):
        original = ZipFile.write
        for kind in ('missing', 'duplicate', 'extra', 'traversal', 'link', 'dos_directory', 'dos_volume'):
            with self.subTest(kind=kind):
                before = self.previous_artifacts()
                def changed(archive, filename, arcname=None, *args, **kwargs):
                    if str(arcname) != 'output/readme.txt':
                        return original(archive, filename, arcname, *args, **kwargs)
                    if kind == 'missing': return
                    if kind in ('link', 'dos_directory', 'dos_volume'):
                        from zipfile import ZipInfo
                        info = ZipInfo(str(arcname))
                        if kind == 'link':
                            info.external_attr = (0o120777 << 16)
                        else:
                            info.create_system = 0
                            info.external_attr = 0x10 if kind == 'dos_directory' else 0x08
                        return archive.writestr(info, Path(filename).read_bytes())
                    original(archive, filename, arcname, *args, **kwargs)
                    name = str(arcname) if kind == 'duplicate' else ('../escape.txt' if kind == 'traversal' else 'unapproved.txt')
                    archive.writestr(name, Path(filename).read_bytes())
                with warnings.catch_warnings():
                    warnings.simplefilter('ignore', UserWarning)
                    with mock.patch.object(ZipFile, 'write', new=changed):
                        with self.assertRaisesRegex(RuntimeError, 'archive'):
                            self.store.ship(self.mission)
                self.assert_preserved(before)

    def test_actual_closed_zip_corruption_or_truncation_refuses_and_cleans_temporary_files(self):
        original = ZipFile.close
        for kind in ('compressed_payload', 'truncated'):
            with self.subTest(kind=kind):
                before = self.previous_artifacts()
                injected = []
                def close(archive):
                    writing = archive.fp is not None and archive.mode == 'w'
                    original(archive)
                    if not writing or injected: return
                    path = Path(archive.filename)
                    if path.parent != self.outbox or path.suffix != '.tmp': return
                    raw = bytearray(path.read_bytes())
                    if kind == 'truncated':
                        raw = raw[:10]
                    else:
                        with ZipFile(path) as reader:
                            entry = reader.getinfo('output/readme.txt')
                            name_size, extra_size = struct.unpack_from('<HH', raw, entry.header_offset + 26)
                            offset = entry.header_offset + 30 + name_size + extra_size
                            raw[offset + entry.compress_size // 2] ^= 0x40
                    path.write_bytes(raw)
                    injected.append(True)
                with mock.patch.object(ZipFile, 'close', new=close):
                    with self.assertRaisesRegex(RuntimeError, 'archive.*corrupt'):
                        self.store.ship(self.mission)
                self.assertEqual(injected, [True])
                self.assert_preserved(before)

    def test_staged_file_change_after_its_archive_write_refuses_bundle_zip_divergence(self):
        before = self.previous_artifacts()
        original = ZipFile.write
        def changed(archive, filename, arcname=None, *args, **kwargs):
            result = original(archive, filename, arcname, *args, **kwargs)
            if str(arcname) == 'output/readme.txt':
                Path(filename).write_bytes(b'Late staged change after ZIP read.\n')
            return result
        with mock.patch.object(ZipFile, 'write', new=changed):
            with self.assertRaisesRegex(RuntimeError, 'sealed bundle changed'):
                self.store.ship(self.mission)
        self.assert_preserved(before)

    def test_unapproved_staging_change_cannot_be_resealed_by_rewriting_integrity(self):
        original = ArtifactStore._write_bundle
        for name in ('output/readme.txt', 'output/unapproved.txt', 'meta/unapproved.txt'):
            with self.subTest(name=name):
                before = self.previous_artifacts()
                def changed(mission, qa, quality, approval, bundle):
                    original(mission, qa, quality, approval, bundle)
                    (bundle / name).write_bytes(b'Unapproved but internally consistent new data.\n')
                    original(mission, qa, quality, approval, bundle)
                with mock.patch.object(ArtifactStore, '_write_bundle', side_effect=changed):
                    with self.assertRaisesRegex(RuntimeError, 'approved staged files changed'):
                        self.store.ship(self.mission)
                self.assert_preserved(before)

    def test_malformed_or_incomplete_host_integrity_manifest_refuses_publication(self):
        original = ArtifactStore._write_bundle
        for content in (b'{', b'{"version":1,"files":[]}', b'{"version":true,"files":[]}'):
            with self.subTest(content=content):
                before = self.previous_artifacts()
                def changed(mission, qa, quality, approval, bundle):
                    original(mission, qa, quality, approval, bundle)
                    (bundle / 'integrity_manifest.json').write_bytes(content)
                with mock.patch.object(ArtifactStore, '_write_bundle', side_effect=changed):
                    with self.assertRaisesRegex(RuntimeError, 'integrity manifest'):
                        self.store.ship(self.mission)
                self.assert_preserved(before)

    def test_source_file_symlinks_in_each_packaged_tree_refuse_without_replacing_artifacts(self):
        outside = self.base / "outside-private.txt"
        outside.write_bytes(b"private bytes must never be packaged")
        before = self.previous_artifacts()
        for tree in ("output", "qa", "shipping", "meta"):
            with self.subTest(tree=tree):
                alias = self.workspace / tree / "injected_alias.txt"
                alias.symlink_to(outside)
                try:
                    with self.assertRaisesRegex(RuntimeError, "symlink|alias|reparse"):
                        self.store.ship(self.mission)
                    self.assert_preserved(before)
                    self.assertEqual(outside.read_bytes(), b"private bytes must never be packaged")
                finally:
                    alias.unlink()

    def test_source_directory_symlinks_in_each_packaged_tree_refuse(self):
        outside = self.base / "outside-directory"
        outside.mkdir()
        (outside / "private.txt").write_bytes(b"not approved")
        before = self.previous_artifacts()
        for tree in ("output", "qa", "shipping", "meta"):
            with self.subTest(tree=tree):
                alias = self.workspace / tree / "linked_directory"
                alias.symlink_to(outside, target_is_directory=True)
                try:
                    with self.assertRaises(RuntimeError):
                        self.store.ship(self.mission)
                    self.assert_preserved(before)
                finally:
                    alias.unlink()

    def test_packaged_tree_root_alias_refuses(self):
        before = self.previous_artifacts()
        for tree in ("output", "qa", "shipping", "meta"):
            with self.subTest(tree=tree):
                source = self.workspace / tree
                saved = self.base / ("saved-" + tree)
                source.rename(saved)
                source.symlink_to(saved, target_is_directory=True)
                try:
                    with self.assertRaises(RuntimeError):
                        self.store.ship(self.mission)
                    self.assert_preserved(before)
                finally:
                    source.unlink()
                    saved.rename(source)

    def test_source_hardlinks_in_each_packaged_tree_refuse(self):
        outside = self.base / "hardlink-target.txt"
        outside.write_bytes(b"externally aliased data")
        before = self.previous_artifacts()
        for tree in ("output", "qa", "shipping", "meta"):
            with self.subTest(tree=tree):
                alias = self.workspace / tree / "hardlink.txt"
                os.link(outside, alias)
                try:
                    with self.assertRaisesRegex(RuntimeError, "hardlink"):
                        self.store.ship(self.mission)
                    self.assert_preserved(before)
                finally:
                    alias.unlink()

    def test_mission_or_workspace_directory_alias_refuses_before_external_mutation(self):
        for component in ("mission", "workspace"):
            with self.subTest(component=component):
                source = self.mission_dir if component == "mission" else self.workspace
                saved = self.base / ("external-" + component)
                source.rename(saved)
                before = regular_bytes(saved)
                source.symlink_to(saved, target_is_directory=True)
                try:
                    with self.assertRaises(RuntimeError):
                        self.store.ship(self.mission)
                    self.assertEqual(regular_bytes(saved), before)
                    self.assertFalse(self.zip_path.exists())
                finally:
                    source.unlink()
                    saved.rename(source)

    def test_existing_bundle_alias_or_nested_alias_refuses_before_outbox_replace(self):
        before = self.previous_artifacts()
        outside = self.base / "outside-bundle"
        outside.mkdir()
        (outside / "preserve.txt").write_bytes(b"external artifact")
        outside_before = regular_bytes(outside)
        for nested in (False, True):
            with self.subTest(nested=nested):
                if nested:
                    alias = self.bundle / "nested_alias"
                    alias.symlink_to(outside, target_is_directory=True)
                else:
                    self.bundle.rename(self.base / "saved-bundle")
                    alias = self.bundle
                    alias.symlink_to(outside, target_is_directory=True)
                try:
                    with self.assertRaises(RuntimeError):
                        self.store.ship(self.mission)
                    self.assertEqual(self.zip_path.read_bytes(), before[1])
                    self.assertEqual(regular_bytes(outside), outside_before)
                    self.assertTrue(alias.is_symlink())
                finally:
                    alias.unlink()
                    if not nested:
                        (self.base / "saved-bundle").rename(self.bundle)
                self.assert_preserved(before)

    def test_outbox_zip_alias_and_hardlink_refuse_before_bundle_mutation(self):
        before = self.previous_artifacts()
        outside = self.base / "outside-zip"
        outside.write_bytes(b"external zip must remain unchanged")
        for hardlink in (False, True):
            with self.subTest(hardlink=hardlink):
                self.zip_path.unlink()
                if hardlink:
                    os.link(outside, self.zip_path)
                else:
                    self.zip_path.symlink_to(outside)
                try:
                    with self.assertRaises(RuntimeError):
                        self.store.ship(self.mission)
                    self.assertEqual(regular_bytes(self.bundle), before[0])
                    self.assertEqual(outside.read_bytes(), b"external zip must remain unchanged")
                finally:
                    self.zip_path.unlink()
                    self.zip_path.write_bytes(before[1])

    def test_destination_bundle_hardlinked_file_refuses(self):
        before = self.previous_artifacts()
        outside = self.base / "external-artifact"
        outside.write_bytes(b"do not mutate")
        os.link(outside, self.bundle / "hardlink.txt")
        with self.assertRaisesRegex(RuntimeError, "hardlink"):
            self.store.ship(self.mission)
        self.assertEqual(self.zip_path.read_bytes(), before[1])
        self.assertEqual(outside.read_bytes(), b"do not mutate")

    def test_host_manifest_and_step_writes_refuse_linked_destination(self):
        outside = self.base / "external-file"
        outside.write_bytes(b"external host file")
        step = {"stage_id": "build", "agent": "FORGE", "output": "summary"}
        destinations = [
            ("manifest.json", lambda: self.store.write_manifest(self.mission)),
            ("02_build_forge.md", lambda: self.store.write_step(self.mission, step)),
        ]
        for filename, operation in destinations:
            with self.subTest(filename=filename):
                alias = self.mission_dir / filename
                alias.symlink_to(outside)
                try:
                    with self.assertRaises(RuntimeError):
                        operation()
                    self.assertEqual(outside.read_bytes(), b"external host file")
                finally:
                    alias.unlink()

    def test_missing_or_changed_approved_output_snapshot_refuses_and_preserves_artifacts(self):
        before = self.previous_artifacts()
        snapshots = [None, {"outputs": []}, dict(self.mission["approval"]["snapshot"])]
        snapshots[-1]["outputs"] = [dict(row) for row in snapshots[-1]["outputs"]]
        snapshots[-1]["outputs"][0]["sha256"] = "0" * 64
        for snapshot in snapshots:
            with self.subTest(snapshot=snapshot):
                self.mission["approval"]["snapshot"] = snapshot
                with self.assertRaises(RuntimeError):
                    self.store.ship(self.mission)
                self.assert_preserved(before)

    def test_changed_host_quality_or_lineage_evidence_refuses(self):
        before = self.previous_artifacts()
        for relative in ("meta/quality_report.json", "meta/lineage.json"):
            with self.subTest(relative=relative):
                path = self.workspace / relative
                raw = path.read_bytes()
                path.write_bytes(b'{"changed_after_approval":true}')
                try:
                    with self.assertRaisesRegex(RuntimeError, "host evidence changed"):
                        self.store.ship(self.mission)
                    self.assert_preserved(before)
                finally:
                    path.write_bytes(raw)

    def test_copy_time_output_drift_is_rejected_against_approved_staged_hashes(self):
        before = self.previous_artifacts()
        original = shutil.copy2
        changed = False

        def edit_then_copy(source, destination, *args, **kwargs):
            nonlocal changed
            if Path(source) == self.workspace / "output" / "readme.txt" and not changed:
                changed = True
                Path(source).write_bytes(b"unapproved replacement")
            return original(source, destination, *args, **kwargs)

        with mock.patch("engine.artifacts.shutil.copy2", side_effect=edit_then_copy):
            with self.assertRaisesRegex(RuntimeError, "source files changed|approved output changed"):
                self.store.ship(self.mission)
        self.assertTrue(changed)
        self.assert_preserved(before)

    def test_raced_in_nested_source_alias_is_never_dereferenced_into_bundle(self):
        before = self.previous_artifacts()
        outside = self.base / "unapproved-private.txt"
        outside.write_bytes(b"must never enter the staging payload")
        original = shutil.copy2

        def inject_then_copy(source, destination, *args, **kwargs):
            if Path(source) == self.workspace / "shipping" / "handoff.md":
                Path(source).unlink()
                Path(source).symlink_to(outside)
            return original(source, destination, *args, **kwargs)

        with mock.patch("engine.artifacts.shutil.copy2", side_effect=inject_then_copy):
            with self.assertRaises(RuntimeError):
                self.store.ship(self.mission)
        self.assert_preserved(before)

    def test_zip_publication_failure_restores_previous_bundle_and_zip(self):
        before = self.previous_artifacts()
        with mock.patch("engine.artifacts.os.replace", side_effect=OSError("local disk replacement failed")):
            with self.assertRaisesRegex(OSError, "replacement failed"):
                self.store.ship(self.mission)
        self.assert_preserved(before)


class ArtifactRealEngineBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.case = test_engine.EngineTests(methodName="runTest")
        self.case.setUp()
        self.addCleanup(self.case.tearDown)

    def test_zip_readback_refusal_saves_failed_mission_without_outbox_or_completion(self):
        engine = self.case.engine
        mission = engine.create_mission('Archive failure engine fixture', 'Build one physical local fixture.',
                                        run_mode='manual')
        self.case.run_manual_to_approval(mission['id'])
        engine.approve(mission['id'], 'Synthetic fixture approval only.')
        completed = self.case.store.state['metrics']['completed']
        original, changed = ZipFile.write, []
        def replace(archive, filename, arcname=None, *args, **kwargs):
            if str(arcname).startswith('output/') and not changed:
                raw = Path(filename).read_bytes()
                if raw:
                    changed.append(str(arcname))
                    return archive.writestr(str(arcname), bytes([raw[0] ^ 1]) + raw[1:])
            return original(archive, filename, arcname, *args, **kwargs)
        with mock.patch.object(ZipFile, 'write', new=replace):
            result = engine.step(mission['id'])
        self.assertTrue(changed)
        self.assertIn('archive', result.get('error', ''))
        durable = json.loads(self.case.store.path.read_text())
        saved = next(row for row in durable['missions'] if row['id'] == mission['id'])
        self.assertEqual(saved['status'], 'FAILED')
        self.assertIsNone(saved.get('outbox_file'))
        self.assertFalse(saved.get('step_in_progress'))
        self.assertIsNone(saved.get('active_agent'))
        self.assertIsNone(saved.get('active_worker'))
        self.assertEqual(durable['metrics']['completed'], completed)
        self.assertFalse(list(self.case.artifacts.outbox_dir.iterdir()))
        directory = self.case.artifacts.mission_dir(mission['id'])
        self.assertFalse((directory / 'verified_bundle').exists())
        self.assertFalse(list(directory.glob('.bundle-stage-*')))

    def test_postapproval_external_alias_cannot_complete_or_enter_verified_zip(self):
        engine = self.case.engine
        mission = engine.create_mission(
            "Approved local engine fixture", "Build the physical verified local artifact.", run_mode="manual",
        )
        self.case.run_manual_to_approval(mission["id"])
        engine.approve(mission["id"], "Local fixture approval")
        outside = self.case.base / "private-external.txt"
        outside.write_bytes(b"UNAPPROVED PRIVATE EXTERNAL BYTES")
        alias = self.case.workspace.root(mission["id"]) / "output" / "unapproved_alias.txt"
        alias.symlink_to(outside)
        try:
            engine.step(mission["id"])
        except RuntimeError:
            # Pre-acquisition workspace checks may refuse before step() converts
            # later failures to a durable failed-step result. Both must fail closed.
            pass
        self.assertNotEqual(mission["status"], "COMPLETE")
        self.assertIsNone(mission.get("outbox_file"))
        self.assertFalse(list(self.case.artifacts.outbox_dir.glob("*.zip")))
        self.assertEqual(outside.read_bytes(), b"UNAPPROVED PRIVATE EXTERNAL BYTES")
        self.assertFalse((self.case.artifacts.mission_dir(mission["id"]) / "verified_bundle").exists())

    def test_manifest_alias_during_provider_failure_still_saves_failed_state_and_clears_latch(self):
        engine = self.case.engine
        for hardlink in (False, True):
            with self.subTest(hardlink=hardlink):
                mission = engine.create_mission(
                    "Durable failure fixture", "Exercise local provider error recovery.", run_mode="manual",
                )
                outside = self.case.base / ("external-manifest-" + str(hardlink))
                outside.write_bytes(b"external bytes must survive failure handling")
                manifest = self.case.artifacts.mission_dir(mission["id"]) / "manifest.json"

                def fail_after_alias(*args, **kwargs):
                    manifest.unlink()
                    if hardlink:
                        os.link(outside, manifest)
                    else:
                        manifest.symlink_to(outside)
                    raise RuntimeError("fixture provider aborted")

                with mock.patch.object(engine.provider, "generate", side_effect=fail_after_alias):
                    result = engine.step(mission["id"])
                self.assertEqual(result["error"], "fixture provider aborted")
                durable = json.loads(self.case.store.path.read_text())
                saved = next(row for row in durable["missions"] if row["id"] == mission["id"])
                self.assertEqual(saved["status"], "FAILED")
                self.assertFalse(saved.get("step_in_progress"))
                self.assertIsNone(saved.get("active_agent"))
                self.assertIsNone(saved.get("active_worker"))
                self.assertTrue(saved.get("artifact_manifest_error"))
                self.assertFalse(any(row.get("mission_id") == mission["id"] for row in durable["agents"]))
                self.assertEqual(outside.read_bytes(), b"external bytes must survive failure handling")
                self.assertEqual(saved["steps"][-1]["status"], "FAILED")


if __name__ == "__main__":
    unittest.main()
