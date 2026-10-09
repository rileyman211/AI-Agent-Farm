import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class WindowsGetLatestBootstrapTests(unittest.TestCase):
    def test_batch_uses_environment_handoff_not_installroot_argv(self):
        text = (ROOT / 'ULTRON_GET_LATEST_WINDOWS.bat').read_text(encoding='utf-8')
        self.assertIn('set "ULTRON_INSTALL_ROOT=%INSTALL_ROOT%"', text)
        self.assertIn('set "ULTRON_INSTALL_ROOT=%INSTALL_ROOT%"', text)
        self.assertIn('ULTRON_GET_LATEST_PYTHON.py', text)
        self.assertIn('%PYTHON_CMD% "%PYUPDATER%" --root "%INSTALL_ROOT%"', text)
        self.assertNotIn('-InstallRoot "%INSTALL_ROOT%"', text)
        self.assertIn(r'F:\Documents\Ultron\Ultron v v0.4\src', text)

    def test_bootstrap_recovers_private_repo_updater_with_existing_credentials(self):
        text = (ROOT / 'ULTRON_GET_LATEST_WINDOWS.bat').read_text(encoding='utf-8')
        self.assertIn('ULTRON_GET_LATEST_PYTHON.py', text)
        self.assertIn('git -C "%INSTALL_ROOT%" fetch --quiet origin main', text)
        self.assertIn('show FETCH_HEAD:ULTRON_GET_LATEST_PYTHON.py', text)
        self.assertIn('gh api -H "Accept: application/vnd.github.raw+json"', text)
        self.assertNotIn('raw.githubusercontent.com/rileyman211/AI-Agent-Farm/main/ULTRON_GET_LATEST_PYTHON.py', text)
        self.assertNotIn('curl.exe', text)
        self.assertNotIn('Invoke-WebRequest', text)

    def test_python_updater_uses_private_repo_credentials_and_safe_recovery(self):
        text = (ROOT / 'ULTRON_GET_LATEST_PYTHON.py').read_text(encoding='utf-8')
        self.assertIn('attempts: int = 5', text)
        self.assertIn('GIT_TERMINAL_PROMPT', text)
        self.assertIn('GCM_INTERACTIVE', text)
        self.assertIn('fetch", "--quiet", "origin", "main"', text)
        self.assertIn('[git, "clone"', text)
        self.assertIn('discover_github_token', text)
        self.assertIn('--prefix=AI-Agent-Farm-{head}/', text)
        self.assertIn('/zipball/{head}', text)
        self.assertIn('requeue_latest_commander_safe_failures.py', text)
        self.assertIn('Commander default prompt verified: NON-PRICE / NON-ETSY.', text)

    def test_python_updater_stops_stale_runtime_without_readonly_pid_collision(self):
        text = (ROOT / 'ULTRON_GET_LATEST_PYTHON.py').read_text(encoding='utf-8')
        self.assertIn('$procId=[int]$row.OwningProcess', text)
        self.assertIn("Stop-Process -Id $procId", text)
        self.assertNotIn('$pid=[int]$row.OwningProcess', text)

    def test_python_updater_relaunches_live_runtime_headlessly(self):
        text = (ROOT / 'ULTRON_GET_LATEST_PYTHON.py').read_text(encoding='utf-8')
        self.assertIn('launch_local_ollama_farm_windows.ps1', text)
        self.assertIn('ExecutionPolicy', text)
        self.assertIn('subprocess.DEVNULL', text)
        self.assertIn('CREATE_NO_WINDOW', text)
        self.assertIn('CREATE_NEW_PROCESS_GROUP', text)
        self.assertNotIn('getattr(subprocess, "DETACHED_PROCESS", 0)', text)
        self.assertIn('updater_runtime_start.log', text)
        self.assertIn('env["ULTRON_FORCE_RESTART"] = "1"', text)
        self.assertIn('wait_for_runtime()', text)
        self.assertIn('Runtime health verified:', text)
        self.assertIn('stale ULTRON runtime did not release port 8765', text)
        self.assertNotIn('["cmd.exe", "/c", "start", "", str(launcher)]', text)

    def test_full_update_retries_branch_and_archive_downloads(self):
        text = (ROOT / 'ULTRON_GET_LATEST_WINDOWS.ps1').read_text(encoding='utf-8')
        self.assertIn('Invoke-GitHubRestWithRetry', text)
        self.assertIn('Invoke-GitHubDownloadWithRetry', text)
        self.assertIn('/zipball/$HeadSha', text)
        self.assertIn('SecurityProtocolType]::Tls12', text)

    def test_get_latest_prefers_canonical_current_before_legacy(self):
        ps = (ROOT / 'ULTRON_GET_LATEST_WINDOWS.ps1').read_text(encoding='utf-8')
        bat = (ROOT / 'ULTRON_GET_LATEST_WINDOWS.bat').read_text(encoding='utf-8')
        current = r'F:\Documents\Ultron\ULTRON_CURRENT\src'
        legacy = r'F:\Documents\Ultron\Ultron v v0.4\src'
        self.assertLess(ps.index(current), ps.index(legacy))
        self.assertLess(bat.index(current), bat.index(legacy))
        self.assertIn('if not defined INSTALL_ROOT if exist "F:\\Documents\\Ultron\\Ultron v v0.4\\src\\runtime.py"', bat)

    def test_get_latest_rejects_update_backup_roots(self):
        ps = (ROOT / 'ULTRON_GET_LATEST_WINDOWS.ps1').read_text(encoding='utf-8')
        bat = (ROOT / 'ULTRON_GET_LATEST_WINDOWS.bat').read_text(encoding='utf-8')
        self.assertIn('_update_backups', ps)
        self.assertIn('_safe_batch_requeue_backup_', ps)
        self.assertIn('_update_backups', bat)
        self.assertIn(r'F:\Documents\Ultron\Ultron v v0.4\src', bat)

    def test_requeue_never_uses_launcher_backup_folder_as_state_root(self):
        text = (ROOT / 'ULTRON_REQUEUE_LATEST_SAFE_WINDOWS.bat').read_text(encoding='utf-8')
        self.assertIn('_update_backups', text)
        self.assertIn('_safe_batch_requeue_backup_', text)
        self.assertNotIn('call :TryRoot "%~dp0"', text)

    def test_powershell_sanitizes_and_falls_back_to_safe_known_root(self):
        text = (ROOT / 'ULTRON_GET_LATEST_WINDOWS.ps1').read_text(encoding='utf-8')
        self.assertIn('function Resolve-SafeInstallRoot', text)
        self.assertIn('function Test-SafeUltronRoot', text)
        self.assertIn('UPDATER_HOTFIX', text)
        self.assertIn('$RECYCLE', text)
        self.assertIn(r'F:\Documents\Ultron\Ultron v v0.4\src', text)
        self.assertNotIn('$Root = (Resolve-Path -LiteralPath $InstallRoot).Path', text)

    def test_duplicate_browser_download_launchers_are_archived_not_deleted(self):
        text = (ROOT / 'ULTRON_GET_LATEST_WINDOWS.ps1').read_text(encoding='utf-8')
        self.assertIn('_legacy_launchers', text)
        self.assertIn('Move-Item -LiteralPath', text)
        self.assertIn('ULTRON_GET_LATEST_WINDOWS', text)

    def test_one_click_uses_self_contained_supported_starter(self):
        text = (ROOT / 'ULTRON_ONE_CLICK_WINDOWS.bat').read_text(encoding='utf-8')
        self.assertIn('v0.50.1', text)
        self.assertIn('ULTRON_LIVE_WINDOWS.bat', text)
        self.assertIn('External send/publish/account/spend/payment actions remain gated', text)
        self.assertIn('self-contained in the repository ZIP', text)
        self.assertNotIn('upgrade_ultron_windows.py --auto', text)
        self.assertNotIn('--full-tests', text)

    def test_get_latest_auto_runs_safe_commander_recovery(self):
        text = (ROOT / 'ULTRON_GET_LATEST_WINDOWS.ps1').read_text(encoding='utf-8')
        self.assertIn('requeue_latest_commander_safe_failures.py', text)
        self.assertIn('ULTRON_REQUEUE_ROOT', text)
        self.assertIn('$RecoveryExit -eq 5', text)
        self.assertIn('[6.5/7] Running safe Commander recovery', text)


if __name__ == '__main__':
    unittest.main()
