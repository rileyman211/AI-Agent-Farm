"""Scoped AI rehearsal acceptance: real local persistence, fictional data only."""
from __future__ import annotations

import copy
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import uuid

import engine.price_marketing_ai_delivery as delivery
from engine.price_marketing_enquiries import EnquiryConflict, EnquiryError, EnquiryStore
from engine.price_marketing_onboarding import AI_CASES, OnboardingStore
from engine.price_marketing_opportunities import OpportunityStore
from engine.price_marketing_discovery import DiscoveryStore
from engine.price_marketing_readiness import ReadinessStore
from engine.price_marketing_review import create_server
from engine.price_marketing_workspace_recovery import backup_workspace, restore_workspace
from engine.providers import ProviderResult
from test_price_marketing_readiness import setup_proposal, readiness_sample
from test_price_marketing_onboarding import save_values

ROOT=Path(__file__).resolve().parents[1]


def configuration(**changes):
    value=dict(delivery.FIXED,review_owner='Fictional exercise owner',manual_fallback='Pause processing and review original source with the owner.',
               training_recipient='Fictional training recipient')
    value.update(changes);return value


def fixture_checks():
    return [dict(case_id=case,result='PASS_REPORTED',actual_result='Synthetic binding fixture for '+case+'; not an actual model/client result.') for case in AI_CASES]


def setup_ai_project(path,kind='AI_WORKFLOW'):
    # Full isolated schema enables the same CLI/recovery boundary as source mode.
    server=create_server(path,0);server.server_close()
    store,opps,discovery,_draft=setup_proposal(path)
    prior=discovery.bundle(1)['latest_discovery']
    value=copy.deepcopy(prior['discovery'])
    value.update(service_kind=kind,deliverables=['One bounded enquiry-to-owner-review workflow.'],
                 acceptance=['Owner reviews original permitted source and held uncertainty.'],
                 client_inputs=['Fictional source and explicit future system permissions.'])
    discovery.save(1,expected_revision=1,expected_opportunity_version=1,expected_enquiry_version=2,owner='Fictional scope preparer',discovery=value)
    draft=discovery.prepare(1,expected_discovery_revision=2,expected_opportunity_version=1,expected_enquiry_version=2,owner='Fictional scope preparer')['record']
    ready=ReadinessStore(discovery)
    ready_values=dict(expected_revision=0,expected_opportunity_version=1,expected_enquiry_version=2,proposal_id=draft['id'],
                      proposal_sha256=draft['body_sha256'],owner='Fictional preparer',readiness=readiness_sample(True))
    ready.save(1,**ready_values)
    projects=OnboardingStore(ready);values=save_values(projects)
    values['plan'].update(project_title='Fictional AI delivery rehearsal',agency_owner='Fictional exercise owner',
        client_owner='Fictional training recipient',release_rollback_plan='Pause processing and review original source with the owner.')
    projects.save(1,**values)
    return store,opps,discovery,ready,projects,ready_values


