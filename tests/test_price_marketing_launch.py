"""Bounded packaging checks: complete public routes, internal-only preparation."""
import hashlib
from html.parser import HTMLParser
import json
import os
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch
from urllib.parse import urlsplit
import zipfile

from tools.build_price_marketing_launch import GUIDE_PATHS, PREPARATION_PATHS, PREVIEW_PAGES, PUBLIC_ASSETS, package_outputs, run_once
from tools.build_price_marketing_plan import build_snapshot
from tools.price_marketing_website_proof import SOURCES

ROOT=Path(__file__).resolve().parents[1]


class Links(HTMLParser):
    def __init__(self):
        super().__init__();self.links=[];self.script_attributes=[];self.blocks=[];self.active=False
    def handle_starttag(self,tag,attrs):
        attrs=dict(attrs)
        if tag=='a' and 'href' in attrs:self.links.append(attrs['href'])
        if tag=='script':self.script_attributes.append(attrs);self.active=attrs.get('id')=='pm-plan-data'
    def handle_endtag(self,tag):
        if tag=='script':self.active=False
    def handle_data(self,data):
        if self.active:self.blocks.append(data)


class LaunchPackagingTests(unittest.TestCase):
    def setUp(self):
        temporary=tempfile.TemporaryDirectory(prefix='price launch ');self.addCleanup(temporary.cleanup)
        self.root=Path(temporary.name)/'reviewed source';self.root.mkdir();self.output=Path(temporary.name)/'release'
        paths=PREPARATION_PATHS|GUIDE_PATHS|{
            'frontend/styles.css','frontend/price-marketing-plan.css','frontend/price-marketing-plan.js',
            'config/price_marketing.json','config/price_marketing_entry_ladder.json',
            'config/price_marketing_custom_launch.json','config/price_marketing_cash_acquisition.json',
        }
        for relative in paths|set(SOURCES.values()):
            target=self.root/relative;target.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(ROOT/relative,target)

    def test_public_archive_contains_all_six_assets_and_every_local_service_link(self):
        result=package_outputs(self.root,self.output)
        with zipfile.ZipFile(result['archives'][0]['path']) as archive:
            names=set(archive.namelist());self.assertEqual(names,set(PUBLIC_ASSETS))
            for filename in ('index.html','websites.html','ai-workflows.html','privacy.html'):
                parser=Links();parser.feed(archive.read(filename).decode())
                for link in parser.links:
                    parsed=urlsplit(link)
                    if not parsed.scheme and not parsed.netloc and parsed.path:
                        self.assertIn(parsed.path,names,link)
            self.assertNotIn('runtime.py',names);self.assertFalse(any(name.endswith('.sqlite3') for name in names))
            self.assertTrue(all(item.create_system==0 and item.external_attr==0x20 for item in archive.infolist()))
        self.assertFalse(result['public_deployment']);self.assertEqual(result['native_windows_acceptance'],'NOT_VERIFIED')

    def test_inline_previews_keep_service_query_and_fragment_routes_inside_complete_preview_set(self):
        result=package_outputs(self.root,self.output)
        self.assertEqual(len(result['static_previews']),4)
        query_link_seen=False
        for filename in PREVIEW_PAGES.values():
            parser=Links();html=(self.output/filename).read_text();parser.feed(html)
            self.assertNotIn('href="styles.css"',html)
            for link in parser.links:
                parsed=urlsplit(link)
                if not parsed.scheme and not parsed.netloc and parsed.path:
                    self.assertIn(parsed.path,PREVIEW_PAGES.values());self.assertTrue((self.output/parsed.path).is_file())
                    if parsed.query=='service=website' and parsed.fragment=='contact':query_link_seen=True
        self.assertTrue(query_link_seen);self.assertEqual(result['static_capture'],'UNAVAILABLE_USE_CONNECTED_DESKTOP_PACKAGE')

    def test_internal_kit_keeps_sources_and_historical_scope_separate_from_public_assets(self):
        result=package_outputs(self.root,self.output)
        with zipfile.ZipFile(result['archives'][1]['path']) as archive:
            names=set(archive.namelist());self.assertIn('business-flow.html',names)
            self.assertIn('business_setup/marketing/prospect-research.json',names)
            self.assertIn('business_setup/client_operations/connected-onboarding.md',names)
            original=(self.root/'business_setup/verification/automation-mode.json').read_bytes()
            self.assertEqual(archive.read('business_setup/verification/automation-mode.json'),original)
            self.assertFalse(any('.env' in name or name.endswith(('.sqlite3','.sqlite')) for name in names))

    def test_unreviewed_manifest_record_cannot_add_private_material_to_launch_kit(self):
        private=self.root/'business_setup/client-records.json';private.write_text('PRIVATE FIXTURE; never package')
        path=self.root/'business_setup/execution.json';value=json.loads(path.read_text())
        value['stages'][0]['outputs'].append({'path':'business_setup/client-records.json','label':'Never package'})
        path.write_text(json.dumps(value))
        with self.assertRaisesRegex(RuntimeError,'Unreviewed preparation'):
            package_outputs(self.root,self.output)
        self.assertFalse(self.output.exists())

    def test_symlink_sources_are_rejected_without_reading_or_packaging_target(self):
        path=self.root/'business_setup/website/ai-workflows.html';path.unlink()
        secret=self.root/'private.txt';secret.write_text('PRIVATE FIXTURE')
        try:path.symlink_to(secret)
        except OSError:self.skipTest('Symlinks unavailable')
        with self.assertRaises(RuntimeError):package_outputs(self.root,self.output)
        self.assertFalse(self.output.exists())

    def test_output_cannot_overwrite_source_or_preparation_directory(self):
        for target in (self.root,self.root/'business_setup',self.root/'business_setup/website'):
            with self.assertRaisesRegex(RuntimeError,'separate from source'):
                package_outputs(self.root,target)

    def test_one_shot_rejects_source_output_before_running_demo_or_creating_files(self):
        target=ROOT/'business_setup'/'must-not-create-this-output'
        with patch('tools.build_price_marketing_launch.subprocess.run') as process:
            with self.assertRaisesRegex(RuntimeError,'separate from source'):
                run_once(output_dir=target)
        process.assert_not_called();self.assertFalse(target.exists())

    def test_output_symlinks_and_hardlinks_cannot_overwrite_source_evidence(self):
        self.output.mkdir();source=self.root/'business_setup/client_operations/demo-output.json';original=source.read_bytes()
        target=self.output/'price-marketing-website-preview.html'
        try:target.symlink_to(source)
        except OSError:self.skipTest('Symlinks unavailable')
        with self.assertRaisesRegex(RuntimeError,'non-alias'):
            package_outputs(self.root,self.output)
        target.unlink();os.link(source,target)
        with self.assertRaisesRegex(RuntimeError,'non-alias'):
            package_outputs(self.root,self.output)
        self.assertEqual(source.read_bytes(),original)

    def test_demo_output_alias_is_held_before_subprocess_dispatch(self):
        self.output.mkdir();source=self.root/'business_setup/client_operations/demo-output.json';original=source.read_bytes()
        target=self.output/'price-marketing-synthetic-demo-output.json'
        try:target.symlink_to(source)
        except OSError:self.skipTest('Symlinks unavailable')
        with patch('tools.build_price_marketing_launch.subprocess.run') as process:
            with self.assertRaises(RuntimeError):run_once(output_dir=self.output)
        process.assert_not_called();self.assertEqual(source.read_bytes(),original)

    def test_snapshot_rejects_aliased_frontend_source(self):
        target=self.root/'frontend/price-marketing-plan.js';target.unlink()
        secret=self.root/'private.txt';secret.write_text('PRIVATE FIXTURE; do not inline')
        try:target.symlink_to(secret)
        except OSError:self.skipTest('Symlinks unavailable')
        with self.assertRaisesRegex(ValueError,'Snapshot source'):
            build_snapshot(self.root,self.output/'flow.html')
        self.assertFalse(self.output.exists())

    def test_snapshot_has_no_installed_farm_navigation_and_stages_keep_live_gates_unverified(self):
        path=build_snapshot(self.root,self.output/'flow.html');html=path.read_text();parser=Links();parser.feed(html)
        plan=json.loads(''.join(parser.blocks))
        self.assertTrue(all(row['links']==[] for row in plan['stages']))
        self.assertNotIn('127.0.0.1:8765',html);self.assertNotIn('window.open(',html)
        self.assertTrue(all(row['business_gate']=='NOT_VERIFIED' for row in plan['execution']['stage_work']))
        self.assertTrue(all('src' not in attrs for attrs in parser.script_attributes))

    def test_snapshot_inert_json_escapes_script_delimiters(self):
        marker='</script><script src="https://invalid.example/injection"></script>'
        plan={'business':{},'title':marker,'stages':[]}
        with patch('tools.build_price_marketing_plan.build_price_marketing_plan',return_value=plan):
            path=build_snapshot(self.root,self.output/'flow.html')
        parser=Links();parser.feed(path.read_text())
        self.assertEqual(len(parser.script_attributes),3)
        self.assertEqual(json.loads(''.join(parser.blocks))['title'],marker)
        self.assertTrue(all('src' not in attrs for attrs in parser.script_attributes))

    def test_one_shot_build_does_not_rewrite_historical_evidence_or_sample_source(self):
        historical=['business_setup/verification/setup-validation.json','business_setup/verification/automation-mode.json','business_setup/client_operations/demo-output.json']
        before={name:hashlib.sha256((ROOT/name).read_bytes()).hexdigest() for name in historical}
        result=run_once(output_dir=self.output)
        self.assertTrue(result['checks_passed']);self.assertTrue((self.output/'price-marketing-build-checks.json').is_file())
        self.assertTrue((self.output/'price-marketing-synthetic-demo-output.json').is_file())
        self.assertEqual(before,{name:hashlib.sha256((ROOT/name).read_bytes()).hexdigest() for name in historical})


if __name__=='__main__':unittest.main()
