import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlsplit
from tools.build_apply_now_dashboard import build

ROOT = Path(__file__).resolve().parents[1]


class ActiveCashApplyQueueTests(unittest.TestCase):
    def test_verified_queue_may_be_honestly_empty(self):
        data = json.loads((ROOT/"config"/"active_cash_apply_queue.json").read_text(encoding="utf-8"))
        self.assertIsInstance(data["opportunities"], list)
        self.assertIn("current", data["ranking_rule"].lower())
        for row in data["opportunities"]:
            self.assertTrue(str(row.get("url") or "").startswith("https://"))
            host = (urlsplit(row["url"]).hostname or "").lower()
            self.assertFalse(any(host == b or host.endswith("."+b) for b in ("upwork.com","fiverr.com","etsy.com")))

    def test_qualified_proposal_links_require_existing_proof(self):
        data = json.loads((ROOT/"config"/"active_cash_apply_queue.json").read_text(encoding="utf-8"))
        for row in data["opportunities"]:
            if row.get("status") != "APPLY_NOW":
                continue
            self.assertTrue((ROOT/str(row.get("proposal_file") or "")).is_file())

    def test_dashboard_rebuild_never_exposes_upwork(self):
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "APPLY_NOW.html"
            with patch("tools.build_apply_now_dashboard.OUT", out):
                path = build()
            self.assertEqual(path, out)
            html = path.read_text(encoding="utf-8")
        self.assertIn("Tonight Cash", html)
        self.assertNotIn("Open Upwork Job", html)


if __name__=="__main__":
    unittest.main()
