"""Real installed-browser artifact QA, persistent project and private UI. Fictional only."""
import copy
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
import shutil
import sys
import subprocess
import tempfile
import threading
from urllib.parse import urlsplit
import uuid

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT));sys.path.insert(0,str(ROOT/'tests'))
from engine.price_marketing_client_site import build_site
from engine.price_marketing_website_qa import artifact,attach,project_hash
from engine.price_marketing_review import create_server
from tools.build_price_marketing_desktop import build_desktop
from test_price_marketing_onboarding import setup_project,save_values
from playwright.sync_api import sync_playwright,expect


def run():
    output=ROOT/'review_artifacts/price-marketing-website-delivery-qa';output.mkdir(parents=True,exist_ok=True)
    checks={};errors=[];unexpected=[];servers=[];threads=[]
    def start(db):
        server=create_server(db,0);servers.append(server)
        worker=threading.Thread(target=server.serve_forever,kwargs={'poll_interval':.05},daemon=True);worker.start();threads.append(worker);return server
    with tempfile.TemporaryDirectory(prefix='price delivery qa browser ') as temporary:
        root=Path(temporary);db=root/'draft.sqlite3'
        source,opps,discovery,ready,projects,ready_values=setup_project(db)
        parent=projects.save(1,**save_values(projects))['record']
        config=json.loads((ROOT/'business_setup/client_website/fictional-config.json').read_text());config['pages']=[]
        config_path=root/'fictional.json';config_path.write_text(json.dumps(config))
        build_site(config_path,root/'site');identity,_=artifact(root/'site')
        args=dict(project_revision_id=parent['id'],project_sha256=project_hash(parent),site=root/'site',manifest_sha256=identity['manifest_sha256'],
            pages=identity['pages'],deliverable_index=1,owner='Local acceptance reviewer',run_key=str(uuid.uuid4()))
        result=attach(projects,1,**args);record=result['record'];report=record['website_qa']['report']
        assert all(c['result']=='PASS_REPORTED' for c in report['checks']),report
        assert record['revision']==2 and 'scope-1' in record['pending_checks']
        assert all(not record[k] for k in ('can_start_delivery','client_acceptance_verified','training_verified','support_agreed','release_authorized'))
        assert len(source.queue())==1 and source.get(1)['model_status']=='NOT_RUN'
        checks['four_actual_local_checks_saved_on_exact_draft_artifact_without_acceptance_or_workspace_test_leads']=True
        original=copy.deepcopy(report)
        assert attach(projects,1,**args)['duplicate'] and len(projects.bundle(1)['history'])==2
        checks['same_explicit_run_key_reads_saved_result_without_retesting_or_duplicate_revision']=True
        private=start(db)
        try:
            with sync_playwright() as p:
                browser=p.chromium.launch(headless=True,executable_path=shutil.which('chromium'))
                try:
                    context=browser.new_context(viewport={'width':1365,'height':1000},reduced_motion='reduce')
                    context.on('page',lambda tab:tab.on('pageerror',lambda error:errors.append(str(error))))
                    context.on('request',lambda request:unexpected.append(request.url) if urlsplit(request.url).scheme in {'http','https'} and urlsplit(request.url).hostname!='127.0.0.1' else None)
                    page=context.new_page();page.goto(private.session_url)
                    expect(page.locator('#project-website-qa-summary')).to_contain_text('4 of 4 local checks reported pass')
                    expect(page.locator('#project-website-qa-summary')).to_contain_text('SIMULATED_FIXTURE')
                    page.locator('#project-website-qa-summary').locator('..').evaluate('(el)=>el.open=true')
                    saved=json.loads(page.locator('#project-website-qa-report').input_value());assert saved['report']==original
                    page.locator('#project-website-qa-summary').locator('..').screenshot(path=str(output/'saved-local-qa.png'))
                    checks['private_project_ui_displays_original_report_exact_hashes_fixture_limits_and_client_holds']=True

                    # Browsers cannot attach a machine report through the ordinary project API.
                    payload=save_values(projects);payload['plan']['_local_website_qa']=original
                    response=page.request.post(f'http://127.0.0.1:{private.server_port}/api/opportunities/1/project',headers={'Origin':f'http://127.0.0.1:{private.server_port}','X-Review-Token':private.session_token},data=payload)
                    assert response.status==400 and len(projects.bundle(1)['history'])==2
                    checks['private_http_cannot_smuggle_artifact_results_through_operator_project_fields']=True

                    # Original evidence survives a current integrity failure; reading starts no new run.
                    css=root/'site/public/styles.css';css.write_bytes(css.read_bytes()+b'\n/* changed fixture */')
                    page.locator('#reload-project').click();expect(page.locator('#project-website-qa-summary')).to_contain_text('STALE')
                    current=json.loads(page.locator('#project-website-qa-report').input_value())
                    assert current['report']==original and not current['artifact_available']
                    assert len(projects.bundle(1)['latest']['stale_local_website_checks'])==4
                    assert len(projects.bundle(1)['history'])==2
                    checks['artifact_change_is_stale_on_reload_and_preserves_original_hashes_without_automatic_run']=True

                    # A separately selected manifest-consistent broken build gives a real failed mobile result.
                    build_site(config_path,root/'broken-site');css=root/'broken-site/public/styles.css';css.write_bytes(css.read_bytes()+b'\nbody{min-width:2000px}\n')
                    manifest_path=root/'broken-site/site-manifest.json';manifest=json.loads(manifest_path.read_text())
                    manifest['files']['styles.css']={'sha256':hashlib.sha256(css.read_bytes()).hexdigest(),'bytes':len(css.read_bytes())}
                    manifest_path.write_text(json.dumps(manifest,ensure_ascii=False,sort_keys=True,indent=2)+'\n')
                    broken,_=artifact(root/'broken-site');latest=projects.bundle(1)['latest']
                    with ThreadPoolExecutor(max_workers=1) as worker:
                        failed=worker.submit(attach,projects,1,project_revision_id=latest['id'],project_sha256=project_hash(latest),site=root/'broken-site',manifest_sha256=broken['manifest_sha256'],pages=broken['pages'],deliverable_index=1,owner='Local acceptance reviewer',run_key=str(uuid.uuid4())).result()['record']
                    mobile=next(c for c in failed['website_qa']['report']['checks'] if c['case_id']=='website-mobile')
                    assert mobile['result']=='FAIL_REPORTED' and 'website-mobile' in failed['pending_checks']
                    page.locator('#reload-project').click();expect(page.locator('#project-website-qa-summary')).to_contain_text('3 of 4')
                    assert projects.revision(record['id'])['website_qa']['report']==original
                    checks['actual_mobile_failure_is_persisted_in_new_revision_without_overwriting_previous_pass_or_client_holds']=True

                    # Ordinary planning changes drop inherited QA rather than silently rebinding it.
                    values=save_values(projects);values['plan']['project_title']='Revised fictional planning'
                    projects.save(1,**values);page.locator('#reload-project').click()
                    expect(page.locator('#project-website-qa-summary')).to_contain_text('STALE')
                    assert projects.bundle(1)['latest']['website_qa'] is None
                    assert len(projects.bundle(1)['latest']['stale_local_website_checks'])==4
                    checks['later_planning_revision_requires_fresh_qa_and_retains_stale_previous_result']=True

                    private.shutdown();private.server_close();threads[-1].join(timeout=3)
                    restarted=start(db);page.goto(restarted.session_url)
                    expect(page.locator('#project-website-qa-summary')).to_contain_text('STALE')
                    assert len(projects.bundle(1)['history'])==4
                    assert restarted.session_token!=private.session_token
                    assert page.request.get(f'http://127.0.0.1:{restarted.server_port}/api/enquiries').status==401
                    page.set_viewport_size({'width':390,'height':844})
                    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
                    page.locator('#project-website-qa-summary').locator('..').evaluate('(el)=>el.open=true')
                    page.locator('#project-website-qa-summary').locator('..').screenshot(path=str(output/'stale-mobile-qa.png'))
                    checks['restart_and_mobile_private_ui_retain_history_with_new_session_and_no_client_start']=True

                    # Extracted CLI uses only its named dependency closure, with existing browser
                    # tooling and packaged timezone. It records one explicit new fixture run.
                    import zipfile
                    packaged=build_desktop(ROOT,root/'package-build')
                    with zipfile.ZipFile(packaged['archive']) as archive:archive.extractall(root/'extracted')
                    package=root/'extracted/package-build';build_site(config_path,root/'packaged-site')
                    bootstrap='''import runpy,sys,zoneinfo
class NoTzdata:
    def find_spec(self,name,*args):
        if name=="tzdata" or name.startswith("tzdata."):raise ModuleNotFoundError(name)
sys.meta_path.insert(0,NoTzdata())
zoneinfo.reset_tzpath([]);zoneinfo.ZoneInfo.clear_cache()
script=sys.argv.pop(1);sys.argv[0]=script
runpy.run_path(script,run_name="__main__")
'''
                    command=[sys.executable,'-I','-c',bootstrap,str(package/'tools/price_marketing_website_qa.py')]
                    common=['--db',str(db),'--opportunity','1','--site',str(root/'packaged-site'),'--deliverable-index','1']
                    inspected=subprocess.run(command+['inspect',*common],cwd=package,capture_output=True,text=True,timeout=15)
                    assert inspected.returncode==0,inspected.stderr;binding=json.loads(inspected.stdout)
                    run_command=command+['run',*common,'--owner','Local packaged QA fixture','--run-key',str(uuid.uuid4()),
                        '--project-revision-id',str(binding['project_revision_id']),'--project-sha256',binding['project_sha256'],
                        '--manifest-sha256',binding['artifact']['manifest_sha256']]
                    for name in binding['artifact']['pages']:run_command+=['--page',name]
                    ran=subprocess.run(run_command,cwd=package,capture_output=True,text=True,timeout=80)
                    assert ran.returncode==0,ran.stderr;packaged_record=json.loads(ran.stdout)['record']
                    assert all(c['result']=='PASS_REPORTED' for c in packaged_record['website_qa']['report']['checks'])
                    assert not packaged_record['client_acceptance_verified'] and len(source.queue())==1
                    repeated=subprocess.run(run_command,cwd=package,capture_output=True,text=True,timeout=15)
                    assert repeated.returncode==0 and json.loads(repeated.stdout)['duplicate']
                    page.locator('#reload-project').click();expect(page.locator('#project-website-qa-summary')).to_contain_text('4 of 4')
                    assert len(projects.bundle(1)['history'])==5
                    checks['clean_extracted_cli_inspects_runs_and_replays_exact_evidence_in_existing_private_project']=True
                finally:browser.close()
        finally:
            for server in reversed(servers):server.shutdown();server.server_close()
            for worker in threads:worker.join(timeout=3)
    assert not errors,errors;assert not unexpected,unexpected
    result=dict(scope='LOCAL_GENERATED_ARTIFACT_DRAFT_PROJECT_QA_FICTIONAL_INPUTS',checks=checks,
        actual_runner_checks={'normal_artifact':4,'deliberate_overflow_artifact':4,'extracted_cli_artifact':4,'expected_failure':'website-mobile FAIL_REPORTED'},
        javascript_errors=errors,unexpected_requests=unexpected,real_model_calls=0,customer_messages_sent=0,public_deployment=False,
        client_acceptance_verified=False,owned_test_servers_stopped=all(not w.is_alive() for w in threads))
    (output/'browser-checks.json').write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(result,indent=2));return result


if __name__=='__main__':run()
