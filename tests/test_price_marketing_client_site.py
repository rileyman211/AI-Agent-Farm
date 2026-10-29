"""Reusable client-site generation contracts. Fictional config; no external actions."""
import copy
import hashlib
import json
import os
from pathlib import Path
import tempfile
import unittest
from engine.price_marketing_client_site import build_site,load_site,validate_config,create_client_server,TEMPLATES
from engine.price_marketing_enquiries import EnquiryError

ROOT=Path(__file__).resolve().parents[1]


class ClientSiteTests(unittest.TestCase):
    def setUp(self):
        temporary=tempfile.TemporaryDirectory(prefix='client website starter ');self.addCleanup(temporary.cleanup)
        self.root=Path(temporary.name);self.config=self.root/'config.json';self.output=self.root/'generated'
        self.value=json.loads((TEMPLATES/'fictional-config.json').read_text());self.save()
    def save(self):self.config.write_text(json.dumps(self.value))
    def build(self):return build_site(self.config,self.output)

    def test_full_scope_build_is_editable_local_and_has_public_private_separation(self):
        result=self.build();loaded=load_site(self.output)
        self.assertEqual(set(result['files']),{'index.html','privacy.html','styles.css','app.js','services.html','about.html'})
        self.assertEqual(loaded['config']['business']['name'],'Fieldwork Studio')
        self.assertEqual(loaded['manifest']['config_sha256'],hashlib.sha256((self.output/'site-config.json').read_bytes()).hexdigest())
        self.assertFalse(result['can_publish']);self.assertFalse(result['client_acceptance_verified'])
        self.assertFalse((self.output/'public/site-config.json').exists());self.assertFalse((self.output/'public/scope-handover.json').exists())
        self.assertIn('DRAFT_NOT_APPROVED',(self.output/'scope-handover.json').read_text())

    def test_minimum_page_scope_omits_optional_files_and_navigation(self):
        self.value['pages']=[];self.save();self.build();loaded=load_site(self.output)
        self.assertEqual(set(loaded['manifest']['files']),{'index.html','privacy.html','styles.css','app.js'})
        html=(self.output/'public/index.html').read_text();self.assertIn('id="contact"',html)
        self.assertNotIn('href="services.html"',html);self.assertNotIn('href="about.html"',html)

    def test_identical_configuration_builds_identical_manifest_and_asset_bytes(self):
        first=self.build();second=self.root/'second';build_site(self.config,second)
        for path in self.output.rglob('*'):
            if path.is_file():self.assertEqual(path.read_bytes(),(second/path.relative_to(self.output)).read_bytes())

    def test_existing_output_is_preserved(self):
        self.output.mkdir();(self.output/'notes.txt').write_text('Preserve client preparation notes.')
        with self.assertRaises(FileExistsError):self.build()
        self.assertEqual((self.output/'notes.txt').read_text(),'Preserve client preparation notes.')

    def test_real_client_or_typed_approval_and_additional_fields_are_rejected(self):
        for mutation in (lambda x:x.update(mode='LIVE_CLIENT'),lambda x:x['project'].update(scope_status='APPROVED'),lambda x:x.update(approved=True),lambda x:x['business'].update(email='actual@gmail.com'),lambda x:x['handover'].update(approved=True)):
            value=copy.deepcopy(self.value);mutation(value)
            with self.assertRaises(EnquiryError):validate_config(value)

    def test_arbitrary_page_paths_duplicate_pages_and_duplicate_services_are_rejected(self):
        for pages in (['../private'],['services','services'],['index.html'],[True]):
            value=copy.deepcopy(self.value);value['pages']=pages
            with self.assertRaises(EnquiryError):validate_config(value)
        value=copy.deepcopy(self.value);value['services'].append(value['services'][0])
        with self.assertRaises(EnquiryError):validate_config(value)

    def test_required_handover_scope_missing_fields_and_oversize_are_rejected(self):
        for mutation in (lambda x:x['handover'].pop('retention'),lambda x:x['handover'].update(training=''),lambda x:x['services'][0].update(name='x'*81),lambda x:x['business'].update(summary='x'*601),lambda x:x.update(version=True)):
            value=copy.deepcopy(self.value);mutation(value)
            with self.assertRaises(EnquiryError):validate_config(value)

    def test_configured_markup_is_literal_text_in_every_rendered_context(self):
        marker='<img src=x onerror="window.injected=true">'
        self.value['business']['name']=marker;self.value['services'][0]['name']=marker;self.save();self.build()
        html=(self.output/'public/index.html').read_text()
        self.assertNotIn('<img src=x',html);self.assertIn('&lt;img src=x',html);self.assertIn('&quot;window.injected=true&quot;',html)
        self.assertNotIn('src="http',html)

    def test_config_and_output_aliases_are_rejected(self):
        alias=self.root/'aliased.json'
        try:alias.symlink_to(self.config)
        except OSError:self.skipTest('Symlinks unavailable')
        with self.assertRaises(EnquiryError):build_site(alias,self.output)
        folder=self.root/'alias-folder';folder.symlink_to(self.root,target_is_directory=True)
        with self.assertRaises(EnquiryError):build_site(self.config,folder/'output')

    def test_hardlinked_config_is_rejected(self):
        alias=self.root/'hardlinked.json';os.link(self.config,alias)
        with self.assertRaises(EnquiryError):build_site(alias,self.output)

    def test_duplicate_json_keys_and_malformed_config_are_rejected(self):
        self.config.write_text('{"version":1,"version":1}')
        with self.assertRaises(EnquiryError):self.build()
        self.config.write_text('{broken')
        with self.assertRaises(EnquiryError):self.build()

    def test_changed_config_scope_and_asset_bytes_invalidate_load(self):
        for relative in ('site-config.json','scope-handover.json','public/index.html'):
            with self.subTest(relative=relative):
                target=self.root/relative.replace('/','-');build_site(self.config,target)
                path=target/relative;path.write_bytes(path.read_bytes()+b' ')
                with self.assertRaises(EnquiryError):load_site(target)

    def test_extra_public_records_or_private_links_are_not_served(self):
        self.build();(self.output/'public/customer-records.json').write_text('PRIVATE FIXTURE')
        with self.assertRaises(EnquiryError):load_site(self.output)

    def test_public_alias_and_false_release_manifest_are_rejected(self):
        self.build();page=self.output/'public/index.html';page.unlink();page.symlink_to(self.config)
        with self.assertRaises(EnquiryError):load_site(self.output)
        second=self.root/'second';build_site(self.config,second);path=second/'site-manifest.json';manifest=json.loads(path.read_text());manifest['can_publish']=True;path.write_text(json.dumps(manifest))
        with self.assertRaises(EnquiryError):load_site(second)

    def test_rehashed_scope_cannot_claim_customer_approval(self):
        self.build();scope_path=self.output/'scope-handover.json';scope=json.loads(scope_path.read_text());scope['client_acceptance_verified']=True
        scope_path.write_text(json.dumps(scope));manifest_path=self.output/'site-manifest.json';manifest=json.loads(manifest_path.read_text())
        manifest['scope_sha256']=hashlib.sha256(scope_path.read_bytes()).hexdigest();manifest_path.write_text(json.dumps(manifest))
        with self.assertRaisesRegex(EnquiryError,'Scope/handover'):load_site(self.output)

    def test_private_database_rejects_site_ancestry_and_alias_paths_before_creation(self):
        self.build()
        for db in (self.output/'records.sqlite3',self.root/'outside'/'..'/'generated'/'records.sqlite3'):
            with self.assertRaisesRegex(EnquiryError,'outside the generated site'):create_client_server(self.output,db,0)
        alias=self.root/'site-alias'
        try:alias.symlink_to(self.output,target_is_directory=True)
        except OSError:self.skipTest('Symlinks unavailable')
        with self.assertRaisesRegex(EnquiryError,'alias paths'):create_client_server(self.output,alias/'records.sqlite3',0)
        self.assertFalse((self.output/'records.sqlite3').exists())


if __name__=='__main__':unittest.main()
