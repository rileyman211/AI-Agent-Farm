import json
import tempfile
import unittest
from pathlib import Path

from engine.queueing import AutomationQueue


class LiveDistributionContextTests(unittest.TestCase):
    def test_reads_enabled_live_distribution_config(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "data").mkdir()
            (root / "config").mkdir()
            (root / "config" / "live_distribution.json").write_text(
                json.dumps({
                    "enabled": True,
                    "site": {"sales_page_url": "https://example.com/product"},
                    "checkout": {"url": "https://buy.stripe.com/example"},
                }),
                encoding="utf-8",
            )
            queue = AutomationQueue.__new__(AutomationQueue)
            queue.path = root / "data" / "automation.sqlite3"
            value = queue._live_distribution_context()
            self.assertTrue(value["enabled"])
            self.assertEqual(value["site"]["sales_page_url"], "https://example.com/product")

    def test_disabled_config_is_ignored(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "data").mkdir()
            (root / "config").mkdir()
            (root / "config" / "live_distribution.json").write_text(
                json.dumps({"enabled": False}),
                encoding="utf-8",
            )
            queue = AutomationQueue.__new__(AutomationQueue)
            queue.path = root / "data" / "automation.sqlite3"
            self.assertEqual(queue._live_distribution_context(), {})


if __name__ == "__main__":
    unittest.main()
