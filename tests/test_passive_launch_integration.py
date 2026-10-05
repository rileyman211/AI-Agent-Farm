import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class PassiveLaunchIntegrationTests(unittest.TestCase):
    def test_runtime_and_dashboard_expose_passive_launch_desk(self):
        runtime = (ROOT / 'runtime.py').read_text(encoding='utf-8')
        app = (ROOT / 'frontend' / 'app.js').read_text(encoding='utf-8')
        config = (ROOT / 'frontend' / 'config.js').read_text(encoding='utf-8')
        self.assertIn('PassiveLaunchDesk', runtime)
        self.assertIn("'/api/passive-launch'", runtime)
        self.assertIn('function passiveView()', app)
        self.assertIn('passive:passiveView', app)
        self.assertIn('PASSIVE LAUNCH', config)\n        self.assertIn('HOST PUBLISH PACKET', app)\n        self.assertIn('passive_publish_packet.json', runtime if 'passive_publish_packet.json' in runtime else (ROOT / 'engine' / 'passive_launch.py').read_text(encoding='utf-8'))


if __name__ == '__main__':
    unittest.main()
