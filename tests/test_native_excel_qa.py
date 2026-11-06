import csv
from pathlib import Path
import tempfile
import unittest
import zipfile
from tools.native_excel_pilot import build
from tools.native_excel_qa import verify, VerificationError


class ExcelIndependentVerificationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.output = Path(self.temp.name)
        build(output_root=self.output, issue_number=735)
        self.folder = self.output / "issue-735-excel-demo"

    def test_original_produced_files_pass(self):
        result = verify(self.output, 735)
        self.assertTrue(result["passed"])
        self.assertEqual(result["counts"]["clean_rows"], 142)
        self.assertRegex(result["buyer_zip_sha256"], r"^[0-9a-f]{64}$")

    def test_bad_cleaned_csv_detected(self):
        p = self.folder / "02_cleaned_records.csv"
        p.write_text(p.read_text().replace("Repair", "Tampered", 1))
        with self.assertRaisesRegex(VerificationError, "CLEAN_PARTITION_MISMATCH"):
            verify(self.output, 735)

    def test_missing_zip_detected(self):
        (self.folder / "BUYER_SAMPLE.zip").unlink()
        with self.assertRaisesRegex(VerificationError, "OUTPUT_FILE_SET_MISMATCH"):
            verify(self.output, 735)

    def test_corrupt_zip_detected(self):
        p = self.folder / "BUYER_SAMPLE.zip"
        p.write_bytes(b"garbage")
        with self.assertRaises(zipfile.BadZipFile):
            verify(self.output, 735)

    def test_unchanged_on_readonly_verify(self):
        files = {p.name: p.read_bytes() for p in self.folder.iterdir()}
        verify(self.output, 735)
        self.assertEqual(files, {p.name: p.read_bytes() for p in self.folder.iterdir()})


if __name__ == "__main__":
    unittest.main()