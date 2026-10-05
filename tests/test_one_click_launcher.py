import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

class OneClickLauncherTests(unittest.TestCase):
    def test_launcher_uses_shipped_supported_starter(self):
        bat = (ROOT / 'ULTRON_ONE_CLICK_WINDOWS.bat').read_text(encoding='utf-8', errors='replace')
        self.assertIn('ULTRON_LIVE_WINDOWS.bat', bat)
        self.assertNotIn('call "%~dp0ULTRON_START_WINDOWS.bat"', bat)
        self.assertNotIn('upgrade_ultron_windows.py', bat)

    def test_referenced_core_files_exist(self):
        for rel in ('runtime.py','ULTRON_LIVE_WINDOWS.bat','ULTRON_START_WINDOWS.bat','ULTRON_PYTHON_WINDOWS.bat'):
            self.assertTrue((ROOT / rel).is_file(), rel)

if __name__ == '__main__':
    unittest.main()
