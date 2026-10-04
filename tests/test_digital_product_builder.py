import tempfile
import unittest
import zipfile
from pathlib import Path

from engine.digital_product import DESIGNS, validate
from engine.digital_product_builder import build_digital_product_workspace


ROOT = Path(__file__).resolve().parents[1]


class DigitalProductBuilderTests(unittest.TestCase):
    def test_host_builder_materializes_required_physical_package(self):
        with tempfile.TemporaryDirectory() as td:
            workspace = Path(td)
            for name in ("input", "intelligence", "plans", "output", "qa", "shipping", "meta", "temp"):
                (workspace / name).mkdir(parents=True, exist_ok=True)

            mission = {
                "id": "builder-test",
                "title": "Restaurant Direct-Order & Catering Marketing Kit — digital product pilot",
                "workflow_pack": {
                    "pack_id": "digital_product_pilot",
                    "params": {
                        "product_name": "Restaurant Direct-Order & Catering Marketing Kit",
                        "research_notes": "Competition exists; demand remains unvalidated.",
                    },
                },
            }

            records = build_digital_product_workspace(ROOT, workspace, mission)
            output = workspace / "output"

            expected = {f"{name}{ext}" for name in DESIGNS for ext in (".svg", ".pdf")}
            expected |= {
                "product_brief.md",
                "listing_draft.md",
                "buyer_instructions.md",
                "license.md",
                "editability_check.md",
                "listing_preview.png",
                "BUYER_DOWNLOAD.zip",
            }
            self.assertTrue(expected.issubset({p.name for p in output.iterdir() if p.is_file()}))
            self.assertTrue(validate(output / "BUYER_DOWNLOAD.zip")["structural_check_passed"])

            with zipfile.ZipFile(output / "BUYER_DOWNLOAD.zip") as buyer:
                for name in DESIGNS:
                    self.assertEqual(
                        buyer.read(f"editable_sources/{name}.svg"),
                        (output / f"{name}.svg").read_bytes(),
                    )
                    self.assertEqual(
                        buyer.read(f"pdf_samples/{name}.pdf"),
                        (output / f"{name}.pdf").read_bytes(),
                    )
                self.assertEqual(
                    buyer.read("buyer_instructions.txt"),
                    (output / "buyer_instructions.md").read_bytes(),
                )
                self.assertEqual(
                    buyer.read("license.txt"),
                    (output / "license.md").read_bytes(),
                )

            record_paths = {row["path"] for row in records}
            self.assertIn("output/BUYER_DOWNLOAD.zip", record_paths)
            self.assertIn("output/listing_preview.png", record_paths)


if __name__ == "__main__":
    unittest.main()
