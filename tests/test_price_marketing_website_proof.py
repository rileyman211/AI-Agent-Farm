"""Public proof boundary acceptance. Historical reports and people are fictional.

Tests prepare isolated source trees; no model, client connection or publication.
"""
from __future__ import annotations

import copy
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from tools import price_marketing_website_proof as proof

ROOT=Path(__file__).resolve().parents[1]
PRIVATE='PRIVATE_DO_NOT_EXPORT_alex@private.invalid_CREDENTIAL_TOKEN'


class WebsiteProofTests(unittest.TestCase):
    def setUp(self):
        temporary=tempfile.TemporaryDirectory(prefix='price public proof ');self.addCleanup(temporary.cleanup)
        self.base=Path(temporary.name);self.root=self.base/'source';self.site=self.root/'business_setup/website'
        self.site.mkdir(parents=True);self.home=self.site/'index.html'
        self.outside_before='<html>\n<title>Owner edit — preserve exactly</title>\n'
        self.outside_after='\n<footer>Unrelated source edit remains.</footer>\n</html>\n'
        self.home.write_text(self.outside_before+proof.BEGIN+'\n'+proof.END+self.outside_after)
        for relative in proof.SOURCES.values():
            target=self.root/relative;target.parent.mkdir(parents=True,exist_ok=True)
            shutil.copyfile(ROOT/relative,target)

    def source(self,proof_id='ai-rehearsal'):
        return self.root/proof.SOURCES[proof_id]

    def load(self,proof_id='ai-rehearsal'):
        return json.loads(self.source(proof_id).read_text())

    def write(self,value,proof_id='ai-rehearsal'):
        self.source(proof_id).write_text(json.dumps(value,ensure_ascii=False))

    def row(self,proof_id='ai-rehearsal'):
        return next(row for row in proof.snapshot(self.root) if row['id']==proof_id)

    def unavailable(self,proof_id='ai-rehearsal'):
        self.assertEqual(self.row(proof_id),dict(id=proof_id,state='UNAVAILABLE',recorded_date='',record_sha256=''))

    def test_snapshot_exports_only_three_finite_ids_state_date_and_content_digest(self):
        rows=proof.snapshot(self.root)
        self.assertEqual([row['id'] for row in rows],['website-capture','website-checks','ai-rehearsal'])
        for row in rows:
            self.assertEqual(set(row),{'id','state','recorded_date','record_sha256'})
            self.assertEqual(row['state'],'RECORDED_LOCAL_TESTS')
            self.assertRegex(row['recorded_date'],r'^\d{4}-\d{2}-\d{2}$')
            self.assertEqual(row['record_sha256'],hashlib.sha256(self.source(row['id']).read_bytes()).hexdigest())

    def test_arbitrary_private_free_text_model_payloads_and_html_never_reach_public_copy(self):
        for proof_id in proof.SOURCES:
            value=self.load(proof_id)
            value['private_model_payload']={'email':PRIVATE,'token':PRIVATE,'request':'<script>'+PRIVATE+'</script>'}
            value['implementation']['private_notes']=PRIVATE
            value['untrusted_source_path']='/private/'+PRIVATE
            self.write(value,proof_id)
        rendered=proof.render(self.root)
        self.assertNotIn(PRIVATE,rendered);self.assertNotIn('<script>',rendered);self.assertNotIn('/private/',rendered)
        self.assertTrue(all(row['state']=='RECORDED_LOCAL_TESTS' for row in proof.snapshot(self.root)))

    def test_public_copy_keeps_scripted_historical_limits_and_fixed_service_ctas(self):
        rendered=proof.render(self.root)
        self.assertIn('The sample above is prewritten.',rendered)
        self.assertIn('AI responses and owner decisions were scripted fixtures.',rendered)
        self.assertIn('historical record, not a fresh live-system check',rendered)
        self.assertIn('not customer results',rendered)
        self.assertEqual(rendered.count('href="index.html?service=website#contact"'),2)
        self.assertEqual(rendered.count('href="index.html?service=ai#contact"'),1)
        self.assertNotIn('service=combined',rendered)
        self.assertNotIn('business_setup/',rendered)

    def test_missing_record_is_unavailable_without_changing_other_record_states(self):
        self.source().unlink();self.unavailable()
        self.assertEqual(sum(row['state']=='RECORDED_LOCAL_TESTS' for row in proof.snapshot(self.root)),2)
        rendered=proof.render(self.root)
        self.assertIn('Local record unavailable',rendered)
        self.assertNotIn('Nine scripted exercises checked',rendered)
        self.assertIn('href="index.html?service=ai#contact"',rendered)

    def test_malformed_duplicate_and_nonfinite_json_fail_closed_without_rendering_errors(self):
        for raw in ('not json '+PRIVATE,'{"version":1,"version":1,"private":"'+PRIVATE+'"}',
                    '{"version":NaN}', '[]','null','{"verification":"'+PRIVATE+'"}'):
            with self.subTest(raw=raw[:40]):
                self.source().write_text(raw);self.unavailable()
                self.assertNotIn(PRIVATE,proof.render(self.root))

    def test_wrong_workflow_status_and_schema_types_cannot_promote_a_record(self):
        original=self.load()
        for changes in ({'workflow':'other'},{'status':'LIVE_VERIFIED'},{'version':True},{'version':2}):
            with self.subTest(changes=changes):
                self.write(dict(original,**changes));self.unavailable()
        self.write(original)
        for proof_id in proof.SOURCES:
            original=self.load(proof_id)
            primary=(original['isolated_browser'] if proof_id=='website-capture' else original['verification']['browser_suites'][
                'artifact_and_private_project' if proof_id=='website-checks' else 'scoped_ai_delivery'])
            for invalid in ('scope','keys'):
                value=copy.deepcopy(original)
                browser=(value['isolated_browser'] if proof_id=='website-capture' else value['verification']['browser_suites'][
                    'artifact_and_private_project' if proof_id=='website-checks' else 'scoped_ai_delivery'])
                if invalid=='scope':browser['scope']='UNRELATED_PASSING_TESTS'
                else:
                    browser['checks']={'unrelated_pass':True}
                    if proof_id!='website-capture':value['verification']['browser_acceptance_checks']+=1-len(primary['checks'])
                with self.subTest(proof_id=proof_id,invalid=invalid):self.write(value,proof_id);self.unavailable(proof_id)
            self.write(original,proof_id)

    def test_python_and_browser_count_drift_boolean_or_empty_evidence_is_unavailable(self):
        original=self.load()
        mutations=[lambda v:v['verification'].update(python_tests=True),
            lambda v:v['verification'].update(python_tests=1),
            lambda v:v['verification'].update(python_suites=[]),
            lambda v:v['verification']['python_suites'][0].update(passed=True),
            lambda v:v['verification'].update(browser_acceptance_checks=True),
            lambda v:v['verification'].update(browser_acceptance_checks=1),
            lambda v:v['verification'].update(browser_suites={})]
        for mutate in mutations:
            value=copy.deepcopy(original);mutate(value)
            with self.subTest(mutate=mutate):self.write(value);self.unavailable()

    def test_failed_browser_checks_cannot_be_replaced_by_positive_passed_summary(self):
        value=self.load();browser=value['verification']['browser_suites']['scoped_ai_delivery']
        browser['checks'][next(iter(browser['checks']))]=False;browser['passed']=9
        self.write(value);self.unavailable()
        value=self.load('website-capture');value['isolated_browser']['checks']={'fake':'true'};value['isolated_browser']['passed']=9
        self.write(value,'website-capture');self.unavailable('website-capture')

    def test_browser_errors_unexpected_requests_or_real_model_send_values_fail_closed(self):
        original=self.load()
        for changes in ({'javascript_errors':[PRIVATE]},{'unexpected_requests':['https://private.invalid/'+PRIVATE]},
                        {'real_model_calls':True},{'real_model_calls':1},{'customer_messages_sent':False},{'customer_messages_sent':1},
                        {'checks':[]},{'checks':{}},{'checks':{'fake':1}}):
            value=copy.deepcopy(original);value['verification']['browser_suites']['scoped_ai_delivery'].update(changes)
            with self.subTest(changes=changes):
                self.write(value);self.unavailable();self.assertNotIn(PRIVATE,proof.render(self.root))

    def test_capture_live_claims_are_not_projected_as_local_fictional_proof(self):
        original=self.load('website-capture')
        for field in ('real_model_behaviour','external_crm','public_deployment','verified_payment_or_sale','client_acceptance','measured_outcome'):
            value=copy.deepcopy(original);value['live_gates'][field]=True
            with self.subTest(field=field):self.write(value,'website-capture');self.unavailable('website-capture')

    def test_delivery_live_publication_message_or_commercial_claim_changes_are_unavailable(self):
        for proof_id in ('website-checks','ai-rehearsal'):
            original=self.load(proof_id)
            crm='external_crm_or_client_system' if proof_id=='website-checks' else 'external_crm'
            client='actual_client_delivery_training_signoff' if proof_id=='website-checks' else 'client_scope_fit_acceptance_training'
            for changes in ({'public_deployment':True},{'customer_messages_sent':True},{'customer_messages_sent':1},
                            {'buyer_demand':'VERIFIED'},{'measured_outcomes':'42% improvement'},
                            {'real_model_behavior':'VERIFIED'},{crm:'VERIFIED'},{client:'VERIFIED'}):
                value=copy.deepcopy(original);value['live_and_commercial_evidence'].update(changes)
                with self.subTest(proof_id=proof_id,changes=changes):self.write(value,proof_id);self.unavailable(proof_id)

    def test_invalid_naive_future_or_private_timestamp_cannot_enter_public_html(self):
        original=self.load()
        for stamp in ('2026-10-29','2026-10-29T00:00:00','2999-01-01T00:00:00+00:00','2026-02-30T00:00:00+00:00',
                      '2026-01-01T00:00:00+03:00',PRIVATE+'<script>',False):
            with self.subTest(stamp=stamp):
                self.write(dict(original,executed_at_utc=stamp));self.unavailable()
                self.assertNotIn(PRIVATE,proof.render(self.root))

    def test_oversized_report_fails_closed_and_does_not_copy_its_payload(self):
        self.source().write_bytes(PRIVATE.encode()+b'x'*(proof.MAX_BYTES+1));self.unavailable()
        self.assertNotIn(PRIVATE,proof.render(self.root))

    def test_report_symlink_parent_alias_and_hardlink_are_not_followed_into_public_proof(self):
        path=self.source();raw=path.read_bytes();outside=self.base/'outside.json';outside.write_bytes(raw);path.unlink()
        path.symlink_to(outside);self.unavailable();path.unlink()
        os.link(outside,path);self.unavailable();path.unlink();path.write_bytes(raw)
        folder=path.parent;folder.rename(self.base/'moved');folder.symlink_to(self.base/'moved',target_is_directory=True)
        self.assertTrue(all(row['state']=='UNAVAILABLE' for row in proof.snapshot(self.root)))

    def test_build_changes_only_owned_block_and_repeated_build_is_byte_identical(self):
        result=proof.build(self.root);content=self.home.read_text();start,end=proof._bounds(content)
        self.assertEqual(content[:start],self.outside_before);self.assertEqual(content[end:],self.outside_after)
        before=self.home.read_bytes();second=proof.build(self.root)
        self.assertEqual(before,self.home.read_bytes());self.assertEqual(result,second)
        self.assertFalse(result['publication_authorized']);self.assertFalse(result['real_ai_verified'])

    def test_missing_duplicate_or_reversed_markers_preserve_all_original_source(self):
        cases=['<html>user source</html>',proof.BEGIN+proof.BEGIN+proof.END,proof.END+proof.BEGIN,proof.BEGIN+proof.END+proof.END]
        for content in cases:
            self.home.write_text(content)
            with self.subTest(content=content),self.assertRaises(ValueError):proof.build(self.root)
            self.assertEqual(self.home.read_text(),content)

    def test_homepage_alias_or_hardlink_is_never_opened_for_mutation(self):
        original=self.home.read_bytes();outside=self.base/'user-home.html';outside.write_bytes(original);self.home.unlink()
        self.home.symlink_to(outside)
        with self.assertRaises(ValueError):proof.build(self.root)
        self.assertEqual(outside.read_bytes(),original);self.home.unlink();os.link(outside,self.home)
        with self.assertRaises(ValueError):proof.build(self.root)
        self.assertEqual(outside.read_bytes(),original)

    def test_changed_record_bytes_make_proof_stale_even_when_public_facts_stay_same(self):
        proof.build(self.root);before=self.home.read_bytes();value=self.load();value['private_extra']=PRIVATE;self.write(value)
        with self.assertRaisesRegex(ValueError,'stale/changed'):proof.verify(self.root)
        self.assertEqual(self.home.read_bytes(),before)
        proof.build(self.root);self.assertNotEqual(self.home.read_bytes(),before);self.assertNotIn(PRIVATE,self.home.read_text())

    def test_verified_html_and_returned_provenance_use_one_consistent_record_snapshot(self):
        proof.build(self.root);recorded=proof.snapshot(self.root)
        changed=copy.deepcopy(recorded);changed[0].update(state='UNAVAILABLE',recorded_date='',record_sha256='')
        # A second observation could differ; never certify HTML from one read
        # while returning provenance from a later, contradictory observation.
        with patch.object(proof,'snapshot',side_effect=[recorded,changed]) as observations:
            result=proof.verify(self.root)
        self.assertEqual(result['records'],recorded);self.assertEqual(observations.call_count,1)

    def test_explicit_rebuild_of_failed_record_removes_passing_copy_and_retains_service_link(self):
        proof.build(self.root);value=self.load();value['status']='NOT_VERIFIED';self.write(value)
        with self.assertRaises(ValueError):proof.verify(self.root)
        proof.build(self.root);content=self.home.read_text()
        self.assertNotIn('Nine scripted exercises checked',content);self.assertIn('Local record unavailable',content)
        self.assertIn('href="index.html?service=ai#contact"',content)

    def test_concurrent_homepage_edit_is_preserved_instead_of_replaced(self):
        original=self.home.read_bytes();render=proof.render
        for kind in ('in-place','replacement','symlink'):
            if self.home.is_symlink():self.home.unlink()
            self.home.write_bytes(original)
            outside=self.base/('unrelated-'+kind+'.html');outside.write_bytes(original)
            expected=b'NEW_OWNER_EDIT\n'+original if kind=='in-place' else original
            def edit_then_render(root):
                if kind=='in-place':self.home.write_bytes(expected)
                elif kind=='replacement':os.replace(outside,self.home)
                else:self.home.unlink();self.home.symlink_to(outside)
                return render(root)
            with self.subTest(kind=kind),patch.object(proof,'render',side_effect=edit_then_render),self.assertRaises((ValueError,OSError)):
                proof.build(self.root)
            self.assertEqual(self.home.read_bytes(),expected)
            if kind=='symlink':self.assertTrue(self.home.is_symlink());self.assertEqual(outside.read_bytes(),original)

    def test_verify_is_read_only_and_cli_does_not_import_installed_farm(self):
        proof.build(self.root);before={p:p.read_bytes() for p in self.root.rglob('*') if p.is_file()}
        self.assertTrue(proof.verify(self.root)['verified'])
        hostile=self.base/'hostile/engine';hostile.mkdir(parents=True)
        (hostile/'__init__.py').write_text('raise RuntimeError("installed farm must not import")\n')
        result=subprocess.run([sys.executable,'-I',str(ROOT/'tools/price_marketing_website_proof.py'),'verify','--root',str(self.root)],
            cwd=hostile.parent,capture_output=True,text=True,timeout=10)
        self.assertEqual(result.returncode,0,result.stderr);self.assertFalse(json.loads(result.stdout)['publication_authorized'])
        self.assertEqual(before,{p:p.read_bytes() for p in self.root.rglob('*') if p.is_file()})

    def test_release_builder_holds_stale_proof_before_reading_or_copying_payload(self):
        from tools import build_price_marketing_website_release as release
        output=self.base/'release'
        with patch.object(release,'source_file',side_effect=AssertionError('No asset read before stale-proof gate')):
            with self.assertRaisesRegex(ValueError,'local proof is stale/changed'):release.build_release(self.root,output)
        self.assertFalse(output.exists())

    def test_desktop_builder_holds_stale_proof_before_reading_or_copying_payload(self):
        from tools import build_price_marketing_desktop as desktop
        output=self.base/'desktop'
        with patch.object(desktop,'source_file',side_effect=AssertionError('No asset read before stale-proof gate')):
            with self.assertRaisesRegex(ValueError,'local proof is stale/changed'):desktop.build_desktop(self.root,output)
        self.assertFalse(output.exists());self.assertFalse(Path(str(output)+'.zip').exists())

    def test_launch_builder_holds_stale_proof_before_plan_or_output_creation(self):
        from tools import build_price_marketing_launch as launch
        output=self.base/'launch'
        with patch.object(launch,'build_price_marketing_plan',side_effect=AssertionError('No plan work before stale-proof gate')):
            with self.assertRaisesRegex(ValueError,'local proof is stale/changed'):launch.package_outputs(self.root,output)
        self.assertFalse(output.exists())


if __name__=='__main__':unittest.main()
