import tempfile
import unittest
from pathlib import Path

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
        path = build_dashboard()
        text = path.read_text(encoding="utf-8")
        self.assertIn("Copy Proposal", text)
        self.assertIn("Copy Bid", text)
        self.assertIn("Open Sample", text)
        self.assertIn("Commercial Director Treatment", text)
        self.assertIn("ForgeForm", text)


if __name__ == "__main__":
    unittest.main()
