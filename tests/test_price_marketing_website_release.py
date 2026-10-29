"""Public candidate boundaries and failures; no deployment or external requests."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
import warnings
from unittest.mock import patch
import zipfile

from tools.build_price_marketing_website_release import (
    ARCHIVE, HANDOFF, MANIFEST, PUBLIC_ASSETS, build_release, verify_release,
)
from tools.price_marketing_website_proof import SOURCES

ROOT=Path(__file__).resolve().parents[1]


class WebsiteReleaseTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory(prefix='price public release '); self.addCleanup(temp.cleanup)
        self.base=Path(temp.name); self.root=self.base/'source'; self.output=self.base/'candidate'
        self.site=self.root/'business_setup/website'; self.site.mkdir(parents=True)
        for name in (*PUBLIC_ASSETS,'release-handoff.md'):
            shutil.copyfile(ROOT/'business_setup/website'/name,self.site/name)
        for relative in SOURCES.values():
            target=self.root/relative;target.parent.mkdir(parents=True,exist_ok=True)
            shutil.copyfile(ROOT/relative,target)

    def build(self): return build_release(self.root,self.output)

    def test_exact_payload_separate_metadata_and_original_bytes(self):
        (self.site/'private.sqlite3').write_bytes(b'PRIVATE_SENTINEL')
        (self.site/'README.md').write_bytes(b'PRIVATE_SENTINEL')
        before={n:hashlib.sha256((self.site/n).read_bytes()).hexdigest() for n in PUBLIC_ASSETS}
        result=self.build(); self.assertEqual(6,result['public_files']); self.assertFalse(result['publication_authorized'])
        self.assertFalse(result['checksums_are_authentication'])
        self.assertEqual(set(PUBLIC_ASSETS),{p.name for p in (self.output/'public').iterdir()})
        with zipfile.ZipFile(self.output/ARCHIVE) as archive:
            self.assertEqual(set(PUBLIC_ASSETS),set(archive.namelist()))
            self.assertNotIn(b'PRIVATE_SENTINEL',b''.join(archive.read(n) for n in archive.namelist()))
            for name in PUBLIC_ASSETS:
                self.assertEqual(before[name],hashlib.sha256(archive.read(name)).hexdigest())
        self.assertTrue((self.output/HANDOFF).is_file()); self.assertTrue((self.output/MANIFEST).is_file())
        self.assertEqual(before,{n:hashlib.sha256((self.site/n).read_bytes()).hexdigest() for n in PUBLIC_ASSETS})

    def test_deterministic_rebuild_and_archive_root(self):
        first=self.build(); second=build_release(self.root,self.base/'second')
        self.assertEqual(first['release_id'],second['release_id'])
        self.assertEqual(first['archive_sha256'],second['archive_sha256'])

    def test_existing_destination_unchanged(self):
        self.output.mkdir(); (self.output/'user.txt').write_text('preserve')
        with self.assertRaises(ValueError): self.build()
        self.assertEqual('preserve',(self.output/'user.txt').read_text())

    def test_source_and_served_output_refused(self):
        for path in (self.site/'new', self.root/'data/new',self.base/'public/new', self.root/'tools/new'):
            path.parent.mkdir(exist_ok=True,parents=True)
            with self.subTest(path=path),self.assertRaises(ValueError): build_release(self.root,path)

    def test_missing_parent_and_source_fail_without_output(self):
        with self.assertRaises(ValueError): build_release(self.root,self.base/'absent/new')
        (self.site/'app.js').unlink()
        with self.assertRaises(RuntimeError): self.build()
        self.assertFalse(self.output.exists())

    def test_alias_and_hardlinked_source_refused(self):
        source=self.site/'app.js'; saved=source.read_bytes(); source.unlink()
        original=self.base/'original.js'; original.write_bytes(saved); source.symlink_to(original)
        with self.assertRaises(RuntimeError): self.build()
        source.unlink(); os.link(original,source)
        with self.assertRaises(RuntimeError): self.build()

    def test_parent_alias_and_traversal_refused(self):
        alias=self.base/'alias'; alias.symlink_to(self.base,target_is_directory=True)
        for output in (alias/'candidate',self.base/'source/../candidate'):
            with self.subTest(output=output),self.assertRaises(ValueError): build_release(self.root,output)

    def test_oversized_source_refused(self):
        (self.site/'app.js').write_bytes(b'x'*(256*1024+1))
        with self.assertRaises(ValueError): self.build()
        self.assertFalse(self.output.exists())

    def test_broken_route_anchor_and_query_refused(self):
        path=self.site/'websites.html'; original=path.read_text()
        for href in ('private.sqlite3','index.html#absent','index.html?token=secret','https://example.com/script.js'):
            path.write_text(original.replace('href="styles.css"','href="'+href+'"',1))
            with self.subTest(href=href),self.assertRaises(ValueError): self.build()

    def test_form_and_demo_contract_drift_refused(self):
        path=self.site/'index.html'; original=path.read_text()
        for content in (original.replace('name="followup"','name="followup" checked'),
                        original.replace('name="business"','name="owner"'),
                        original.replace('not a live AI integration','a live AI integration')):
            path.write_text(content)
            with self.assertRaises(ValueError): self.build()

    def test_unreviewed_dependencies_refused(self):
        css=self.site/'styles.css'; css.write_text(css.read_text()+'\n@import "https://example.com/a.css";')
        with self.assertRaises(ValueError): self.build()

    def test_public_private_file_additions_refused(self):
        self.build(); extra=self.output/'public/owner.sqlite3'; extra.write_bytes(b'private')
        with self.assertRaises(ValueError): verify_release(self.output)
        extra.unlink(); (self.output/'unexpected').write_text('x')
        with self.assertRaises(ValueError): verify_release(self.output)

    def test_changed_asset_manifest_handoff_and_zip_refused(self):
        self.build()
        for path in (self.output/'public/app.js',self.output/MANIFEST,self.output/HANDOFF,self.output/ARCHIVE):
            original=path.read_bytes(); path.write_bytes(original+b'changed')
            with self.subTest(path=path),self.assertRaises((ValueError,zipfile.BadZipFile)):
                verify_release(self.output)
            path.write_bytes(original)
        self.assertTrue(verify_release(self.output)['verified'])

    def test_zip_private_entry_duplicate_and_traversal_refused(self):
        self.build(); path=self.output/ARCHIVE; original=path.read_bytes()
        for name in ('PRIVATE-HANDOFF.md','../private.sqlite3','app.js'):
            with warnings.catch_warnings():
                warnings.simplefilter('ignore',UserWarning)
                with zipfile.ZipFile(path,'a') as archive: archive.writestr(name,b'private')
            with self.subTest(name=name),self.assertRaises(ValueError): verify_release(self.output)
            path.write_bytes(original)

    def test_zip_symlink_member_refused_even_with_refreshed_archive_hash(self):
        self.build(); path=self.output/ARCHIVE
        with zipfile.ZipFile(path) as archive:
            entries=[(entry,archive.read(entry)) for entry in archive.infolist()]
        with zipfile.ZipFile(path,'w') as archive:
            for entry,content in entries:
                if entry.filename=='app.js':
                    entry.create_system=3; entry.external_attr=0o120777<<16
                archive.writestr(entry,content)
        manifest=json.loads((self.output/MANIFEST).read_text())
        manifest['archive']['sha256']=hashlib.sha256(path.read_bytes()).hexdigest()
        (self.output/MANIFEST).write_text(json.dumps(manifest,sort_keys=True,indent=2)+'\n')
        with self.assertRaisesRegex(ValueError,'metadata'): verify_release(self.output)

    def test_public_and_metadata_aliases_refused(self):
        self.build()
        for path in (self.output/'public/app.js',self.output/MANIFEST,self.output/HANDOFF,self.output/ARCHIVE):
            content=path.read_bytes(); external=self.base/'alias-target'; external.write_bytes(content)
            path.unlink(); path.symlink_to(external)
            with self.subTest(path=path),self.assertRaises(RuntimeError): verify_release(self.output)
            path.unlink(); path.write_bytes(content)
        public=self.output/'public'; public.rename(self.output/'moved'); public.symlink_to(self.output/'moved',target_is_directory=True)
        with self.assertRaises(ValueError): verify_release(self.output)

    def test_interrupted_build_cleans_only_new_output(self):
        original=Path.write_bytes
        def fail(path,content):
            if path.name==HANDOFF: raise OSError('simulated disk outage')
            return original(path,content)
        with patch.object(Path,'write_bytes',fail),self.assertRaises(OSError): self.build()
        self.assertFalse(self.output.exists()); self.assertTrue((self.site/'app.js').is_file())
        self.assertTrue(self.build()['verified'])

    def test_cli_build_verify_and_error_no_side_effectful_imports(self):
        # Installed engine name cannot be initialized by a static package operation.
        hostile=self.base/'hostile/engine'; hostile.mkdir(parents=True)
        (hostile/'__init__.py').write_text('raise RuntimeError("engine import forbidden")')
        env={**os.environ,'PYTHONPATH':str(hostile.parent)}
        command=[sys.executable,str(ROOT/'tools/build_price_marketing_website_release.py')]
        destination=self.base/'cli'
        result=subprocess.run(command+['build','--destination',str(destination)],capture_output=True,text=True,env=env,timeout=15)
        self.assertEqual(0,result.returncode,result.stderr); self.assertTrue(json.loads(result.stdout)['verified'])
        result=subprocess.run(command+['verify','--release',str(destination)],capture_output=True,text=True,env=env,timeout=15)
        self.assertEqual(0,result.returncode,result.stderr)
        result=subprocess.run(command+['build','--destination',str(destination)],capture_output=True,text=True,env=env,timeout=15)
        self.assertEqual(2,result.returncode); self.assertFalse(json.loads(result.stderr)['verified'])


if __name__=='__main__': unittest.main()
