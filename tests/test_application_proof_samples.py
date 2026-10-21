import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from pypdf import PdfReader

from tools.build_application_samples import build_all
from tools.build_apply_now_dashboard import build as build_dashboard


class ApplicationProofSampleTests(unittest.TestCase):
    def test_builds_three_readable_two_page_pdfs(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        out = Path(td.name)
        files = build_all(out)
        self.assertEqual(len(files), 3)
        for path in files:
            self.assertTrue(path.is_file())
            self.assertGreater(path.stat().st_size, 2000)
            reader = PdfReader(str(path))
            self.assertEqual(len(reader.pages), 2)
            text = "\n".join((p.extract_text() or "") for p in reader.pages)
            self.assertIn("DEMONSTRATION SAMPLE", text)

    def test_apply_now_dashboard_contains_copy_and_sample_actions(self):
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "APPLY_NOW.html"
            with patch("tools.build_apply_now_dashboard.OUT", out):
                path = build_dashboard()
            self.assertEqual(path, out)
            text = path.read_text(encoding="utf-8")
        self.assertIn("Tonight Cash", text)
        self.assertIn("Truth boundary", text)
        self.assertNotIn("Open Upwork Job", text)
        self.assertNotIn("ForgeForm", text)


if __name__ == "__main__":
    unittest.main()
