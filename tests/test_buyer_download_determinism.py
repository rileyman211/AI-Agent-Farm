"""The reviewed buyer archive must retain its bytes across fresh builds."""

import shutil
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

from digital_product_launch import build_buyer_download


class BuyerDownloadDeterminismTests(unittest.TestCase):
    def test_rebuild_across_zip_timestamp_boundary_keeps_exact_bytes(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            sample = root / "sample"
            launch = root / "launch"
            shutil.copytree(build_buyer_download.SAMPLE, sample)
            launch.mkdir()

            with patch.object(build_buyer_download, "SAMPLE", sample), patch.object(
                build_buyer_download, "LAUNCH", launch
            ):
                first = build_buyer_download.build().read_bytes()
                time.sleep(2.1)  # Cross ZIP's two-second timestamp resolution.
                second = build_buyer_download.build().read_bytes()

            self.assertEqual(first, second)
            with ZipFile(launch / "BUYER_DOWNLOAD.zip") as archive:
                self.assertIsNone(archive.testzip())
                self.assertEqual(len(archive.namelist()), 12)


if __name__ == "__main__":
    unittest.main()
