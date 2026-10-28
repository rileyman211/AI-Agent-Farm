"""A restored held workspace in the real private UI. Fictional records only."""
from __future__ import annotations
import json
from pathlib import Path
import shutil
import sys
import tempfile
import threading
from urllib.parse import urlsplit

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT));sys.path.insert(0,str(ROOT/'tests'))
from playwright.sync_api import sync_playwright,expect
from engine.price_marketing_review import create_server
from engine.price_marketing_enquiries import EnquiryStore,EnquiryConflict
from engine.price_marketing_enquiry_model import EnquiryModelProcessor
from engine.price_marketing_workspace_recovery import backup_workspace,restore_workspace,verify_backup
from test_price_marketing_workspace_recovery import setup_recovery,logical_rows,CONTROL_TABLES,NeverCalledFixture


def run():
    output=ROOT/'review_artifacts/price-marketing-workspace-recovery';output.mkdir(parents=True,exist_ok=True)
    checks={};errors=[];unexpected=[];servers=[];threads=[];ports=set()
    with tempfile.TemporaryDirectory(prefix='price restored browser ') as directory:
        root=Path(directory);source=root/'fictional.sqlite3';restored=root/'restored.sqlite3';backup=root/'private-backup'
        store,processor,support=setup_recovery(source);before=logical_rows(source)
        def start(path):
            instance=create_server(path,0);ports.add(instance.server_port);servers.append(instance)
            worker=threading.Thread(target=instance.serve_forever,kwargs={'poll_interval':.05},daemon=True);worker.start();threads.append(worker);return instance
        original=start(source)
        try:
            snapshot=backup_workspace(source,backup);result=restore_workspace(backup,restored);recovered=start(restored)
            assert snapshot['inventory']==result['preserved_inventory'] and logical_rows(source)==before
            checks['running_source_snapshot_and_new_restore_leave_original_lifecycle_records_unchanged']=True
            with sync_playwright() as p:
                browser=p.chromium.launch(headless=True,executable_path=shutil.which('chromium'))
                try:
                    context=browser.new_context(viewport={'width':1365,'height':1000},reduced_motion='reduce')
                    context.on('page',lambda page:page.on('pageerror',lambda error:errors.append(str(error))))
                    def observe(request):
                        url=urlsplit(request.url)
                        if url.scheme in {'http','https'} and (url.hostname!='127.0.0.1' or url.port not in ports):unexpected.append(request.url)
                    context.on('request',observe);page=context.new_page();page.goto(recovered.session_url)
                    expect(page.locator('#processing-state')).to_have_text('Processing paused')
                    expect(page.locator('#queue-count')).to_contain_text('3 enquiries')
                    page.locator('#queue-list button').filter(has_text='Fictional Readiness Buyer').click()
                    expect(page.locator('#messages-result')).to_contain_text('Saved draft 2')
                    expect(page.locator('#project-summary')).to_contain_text('revision 2')
                    expect(page.locator('#support-review-result')).to_contain_text('Saved review 2')
                    page.locator('#support-cases button').first.click();expect(page.locator('#support-case-result')).to_contain_text('revision 2')
                    checks['restored_ui_retains_enquiry_discovery_drafts_project_and_support_history_with_processing_paused']=True

                    private_base='http://127.0.0.1:'+str(recovered.server_port)
                    response=page.request.get(private_base+'/api/enquiries',headers={'X-Review-Token':original.session_token})
                    assert response.status==401 and original.session_token!=recovered.session_token
                    assert page.request.get(private_base+'/api/enquiries').status==401
                    checks['reopening_restore_uses_a_new_private_session_and_rejects_old_or_missing_token']=True

                    provider=NeverCalledFixture();restored_store=EnquiryStore(restored);restored_processor=EnquiryModelProcessor(restored_store)
                    pending=restored_processor.runs(2);assert pending[0]['status']=='RUNNING'
                    try:restored_processor.process(3,provider)
                    except EnquiryConflict as error:assert 'paused' in str(error)
                    else:raise AssertionError('Restored processing hold was not enforced.')
                    assert provider.calls==0
                    assert restored_processor.processing_control()['paused']
                    assert restored_processor.runs(2)[0]['status']=='RUNNING'
                    checks['in_flight_claim_stays_in_history_and_new_work_is_held_without_provider_dispatch']=True

                    original_enquiry=store.get(1)['enquiry'];replay=restored_store.ingest(original_enquiry)
                    assert replay['duplicate'] and replay['record']['id']==1
                    after=logical_rows(restored)
                    for table in before:
                        if table not in CONTROL_TABLES:assert before[table]==after[table],table
                    assert verify_backup(backup)['database_sha256']==snapshot['database_sha256']
                    checks['duplicate_intake_stays_one_record_and_all_original_histories_remain_exact']=True

                    page.locator('#messages-card').screenshot(path=str(output/'restored-messages.png'))
                    page.locator('#support-card').screenshot(path=str(output/'restored-support.png'))
                    page.set_viewport_size({'width':390,'height':844});page.reload();expect(page.locator('#processing-state')).to_have_text('Processing paused')
                    assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth')
                    page.locator('#support-review-card').screenshot(path=str(output/'restored-mobile.png'))
                    recovered.shutdown();recovered.server_close();threads[-1].join(timeout=3);servers.pop();threads.pop()
                    restarted=start(restored);page.goto(restarted.session_url);expect(page.locator('#processing-state')).to_have_text('Processing paused')
                    page.locator('#queue-list button').filter(has_text='Fictional Readiness Buyer').click()
                    expect(page.locator('#support-review-result')).to_contain_text('Saved review 2')
                    assert not support.bundle(1)['live_support_enabled']
                    checks['mobile_reload_and_restart_preserve_pause_and_do_not_verify_client_or_commercial_gates']=True
                finally:browser.close()
        finally:
            for server in reversed(servers):server.shutdown();server.server_close()
            for worker in threads:worker.join(timeout=3)
    assert not errors,errors
    assert not unexpected,unexpected
    report=dict(scope='LOCAL_RESTORED_WORKSPACE_FICTIONAL_INPUTS',checks=checks,javascript_errors=errors,unexpected_requests=unexpected,real_provider_calls=0,customer_messages_sent=0,payment_or_public_deployment=False,live_client_acceptance=False,owned_test_servers_stopped=True)
    (output/'browser-checks.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report,indent=2));return report


if __name__=='__main__':run()
