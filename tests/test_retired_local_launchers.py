"""Static BAT retirement contracts and executable Python CLI refusal tests."""
import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
CONFIGURATOR = ROOT / "tools/configure_starnet_ollama_farm.py"
RETIRED_LAUNCHERS = (
    "ULTRON_COMPLETE_ENGINE_SYNC_AND_RUN.bat",
    "ULTRON_SYNC_CONFIG_AND_RESUME.bat",
    "ULTRON_FIX_LOCAL_CASH_QUEUE.bat",
    "ULTRON_FIX_COMMANDER_OLLAMA_ROUTE.bat",
    "ULTRON_FORCE_LOCAL_OLLAMA_FARM.bat",
    "ULTRON_DIRECT_LOCAL_OLLAMA_REPAIR_AND_RUN.bat",
    "ULTRON_RESUME_DIRECT_LOCAL_OLLAMA.bat",
    "ULTRON_RESUME_AFTER_FONT_FIX.bat",
    "ULTRON_FAST_LOCAL_BRAIN_WINDOWS.bat",
    "ULTRON_FAST_LOCAL_BRAIN_WINDOWS_V2.bat",
)
NOTICE_TARGETS = (
    "docs/LOCAL_LAUNCHER_SAFETY.md",
    "ULTRON_ONE_CLICK_WINDOWS.bat",
    "ULTRON_GET_LATEST_WINDOWS.bat",
)


def notice_commands(text):
    """A narrow source contract, not a general cmd.exe parser/emulator."""
    if any(ord(char) > 126 or ord(char) < 32 and char not in "\r\n" for char in text):
        raise ValueError("notice must use printable ASCII and normal line endings")
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if not lines or lines[0].lower() != "@echo off" or lines[-1].lower() != "exit /b 2":
        raise ValueError("notice must start with @echo off and end with fixed failure exit /b 2")
    for line in lines[1:-1]:
        low = line.lower()
        if low == "setlocal enableextensions" or low == "echo.":
            continue
        if not (low.startswith("echo ") or low.startswith("title ")):
            raise ValueError("unexpected executable command: " + line)
        literal = line.split(" ", 1)[1]
        if not literal or any(char in literal for char in "%!&|<>^()"):
            raise ValueError("notice text must be literal with no CMD expansion or metacharacters")
    return lines


