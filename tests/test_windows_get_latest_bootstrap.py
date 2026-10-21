import unittest
from pathlib import Path

from tests.test_retired_local_launchers import notice_commands

ROOT = Path(__file__).resolve().parents[1]


class WindowsGetLatestBootstrapTests(unittest.TestCase):
    def test_batch_uses_environment_handoff_and_checked_protocol(self):
        text = (ROOT / 'ULTRON_GET_LATEST_WINDOWS.bat').read_text(encoding='utf-8')
        self.assertIn('set "ULTRON_INSTALL_ROOT=%INSTALL_ROOT%"', text)
        self.assertIn('%PYTHON_CMD% "%PYUPDATER%" --root "%INSTALL_ROOT%" --maintenance-protocol 1 --no-start', text)
        self.assertNotIn('-InstallRoot "%INSTALL_ROOT%"', text)

    def test_bootstrap_never_replaces_missing_updater_before_maintenance_guard(self):
        text = (ROOT / 'ULTRON_GET_LATEST_WINDOWS.bat').read_text(encoding='utf-8')
        self.assertIn('if not exist "%PYUPDATER%"', text)
        self.assertIn('exit /b 2', text)
        for command in ('fetch --quiet', 'gh api', 'Invoke-WebRequest', 'move /y', 'curl.exe'):
            self.assertNotIn(command, text)

    def test_python_updater_retains_private_repo_auth_and_exact_archive_revision(self):
        text = (ROOT / 'ULTRON_GET_LATEST_PYTHON.py').read_text(encoding='utf-8')
        for contract in ('GIT_TERMINAL_PROMPT', 'GCM_INTERACTIVE', 'discover_github_token',
                         'fetch", "--quiet", "origin", "main"', '/zipball/{head}',
                         '--prefix=AI-Agent-Farm-{head}/', 'merge-base', '--is-ancestor'):
            self.assertIn(contract, text)

    def test_python_updater_shares_runtime_lock_instead_of_stopping_live_processes(self):
        text = (ROOT / 'ULTRON_GET_LATEST_PYTHON.py').read_text(encoding='utf-8')
        self.assertIn('RuntimeSingletonLock', text)
        self.assertIn('runtime.singleton.lock', text)
        self.assertNotIn('Stop-Process', text)
        self.assertNotIn('def stop_local_runtime', text)

    def test_python_updater_never_starts_or_requeues_business_work(self):
        text = (ROOT / 'ULTRON_GET_LATEST_PYTHON.py').read_text(encoding='utf-8')
        for action in ('subprocess.Popen', 'ULTRON_FORCE_RESTART', 'def start_ultron',
                       'def safe_requeue', 'def wait_for_runtime', 'requeue_latest_commander_safe_failures.py'):
            self.assertNotIn(action, text)
        self.assertIn('updates are always offline', text)

    def test_alternate_powershell_updater_is_retired_before_any_action(self):
        lines = [x.strip() for x in (ROOT / 'ULTRON_GET_LATEST_WINDOWS.ps1').read_text().splitlines() if x.strip()]
        self.assertEqual(len(lines), 3)
        self.assertTrue(lines[0].startswith('param('))
        self.assertTrue(lines[1].startswith("Write-Error 'RETIRED:"))
        self.assertEqual(lines[2], 'exit 2')

    def test_get_latest_prefers_canonical_current_before_legacy(self):
        bat = (ROOT / 'ULTRON_GET_LATEST_WINDOWS.bat').read_text(encoding='utf-8')
        current = r'F:\Documents\Ultron\ULTRON_CURRENT\src'
        legacy = r'F:\Documents\Ultron\Ultron v v0.4\src'
        self.assertLess(bat.index(current), bat.index(legacy))

    def test_python_root_resolver_rejects_update_backup_roots(self):
        text = (ROOT / 'ULTRON_GET_LATEST_PYTHON.py').read_text(encoding='utf-8')
        for rejected in ('updater_hotfix', '_update_backups', '_safe_batch_requeue_backup_', '$recycle.bin'):
            self.assertIn(rejected, text.lower())

    def test_requeue_never_uses_launcher_backup_folder_as_state_root(self):
        text = (ROOT / 'ULTRON_REQUEUE_LATEST_SAFE_WINDOWS.bat').read_text(encoding='utf-8')
        self.assertIn('_update_backups', text)
        self.assertIn('_safe_batch_requeue_backup_', text)
        self.assertNotIn('call :TryRoot "%~dp0"', text)

    def test_local_config_is_explicitly_excluded_from_application_overlay(self):
        text = (ROOT / 'ULTRON_GET_LATEST_PYTHON.py').read_text(encoding='utf-8')
        self.assertIn('"config"', text)
        self.assertIn('def excluded_relative', text)
        self.assertIn('def _verify_application_baseline', text)

    def test_legacy_repair_cannot_download_or_invoke_alternate_updater(self):
        text = (ROOT / 'ULTRON_REPAIR_AND_RUN_WINDOWS.bat').read_text(encoding='utf-8')
        notice_commands(text)
        self.assertIn('[RETIRED]', text)

    def test_one_click_uses_self_contained_supported_starter(self):
        text = (ROOT / 'ULTRON_ONE_CLICK_WINDOWS.bat').read_text(encoding='utf-8')
        self.assertIn('v0.50.1', text)
        self.assertIn('ULTRON_LIVE_WINDOWS.bat', text)
        self.assertIn('External send/publish/account/spend/payment actions remain gated', text)
        self.assertNotIn('upgrade_ultron_windows.py --auto', text)

    def test_success_notice_keeps_runtime_stopped(self):
        text = (ROOT / 'ULTRON_GET_LATEST_WINDOWS.bat').read_text(encoding='utf-8')
        self.assertIn('The runtime remains stopped.', text)
        self.assertNotIn('restart requested', text)


if __name__ == '__main__':
    unittest.main()
