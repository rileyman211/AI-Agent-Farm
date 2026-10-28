"""Scoped support browser acceptance. Fictional reports, no external actions."""
from __future__ import annotations
import json
from pathlib import Path
import re
import shutil
import sys
import tempfile
import threading
from urllib.parse import urlsplit

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT));sys.path.insert(0,str(ROOT/'tests'))
from playwright.sync_api import sync_playwright,expect
from engine.price_marketing_review import create_server
from test_price_marketing_support import setup_support,case_sample
from test_price_marketing_onboarding import save_values


def run():
    output=ROOT/'review_artifacts/price-marketing-support';output.mkdir(parents=True,exist_ok=True)
    checks={};errors=[];unexpected=[];ports=set();server=None;worker=None
    with tempfile.TemporaryDirectory(prefix='price support browser ') as directory:
        path=Path(directory)/'fictional.sqlite3';source,opps,discovery,ready,projects,ready_values,support=setup_support(path)
        def start():
            instance=create_server(path,0);ports.add(instance.server_port);thread=threading.Thread(target=instance.serve_forever,kwargs={'poll_interval':.05},daemon=True);thread.start();return instance,thread
        server,worker=start()
        try:
            with sync_playwright() as p:
                browser=p.chromium.launch(headless=True,executable_path=shutil.which('chromium'))
                try:
                    context=browser.new_context(viewport={'width':1365,'height':1000},reduced_motion='reduce')
                    context.on('page',lambda page:page.on('pageerror',lambda error:errors.append(str(error))))
                    def observe(request):
                        url=urlsplit(request.url)
                        if url.scheme in {'http','https'} and (url.hostname!='127.0.0.1' or url.port not in ports):unexpected.append(request.url)
                    context.on('request',observe);page=context.new_page();page.goto(server.session_url)
                    expect(page.locator('#support-card')).to_be_visible();assert support.bundle(1)['cases']==[]
                    page.locator('#support-case-form details summary').click()
                    sample=case_sample();sample['title']='<img src=x onerror="window.untrustedRan=true"> Fictional capture outage'
                    for key,val in sample.items():
                        el=page.locator('#support-case-'+key)
                        if el.evaluate('(el)=>el.tagName')=='SELECT':el.select_option(val)
                        else:el.fill(val)
                    page.locator('#save-support-case').click();expect(page.locator('#support-notice')).to_contain_text('Case revision saved locally')
                    expect(page.locator('#support-case-result')).to_contain_text('Saved case 1 · revision 1')
                    assert not support.bundle(1)['cases'][0]['resolution_verified'] and page.evaluate('window.untrustedRan===undefined')
                    assert page.locator('#support-card img').count()==0
                    checks['scoped_owned_report_saves_literal_text_without_live_sla_or_resolution']=True

                    page.locator('#support-case-uncertain_action').select_option('UNCERTAIN')
                    page.locator('#support-case-uncertain_action_reference').fill('Fixture action receipt needs reconciliation; no retry.')
                    page.locator('#save-support-case').click();expect(page.locator('#support-case-result')).to_contain_text('revision 2')
                    page.locator('#support-case-state').select_option('RESOLUTION_REPORTED')
                    page.locator('#support-case-resolution_summary').fill('A fixture correction is reported.')
                    page.locator('#support-case-verification_reference').fill('Fictional scoped QA only.')
                    page.locator('#save-support-case').click();expect(page.locator('#support-notice')).to_contain_text('Reconcile the uncertain action')
                    assert support.case_history(1)['latest']['revision']==2
                    page.locator('#support-case-uncertain_action').select_option('RECONCILED_REPORTED')
                    page.locator('#support-case-reconciliation_reference').fill('Fixture receipt checked against original; no provider contacted.')
                    page.locator('#save-support-case').click();expect(page.locator('#support-case-result')).to_contain_text('revision 3')
                    assert not support.case_history(1)['latest']['client_confirmation_verified']
                    page.locator('#support-filter').select_option('OPEN');expect(page.locator('#support-count')).to_contain_text('0 shown')
                    page.locator('#support-filter').select_option('ALL')
                    checks['uncertainty_requires_reconciliation_before_reported_resolution_and_queue_filter_is_honest']=True

                    page.locator('#support-case-next_action').fill('Preserve this fictional action while reconciling a lost save receipt.')
                    def lose_receipt(route):route.fetch();route.abort('failed')
                    page.route('**/api/opportunities/1/support-cases',lose_receipt);page.locator('#save-support-case').click()
                    expect(page.locator('#support-notice')).to_contain_text('no automatic retry');expect(page.locator('#save-support-case')).to_be_disabled()
                    assert support.case_history(1)['latest']['revision']==4
                    page.unroute('**/api/opportunities/1/support-cases',lose_receipt);page.locator('#reload-support').click()
                    expect(page.locator('#support-case-next_action')).to_have_value('Preserve this fictional action while reconciling a lost save receipt.')
                    expect(page.locator('#save-support-case')).to_be_disabled();page.locator('#use-saved-support-case').click()
                    expect(page.locator('#support-case-result')).to_contain_text('revision 4');assert len(support.case_history(1)['history'])==4
                    checks['lost_case_receipt_preserves_fields_and_reconciles_one_revision_before_further_save']=True

                    page.locator('#support-card > details summary').click();page.locator('#support-case-snapshots').select_option('1');page.locator('#view-support-case-snapshot').click()
                    expect(page.locator('#support-case-snapshot-text')).to_have_value(re.compile('"revision": 1'))
                    historic=json.loads(page.locator('#support-case-snapshot-text').input_value());assert historic['case']['uncertain_action']=='NONE_REPORTED'
                    assert historic['project_scope']['deliverables']==['One agreed page.']
                    expect(page.locator('#support-case-uncertain_action')).to_have_value('RECONCILED_REPORTED')
                    checks['historical_report_retains_original_project_scope_without_replacing_editing_fields']=True

                    revised=save_values(projects);revised['plan']['support_plan']='Changed proposed fixture support plan; not an SLA.';projects.save(1,**revised)
                    page.locator('#reload-support').click();page.locator('#use-saved-support-case').click()
                    expect(page.locator('#support-case-result')).to_contain_text('STALE PROJECT');expect(page.locator('#save-support-case')).to_be_disabled()
                    page.locator('#support-case-state').select_option('ON_HOLD');page.locator('#save-support-case').click()
                    expect(page.locator('#support-case-result')).to_contain_text('revision 5')
                    page.locator('#rebind-support-case').click();page.locator('#support-case-state').select_option('OPEN');page.locator('#save-support-case').click()
                    expect(page.locator('#support-case-result')).to_contain_text('revision 6');assert not support.case_history(1)['latest']['project_stale']
                    checks['new_project_holds_old_scope_and_requires_explicit_rebinding_for_progress']=True

                    page.set_viewport_size({'width':390,'height':844});page.locator('#support-card').scroll_into_view_if_needed()
                    assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth');page.locator('#support-card').screenshot(path=str(output/'incident-mobile.png'))
                    page.set_viewport_size({'width':1365,'height':1000});page.locator('#support-card').screenshot(path=str(output/'incident-desktop.png'))
                    server.shutdown();server.server_close();worker.join(timeout=3);server,worker=start();page.goto(server.session_url)
                    page.locator('#support-cases button').first.click();expect(page.locator('#support-case-result')).to_contain_text('revision 6')
                    assert len(support.case_history(1)['history'])==6
                    checks['mobile_and_restart_preserve_all_case_revisions_with_new_private_session']=True

                    source.review(1,expected_version=2,disposition='CLOSED',owner='Riley',note='Fixture source closed; no client action.')
                    page.locator('#reload-support').click();page.locator('#use-saved-support-case').click()
                    expect(page.locator('#support-summary')).to_contain_text('STALE');expect(page.locator('#save-support-case')).to_be_disabled()
                    page.locator('#support-case-state').select_option('ON_HOLD');page.locator('#save-support-case').click()
                    expect(page.locator('#support-case-result')).to_contain_text('revision 7');assert not support.case_history(1)['latest']['can_control_system']
                    checks['closed_source_allows_only_recording_hold_and_never_controls_a_client_system']=True
                finally:browser.close()
        finally:
            if server:server.shutdown();server.server_close()
            if worker:worker.join(timeout=3)
    assert not errors,errors
    assert not unexpected,unexpected
    report=dict(scope='LOCAL_SUPPORT_INCIDENTS_FICTIONAL_INPUTS',checks=checks,javascript_errors=errors,unexpected_requests=unexpected,external_actions=0,real_model_calls=0,live_support_verified=False)
    (output/'incident-browser-checks.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report,indent=2));return report


if __name__=='__main__':run()
