"""Durable artifact/project QA binding. All injected outcomes are simulated fixtures."""
import copy
import json
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch
import uuid

from engine.price_marketing_client_site import build_site
from engine.price_marketing_enquiries import EnquiryConflict, EnquiryError, EnquiryStore
from engine.price_marketing_opportunities import OpportunityStore
from engine.price_marketing_discovery import DiscoveryStore
from engine.price_marketing_readiness import ReadinessStore
from engine.price_marketing_onboarding import OnboardingStore
from engine.price_marketing_website_qa import CASES, artifact, attach, inspect_saved, project_hash
from test_price_marketing_onboarding import setup_project, save_values

ROOT=Path(__file__).resolve().parents[1]


def simulated_checks():
    return [dict(case_id=case,result='PASS_REPORTED',actual_result='SIMULATED fixture result; no browser or client observation.') for case in CASES]


class WebsiteArtifactQATests(unittest.TestCase):
    def setUp(self):
        temporary=tempfile.TemporaryDirectory(prefix='price artifact binding '); self.addCleanup(temporary.cleanup)
        self.root=Path(temporary.name);self.path=self.root/'workspace.sqlite3';self.site=self.root/'fictional-site'
        self.source,self.opps,self.discovery,self.ready,self.projects,self.ready_values=setup_project(self.path)
        self.parent=self.projects.save(1,**save_values(self.projects))['record']
        self.config=self.root/'fictional-config.json'
        self.config_value=json.loads((ROOT/'business_setup/client_website/fictional-config.json').read_text())
        self.config_value['pages']=[];self.config.write_text(json.dumps(self.config_value))
        build_site(self.config,self.site)
        self.runner=Mock(side_effect=lambda _site:simulated_checks())

    def values(self,**changes):
        parent=self.projects.bundle(1)['latest'];identity,_=artifact(self.site)
        value=dict(project_revision_id=parent['id'],project_sha256=project_hash(parent),site=self.site,
                   manifest_sha256=identity['manifest_sha256'],pages=identity['pages'],deliverable_index=1,
                   owner='Fictional QA operator',run_key=str(uuid.uuid4()),_runner=self.runner)
        value.update(changes);return value

    def attach(self,**changes):return attach(self.projects,1,**self.values(**changes))

    def reopen(self):
        return OnboardingStore(ReadinessStore(DiscoveryStore(OpportunityStore(EnquiryStore(self.path)))))

    def change_scope(self,service_kind):
        scope=copy.deepcopy(self.discovery.bundle(1)['latest_discovery']['discovery']);scope['service_kind']=service_kind
        self.discovery.save(1,expected_revision=1,expected_opportunity_version=1,expected_enquiry_version=2,owner='Fixture owner',discovery=scope)
        draft=self.discovery.prepare(1,expected_discovery_revision=2,expected_opportunity_version=1,expected_enquiry_version=2,owner='Fixture owner')['record']
        self.ready.save(1,**{**copy.deepcopy(self.ready_values),'expected_revision':1,'proposal_id':draft['id'],'proposal_sha256':draft['body_sha256']})
        value=save_values(self.projects);value['plan']=self.projects.bundle(1)['template']
        return self.projects.save(1,**value)['record']

    def test_binding_creates_revision_and_only_finite_website_cases_reported(self):
        record=self.attach()['record'];qa=record['website_qa'];report=qa['report']
        self.assertEqual(record['revision'],2);self.assertEqual(report['tested_project_revision_id'],self.parent['id'])
        self.assertEqual(report['tested_project_sha256'],project_hash(self.parent))
        self.assertEqual(report['artifact'],artifact(self.site)[0]);self.assertEqual(report['deliverable'],'One agreed page.')
        self.assertEqual(report['scope_mapping'],'OPERATOR_SELECTED_UNVERIFIED');self.assertEqual(report['evidence_mode'],'SIMULATED_FIXTURE')
        self.assertEqual(record['scope'],self.parent['scope']);self.assertFalse(qa['stale']);self.assertTrue(qa['artifact_available'])
        self.assertNotIn('_local_website_qa',record['plan']);self.assertEqual(record['plan']['deliverables'],self.parent['plan']['deliverables'])
        checks={row['case_id']:row for row in record['plan']['checks']}
        self.assertEqual(checks['scope-1']['result'],'NOT_RUN')
        self.assertTrue(all(checks[key]['result']=='PASS_REPORTED' and checks[key]['evidence_mode']=='SIMULATED_FIXTURE' for key in CASES))
        self.assertEqual(record['pending_checks'],['scope-1']);self.assertEqual(record['status'],'DRAFT_BLOCKED')
        for name in ('can_start_delivery','client_acceptance_verified','training_verified','support_agreed','release_authorized'):
            self.assertFalse(record[name])
        self.assertFalse(report['client_acceptance_verified']);self.assertEqual(report['real_model_calls'],0)
        self.assertEqual(report['customer_messages_sent'],0);self.assertFalse(report['public_deployment'])
        self.assertEqual(len(self.source.queue()),1);self.assertEqual(self.source.get(1)['model_status'],'NOT_RUN')

    def test_owner_listener_start_failure_closes_owned_website_worker(self):
        import http.client
        from engine.price_marketing_website_qa import run_checks
        from engine.price_marketing_client_site import create_client_server
        captured=[];before=set(threading.enumerate())
        def website(*args,**kwargs):
            server=create_client_server(*args,**kwargs);captured.append(server);return server
        with patch('engine.price_marketing_website_qa.create_client_server',side_effect=website), \
                patch('engine.price_marketing_review.create_server',side_effect=OSError('SIMULATED owner bind failure')):
            with self.assertRaisesRegex(OSError,'SIMULATED owner bind failure'):run_checks(self.site)
        self.assertEqual(len(captured),1);self.assertEqual(captured[0].socket.fileno(),-1)
        self.assertFalse([t for t in threading.enumerate() if t not in before and t.is_alive()])
        client=http.client.HTTPConnection('127.0.0.1',captured[0].server_port,timeout=.5)
        try:
            with self.assertRaises(OSError):client.request('GET','/')
        finally:client.close()
        self.assertEqual(len(self.projects.bundle(1)['history']),1)

    def test_worker_start_failure_closes_bound_listener_without_shutdown_deadlock(self):
        from engine.price_marketing_website_qa import run_checks
        from engine.price_marketing_client_site import create_client_server
        captured=[]
        def website(*args,**kwargs):
            server=create_client_server(*args,**kwargs);captured.append(server);return server
        with patch('engine.price_marketing_website_qa.create_client_server',side_effect=website), \
                patch('engine.price_marketing_website_qa.threading.Thread.start',side_effect=RuntimeError('SIMULATED thread failure')):
            with self.assertRaisesRegex(RuntimeError,'SIMULATED thread failure'):run_checks(self.site)
        self.assertEqual(captured[0].socket.fileno(),-1)

    def test_missing_playwright_reports_unavailable_without_dispatch_or_revision(self):
        import builtins
        from engine.price_marketing_website_qa import run_checks
        original=builtins.__import__
        def unavailable(name,*args,**kwargs):
            if name=='playwright.sync_api':raise ModuleNotFoundError('SIMULATED unavailable browser dependency')
            return original(name,*args,**kwargs)
        with patch('builtins.__import__',side_effect=unavailable),self.assertRaisesRegex(EnquiryError,'existing Playwright'):
            run_checks(self.site)
        self.assertEqual(len(self.projects.bundle(1)['history']),1)

    def test_optimized_python_cannot_disable_checks_and_report_pass(self):
        command='from tools.price_marketing_website_qa import module; module("website_qa").run_checks("never-opened")'
        result=subprocess.run([sys.executable,'-O','-c',command],cwd=ROOT,capture_output=True,text=True,timeout=15)
        self.assertNotEqual(result.returncode,0);self.assertIn('Optimized -O/-OO',result.stderr)
        self.assertEqual(len(self.projects.bundle(1)['history']),1)

    def test_browser_launch_failure_closes_owned_workers_without_saved_pass(self):
        from engine.price_marketing_website_qa import run_checks
        before=set(threading.enumerate())
        with patch('playwright.sync_api.sync_playwright') as factory:
            factory.return_value.__enter__.return_value.chromium.launch.side_effect=RuntimeError('SIMULATED browser startup failure')
            with self.assertRaisesRegex(EnquiryError,'existing browser could not start'):run_checks(self.site)
        self.assertFalse([t for t in threading.enumerate() if t not in before and t.is_alive()])
        self.assertEqual(len(self.projects.bundle(1)['history']),1)

    def test_restart_preserves_report_and_exact_replay_does_not_run_again(self):
        values=self.values();first=attach(self.projects,1,**values)['record'];reopened=self.reopen()
        second=attach(reopened,1,**{**values,'_runner':Mock(side_effect=AssertionError('No redispatch'))})
        self.assertTrue(second['duplicate']);self.assertEqual(second['record']['id'],first['id'])
        self.assertEqual(second['record']['website_qa']['report'],first['website_qa']['report'])
        self.assertEqual(len(reopened.bundle(1)['history']),2);self.assertEqual(self.runner.call_count,1)

    def test_reused_run_key_with_different_request_is_conflict(self):
        values=self.values();attach(self.projects,1,**values)
        with self.assertRaises(EnquiryConflict):attach(self.projects,1,**{**values,'owner':'Different fixture owner'})
        self.assertEqual(self.runner.call_count,1);self.assertEqual(len(self.projects.bundle(1)['history']),2)

    def test_wrong_project_hash_id_manifest_pages_and_deliverable_hold_before_runner(self):
        changes=[{'project_revision_id':999},{'project_sha256':'0'*64},{'manifest_sha256':'0'*64},
                 {'pages':['index.html']},{'deliverable_index':2}]
        for value in changes:
            with self.subTest(value=value),self.assertRaises((EnquiryConflict,EnquiryError)):
                self.attach(**value)
        self.runner.assert_not_called();self.assertEqual(len(self.projects.bundle(1)['history']),1)

    def test_invalid_identifiers_page_shapes_and_ownership_never_dispatch(self):
        changes=[{'project_revision_id':True},{'deliverable_index':True},{'deliverable_index':0},
                 {'owner':''},{'run_key':'not-a-uuid'},{'project_sha256':None},{'manifest_sha256':True},
                 {'pages':None},{'pages':[]},{'pages':['index.html','index.html']},{'pages':[{}]}]
        for value in changes:
            with self.subTest(value=value),self.assertRaises((EnquiryConflict,EnquiryError)):
                self.attach(**value)
        self.runner.assert_not_called()

    def test_missing_project_or_ai_only_scope_cannot_attach_website_evidence(self):
        path=self.root/'empty-project.sqlite3';_source,_opps,_disc,_ready,projects,_values=setup_project(path)
        with self.assertRaises(EnquiryConflict):attach(projects,1,**self.values())
        self.change_scope('AI_WORKFLOW')
        with self.assertRaises(EnquiryError):self.attach()
        self.runner.assert_not_called()

    def test_combined_project_does_not_auto_pass_ai_or_prose_scope_cases(self):
        self.change_scope('WEBSITE_AND_AI');record=self.attach()['record']
        untouched=[row for row in record['plan']['checks'] if row['case_id'] not in CASES]
        self.assertTrue(any(row['case_id'].startswith('ai-') for row in untouched))
        self.assertTrue(all(row['result']=='NOT_RUN' and row['evidence_mode']=='UNTESTED' for row in untouched))
        self.assertFalse(record['client_acceptance_verified'])

    def test_stale_parent_and_missing_artifact_hold_before_dispatch(self):
        values=self.values();self.source.review(1,expected_version=2,disposition='CLOSED',owner='Fixture owner',note='Fictional withdrawal.')
        with self.assertRaises(EnquiryConflict):attach(self.projects,1,**values)
        self.runner.assert_not_called()

    def test_tampered_or_aliased_artifact_is_held_before_dispatch(self):
        values=self.values();path=self.site/'public/app.js';saved=path.read_bytes();path.write_bytes(saved+b'\nchanged')
        with self.assertRaises(EnquiryError):attach(self.projects,1,**values)
        path.write_bytes(saved);alias=self.root/'site-alias';alias.symlink_to(self.site,target_is_directory=True)
        with self.assertRaises(EnquiryError):attach(self.projects,1,**{**values,'site':alias})
        self.runner.assert_not_called()

    def test_failed_or_blocked_checks_persist_and_remain_pending(self):
        checks=simulated_checks();checks[1].update(result='FAIL_REPORTED',actual_result='SIMULATED overflow fixture.')
        checks[3].update(result='BLOCKED',actual_result='SIMULATED destination outage fixture.')
        record=self.attach(_runner=lambda _site:checks)['record']
        self.assertEqual(record['website_qa']['report']['checks'],checks)
        self.assertIn('website-mobile',record['pending_checks']);self.assertIn('website-enquiry',record['pending_checks'])
        self.assertFalse(record['client_acceptance_verified'])

    def test_incomplete_or_unsupported_runner_outputs_do_not_save(self):
        valid=simulated_checks();variants=[valid[:-1],tuple(valid),list(reversed(valid)),[dict(valid[0],unexpected=True),*valid[1:]],
                                           [dict(valid[0],result='VERIFIED_LIVE'),*valid[1:]]]
        for checks in variants:
            with self.subTest(checks=checks),self.assertRaises(EnquiryError):self.attach(_runner=lambda _site:checks)
        self.assertEqual(len(self.projects.bundle(1)['history']),1)

    def test_runner_exception_never_records_a_pass_or_partial_revision(self):
        with self.assertRaises(RuntimeError):self.attach(_runner=Mock(side_effect=RuntimeError('SIMULATED browser startup outage')))
        self.assertEqual(len(self.projects.bundle(1)['history']),1);self.assertIsNone(self.projects.bundle(1)['latest_website_qa'])

    def test_artifact_replaced_during_run_holds_save(self):
        def replace(_site):
            shutil.rmtree(self.site);self.config_value['business']['tagline']='A different fictional version.'
            self.config.write_text(json.dumps(self.config_value));build_site(self.config,self.site)
            return simulated_checks()
        with self.assertRaises(EnquiryConflict):self.attach(_runner=replace)
        self.assertEqual(len(self.projects.bundle(1)['history']),1)

    def test_project_or_source_changed_during_run_holds_save(self):
        def change(_site):
            values=save_values(self.projects);values['plan']['open_items']='SIMULATED concurrent plan change.'
            self.projects.save(1,**values);return simulated_checks()
        with self.assertRaises(EnquiryConflict):self.attach(_runner=change)
        self.assertEqual(len(self.projects.bundle(1)['history']),2);self.assertIsNone(self.projects.bundle(1)['latest_website_qa'])

    def test_later_artifact_integrity_failure_marks_stale_without_mutating_original(self):
        first=self.attach()['record'];original=copy.deepcopy(first['website_qa']['report'])
        path=self.site/'public/app.js';path.write_bytes(path.read_bytes()+b'\nchanged')
        current=self.projects.bundle(1)['latest_website_qa']
        self.assertTrue(current['stale']);self.assertTrue(current['artifact_changed']);self.assertFalse(current['artifact_available'])
        self.assertEqual(current['report'],original);self.assertEqual(self.projects.revision(first['id'])['website_qa']['report'],original)
        latest=self.projects.bundle(1)['latest']
        self.assertEqual(set(latest['stale_local_website_checks']),set(CASES))
        self.assertTrue(set(CASES)<=set(latest['pending_checks']))
        self.assertTrue(all(row['result']=='PASS_REPORTED' for row in latest['plan']['checks'] if row['case_id'] in CASES))

    def test_valid_artifact_replacement_marks_changed_but_available(self):
        first=self.attach()['record'];original=copy.deepcopy(first['website_qa']['report'])
        shutil.rmtree(self.site);self.config_value['business']['tagline']='Another fictional version.'
        self.config.write_text(json.dumps(self.config_value));build_site(self.config,self.site)
        current=self.projects.bundle(1)['latest_website_qa']
        self.assertTrue(current['stale']);self.assertTrue(current['artifact_available']);self.assertTrue(current['artifact_changed'])
        self.assertEqual(current['report'],original)

    def test_later_project_revision_keeps_original_qa_in_history_and_stale(self):
        first=self.attach()['record'];original=copy.deepcopy(first['website_qa']['report'])
        values=save_values(self.projects);values['plan']['open_items']='Review changed planning dependency.'
        latest=self.projects.save(1,**values)['record'];self.assertIsNone(latest['website_qa'])
        self.assertTrue(set(CASES)<=set(latest['pending_checks']))
        history=self.projects.bundle(1)['latest_website_qa'];self.assertTrue(history['stale']);self.assertTrue(history['project_changed'])
        self.assertEqual(history['report'],original);self.assertEqual(self.projects.revision(first['id'])['website_qa']['report'],original)

    def test_later_source_change_marks_report_stale_and_exact_replay_is_read_only(self):
        values=self.values();first=attach(self.projects,1,**values)['record']
        self.source.review(1,expected_version=2,disposition='CLOSED',owner='Fixture owner',note='Fictional withdrawal.')
        replay=attach(self.projects,1,**values)
        self.assertTrue(replay['duplicate']);self.assertTrue(replay['record']['website_qa']['stale'])
        self.assertEqual(replay['record']['website_qa']['report'],first['website_qa']['report']);self.assertEqual(self.runner.call_count,1)

    def test_reads_and_restart_never_dispatch_checks(self):
        first=self.attach()['record'];report=first['website_qa']['report']
        with patch('engine.price_marketing_website_qa.run_checks',side_effect=AssertionError('Read must never run checks')):
            self.assertFalse(inspect_saved(report)['stale']);self.assertFalse(self.reopen().bundle(1)['latest_website_qa']['stale'])
            self.assertEqual(self.projects.revision(first['id'])['website_qa']['report'],report)

    def test_audit_failure_rolls_back_qa_revision_and_report(self):
        before=self.opps.history(1)
        with patch.object(self.opps,'_event',side_effect=RuntimeError('SIMULATED history outage')):
            with self.assertRaises(RuntimeError):self.attach()
        self.assertEqual(len(self.projects.bundle(1)['history']),1);self.assertEqual(self.opps.history(1),before)
        self.assertIsNone(self.projects.bundle(1)['latest_website_qa'])

    def test_ordinary_project_plan_cannot_inject_artifact_or_verified_flags(self):
        for key,value in [('_local_website_qa',{'evidence_mode':'VERIFIED_LIVE'}),('client_acceptance_verified',True)]:
            values=save_values(self.projects);values['plan'][key]=value
            with self.subTest(key=key),self.assertRaises(EnquiryError):self.projects.save(1,**values)
        self.assertEqual(len(self.projects.bundle(1)['history']),1)

    def test_backup_restore_preserves_report_and_case_rows_with_processing_paused(self):
        from engine.price_marketing_review import create_server
        from engine.price_marketing_workspace_recovery import backup_workspace,restore_workspace
        server=create_server(self.path,0);server.server_close()
        first=self.attach()['record'];backup=self.root/'private-backup';restored=self.root/'held.sqlite3'
        backup_workspace(self.path,backup);restore_workspace(backup,restored)
        projects=OnboardingStore(ReadinessStore(DiscoveryStore(OpportunityStore(EnquiryStore(restored)))))
        after=projects.bundle(1)['latest']
        self.assertEqual(after['website_qa']['report'],first['website_qa']['report']);self.assertEqual(after['plan']['checks'],first['plan']['checks'])
        with sqlite3.connect(restored) as db:
            self.assertEqual(db.execute('SELECT paused FROM price_enquiry_processing_control').fetchone()[0],1)
        self.assertFalse(after['can_start_delivery']);self.assertFalse(after['client_acceptance_verified'])

    def test_cli_inspect_reports_binding_without_running_or_saving(self):
        from engine.price_marketing_review import create_server
        server=create_server(self.path,0);server.server_close()
        before=len(self.projects.bundle(1)['history'])
        result=subprocess.run([sys.executable,str(ROOT/'tools/price_marketing_website_qa.py'),'inspect','--db',str(self.path),
             '--opportunity','1','--site',str(self.site),'--deliverable-index','1'],capture_output=True,text=True,timeout=15)
        self.assertEqual(result.returncode,0,result.stderr);data=json.loads(result.stdout)
        self.assertFalse(data['saved']);self.assertFalse(data['tests_run']);self.assertEqual(data['project_sha256'],project_hash(self.parent))
        self.assertEqual(data['artifact'],artifact(self.site)[0]);self.assertEqual(len(self.projects.bundle(1)['history']),before)

    def test_cli_rejects_unrecognized_database_without_initializing_preview_tables(self):
        unknown=self.root/'unrelated.sqlite3'
        with sqlite3.connect(unknown) as db:db.execute('CREATE TABLE unrelated(value TEXT)')
        before=unknown.read_bytes()
        result=subprocess.run([sys.executable,str(ROOT/'tools/price_marketing_website_qa.py'),'inspect','--db',str(unknown),
            '--opportunity','1','--site',str(self.site),'--deliverable-index','1'],capture_output=True,text=True,timeout=15)
        self.assertEqual(result.returncode,2);self.assertFalse(json.loads(result.stderr)['saved']);self.assertEqual(unknown.read_bytes(),before)
        with sqlite3.connect(unknown) as db:self.assertEqual(db.execute("SELECT name FROM sqlite_schema WHERE type='table'").fetchall(),[('unrelated',)])


if __name__=='__main__':unittest.main()
