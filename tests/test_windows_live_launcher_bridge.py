import unittest
from pathlib import Path


class WindowsLiveLauncherBridgeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.text = (Path(__file__).resolve().parents[1] / 'launch_price_marketing_farm_windows.ps1').read_text(encoding='utf-8')

    def test_reuse_requires_authenticated_v1_bridge(self):
        self.assertIn('function Test-StarNetBridge', self.text)
        self.assertIn('/v1/models', self.text)
        self.assertIn('Authorization = "Bearer $BearerKey"', self.text)
        self.assertIn('if (Test-StarNetBridge $key)', self.text)

    def test_mismatched_live_sidecar_is_restarted_before_ultron(self):
        self.assertIn('StarNet is healthy but its /v1 bearer key does not match this ULTRON launch.', self.text)
        self.assertIn('Stop-ExistingStarNetListener', self.text)
        self.assertIn('Stop-Process -Id $pidToStop -Force', self.text)

    def test_stale_ultron_listener_is_restarted_too(self):
        self.assertIn('Get-NetTCPConnection -LocalPort 8765', self.text)
        self.assertIn('Stopping stale ULTRON listener on port 8765 before bridge relaunch...', self.text)

    def test_launcher_fails_closed_when_v1_auth_never_matches(self):
        self.assertIn('throw "StarNet did not pass BOTH /health and authenticated /v1/models', self.text)


if __name__ == '__main__':
    unittest.main()