class RetiredLocalLauncherTests(unittest.TestCase):
    def test_all_ten_entrypoints_only_print_retirement_guidance_and_fail(self):
        for filename in RETIRED_LAUNCHERS:
            with self.subTest(launcher=filename):
                text = (ROOT / filename).read_text(encoding="utf-8-sig")
                try:
                    commands = notice_commands(text)
                except ValueError as exc:
                    self.fail(str(exc))
                self.assertIn("retired", text.lower())
                echo_text = "\n".join(line[5:] for line in commands if line.lower().startswith("echo "))
                for target in NOTICE_TARGETS:
                    self.assertIn(target.lower(), echo_text.replace("\\", "/").lower())
                    self.assertTrue((ROOT / target).is_file(), target)

    def test_notice_contract_rejects_automatic_handoff_and_disguised_commands(self):
        for command in (
            "call ULTRON_ONE_CLICK_WINDOWS.bat",
            "start ULTRON_GET_LATEST_WINDOWS.bat",
            "powershell.exe -Command Stop-Process",
            "echo Read guide & call ULTRON_ONE_CLICK_WINDOWS.bat",
            "echo %COMSPEC%",
            "echo !ULTRON_MODEL!",
            "echo guide > config.json",
            "echo guide | python",
            "echo continued^",
            "echo grouped (command)",
            "rem harmless & del config.json",
            ":hidden",
        ):
            with self.subTest(command=command), self.assertRaises(ValueError):
                notice_commands("@echo off\n" + command + "\nexit /b 2\n")
        with self.assertRaises(ValueError):
            notice_commands("@echo off\necho retired\nexit /b 0\n")
        with self.assertRaises(ValueError):
            notice_commands("@echo off\necho retired\nexit /b 2\ncall other.bat\n")

    @staticmethod
    def seed_user_workspaces(root):
        local = root / "Local"
        roaming = root / "Roaming"
        for workspace in (
            local / "StarNet/workspaces", local / "Skynet/workspaces",
            roaming / "ai.skynet.harness/workspaces",
        ):
            workspace.mkdir(parents=True)
            (workspace / "agent.roster.json").write_text(json.dumps({
                "version": 1, "agents": [{
                    "agentId": "oracle", "name": "ORACLE", "provider": "user-provider",
                    "model": "user-chosen-model", "custom": "Preserve this roster verbatim.",
                }],
            }), encoding="utf-8")
            (workspace / "agent.save.json").write_text(json.dumps({
                "doc": {"agent": {"id": "user-lead", "model": "user-chosen-model"},
                        "agents": [{"id": "user-crew", "custom": "preserve"}]},
                "savedAt": "fixture-user-save",
            }), encoding="utf-8")
        return local, roaming

    @staticmethod
    def files_under(root):
        return {path.relative_to(root).as_posix(): path.read_bytes()
                for path in root.rglob("*") if path.is_file()}

    def assert_cli_refuses_without_writing(self, override):
        with tempfile.TemporaryDirectory(prefix="ultron-retired-cli-") as temporary:
            root = Path(temporary)
            local, roaming = self.seed_user_workspaces(root)
            before = self.files_under(root)
            environment = os.environ.copy()
            environment["LOCALAPPDATA"] = str(local)
            environment["APPDATA"] = str(roaming)
            if override is None:
                environment.pop("ULTRON_LOCAL_MODEL", None)
            else:
                environment["ULTRON_LOCAL_MODEL"] = override
            # Execute the actual __main__ path in a child interpreter while
            # confining even legacy Path.home() discovery to this fixture.
            bootstrap = (
                "import pathlib,runpy,sys; "
                "fixture_home=pathlib.Path(sys.argv[2]); "
                "pathlib.Path.home=classmethod(lambda cls: fixture_home); "
                "script=sys.argv[1]; sys.argv=[script]; "
                "runpy.run_path(script,run_name='__main__')"
            )
            result = subprocess.run(
                [sys.executable, "-c", bootstrap, str(CONFIGURATOR), str(root / "FixtureHome")],
                cwd=root, env=environment,
                capture_output=True, text=True, timeout=10, check=False,
            )
            self.assertEqual(self.files_under(root), before, "CLI changed user files or created backup artifacts")
            self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
            output = result.stdout + result.stderr
            self.assertIn("retired", output.lower())
            self.assertIn("docs/local_launcher_safety.md", output.replace("\\", "/").lower())
            self.assertNotIn("STARNET_WORKSPACE=", output)
            self.assertNotIn("ROSTER_BACKUP=", output)

    def test_python_cli_default_refuses_and_preserves_all_seeded_user_files(self):
        self.assert_cli_refuses_without_writing(None)

    def test_python_cli_explicit_small_model_refuses_and_preserves_all_seeded_user_files(self):
        self.assert_cli_refuses_without_writing("qwen3:1.7b")

    def test_direct_main_refuses_before_workspace_discovery_backup_or_patch_helpers(self):
        spec = importlib.util.spec_from_file_location("retired_starnet_configurator_fixture", CONFIGURATOR)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        for model in (module.MODEL, "qwen3:1.7b"):
            with self.subTest(model=model):
                output = io.StringIO()
                with patch.object(module, "MODEL", model), \
                     patch.object(module, "candidates", side_effect=AssertionError("workspace discovery must not run")) as discovery, \
                     patch.object(module, "backup", side_effect=AssertionError("backup must not run")) as backup, \
                     patch.object(module, "patch_roster", side_effect=AssertionError("roster patch must not run")) as roster, \
                     patch.object(module, "patch_save", side_effect=AssertionError("save patch must not run")) as save, \
                     redirect_stdout(output), redirect_stderr(output):
                    self.assertEqual(module.main(), 2)
                for helper in (discovery, backup, roster, save):
                    helper.assert_not_called()
                self.assertIn("retired", output.getvalue().lower())


if __name__ == "__main__":
    unittest.main()