class AIDeliveryTests(unittest.TestCase):
    def setUp(self):
        temporary=tempfile.TemporaryDirectory(prefix='price scoped ai tests ');self.addCleanup(temporary.cleanup)
        self.folder=Path(temporary.name);self.path=self.folder/'workspace.sqlite3'
        self.store,self.opps,self.discovery,self.ready,self.projects,self.ready_values=setup_ai_project(self.path)

    def values(self,**changes):
        parent=self.projects.bundle(1)['latest'];config=configuration()
        value=dict(project_revision_id=parent['id'],project_sha256=delivery.project_hash(parent),configuration=config,
            configuration_sha256=delivery._hash(config),deliverable_index=1,owner='Fictional test operator',run_key=str(uuid.uuid4()))
        value.update(changes);return value

    def attach(self,**changes):
        return delivery.attach(self.projects,1,**self.values(**changes))

    def simulated(self,_configuration):
        return fixture_checks()

    def save_fixture(self):
        return self.attach(_runner=self.simulated)['record']

    def test_closed_configuration_preserves_safe_types_and_finite_provider_destination(self):
        self.assertEqual(delivery.validate_configuration(configuration()),configuration())
        for changes in ({'version':True},{'max_attempts':True},{'max_attempts':4},{'external_actions_enabled':True},
                        {'external_actions_enabled':0},{'provider':'ollama'},{'destination':'https://crm.example'},
                        {'evidence_mode':'LIVE'},{'pattern':'ARBITRARY_COMMAND'},{'endpoint':'http://127.0.0.1'},
                        {'credentials':'secret'},{'review_owner':''},{'manual_fallback':''},{'training_recipient':''},
                        {'review_owner':'x\x00y'},{'manual_fallback':'x'*1001}):
            with self.subTest(changes=changes),self.assertRaises(EnquiryError):
                delivery.validate_configuration(configuration(**changes))

    def test_template_and_project_reads_do_not_run_exercises_or_record_training(self):
        before=self.store.history(1);parent=self.projects.bundle(1)['latest']
        with patch.object(delivery,'run_checks',side_effect=AssertionError('Reads must not run exercises')):
            config=delivery.template(parent);read=self.projects.revision(parent['id']);bundle=self.projects.bundle(1)
        self.assertEqual(config,configuration());self.assertIsNone(read['ai_delivery']);self.assertIsNone(bundle['latest_ai_delivery'])
        self.assertEqual(self.store.history(1),before);self.assertFalse(read['training_verified'])

    def test_multiline_unicode_configuration_runs_and_persists_with_validated_byte_limits(self):
        values=[configuration(review_owner='測'*240,manual_fallback='Pause processing.\nReview manually.\n'+'測'*960,training_recipient='測'*240),
                configuration(review_owner='😀'*240,manual_fallback='😀'*1000,training_recipient='😀'*240)]
        for config in values:
            row=self.attach(configuration=config,configuration_sha256=delivery._hash(config))['record']
            self.assertTrue(all(check['result']=='PASS_REPORTED' for check in row['ai_delivery']['report']['checks']))
            self.assertEqual(row['ai_delivery']['report']['handover']['manual_fallback'],config['manual_fallback'])
        with self.assertRaises(EnquiryError):delivery.validate_configuration(configuration(review_owner='\ud800'))

    def test_real_nine_case_rehearsal_uses_local_components_without_network(self):
        with patch('socket.socket',side_effect=AssertionError('No network allowed in rehearsal')):
            rows=delivery.run_checks(configuration())
        self.assertEqual([r['case_id'] for r in rows],list(AI_CASES))
        self.assertTrue(all(r['result']=='PASS_REPORTED' for r in rows),rows)
        self.assertIn('simulated clock',next(r['actual_result'] for r in rows if r['case_id']=='ai-restart'))
        self.assertEqual(len(self.store.queue()),1);self.assertEqual(self.store.get(1)['model_status'],'NOT_RUN')

    def test_invalid_fixture_model_output_is_reported_as_failure_not_live_intelligence(self):
        with patch.object(delivery._Fixture,'generate',return_value=ProviderResult(text='{"unsupported":"untrusted"}')):
            rows=delivery.run_checks(configuration())
        self.assertEqual(next(r['result'] for r in rows if r['case_id']=='ai-normal'),'FAIL_REPORTED')
        self.assertTrue(any(r['result']=='PASS_REPORTED' for r in rows),rows)
        self.assertTrue(all('client' in r['actual_result'] or 'Fictional' in r['actual_result'] or 'fixture' in r['actual_result'].lower() or 'Scripted' in r['actual_result'] or 'scripted' in r['actual_result'] or 'Pause' in r['actual_result'] for r in rows))

    def test_future_project_catalog_case_is_not_automatically_exercised_or_passed(self):
        original_cases=tuple(delivery.CASES)
        with patch.dict(AI_CASES,{'ai-future-unsupported':'New acceptance requirement needs its own implementation.'}):
            rows=delivery.run_checks(configuration())
            self.assertEqual(tuple(r['case_id'] for r in rows),original_cases)
            _store,_opps,_discovery,_ready,projects,_values=setup_ai_project(self.folder/'future.sqlite3')
            parent=projects.bundle(1)['latest']
            values=self.values(project_revision_id=parent['id'],project_sha256=delivery.project_hash(parent))
            checks=[dict(case_id=case,result='PASS_REPORTED',actual_result='Fixed synthetic binding fixture only.') for case in original_cases]
            saved=delivery.attach(projects,1,**values,_runner=lambda _:checks)['record']
            future=next(row for row in saved['plan']['checks'] if row['case_id']=='ai-future-unsupported')
            self.assertEqual(future['result'],'NOT_RUN');self.assertIn('ai-future-unsupported',saved['pending_checks'])

    def test_unknown_exercise_is_a_failure_instead_of_reusing_previous_result(self):
        with patch.object(delivery,'CASES',delivery.CASES+('ai-unsupported',)):
            rows=delivery.run_checks(configuration())
        unknown=rows[-1]
        self.assertEqual(unknown['case_id'],'ai-unsupported');self.assertEqual(unknown['result'],'FAIL_REPORTED')
        self.assertIn('failed',unknown['actual_result']);self.assertNotEqual(unknown['actual_result'],rows[-2]['actual_result'])

    def test_internal_runner_receives_copy_without_changing_bound_configuration(self):
        values=self.values();original=copy.deepcopy(values['configuration'])
        def mutate(config):
            config['review_owner']='Mutated runner copy';return fixture_checks()
        saved=delivery.attach(self.projects,1,**values,_runner=mutate)['record']
        self.assertEqual(values['configuration'],original)
        self.assertEqual(saved['ai_delivery']['report']['configuration'],original)
        self.assertEqual(saved['ai_delivery']['report']['configuration_sha256'],delivery._hash(original))

    def test_optimized_python_does_not_disable_runtime_failure_checks(self):
        code='''from unittest.mock import patch
from engine.price_marketing_ai_delivery import FIXED,run_checks,_Fixture
from engine.providers import ProviderResult
v=dict(FIXED,review_owner="Fictional",manual_fallback="Pause and review",training_recipient="Fictional")
with patch.object(_Fixture,"generate",return_value=ProviderResult(text="{}")):
 rows=run_checks(v)
if next(r["result"] for r in rows if r["case_id"]=="ai-normal")!="FAIL_REPORTED":raise RuntimeError("Optimized false pass")
print("optimized checks active")
'''
        result=subprocess.run([sys.executable,'-O','-c',code],cwd=ROOT,capture_output=True,text=True,timeout=15)
        self.assertEqual(result.returncode,0,result.stderr);self.assertIn('optimized checks active',result.stdout)

    def test_exact_saved_scope_configuration_and_parent_hash_are_persisted(self):
        values=self.values();parent=self.projects.bundle(1)['latest']
        saved=delivery.attach(self.projects,1,**values,_runner=self.simulated)['record']
        report=saved['ai_delivery']['report']
        self.assertEqual(report['configuration'],values['configuration']);self.assertEqual(report['configuration_sha256'],values['configuration_sha256'])
        self.assertEqual(report['tested_project_revision_id'],parent['id']);self.assertEqual(report['tested_project_sha256'],values['project_sha256'])
        self.assertEqual(report['deliverable'],parent['scope']['deliverables'][0]);self.assertEqual(report['scope_mapping'],'OPERATOR_SELECTED_UNVERIFIED')
        self.assertNotIn('_local_ai_delivery',saved['plan']);self.assertFalse(saved['ai_delivery']['stale'])

    def test_only_nine_ai_rows_change_and_prose_scope_remains_pending(self):
        parent=self.projects.bundle(1)['latest'];saved=self.save_fixture()
        before={r['case_id']:r for r in parent['plan']['checks']}
        for row in saved['plan']['checks']:
            if row['case_id'] in AI_CASES:
                self.assertEqual(row['result'],'PASS_REPORTED');self.assertEqual(row['evidence_mode'],'SIMULATED_FIXTURE')
                self.assertTrue(row['evidence_reference'].startswith('local-ai-delivery:'))
            else:self.assertEqual(row,before[row['case_id']])
        self.assertEqual(saved['pending_checks'],['scope-1'])

    def test_combined_scope_website_checks_are_not_passed_by_ai_rehearsal(self):
        _store,_opps,_discovery,_ready,projects,_values=setup_ai_project(self.folder/'combined.sqlite3',kind='WEBSITE_AND_AI')
        parent=projects.bundle(1)['latest'];values=self.values(project_revision_id=parent['id'],project_sha256=delivery.project_hash(parent))
        result=delivery.attach(projects,1,**values,_runner=self.simulated)['record']
        self.assertTrue(all(r['result']=='NOT_RUN' for r in result['plan']['checks'] if r['case_id'].startswith('website-')))
        self.assertEqual(len(result['stale_local_website_checks']),0)

    def test_website_only_scope_and_out_of_range_deliverable_hold_before_runner(self):
        _store,_opps,_discovery,_ready,projects,_values=setup_ai_project(self.folder/'website.sqlite3',kind='WEBSITE')
        parent=projects.bundle(1)['latest']
        with self.assertRaises(EnquiryError):
            delivery.attach(projects,1,**self.values(project_revision_id=parent['id'],project_sha256=delivery.project_hash(parent)),_runner=lambda _:self.fail('Invalid scope ran'))
        with self.assertRaises(EnquiryError):self.attach(deliverable_index=2,_runner=lambda _:self.fail('Unknown deliverable ran'))
        self.assertEqual(len(self.projects.bundle(1)['history']),1)

    def test_invalid_binding_ids_hashes_keys_and_owner_cannot_run(self):
        for changes in ({'project_revision_id':True},{'project_revision_id':999},{'project_sha256':'0'*64},
                        {'configuration_sha256':'0'*64},{'configuration_sha256':'bad'},{'deliverable_index':True},
                        {'run_key':'not-a-uuid'},{'run_key':str(uuid.uuid1())},{'owner':''}):
            with self.subTest(changes=changes),self.assertRaises(EnquiryError):
                self.attach(**changes,_runner=lambda _:self.fail('Invalid binding ran'))
        self.assertEqual(len(self.projects.bundle(1)['history']),1)

    def test_exact_run_key_replay_does_not_run_or_duplicate_revision(self):
        values=self.values();first=delivery.attach(self.projects,1,**values,_runner=self.simulated)['record']
        with patch.object(delivery,'run_checks',side_effect=AssertionError('Completed replay re-ran')):
            replay=delivery.attach(self.projects,1,**values)
        self.assertTrue(replay['duplicate']);self.assertEqual(replay['record']['id'],first['id'])
        self.assertEqual(len(self.projects.bundle(1)['history']),2)

    def test_conflicting_run_key_cannot_replace_original_configuration_or_owner(self):
        values=self.values();first=delivery.attach(self.projects,1,**values,_runner=self.simulated)['record']
        for changes in ({'owner':'Different owner'},{'deliverable_index':2},{'configuration':configuration(review_owner='Another fixture owner'),
                        'configuration_sha256':delivery._hash(configuration(review_owner='Another fixture owner'))}):
            with self.subTest(changes=changes),self.assertRaises(EnquiryConflict):
                delivery.attach(self.projects,1,**dict(values,**changes),_runner=lambda _:self.fail('Conflicting key ran'))
        self.assertEqual(self.projects.bundle(1)['latest']['id'],first['id'])

    def test_new_planning_revision_makes_original_ai_passes_pending_without_rewriting_results(self):
        first=self.save_fixture();values=save_values(self.projects);values['plan']['training_plan']='New draft walkthrough, not completion.'
        second=self.projects.save(1,**values)['record']
        self.assertIsNone(second['ai_delivery']);self.assertEqual(set(second['stale_local_ai_checks']),set(AI_CASES))
        self.assertTrue(set(AI_CASES)<=set(second['pending_checks']))
        historical=self.projects.revision(first['id']);self.assertTrue(historical['ai_delivery']['stale'])
        self.assertTrue(all(r['result']=='PASS_REPORTED' for r in historical['plan']['checks'] if r['case_id'] in AI_CASES))
        self.assertEqual(self.projects.bundle(1)['latest_ai_delivery']['report']['run_key'],first['ai_delivery']['report']['run_key'])

    def test_source_change_makes_saved_report_stale_and_new_run_is_held(self):
        first=self.save_fixture();self.store.review(1,expected_version=2,disposition='CLOSED',owner='Fictional owner',note='Synthetic source withdrawn.')
        historical=self.projects.revision(first['id']);self.assertTrue(historical['ai_delivery']['stale'])
        self.assertTrue(set(AI_CASES)<=set(historical['pending_checks']))
        with self.assertRaises(EnquiryConflict):self.attach(_runner=lambda _:self.fail('Stale source ran'))

    def test_config_corruption_is_stale_on_read_and_preserves_original_report(self):
        saved=self.save_fixture();report=copy.deepcopy(saved['ai_delivery']['report'])
        report['configuration']['review_owner']='Different bytes'
        observed=delivery.inspect_saved(report)
        self.assertTrue(observed['configuration_changed']);self.assertTrue(observed['stale'])
        self.assertEqual(report['configuration']['review_owner'],'Different bytes')
        self.assertFalse(delivery.inspect_saved(saved['ai_delivery']['report'])['stale'])

    def test_regular_plan_cannot_inject_machine_report_or_verified_flags(self):
        for extra in ({'_local_ai_delivery':{'evidence_mode':'SIMULATED_FIXTURE'}},{'ai_delivery':{'checks':fixture_checks()}},
                      {'client_acceptance_verified':True}):
            values=save_values(self.projects);values['plan'].update(extra)
            with self.subTest(extra=extra),self.assertRaises(EnquiryError):self.projects.save(1,**values)
        self.assertEqual(len(self.projects.bundle(1)['history']),1)

    def test_incomplete_duplicate_unsupported_or_unattributed_check_set_does_not_save(self):
        malformed=[fixture_checks()[:-1],fixture_checks()+[fixture_checks()[0]],None]
        duplicate=fixture_checks();duplicate[-1]=copy.deepcopy(duplicate[0]);malformed.append(duplicate)
        unknown=fixture_checks();unknown[0]['result']='VERIFIED';malformed.append(unknown)
        missing=fixture_checks();missing[0]['actual_result']='';malformed.append(missing)
        for rows in malformed:
            with self.subTest(rows=rows),self.assertRaises(EnquiryError):self.attach(_runner=lambda _,rows=rows:rows)
        self.assertEqual(len(self.projects.bundle(1)['history']),1)

    def test_reported_failure_and_blocked_case_are_saved_without_overwriting_old_pass(self):
        first=self.save_fixture()
        def failed(_):
            rows=fixture_checks();rows[0].update(result='FAIL_REPORTED',actual_result='Deliberate synthetic normal failure')
            rows[1].update(result='BLOCKED',actual_result='Deliberate synthetic missing-case block');return rows
        second=self.attach(_runner=failed)['record']
        self.assertEqual(second['plan']['checks'][1]['result'],'FAIL_REPORTED')
        self.assertTrue({'ai-normal','ai-missing'}<=set(second['pending_checks']))
        self.assertEqual(self.projects.revision(first['id'])['plan']['checks'][1]['result'],'PASS_REPORTED')

    def test_runner_exception_saves_no_partial_project_revision(self):
        with self.assertRaises(RuntimeError):self.attach(_runner=lambda _:(_ for _ in ()).throw(RuntimeError('Synthetic startup failure')))
        self.assertEqual(len(self.projects.bundle(1)['history']),1)

    def test_project_changed_during_exercise_holds_final_evidence_save(self):
        def change(_):
            values=save_values(self.projects);values['plan']['open_items']='Changed while fictional run was in progress.'
            self.projects.save(1,**values);return fixture_checks()
        with self.assertRaises(EnquiryConflict):self.attach(_runner=change)
        latest=self.projects.bundle(1)['latest'];self.assertEqual(latest['revision'],2);self.assertIsNone(latest['ai_delivery'])

    def test_source_changed_during_exercise_holds_final_evidence_save(self):
        def change(_):
            self.store.review(1,expected_version=2,disposition='CLOSED',owner='Fictional owner',note='Withdrawal during fixture run.')
            return fixture_checks()
        with self.assertRaises(EnquiryConflict):self.attach(_runner=change)
        self.assertEqual(len(self.projects.bundle(1)['history']),1)

    def test_audit_failure_rolls_back_project_and_evidence_together(self):
        with patch.object(self.opps,'_event',side_effect=RuntimeError('Synthetic audit failure')):
            with self.assertRaises(RuntimeError):self.attach(_runner=self.simulated)
        self.assertEqual(len(self.projects.bundle(1)['history']),1);self.assertIsNone(self.projects.bundle(1)['latest_ai_delivery'])

    def test_handover_is_named_preparation_and_never_marks_training_or_client_acceptance(self):
        saved=self.save_fixture();report=saved['ai_delivery']['report'];handover=report['handover']
        self.assertEqual(handover['review_owner'],configuration()['review_owner']);self.assertEqual(handover['manual_fallback'],configuration()['manual_fallback'])
        self.assertGreaterEqual(len(handover['steps']),4);self.assertFalse(handover['training_completed'])
        for field in ('client_acceptance_verified','training_verified','support_agreed','release_authorized','can_start_delivery'):
            self.assertFalse(saved[field])
        self.assertEqual(report['real_model_calls'],0);self.assertFalse(report['external_crm_connected'])
        self.assertIn('scripted',report['limits']);self.assertTrue(report['simulated_clock_for_restart'])

    def test_restart_and_held_backup_restore_keep_exact_evidence_without_automatic_run(self):
        saved=self.save_fixture();backup_workspace(self.path,self.folder/'backup')
        restored=self.folder/'restored.sqlite3';restore_workspace(self.folder/'backup',restored)
        restored_projects=OnboardingStore(ReadinessStore(DiscoveryStore(OpportunityStore(EnquiryStore(restored)))))
        with patch.object(delivery,'run_checks',side_effect=AssertionError('Restore/read must not run')):
            row=restored_projects.bundle(1)['latest']
        self.assertEqual(row['ai_delivery']['report'],saved['ai_delivery']['report']);self.assertFalse(row['client_acceptance_verified'])
        with sqlite3.connect(restored) as db:self.assertEqual(db.execute('SELECT paused FROM price_enquiry_processing_control WHERE id=1').fetchone()[0],1)

    def cli(self,*args):
        return subprocess.run([sys.executable,'-I',str(ROOT/'tools/price_marketing_ai_delivery.py'),*map(str,args)],cwd=self.folder,capture_output=True,text=True,timeout=15)

    def test_cli_unknown_workspace_is_unchanged(self):
        unknown=self.folder/'unknown.sqlite3'
        with sqlite3.connect(unknown) as db:db.execute('CREATE TABLE unrelated(value TEXT)')
        before=unknown.read_bytes();result=self.cli('inspect','--db',unknown,'--opportunity',1,'--deliverable-index',1)
        self.assertEqual(result.returncode,2,result.stderr);self.assertEqual(unknown.read_bytes(),before)

    def test_cli_rejects_repeated_json_fields_and_excessive_configuration_without_revision(self):
        config=self.folder/'configuration.json'
        for raw in ('{"version":1,"version":1}',json.dumps(configuration())+' '*9000):
            config.write_text(raw)
            result=self.cli('inspect','--db',self.path,'--opportunity',1,'--deliverable-index',1,'--configuration',config)
            self.assertEqual(result.returncode,2,result.stderr)
        self.assertEqual(len(self.projects.bundle(1)['history']),1)

    def test_cli_inspect_real_run_and_exact_replay_keep_local_model_source_untouched(self):
        inspect=self.cli('inspect','--db',self.path,'--opportunity',1,'--deliverable-index',1)
        self.assertEqual(inspect.returncode,0,inspect.stderr);snapshot=json.loads(inspect.stdout)
        self.assertFalse(snapshot['tests_run']);self.assertFalse(snapshot['saved']);self.assertEqual(len(self.projects.bundle(1)['history']),1)
        config=self.folder/'configuration.json';config.write_text(json.dumps(snapshot['configuration']))
        args=['run','--db',self.path,'--opportunity',1,'--deliverable-index',1,'--configuration',config,
            '--project-revision-id',snapshot['project_revision_id'],'--project-sha256',snapshot['project_sha256'],
            '--configuration-sha256',snapshot['configuration_sha256'],'--owner','Fictional CLI owner','--run-key',str(uuid.uuid4())]
        run=self.cli(*args);self.assertEqual(run.returncode,0,run.stderr);row=json.loads(run.stdout)['record']
        self.assertEqual(len(row['ai_delivery']['report']['checks']),9)
        self.assertTrue(all(c['result']=='PASS_REPORTED' for c in row['ai_delivery']['report']['checks']))
        again=self.cli(*args);self.assertEqual(again.returncode,0,again.stderr);self.assertTrue(json.loads(again.stdout)['duplicate'])
        self.assertEqual(len(self.projects.bundle(1)['history']),2);self.assertEqual(self.store.get(1)['model_status'],'NOT_RUN')


if __name__=='__main__':unittest.main()
