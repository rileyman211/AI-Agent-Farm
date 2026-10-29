"""Check the desktop archive separately from the installed ULTRON source."""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
import zipfile
import shutil
from unittest.mock import patch

from tools.build_price_marketing_desktop import build_desktop, source_files, PUBLIC_ASSETS
from tools.price_marketing_website_proof import SOURCES

ROOT=Path(__file__).resolve().parents[1]


class PriceMarketingDesktopBundleTests(unittest.TestCase):
    def make_source(self,root):
        for relative in source_files().values():
            path=root/relative;path.parent.mkdir(parents=True,exist_ok=True);path.write_text('fictional bytes: '+relative,encoding='utf-8')
        # Packaging-only dummy bytes still need a recognized proof block/records;
        # separate proof tests exercise rejection rather than bypass this guard.
        for relative in {'business_setup/website/index.html',*SOURCES.values()}:
            path=root/relative;path.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(ROOT/relative,path)

    def test_package_contains_only_named_files_and_matching_manifest(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / 'source'
            self.make_source(root)
            (root / '.env').write_text('NEVER_INCLUDE_ME', encoding='utf-8')
            destination = Path(temporary) / 'Desktop Test With Spaces'
            def snapshot(_root, output):
                output.write_text('<html>Fictional preparation snapshot</html>',encoding='utf-8')
                return output
            with patch('tools.build_price_marketing_plan.build_snapshot', side_effect=snapshot):
                result = build_desktop(root, destination)
            manifest = json.loads((destination / 'package-manifest.json').read_text())
            self.assertFalse(result['scheduled'])
            self.assertEqual(result['package_id'], manifest['package_id'])
            self.assertEqual(result['files'], len(source_files())+4)
            self.assertEqual(manifest['mode'],'CONNECTED_LOCAL_DESKTOP_PREVIEW')
            for entry in manifest['files']:
                content = (destination / entry['path']).read_bytes()
                self.assertEqual(entry['sha256'], hashlib.sha256(content).hexdigest())
                self.assertEqual(entry['size'], len(content))
            with zipfile.ZipFile(result['archive']) as archive:
                self.assertIsNone(archive.testzip())
                self.assertEqual(len(archive.namelist()), len(source_files())+5)
                self.assertTrue(all(name.startswith(destination.name + '/') for name in archive.namelist()))
                self.assertFalse(any(name.endswith(('.env', 'runtime.py')) for name in archive.namelist()))
                self.assertTrue(all(entry.create_system == 0 for entry in archive.infolist()))
                self.assertTrue(all(entry.external_attr == 0x20 for entry in archive.infolist()))
                relative={str(Path(name).relative_to(destination.name)) for name in archive.namelist()}
                self.assertTrue({'business_setup/website/'+name for name in PUBLIC_ASSETS}<=relative)
                self.assertTrue({'engine/price_marketing_onboarding.py','frontend/price-marketing-review/onboarding.js','timezone/America/New_York'}<=relative)
                self.assertFalse(any('/config/' in name or name.endswith(('.sqlite3','.sqlite3-wal','.env')) for name in relative))

    def test_existing_test_folder_is_preserved(self):
        with tempfile.TemporaryDirectory() as temporary:
            destination = Path(temporary) / 'Desktop Test'
            destination.mkdir()
            preserved = destination / 'notes.txt'
            preserved.write_text('Keep my desktop acceptance notes.', encoding='utf-8')
            with self.assertRaises(FileExistsError):
                build_desktop(Path(temporary), destination)
            self.assertEqual(preserved.read_text(), 'Keep my desktop acceptance notes.')
            self.assertEqual(list(destination.iterdir()), [preserved])

    def test_existing_archive_is_preserved_even_when_folder_is_absent(self):
        with tempfile.TemporaryDirectory() as temporary:
            destination=Path(temporary)/'Desktop Test'
            archive=Path(str(destination)+'.zip');archive.write_bytes(b'Existing reviewed package')
            with self.assertRaises(FileExistsError):build_desktop(Path(temporary),destination)
            self.assertEqual(archive.read_bytes(),b'Existing reviewed package');self.assertFalse(destination.exists())

    def test_hardlinked_allowed_source_is_rejected_before_package_creation(self):
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(temporary)/'source';self.make_source(root)
            source=root/'engine/price_marketing_enquiries.py';source.unlink()
            private=Path(temporary)/'private.py';private.write_text('DO_NOT_PACKAGE_PRIVATE_BYTES',encoding='utf-8')
            try:source.hardlink_to(private)
            except (OSError,NotImplementedError):self.skipTest('Hardlinks unavailable')
            destination=Path(temporary)/'package'
            with self.assertRaises(ValueError):build_desktop(root,destination)
            self.assertFalse(destination.exists());self.assertEqual(private.read_text(),'DO_NOT_PACKAGE_PRIVATE_BYTES')

    def test_parent_directory_alias_is_rejected_before_package_creation(self):
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(temporary)/'source';self.make_source(root)
            actual=Path(temporary)/'other-engine';shutil.move(str(root/'engine'),actual)
            try:(root/'engine').symlink_to(actual,target_is_directory=True)
            except (OSError,NotImplementedError):self.skipTest('Directory aliases unavailable')
            destination=Path(temporary)/'package'
            with self.assertRaises(ValueError):build_desktop(root,destination)
            self.assertFalse(destination.exists())


if __name__ == '__main__':
    unittest.main()
