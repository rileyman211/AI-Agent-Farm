import json
import tempfile
import unittest
from pathlib import Path
from zipfile import ZipFile

from PIL import Image
import pymupdf

from tools.price_asset_factory import build


ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tests" / "fixtures" / "price_le_sample.json"


class PriceAssetFactoryTests(unittest.TestCase):
    def test_built_pdfs_render_and_c_never_enters_outbound_set(self):
        spec = json.loads(FIXTURE.read_text(encoding="utf-8"))
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            photo = root / "licensed_photo_fixture.jpg"
            # Neutral placeholder pixels for CI geometry only, never sent as real business photo.
            Image.new("RGB", (900, 700), (162, 154, 138)).save(photo)
            results = build(FIXTURE, photo, root / "files")
            self.assertEqual(set(results), {"A", "B", "C"})
            for path in results.values():
                self.assertTrue(path.exists())
                self.assertGreater(path.stat().st_size, 1000)
                with pymupdf.open(path) as doc:
                    self.assertEqual(len(doc), 1)
                    self.assertGreater(len(doc[0].get_text()), 200)
                self.assertTrue(path.with_suffix(".preview.png").exists())
            self.assertIn("_INTERNAL.pdf", results["C"].name)
            zip_file = root / "files" / "Le_s_Alterations_Owner_Review_A_B_ONLY.zip"
            self.assertTrue(zip_file.exists())
            with ZipFile(zip_file) as package:
                names = package.namelist()
                self.assertEqual(len(names), 2)
                self.assertTrue(all("_Asset_A_" in n or "_Asset_B_" in n for n in names))
                self.assertFalse(any("_Asset_C_" in n for n in names))
            manifest = json.loads((root / "files" / "media_manifest.json").read_text())
            self.assertEqual(len(manifest["prospects"][0]["visuals"]), 2)
            self.assertTrue(all(x["depicts_real_business"] is False
                                for x in manifest["prospects"][0]["visuals"]))
            report = json.loads((root / "files" / "qa_report.json").read_text())
            self.assertTrue(report["no_email_sent"])
            self.assertEqual(report["outbound_attachment_paths"],
                             [str(results["A"]), str(results["B"])])
            self.assertEqual(report["internal_only_path"], str(results["C"]))
            self.assertIn("APPROVAL_REQUIRED", report["status"])
            self.assertIn("NOT this business", pymupdf.open(results["B"])[0].get_text())

    def test_missing_photo_blocks_without_fabricating(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            with self.assertRaisesRegex(ValueError, "Photo file not found"):
                build(FIXTURE, root / "missing.jpg", root / "results")

    def test_generated_source_is_not_permitted_in_pilot(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            photo=root / "photo.jpg"
            Image.new("RGB", (400, 300), "beige").save(photo)
            obj=json.loads(FIXTURE.read_text(encoding="utf-8"))
            obj["photo"]["source_kind"]="generated_support"
            spec=root/"fixture.json"
            spec.write_text(json.dumps(obj), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "real photography"):
                build(spec, photo, root/"results")


if __name__ == "__main__":
    unittest.main()
