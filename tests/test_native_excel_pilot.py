import csv
from pathlib import Path
import tempfile
import unittest
from tools.native_excel_pilot import build, clean, _records, EXPECTED
from openpyxl import load_workbook

class NativeExcelTests(unittest.TestCase):
    def test_exact_reconciliation(self):
        accepted, review, changes, duplicates = clean(_records())
        self.assertEqual((len(accepted), len(review), duplicates), (142, 16, 10))
        self.assertTrue(changes)
        self.assertTrue(all(len(row["id"]) == 6 and row["id"].startswith("0") for row in accepted))

    def test_real_product_and_no_replay(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            result = build(output_root=root, issue_number=401)
            self.assertTrue(result["verified"])
            self.assertEqual(result["metrics"], EXPECTED)
            archive = root / "issue-401-excel-demo" / "BUYER_SAMPLE.zip"
            self.assertEqual(result["artifact_bytes"], archive.stat().st_size)
            with self.assertRaises(FileExistsError):
                build(output_root=root, issue_number=401)
            wb = load_workbook(root / "issue-401-excel-demo" / "05_cleaned_workbook.xlsx", read_only=True)
            self.assertEqual(wb["Cleaned Records"]["A2"].data_type, "s")
            wb.close()

    def test_conflicts_not_silently_removed(self):
        base = {"id":"000001","customer_email":"a@example.invalid",
                "phone":"555-0100","service":"Repair","date":"2026-11-01"}
        records = [{**base,"amount":"10.00","notes":"A"},
                   {**base,"amount":"20.00","notes":"B"}]
        accepted, review, _, duplicates = clean(records)
        self.assertEqual((len(accepted), len(review), duplicates), (0, 2, 0))

if __name__ == "__main__":
    unittest.main()
