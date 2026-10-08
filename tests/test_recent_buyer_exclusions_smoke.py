import tempfile
import unittest
from pathlib import Path

from engine.runner import WorkflowEngine


class _Store:
    def __init__(self, path):
        self.path = Path(path)


class RecentBuyerExclusionSmokeTests(unittest.TestCase):
    def test_missing_history_db_returns_empty_without_name_error(self):
        with tempfile.TemporaryDirectory() as td:
            engine = WorkflowEngine.__new__(WorkflowEngine)
            engine.store = _Store(Path(td) / "data" / "state.json")
            result = engine._recent_buyer_exclusions(hours=72, limit=5)
            self.assertEqual(
                result,
                {"buyer_names": [], "direct_employer_names": [], "role_urls": []},
            )


if __name__ == "__main__":
    unittest.main()
