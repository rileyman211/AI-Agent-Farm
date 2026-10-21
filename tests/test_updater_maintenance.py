"""Offline update acceptance with isolated files, SQLite, and OS locks only."""
import importlib.util
import io
import json
import os
import hashlib
import py_compile
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
import zipfile
from contextlib import ExitStack, redirect_stdout
from pathlib import Path
from unittest.mock import patch
import sqlite3

from engine.runtime_lock import RuntimeSingletonLock


ROOT = Path(__file__).resolve().parents[1]
UPDATER = ROOT / "ULTRON_GET_LATEST_PYTHON.py"
PREVIOUS = "a" * 40
INCOMING = "b" * 40
PRESERVED = ("config", "data", "runs", "outbox", "inbox", "publication_drafts")


def load_updater():
    spec = importlib.util.spec_from_file_location("updater_maintenance_fixture", UPDATER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def sha(data):
    return hashlib.sha256(data).hexdigest()


class UpdaterMaintenanceTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="ultron-maintenance-")
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name)
        self.install = self.base / "install"
        self.source = self.base / "source"
        self.updater = load_updater()
        for directory in (*PRESERVED, "engine", "frontend"):
            (self.install / directory).mkdir(parents=True, exist_ok=True)
            (self.source / directory).mkdir(parents=True, exist_ok=True)
        for path, data in {
            "runtime.py": b"VERSION = 'old fixture'\n",
            "engine/worker.py": b"WORKER = 'old fixture'\n",
            "frontend/app.js": b"const fixture = 'old';\n",
        }.items():
            (self.install / path).write_bytes(data)
        for path, data in {
            "runtime.py": b"VERSION = 'incoming fixture'\n",
            "engine/worker.py": b"WORKER = 'incoming fixture'\n",
            "engine/commander.py": b"COMMANDER = 'incoming fixture'\n",
            "engine/introduced.py": b"INTRODUCED = True\n",
            "frontend/app.js": b"const fixture = 'incoming';\n",
        }.items():
            (self.source / path).write_bytes(data)
        for directory in PRESERVED:
            (self.install / directory / "local-user-fixture.txt").write_bytes(b"preserve local bytes\r\n")
            (self.source / directory / "local-user-fixture.txt").write_bytes(b"incoming must not overwrite\n")
            (self.source / directory / "incoming-only.txt").write_bytes(b"must not install in local state\n")
        (self.install / "config/ultron_engineering_state.json").write_bytes(b'{"checkpoint":"newer local branch"}\r\n')
        (self.source / "config/ultron_engineering_state.json").write_bytes(b'{"checkpoint":"stale incoming branch"}\n')
        (self.install / ".env").write_bytes(b"FIXTURE_ONLY=preserve\r\n")
        (self.source / ".env").write_bytes(b"FIXTURE_ONLY=incoming\n")
        self.state_path = self.install / "data/state.json"
        self.state_path.write_text(json.dumps({"missions": []}), encoding="utf-8")
        self.database = self.install / "data/automation.sqlite3"
        with sqlite3.connect(self.database) as connection:
            connection.execute("CREATE TABLE jobs(id TEXT PRIMARY KEY,state TEXT)")
        self.manifest = self.install / "data/application_source_manifest.json"
        self.manifest.write_text(json.dumps({
            "revision": PREVIOUS, "files": {path: sha((self.install / path).read_bytes())
                                           for path in ("runtime.py", "engine/worker.py", "frontend/app.js")},
        }), encoding="utf-8")
        self.marker = self.install / "data/update_transaction.json"
        self.lock_path = self.install / "data/runtime.singleton.lock"

    def app_files(self):
        return {path.relative_to(self.install).as_posix(): path.read_bytes()
                for path in self.install.rglob("*") if path.is_file()
                and path.relative_to(self.install).parts[0] not in (*PRESERVED, "_update_backups", ".git", "__pycache__")}

    def preserved_files(self):
        excluded = {"runtime.singleton.lock", "application_source_manifest.json", "update_transaction.json"}
        return {path.relative_to(self.install).as_posix(): path.read_bytes()
                for directory in PRESERVED for path in (self.install / directory).rglob("*")
                if path.is_file() and not (directory == "data" and path.name in excluded)}

    def maintenance(self, *, verify_revision_order=False):
        stack = ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(patch.object(self.updater, "_port_open", return_value=False))
        if not verify_revision_order:
            stack.enter_context(patch.object(self.updater, "_assert_revision_order", return_value=None, create=True))
        stack.enter_context(self.updater.maintenance(self.install))
        return stack

    def apply(self, validator=lambda root: None):
        return self.updater.apply_update(self.source, self.install, revision=INCOMING, validator=validator)

    def test_successful_update_preserves_all_local_configuration_and_artifact_bytes(self):
        preserved = self.preserved_files()
        environment = (self.install / ".env").read_bytes()
        validated = []

        def validate(root):
            self.assertEqual(root, self.install)
            self.assertEqual((root / "runtime.py").read_bytes(), (self.source / "runtime.py").read_bytes())
            validated.append(root)

        with self.maintenance():
            self.apply(validate)
        self.assertEqual(validated, [self.install])
        self.assertEqual(self.preserved_files(), preserved)
        self.assertEqual((self.install / ".env").read_bytes(), environment)
        self.assertFalse(self.marker.exists())
        manifest = json.loads(self.manifest.read_text())
        self.assertEqual(manifest["revision"], INCOMING)
        for relative, digest in manifest["files"].items():
            self.assertEqual(sha((self.install / relative).read_bytes()), digest)
            self.assertNotEqual(Path(relative).parts[0], "config")
        self.assertIn("engine/introduced.py", manifest["files"])

    def test_update_never_overwrites_or_deletes_its_recovery_interpreter_and_lock_protocol(self):
        controls = (
            "ULTRON_GET_LATEST_PYTHON.py", "ULTRON_GET_LATEST_WINDOWS.bat",
            "engine/runtime_lock.py", "engine/__init__.py",
        )
        previous = json.loads(self.manifest.read_text())
        for relative in controls:
            (self.install / relative).write_bytes(b"# installed recovery protocol fixture\n")
            (self.source / relative).write_bytes(b"# incoming protocol must require separate migration\n")
            previous["files"][relative] = sha((self.install / relative).read_bytes())
        self.manifest.write_text(json.dumps(previous), encoding="utf-8")
        before = {relative: (self.install / relative).read_bytes() for relative in controls}
        with self.maintenance():
            self.apply()
        for relative, data in before.items():
            self.assertEqual((self.install / relative).read_bytes(), data)
        current = json.loads(self.manifest.read_text())["files"]
        self.assertTrue(set(controls).isdisjoint(current))

    def test_apply_and_recovery_require_the_maintenance_guard(self):
        before = self.app_files()
        with self.assertRaises(RuntimeError):
            self.apply()
        with self.assertRaises(RuntimeError):
            self.updater.recover_interrupted_update(self.install)
        self.assertEqual(self.app_files(), before)
        self.assertFalse(self.marker.exists())

    def test_runtime_lock_held_before_listener_start_blocks_maintenance(self):
        runtime = RuntimeSingletonLock(self.lock_path)
        try:
            with patch.object(self.updater, "_port_open", return_value=False):
                with self.assertRaises(RuntimeError):
                    with self.updater.maintenance(self.install):
                        self.fail("maintenance entered while runtime owns singleton")
        finally:
            runtime.release()
        self.assertFalse(self.marker.exists())

    def test_maintenance_guard_fences_another_runtime_process(self):
        code = (
            "import sys; sys.path.insert(0,sys.argv[1]); "
            "from engine.runtime_lock import RuntimeSingletonLock; RuntimeSingletonLock(sys.argv[2])"
        )
        with self.maintenance():
            result = subprocess.run(
                [sys.executable, "-c", code, str(ROOT), str(self.lock_path)],
                cwd=self.base, capture_output=True, text=True, timeout=10, check=False,
            )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("lock", result.stderr.lower())

    def test_real_runtime_entrypoint_rejects_marker_before_execution_imports_or_state_writes(self):
        probe = self.base / "runtime-startup-probe"
        (probe / "data").mkdir(parents=True)
        (probe / "runtime.py").write_bytes((ROOT / "runtime.py").read_bytes())
        (probe / "data/update_transaction.json").write_text('{"fixture":"unfinished update"}')
        state = probe / "data/state.json"
        state.write_bytes(b'{"missions":[],"fixture":"preserve"}\n')
        before = state.read_bytes()
        child = r'''
import builtins, pathlib, runpy, sys
sys.path.insert(0,sys.argv[1])
original_import=builtins.__import__
def guarded_import(name,*args,**kwargs):
    if name in {'engine.source_identity','engine.artifacts','engine.providers','engine.state','engine.runner'}:
        raise AssertionError('execution import happened before maintenance refusal')
    return original_import(name,*args,**kwargs)
builtins.__import__=guarded_import
runpy.run_path(sys.argv[2],run_name='__main__')
'''
        result = subprocess.run(
            [sys.executable, "-c", child, str(ROOT), str(probe / "runtime.py")],
            cwd=probe, capture_output=True, text=True, timeout=10, check=False,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("unfinished update", result.stderr.lower())
        self.assertNotIn("execution import happened", result.stderr)
        self.assertEqual(state.read_bytes(), before)

    def test_listener_blocks_maintenance_before_download_or_source_mutation(self):
        before = self.app_files()
        with patch.object(self.updater, "_port_open", return_value=True):
            with self.assertRaises(RuntimeError):
                with self.updater.maintenance(self.install):
                    self.fail("listener was treated as idle")
        self.assertEqual(self.app_files(), before)
        self.assertFalse(self.marker.exists())

    def test_starting_and_running_durable_queue_jobs_block_maintenance(self):
        for state in ("STARTING", "RUNNING"):
            with self.subTest(state=state):
                with sqlite3.connect(self.database) as connection:
                    connection.execute("DELETE FROM jobs")
                    connection.execute("INSERT INTO jobs VALUES('fixture-active',?)", (state,))
                with patch.object(self.updater, "_port_open", return_value=False), self.assertRaises(RuntimeError):
                    with self.updater.maintenance(self.install):
                        self.fail("durable active queue work was ignored")
        self.assertFalse(self.marker.exists())

    def test_running_missions_or_inflight_steps_block_maintenance(self):
        for mission in ({"id": "fixture", "status": "RUNNING"},
                        {"id": "fixture", "status": "PAUSED", "step_in_progress": True}):
            with self.subTest(mission=mission):
                self.state_path.write_text(json.dumps({"missions": [mission]}), encoding="utf-8")
                with patch.object(self.updater, "_port_open", return_value=False), self.assertRaises(RuntimeError):
                    with self.updater.maintenance(self.install):
                        self.fail("mission execution was ignored")

    def test_corrupt_or_unreadable_durable_state_cannot_count_as_idle(self):
        original = self.state_path.read_bytes()
        for payload in (b"not JSON", b'{"missions":"invalid-shape"}'):
            with self.subTest(payload=payload):
                self.state_path.write_bytes(payload)
                with patch.object(self.updater, "_port_open", return_value=False), self.assertRaises(RuntimeError):
                    with self.updater.maintenance(self.install):
                        self.fail("invalid state counted as idle")
        self.state_path.write_bytes(original)
        self.database.write_bytes(b"not a SQLite database")
        with patch.object(self.updater, "_port_open", return_value=False), self.assertRaises(RuntimeError):
            with self.updater.maintenance(self.install):
                self.fail("corrupt queue counted as idle")

    def test_validation_failure_restores_exact_application_set_and_previous_manifest(self):
        before = self.app_files()
        preserved = self.preserved_files()
        manifest = self.manifest.read_bytes()

        def reject(root):
            self.assertTrue((root / "engine/introduced.py").exists())
            raise RuntimeError("fixture validator rejected incoming application")

        with self.maintenance(), self.assertRaises(RuntimeError):
            self.apply(reject)
        self.assertEqual(self.app_files(), before)
        self.assertEqual(self.preserved_files(), preserved)
        self.assertEqual(self.manifest.read_bytes(), manifest)
        self.assertFalse(self.marker.exists())

    def test_rollback_cannot_execute_rejected_bytecode_when_source_size_and_mtime_match(self):
        local = self.install / "engine/worker.py"
        incoming = self.source / "engine/worker.py"
        local.write_bytes(b"VALUE = 'old'\n")
        incoming.write_bytes(b"VALUE = 'new'\n")
        for path in (local, incoming):
            os.utime(path, (1700000000, 1700000000))
        manifest = json.loads(self.manifest.read_text())
        manifest["files"]["engine/worker.py"] = sha(local.read_bytes())
        self.manifest.write_text(json.dumps(manifest), encoding="utf-8")

        def reject_after_compile(root):
            py_compile.compile(str(root / "engine/worker.py"), doraise=True)
            raise RuntimeError("fixture rejected validation after compiling incoming source")

        with self.maintenance(), self.assertRaises(RuntimeError):
            self.apply(reject_after_compile)
        self.assertEqual(local.read_bytes(), b"VALUE = 'old'\n")
        child = (
            "import importlib.util,sys; "
            "s=importlib.util.spec_from_file_location('fixture_worker',sys.argv[1]); "
            "m=importlib.util.module_from_spec(s); s.loader.exec_module(m); print(m.VALUE)"
        )
        result = subprocess.run(
            [sys.executable, "-c", child, str(local)], cwd=self.base,
            capture_output=True, text=True, timeout=10, check=True,
        )
        self.assertEqual(result.stdout.strip(), "old")
        self.assertFalse(self.marker.exists())

    def test_dirty_known_application_file_refuses_before_overwrite(self):
        (self.install / "engine/worker.py").write_bytes(b"NEWER_USER_EDIT = True\n")
        before = self.app_files()
        with self.maintenance(), self.assertRaises(RuntimeError):
            self.apply()
        self.assertEqual(self.app_files(), before)
        self.assertFalse(self.marker.exists())

    def test_user_edit_between_baseline_verification_and_backup_cannot_be_accepted_as_old_source(self):
        before = self.app_files()
        copy = shutil.copy2
        edited = False
        user_bytes = b"NEWER_USER_EDIT_BEFORE_BACKUP = True\n"

        def edit_after_first_incoming_file_was_staged(source, destination, *args, **kwargs):
            nonlocal edited
            result = copy(source, destination, *args, **kwargs)
            if not edited and Path(source) == self.source / "engine/commander.py":
                edited = True
                (self.install / "engine/worker.py").write_bytes(user_bytes)
            return result

        with self.maintenance(), patch.object(
            self.updater.shutil, "copy2", side_effect=edit_after_first_incoming_file_was_staged,
        ), self.assertRaises(RuntimeError):
            self.apply()
        self.assertTrue(edited)
        before["engine/worker.py"] = user_bytes
        self.assertEqual(self.app_files(), before)
        self.assertFalse(self.marker.exists())

    def test_editor_change_during_overlay_is_preserved_and_keeps_startup_fenced(self):
        replace = os.replace
        edited = False
        user_bytes = b"NEWER_USER_EDIT_DURING_MAINTENANCE = True\n"

        def edit_later_target_after_first_replacement(source, destination):
            nonlocal edited
            result = replace(source, destination)
            if not edited and Path(destination) == self.install / "engine/commander.py":
                edited = True
                (self.install / "runtime.py").write_bytes(user_bytes)
            return result

        with self.maintenance(), patch.object(
            self.updater.os, "replace", side_effect=edit_later_target_after_first_replacement,
        ), self.assertRaises(RuntimeError):
            self.apply()
        self.assertTrue(edited)
        self.assertEqual((self.install / "runtime.py").read_bytes(), user_bytes)
        self.assertTrue(self.marker.exists())
        with self.assertRaisesRegex(RuntimeError, "(?i)maintenance|update"):
            RuntimeSingletonLock(self.lock_path)

    def test_locally_deleted_managed_application_file_is_drift_not_permission_to_recreate(self):
        (self.install / "engine/worker.py").unlink()
        before = self.app_files()
        with self.maintenance(), self.assertRaises(RuntimeError):
            self.apply()
        self.assertEqual(self.app_files(), before)
        self.assertFalse(self.marker.exists())

    def add_upstream_removed_module(self):
        relative = "engine/removed_upstream.py"
        path = self.install / relative
        path.write_bytes(b"PREVIOUSLY_MANAGED = True\n")
        manifest = json.loads(self.manifest.read_text())
        manifest["files"][relative] = sha(path.read_bytes())
        self.manifest.write_text(json.dumps(manifest), encoding="utf-8")
        return path

    def test_verified_upstream_removed_module_is_deleted_and_removed_from_manifest(self):
        removed = self.add_upstream_removed_module()
        with self.maintenance():
            self.apply()
        self.assertFalse(removed.exists())
        self.assertNotIn("engine/removed_upstream.py", json.loads(self.manifest.read_text())["files"])

    def test_upstream_removal_is_rolled_back_with_the_previous_application_set(self):
        self.add_upstream_removed_module()
        before = self.app_files()
        manifest = self.manifest.read_bytes()

        def rejected(root):
            self.assertFalse((root / "engine/removed_upstream.py").exists())
            raise RuntimeError("fixture rejects application after upstream module removal")

        with self.maintenance(), self.assertRaises(RuntimeError):
            self.apply(rejected)
        self.assertEqual(self.app_files(), before)
        self.assertEqual(self.manifest.read_bytes(), manifest)
        self.assertFalse(self.marker.exists())

    def test_crash_recovery_restores_a_module_deleted_by_the_interrupted_update(self):
        removed = self.add_upstream_removed_module()
        before = self.app_files()
        self.interrupted_update()
        self.assertFalse(removed.exists())
        with self.maintenance():
            self.updater.recover_interrupted_update(self.install)
        self.assertEqual(self.app_files(), before)
        self.assertFalse(self.marker.exists())

    def test_unknown_existing_collision_is_preserved_and_refuses_the_update(self):
        (self.install / "engine/introduced.py").write_bytes(b"USER_MODULE = True\n")
        before = self.app_files()
        with self.maintenance(), self.assertRaises(RuntimeError):
            self.apply()
        self.assertEqual(self.app_files(), before)
        self.assertFalse(self.marker.exists())

    def test_invalid_existing_manifest_refuses_unknown_baseline(self):
        self.manifest.write_bytes(b"malformed fixture manifest")
        before = self.app_files()
        with self.maintenance(), self.assertRaises(RuntimeError):
            self.apply()
        self.assertEqual(self.app_files(), before)
        self.assertFalse(self.marker.exists())

    def interrupted_update(self):
        child = r'''
import importlib.util, os, pathlib, sys
sys.path.insert(0,sys.argv[1])
spec=importlib.util.spec_from_file_location('fixture_updater',sys.argv[2])
updater=importlib.util.module_from_spec(spec); spec.loader.exec_module(updater)
updater._port_open=lambda *args,**kwargs:False
updater._assert_revision_order=lambda *args,**kwargs:None
def stopped(*args,**kwargs): os._exit(71)
with updater.maintenance(pathlib.Path(sys.argv[3])):
    updater.apply_update(pathlib.Path(sys.argv[4]),pathlib.Path(sys.argv[3]),revision='b'*40,validator=stopped)
'''
        result = subprocess.run(
            [sys.executable, "-c", child, str(ROOT), str(UPDATER), str(self.install), str(self.source)],
            cwd=self.base, capture_output=True, text=True, timeout=10, check=False,
        )
        self.assertEqual(result.returncode, 71, result.stdout + result.stderr)
        self.assertTrue(self.marker.is_file())

    def test_crashed_overlay_blocks_runtime_until_full_recovery_then_allows_restart(self):
        before = self.app_files()
        manifest = self.manifest.read_bytes()
        self.interrupted_update()
        self.assertNotEqual(self.app_files(), before)
        with self.assertRaisesRegex(RuntimeError, "(?i)maintenance|update"):
            RuntimeSingletonLock(self.lock_path)
        with self.maintenance():
            self.updater.recover_interrupted_update(self.install)
        self.assertEqual(self.app_files(), before)
        self.assertEqual(self.manifest.read_bytes(), manifest)
        self.assertFalse(self.marker.exists())
        runtime = RuntimeSingletonLock(self.lock_path)
        runtime.release()

    def test_existing_unfinished_transaction_blocks_another_apply(self):
        self.interrupted_update()
        partial = self.app_files()
        with self.maintenance(), self.assertRaises(RuntimeError):
            self.apply()
        self.assertEqual(self.app_files(), partial)
        self.assertTrue(self.marker.exists())

    def test_failed_recovery_keeps_startup_blocked_and_can_resume_rollback(self):
        before = self.app_files()
        self.interrupted_update()
        replace = os.replace

        def storage_failure(source, destination):
            if Path(destination) == self.install / "runtime.py":
                raise OSError("fixture storage failure during runtime restore")
            return replace(source, destination)

        with self.maintenance(), patch.object(self.updater.os, "replace", side_effect=storage_failure):
            with self.assertRaises(OSError):
                self.updater.recover_interrupted_update(self.install)
        self.assertTrue(self.marker.exists())
        with self.assertRaisesRegex(RuntimeError, "(?i)maintenance|update"):
            RuntimeSingletonLock(self.lock_path)
        with self.maintenance():
            self.updater.recover_interrupted_update(self.install)
        self.assertEqual(self.app_files(), before)
        self.assertFalse(self.marker.exists())

    def test_corrupt_rollback_backup_cannot_clear_the_startup_blocker(self):
        self.interrupted_update()
        partial = self.app_files()
        backups = [path for path in (self.install / "_update_backups").rglob("worker.py")
                   if path.read_bytes() == b"WORKER = 'old fixture'\n"]
        self.assertEqual(len(backups), 1)
        backups[0].write_bytes(b"CORRUPT_FIXTURE_BACKUP = True\n")
        with self.maintenance(), self.assertRaises(RuntimeError):
            self.updater.recover_interrupted_update(self.install)
        self.assertTrue(self.marker.exists())
        self.assertEqual(self.app_files(), partial)
        with self.assertRaisesRegex(RuntimeError, "(?i)maintenance|update"):
            RuntimeSingletonLock(self.lock_path)

    def test_unexpected_user_deletion_after_crash_is_not_recreated_by_recovery(self):
        self.interrupted_update()
        deleted = self.install / "engine/worker.py"
        self.assertTrue(deleted.exists())
        deleted.unlink()
        partial = self.app_files()
        with self.maintenance(), self.assertRaises(RuntimeError):
            self.updater.recover_interrupted_update(self.install)
        self.assertFalse(deleted.exists())
        self.assertEqual(self.app_files(), partial)
        self.assertTrue(self.marker.exists())
        with self.assertRaisesRegex(RuntimeError, "(?i)maintenance|update"):
            RuntimeSingletonLock(self.lock_path)

    def test_source_and_destination_symlinks_cannot_escape_installation(self):
        outside = self.base / "outside.py"
        outside.write_bytes((self.install / "engine/worker.py").read_bytes())
        incoming = self.source / "engine/worker.py"
        incoming.unlink()
        incoming.symlink_to(outside)
        with self.maintenance(), self.assertRaises(RuntimeError):
            self.apply()
        incoming.unlink()
        incoming.write_bytes(b"WORKER = 'incoming fixture'\n")
        destination = self.install / "engine/worker.py"
        destination.unlink()
        destination.symlink_to(outside)
        original = outside.read_bytes()
        with self.maintenance(), self.assertRaises(RuntimeError):
            self.apply()
        self.assertEqual(outside.read_bytes(), original)
        self.assertTrue(destination.is_symlink())
        self.assertFalse(self.marker.exists())

    def fake_archive(self, root, work, destination):
        with zipfile.ZipFile(destination, "w") as archive:
            for path in self.source.rglob("*"):
                if path.is_file():
                    archive.write(path, "fixture-source/" + path.relative_to(self.source).as_posix())
        return INCOMING, "synthetic local fixture archive"

    def main(self, *arguments, protocol=True, archive=None):
        stack = ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(patch.object(self.updater, "resolve_root", return_value=self.install))
        stack.enter_context(patch.object(self.updater, "_port_open", return_value=False))
        if protocol:
            stack.enter_context(patch.object(self.updater, "_assert_runtime_protocol", return_value=None))
        fetch = stack.enter_context(patch.object(
            self.updater, "create_private_repo_archive", side_effect=archive or self.fake_archive,
        ))
        stack.enter_context(patch("sys.argv", [str(UPDATER), "--root", str(self.install),
                                              "--maintenance-protocol", "1", *arguments]))
        return stack, fetch

    def test_default_and_no_start_cli_never_stop_requeue_start_or_poll_runtime(self):
        for arguments in ((), ("--no-start",)):
            with self.subTest(arguments=arguments), self.main(*arguments)[0]:
                with ExitStack() as stack:
                    for name in ("stop_local_runtime", "safe_requeue", "start_ultron", "wait_for_runtime"):
                        stack.enter_context(patch.object(
                            self.updater, name, create=True,
                            side_effect=AssertionError("offline updater must not call " + name),
                        ))
                    applied = stack.enter_context(patch.object(self.updater, "apply_update", return_value={"revision": INCOMING}))
                    with redirect_stdout(io.StringIO()):
                        self.updater.main()
                    applied.assert_called_once()

    def test_active_work_cli_refuses_before_archive_or_download(self):
        with sqlite3.connect(self.database) as connection:
            connection.execute("INSERT INTO jobs VALUES('fixture-active','RUNNING')")
        with self.main()[0]:
            with self.assertRaises(RuntimeError), redirect_stdout(io.StringIO()):
                self.updater.main()
            self.updater.create_private_repo_archive.assert_not_called()

    def test_legacy_runtime_protocol_refuses_before_archive_or_download(self):
        with self.main(protocol=False)[0]:
            with self.assertRaises(RuntimeError), redirect_stdout(io.StringIO()):
                self.updater.main()
            self.updater.create_private_repo_archive.assert_not_called()

    def test_cli_recovers_interrupted_application_before_protocol_checks_or_new_downloads(self):
        before = self.app_files()
        self.interrupted_update()
        with self.main(protocol=False)[0], patch.object(
            self.updater, "_assert_runtime_protocol", side_effect=AssertionError("must recover before protocol inspection"),
        ) as protocol:
            with redirect_stdout(io.StringIO()):
                self.updater.main()
            protocol.assert_not_called()
            self.updater.create_private_repo_archive.assert_not_called()
        self.assertEqual(self.app_files(), before)
        self.assertFalse(self.marker.exists())

    def test_archive_traversal_is_rejected_before_apply(self):
        def traversal(root, work, destination):
            with zipfile.ZipFile(destination, "w") as archive:
                archive.writestr("fixture-source/runtime.py", "# fixture\n")
                archive.writestr("fixture-source/engine/commander.py", "# fixture\n")
                archive.writestr("../escape.py", "ESCAPED = True\n")
            return INCOMING, "synthetic traversal fixture"

        with self.main(archive=traversal)[0], patch.object(self.updater, "apply_update") as apply:
            with self.assertRaises(RuntimeError), redirect_stdout(io.StringIO()):
                self.updater.main()
            apply.assert_not_called()
        self.assertFalse((self.base / "escape.py").exists())

    def test_archive_symlink_is_rejected_before_any_extraction(self):
        archive_path = self.base / "symlink.zip"
        with zipfile.ZipFile(archive_path, "w") as archive:
            archive.writestr("fixture-source/runtime.py", "# fixture\n")
            archive.writestr("fixture-source/engine/commander.py", "# fixture\n")
            link = zipfile.ZipInfo("fixture-source/engine/escaped.py")
            link.create_system = 3
            link.external_attr = (stat.S_IFLNK | 0o777) << 16
            archive.writestr(link, "../../outside.py")
        extract = self.base / "extract"
        extract.mkdir()
        with self.assertRaises(RuntimeError):
            self.updater.extract_archive(archive_path, extract)
        self.assertEqual(list(extract.iterdir()), [])

    def test_manifest_without_revision_graph_cannot_authorize_newer_or_older_source(self):
        before = self.app_files()
        with self.maintenance(verify_revision_order=True), self.assertRaises(RuntimeError):
            self.apply()
        self.assertEqual(self.app_files(), before)
        self.assertFalse(self.marker.exists())

    def git_fixture(self):
        if not shutil.which("git"):
            self.skipTest("local Git is required for source ancestry acceptance")

        def git(*arguments):
            result = subprocess.run(
                ["git", "-C", str(self.install), *arguments],
                capture_output=True, text=True, timeout=10, check=True,
            )
            return result.stdout.strip()

        self.manifest.unlink()
        (self.install / ".gitignore").write_text(
            "\n".join('/' + name for name in (*PRESERVED, ".env", "_update_backups")) + "\n",
            encoding="utf-8",
        )
        git("init", "-q")
        git("add", "--all")
        git("-c", "user.name=Local fixture", "-c", "user.email=fixture@example.com", "commit", "-qm", "old fixture source")
        previous = git("rev-parse", "HEAD")
        for relative in ("runtime.py", "engine/worker.py", "engine/commander.py", "engine/introduced.py", "frontend/app.js"):
            destination = self.install / relative
            destination.write_bytes((self.source / relative).read_bytes())
        git("add", "--all")
        git("-c", "user.name=Local fixture", "-c", "user.email=fixture@example.com", "commit", "-qm", "incoming fixture source")
        incoming = git("rev-parse", "HEAD")
        git("checkout", "--detach", "-q", previous)
        return previous, incoming

    def test_clean_local_git_ancestor_can_authorize_update_without_a_manifest(self):
        _, revision = self.git_fixture()
        with self.maintenance(verify_revision_order=True):
            self.updater.apply_update(self.source, self.install, revision=revision, validator=lambda root: None)
        self.assertEqual(json.loads(self.manifest.read_text())["revision"], revision)
        self.assertEqual((self.install / "runtime.py").read_bytes(), (self.source / "runtime.py").read_bytes())

    def test_recorded_manifest_revision_prevents_downgrade_even_when_git_head_is_older(self):
        previous, incoming = self.git_fixture()
        with self.maintenance(verify_revision_order=True):
            self.updater.apply_update(self.source, self.install, revision=incoming, validator=lambda root: None)
        before = self.app_files()
        with self.maintenance(verify_revision_order=True), self.assertRaises(RuntimeError):
            self.updater.apply_update(self.source, self.install, revision=previous, validator=lambda root: None)
        self.assertEqual(self.app_files(), before)
        self.assertEqual(json.loads(self.manifest.read_text())["revision"], incoming)

    def test_dirty_git_application_is_preserved_and_refuses_update(self):
        _, incoming = self.git_fixture()
        (self.install / "engine/worker.py").write_bytes(b"NEWER_USER_EDIT = True\n")
        before = self.app_files()
        with self.maintenance(verify_revision_order=True), self.assertRaises(RuntimeError):
            self.updater.apply_update(self.source, self.install, revision=incoming, validator=lambda root: None)
        self.assertEqual(self.app_files(), before)
        self.assertFalse(self.marker.exists())

    def test_edit_after_clean_git_check_cannot_become_the_verified_source_snapshot(self):
        _, incoming = self.git_fixture()
        before = self.app_files()
        quiet = self.updater._quiet_command
        edited = False
        user_bytes = b"USER_EDIT_AFTER_CLEAN_GIT_CHECK = True\n"

        def edit_before_tracked_source_hashes_are_captured(command, **kwargs):
            nonlocal edited
            result = quiet(command, **kwargs)
            if not edited and command[-2:] == ["ls-files", "-z"]:
                edited = True
                (self.install / "engine/worker.py").write_bytes(user_bytes)
            return result

        with self.maintenance(verify_revision_order=True), patch.object(
            self.updater, "_quiet_command", side_effect=edit_before_tracked_source_hashes_are_captured,
        ), self.assertRaises(RuntimeError):
            self.updater.apply_update(self.source, self.install, revision=incoming, validator=lambda root: None)
        self.assertTrue(edited)
        before["engine/worker.py"] = user_bytes
        self.assertEqual(self.app_files(), before)
        self.assertFalse(self.marker.exists())


if __name__ == "__main__":
    unittest.main()
