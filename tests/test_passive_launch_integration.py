import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class PassiveLaunchIntegrationTests(unittest.TestCase):
    def test_runtime_and_dashboard_expose_passive_launch_desk(self):
        runtime = (ROOT / 'runtime.py').read_text(encoding='utf-8')
        app = (ROOT / 'frontend' / 'app.js').read_text(encoding='utf-8')
        config = (ROOT / 'frontend' / 'config.js').read_text(encoding='utf-8')
        passive = (ROOT / 'engine' / 'passive_launch.py').read_text(encoding='utf-8')
        self.assertIn('PassiveLaunchDesk', runtime)
        self.assertIn("'/api/passive-launch'", runtime)
        self.assertIn('function passiveView()', app)
        self.assertIn('passive:passiveView', app)
        self.assertIn('PASSIVE LAUNCH', config)
        self.assertIn('HOST PUBLISH PACKET', app)
        self.assertIn('passive_publish_packet.json', passive)
        self.assertIn("'/api/passive-publication'", runtime)
        self.assertIn("'/api/passive-publication/report'", runtime)
        self.assertIn('REPORT MANUAL STOREFRONT LISTING', app)
        self.assertIn('OPERATOR_REPORTED_UNVERIFIED', (ROOT / 'engine' / 'passive_publication.py').read_text(encoding='utf-8'))


if __name__ == '__main__':
    unittest.main()
