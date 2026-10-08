import json
import tempfile
import unittest
from pathlib import Path

from engine.quality import QualityGate


class BuyerScoutEmptyQualityTests(unittest.TestCase):
    def _write(self, root, shortlist, verifications):
        (root / 'output').mkdir(parents=True, exist_ok=True)
        (root / 'intelligence').mkdir(parents=True, exist_ok=True)
        (root / 'output' / 'buyer_shortlist.json').write_text(
            json.dumps(shortlist), encoding='utf-8'
        )
        (root / 'intelligence' / 'buyer_verification.json').write_text(
            json.dumps({'verifications': verifications}), encoding='utf-8'
        )

    def test_empty_shortlist_with_all_rejected_verifications_is_honest_empty(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            self._write(
                root,
                {'qualified': [], 'watchlist': [], 'skips': []},
                [
                    {'final_verdict': False, 'current_open': False, 'hard_requirement_fit': False},
                    {'final_verdict': 'rejected', 'current_open': False},
                ],
            )
            self.assertTrue(QualityGate._buyer_scout_honest_empty(root))

    def test_empty_shortlist_cannot_hide_still_verified_role(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            self._write(
                root,
                {'qualified': [], 'watchlist': [], 'skips': []},
                [
                    {'final_verdict': 'verified', 'current_open': True, 'hard_requirement_fit': True},
                ],
            )
            self.assertFalse(QualityGate._buyer_scout_honest_empty(root))

    def test_nonempty_shortlist_is_not_empty_override(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            self._write(
                root,
                {'qualified': [{'buyer_name': 'Example'}], 'watchlist': [], 'skips': []},
                [],
            )
            self.assertFalse(QualityGate._buyer_scout_honest_empty(root))


if __name__ == '__main__':
    unittest.main()
