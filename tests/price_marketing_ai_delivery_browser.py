"""Actual private UI/source/extracted CLI acceptance; all AI responses fictional."""
from __future__ import annotations

import copy
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import uuid
import zipfile

ROOT=Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:sys.path.insert(0,str(ROOT))
from engine.price_marketing_review import create_server
from tools.build_price_marketing_desktop import build_desktop
from test_price_marketing_ai_delivery import setup_ai_project,configuration
from test_price_marketing_onboarding import save_values


def main():
    from playwright.sync_api import expect,sync_playwright
    output=ROOT/'review_artifacts/price-marketing-ai-delivery';output.mkdir(parents=True,exist_ok=True)
    checks,errors,unexpected={},[],[];servers=[];workers=[];ports=set()
    with tempfile.TemporaryDirectory(prefix='price scoped ai browser ') as temporary:
        folder=Path(temporary);db=folder/'workspace.sqlite3';config_file=folder/'configuration.json'
        source,opps,discovery,ready,projects,_=setup_ai_project(db,'WEBSITE_AND_AI')
        def start():
            server=create_server(db,0);servers.append(server);ports.add(server.server_port)
            worker=threading.Thread(target=server.serve_forever,kwargs={'poll_interval':.05},daemon=True);workers.append(worker);worker.start();return server
        def cli(command,*,tool=ROOT/'tools/price_marketing_ai_delivery.py',extra=(),ok=0):
            args=[sys.executable,'-I',str(tool),command,'--db',str(db),'--opportunity','1','--deliverable-index','1',*map(str,extra)]
            r=subprocess.run(args,cwd=tool.parent,capture_output=True,text=True,timeout=20)
            assert r.returncode==ok,(r.returncode,r.stderr)
            return json.loads(r.stdout if ok==0 else r.stderr)
        def run_args(binding,key):
            return ['--configuration',config_file,'--project-revision-id',binding['project_revision_id'],'--project-sha256',binding['project_sha256'],
                '--configuration-sha256',binding['configuration_sha256'],'--run-key',key,'--owner','Fictional rehearsal operator']
        try:
            server=start()
            with sync_playwright() as p:
                browser=p.chromium.launch(headless=True,executable_path=shutil.which('chromium') or shutil.which('google-chrome'))
                context=browser.new_context(viewport={'width':1365,'height':1000})
                context.on('page',lambda page:page.on('pageerror',lambda error:errors.append(str(error))))
                context.route('**/*',lambda route:route.continue_() if any(route.request.url.startswith(f'http://127.0.0.1:{port}/') for port in ports) else (unexpected.append(route.request.url),route.abort())[-1])
                page=context.new_page();page.goto(server.session_url)
                panel=page.locator('#project-ai-delivery-summary').locator('..');panel.evaluate('(el)=>el.open=true')
                expect(page.locator('#project-ai-delivery-summary')).to_contain_text('No AI rehearsal saved')
                assert len(projects.bundle(1)['history'])==1 and source.get(1)['model_status']=='NOT_RUN'
                config=configuration(manual_fallback='Pause new work.\nInspect original request and reconcile manually.')
                config_file.write_text(json.dumps(config,ensure_ascii=False))
                binding=cli('inspect',extra=['--configuration',config_file]);assert not binding['tests_run'] and not binding['saved']
                checks['reads_inspect_and_private_panel_run_no_models_fixtures_or_project_writes']=True

                key=str(uuid.uuid4());args=run_args(binding,key);saved=cli('run',extra=args)['record']
                assert saved['revision']==2 and len(saved['ai_delivery']['report']['checks'])==9
                assert all(c['result']=='PASS_REPORTED' for c in saved['ai_delivery']['report']['checks'])
                assert set(saved['pending_checks'])=={'scope-1','website-desktop','website-mobile','website-accessibility','website-enquiry'}
                assert len(source.queue())==1 and source.get(1)['model_status']=='NOT_RUN'
                checks['actual_nine_fixture_exercises_bind_exact_project_configuration_without_business_test_leads_or_scope_website_passes']=True

                page.reload();panel=page.locator('#project-ai-delivery-summary').locator('..');panel.evaluate('(el)=>el.open=true')
                expect(page.locator('#project-ai-delivery-summary')).to_contain_text('9 of 9 fictional exercises reported pass')
                report=json.loads(page.locator('#project-ai-delivery-report').input_value())
                assert report['report']['configuration_sha256']==binding['configuration_sha256']
                assert report['report']['handover']['training_completed'] is False
                assert page.locator('#project-ai-handover li').count()==5
                expect(page.locator('#project-summary')).to_contain_text('DELIVERY BLOCKED')
                panel.screenshot(path=str(output/'saved-ai-rehearsal.png'))
                checks['private_panel_retains_original_hashes_limits_handover_and_unverified_training_client_gates']=True

                replay=cli('run',extra=args);assert replay['duplicate'] and replay['record']['id']==saved['id'] and len(projects.bundle(1)['history'])==2
                config_file.write_text(json.dumps(dict(config,external_actions_enabled=True)))
                cli('run',extra=args,ok=2);assert len(projects.bundle(1)['history'])==2
                assert projects.revision(saved['id'])['ai_delivery']['report']['configuration']==config
                config_file.write_text(json.dumps(config))
                checks['completed_exact_replay_never_reruns_and_changed_unsafe_configuration_cannot_rewrite_saved_evidence']=True

                values=save_values(projects);values['plan']['_local_ai_delivery']=saved['ai_delivery']['report']
                response=context.request.post(f'http://127.0.0.1:{server.server_port}/api/opportunities/1/project',
                    headers={'X-Review-Token':server.session_token,'Origin':f'http://127.0.0.1:{server.server_port}'},data=values)
                assert response.status==400 and len(projects.bundle(1)['history'])==2
                assert context.request.get(f'http://127.0.0.1:{server.server_port}/api/enquiries/1').status==401
                checks['private_auth_and_ordinary_project_api_cannot_inject_machine_report_or_start_delivery']=True

                values=save_values(projects);values['plan']['training_plan']='Fictional revised handover; attendance unverified.'
                changed=projects.save(1,**values)['record'];assert changed['ai_delivery'] is None and len(changed['stale_local_ai_checks'])==9
                assert all(c['result']=='PASS_REPORTED' for c in projects.revision(saved['id'])['ai_delivery']['report']['checks'])
                page.reload();panel=page.locator('#project-ai-delivery-summary').locator('..');panel.evaluate('(el)=>el.open=true')
                expect(page.locator('#project-ai-delivery-summary')).to_contain_text('STALE')
                assert all(case in changed['pending_checks'] for case in changed['stale_local_ai_checks'])
                checks['new_planning_revision_keeps_original_results_but_requires_nine_fresh_ai_checks']=True

                build=build_desktop(ROOT,folder/'package')
                with zipfile.ZipFile(build['archive']) as archive:archive.extractall(folder/'extracted')
                tool=folder/'extracted/package/tools/price_marketing_ai_delivery.py'
                assert (tool.parents[1]/'business_setup/client_operations/connected-ai-delivery.md').is_file()
                packaged_binding=cli('inspect',tool=tool,extra=['--configuration',config_file])
                package_args=run_args(packaged_binding,str(uuid.uuid4()))
                extracted=cli('run',tool=tool,extra=package_args)['record']
                assert extracted['revision']==4 and not extracted['client_acceptance_verified'] and not extracted['training_verified']
                assert all(c['result']=='PASS_REPORTED' for c in extracted['ai_delivery']['report']['checks'])
                assert cli('run',tool=tool,extra=package_args)['duplicate'] and len(source.queue())==1
                checks['clean_extracted_cli_contains_named_dependencies_guide_and_saves_exact_replay_without_real_ai']=True

                server.shutdown();server.server_close();workers[-1].join(3);server=start()
                page.goto(server.session_url);page.set_viewport_size({'width':390,'height':844})
                panel=page.locator('#project-ai-delivery-summary').locator('..');panel.evaluate('(el)=>el.open=true')
                expect(page.locator('#project-ai-delivery-summary')).to_contain_text('9 of 9')
                assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+1')
                panel.screenshot(path=str(output/'mobile-ai-rehearsal.png'))
                source.review(1,expected_version=2,disposition='CLOSED',owner='Fictional owner',note='Fictional scope withdrawn; no external action.')
                page.reload();page.locator('#include-closed').check()
                page.locator('.queue-item').click()
                panel=page.locator('#project-ai-delivery-summary').locator('..');panel.evaluate('(el)=>el.open=true')
                expect(page.locator('#project-ai-delivery-summary')).to_contain_text('STALE')
                assert not projects.bundle(1)['latest']['can_start_delivery']
                checks['restart_mobile_and_source_withdrawal_preserve_history_stale_flags_and_client_holds']=True
                assert not errors and not unexpected,(errors,unexpected)
                checks['no_javascript_errors_unexpected_requests_real_models_sends_payments_or_deployments']=True
                browser.close()
        finally:
            for server,worker in reversed(list(zip(servers,workers))):
                if worker.is_alive():server.shutdown()
                server.server_close();worker.join(3)
    report=dict(scope='LOCAL_SCOPED_AI_REHEARSAL_SOURCE_EXTRACTED_PRIVATE_UI',checks=checks,javascript_errors=errors,
        unexpected_requests=unexpected,real_model_calls=0,customer_messages_sent=0,external_crm_connected=False,
        public_deployment=False,client_acceptance_verified=False,training_completed=False,native_windows_verified=False,owned_servers_stopped=True)
    (output/'browser-report.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report,indent=2))


if __name__=='__main__':main()
