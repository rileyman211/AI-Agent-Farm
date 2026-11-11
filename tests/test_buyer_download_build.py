import shutil
import tempfile
import unittest
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest.mock import patch

import fitz

from digital_product_launch import build_buyer_download
from engine.digital_product import validate


ROOT = Path(__file__).resolve().parents[1]


class BuyerDownloadBuildTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.sample = self.root / "sample"
        self.sample.mkdir()
        self.launch = self.root / "launch"
        self.launch.mkdir()
        self.legacy_staging = self.launch / ".buyer_build" / "keep.txt"
        self.legacy_staging.parent.mkdir()
        self.legacy_staging.write_text("another build's work", encoding="utf-8")
        (self.sample / "buyer_instructions.md").write_text("Buyer instructions\n", encoding="utf-8")
        (self.sample / "license.md").write_text("Buyer license\n", encoding="utf-8")
        (self.sample / "catering_menu.svg").write_text("user-edited SVG source", encoding="utf-8")
        (self.sample / "listing_preview.png").write_bytes(b"user-edited preview")
        self.paths = patch.multiple(build_buyer_download, SAMPLE=self.sample, LAUNCH=self.launch)
        self.paths.start()
        self.addCleanup(self.paths.stop)

    def source_snapshot(self):
        return {
            path.relative_to(self.sample).as_posix(): path.read_bytes()
            for path in self.sample.rglob("*") if path.is_file()
        }

    def assert_staging_preserved(self):
        self.assertEqual(self.legacy_staging.read_text(encoding="utf-8"), "another build's work")
        self.assertEqual(list(self.launch.glob(".buyer-build-*")), [])

    def test_real_build_preserves_source_edits_and_produces_valid_archive(self):
        shutil.copy2(ROOT / "digital_product_sample" / "generate_kit.py", self.sample / "generate_kit.py")
        before = self.source_snapshot()

        target = build_buyer_download.build()

        self.assertEqual(target, self.launch / "BUYER_DOWNLOAD.zip")
        self.assertTrue(validate(target)["structural_check_passed"])
        self.assertEqual(self.source_snapshot(), before)
        self.assert_staging_preserved()
        with zipfile.ZipFile(target) as archive:
            self.assertEqual(archive.read("buyer_instructions.txt"), b"Buyer instructions\n")
            self.assertEqual(archive.read("license.txt"), b"Buyer license\n")
            dimensions = {"catering_menu": (612, 792), "office_lunch_flyer": (612, 792),
                          "order_sign": (612, 792), "social_post": (600, 600),
                          "social_story": (450, 800)}
            for name, (width, height) in dimensions.items():
                with self.subTest(name=name):
                    svg = archive.read(f"editable_sources/{name}.svg")
                    root = ET.fromstring(svg)
                    self.assertEqual(root.attrib["width"], f"{width}pt")
                    self.assertEqual(root.attrib["height"], f"{height}pt")
                    self.assertEqual(svg, (ROOT / "digital_product_sample" / f"{name}.svg").read_bytes())
                    with fitz.open(stream=archive.read(f"pdf_samples/{name}.pdf"), filetype="pdf") as doc:
                        self.assertEqual(len(doc), 1)
                        self.assertAlmostEqual(doc[0].rect.width, width)
                        self.assertAlmostEqual(doc[0].rect.height, height)
                        fonts = {row[3].split("+", 1)[-1]: doc.extract_font(row[0])[3]
                                 for row in doc.get_page_fonts(0, full=True)}
                        used = {span["font"] for block in doc[0].get_text("dict")["blocks"]
                                for line in block.get("lines", []) for span in line["spans"]}
                        self.assertTrue(used)
                        self.assertTrue(all(fonts.get(font) for font in used),
                                        "PDF sample text must use embedded fonts")

    def test_failed_generation_preserves_source_and_previous_download(self):
        (self.sample / "generate_kit.py").write_text(
            "from pathlib import Path\n"
            "Path(__file__).with_name('catering_menu.svg').write_text('generated replacement')\n"
            "raise RuntimeError('generation failed')\n",
            encoding="utf-8",
        )
        before = self.source_snapshot()
        target = self.launch / "BUYER_DOWNLOAD.zip"
        target.write_bytes(b"previous download")

        with self.assertRaisesRegex(RuntimeError, "generation failed"):
            build_buyer_download.build()

        self.assertEqual(self.source_snapshot(), before)
        self.assertEqual(target.read_bytes(), b"previous download")
        self.assert_staging_preserved()
