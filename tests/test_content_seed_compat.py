import csv
import tempfile
import unittest
from pathlib import Path

from engine.content import ContentPilot


class ContentPilotSeedCompatibilityTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def _snapshot(self, text, *, encoding='utf-8'):
        seed = self.root / 'topic_queue.csv'
        seed.write_text(text, encoding=encoding)
        pilot = ContentPilot(self.root / 'content.sqlite3', object(), seed)
        return pilot.snapshot()

    def test_legacy_seed_without_content_id_gets_deterministic_ids(self):
        snap = self._snapshot(
            'index,topic,audience,status\n'
            '0,Restaurant direct orders,Restaurant owners,READY\n'
            '1,Contractor websites,Contractors,READY\n'
        )
        self.assertEqual([r['id'] for r in snap['topics']], ['PM-C001', 'PM-C002'])

    def test_utf8_bom_seed_is_accepted(self):
        seed = self.root / 'topic_queue.csv'
        seed.write_bytes(('\ufeffcontent_id,topic,audience\n'
                          'PM-C009,BOM topic,BOM audience\n').encode('utf-8'))
        pilot = ContentPilot(self.root / 'content.sqlite3', object(), seed)
        self.assertEqual(pilot.snapshot()['topics'][0]['id'], 'PM-C009')


if __name__ == '__main__':
    unittest.main()
