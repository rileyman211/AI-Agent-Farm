"""Owned finite browser checks of technical support handover; fictional data only."""
from __future__ import annotations
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
from urllib.parse import urlsplit

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT));sys.path.insert(0,str(ROOT/'tests'))
from playwright.sync_api import sync_playwright, expect
from engine.price_marketing_review import create_server
from test_price_marketing_support_handoff import setup_handoff
from test_price_marketing_support import case_sample,review_sample,case_values
from tools.build_price_marketing_desktop import build_desktop


def run():
    output=ROOT/'review_artifacts/price-marketing-support-handoff';output.mkdir(parents=True,exist_ok=True)
    checks,errors,unexpected,ports={},[],[],set();server=worker=None
    with tempfile.TemporaryDirectory(prefix='price support handover browser ') as temporary:
        root=Path(temporary);path,site,source,opps,projects,support=setup_handoff(root)
        def start():
            instance=create_server(path,0);ports.add(instance.server_port)
            thread=threading.Thread(target=instance.serve_forever,kwargs={'poll_interval':.05},daemon=True);thread.start()
            return instance,thread
        def save_review(page,reset=False):
            if reset:page.locator('#reset-support-review').click()
            value=review_sample()
            for key in ('period_start','period_end'):page.locator('#support-review-'+key).fill(value[key])
            page.locator('#save-support-review').click()
            expect(page.locator('#support-review-notice')).to_contain_text('Internal review saved locally')
        server,worker=start()
        try:
            with sync_playwright() as playwright:
                browser=playwright.chromium.launch(headless=True,executable_path=shutil.which('chromium') or shutil.which('google-chrome'))
                try:
                    context=browser.new_context(viewport={'width':1365,'height':1000},reduced_motion='reduce')
                    context.on('page',lambda page:page.on('pageerror',lambda error:errors.append(str(error))))
                    def observe(request):
                        url=urlsplit(request.url)
                        if url.scheme in {'http','https'} and (url.hostname!='127.0.0.1' or url.port not in ports):unexpected.append(request.url)
                    context.on('request',observe);page=context.new_page();page.goto(server.session_url)
                    expect(page.locator('#support-handoff')).to_contain_text('Website QA: RECORDED LOCAL PASS')
                    expect(page.locator('#support-handoff')).to_contain_text('AI rehearsal: NOT RECORDED')
                    expect(page.locator('#support-handoff')).to_contain_text('scope-1')
                    expect(page.locator('#support-handoff')).to_contain_text('scripted fixtures')
                    assert support.bundle(1)['cases']==[] and support.bundle(1)['latest_review'] is None
                    checks['read_only_current_handover_shows_fixture_limits_pending_scope_and_no_live_acceptance']=True

                    sample=case_sample()
                    for key in ('title','affected_system','impact','owner','next_action','manual_fallback','report_reference'):
                        page.locator('#support-case-'+key).fill(sample[key])
                    page.locator('#save-support-case').click();expect(page.locator('#support-notice')).to_contain_text('Case revision saved locally')
                    original=support.bundle(1)['cases'][0]
                    save_review(page);old_review=support.bundle(1)['latest_review']
                    assert original['delivery_handoff']['website']['state']=='RECORDED_LOCAL_PASS'
                    assert old_review['review']['metrics']==[] and not old_review['measured_outcomes_verified']
                    checks['case_and_unknown_outcome_review_save_original_exact_handover_without_copying_qa_to_metrics']=True

                    artifact=site/'public/index.html';artifact.write_bytes(artifact.read_bytes()+b'\n<!-- fixture artifact change -->')
                    page.reload();expect(page.locator('#support-handoff')).to_contain_text('ON HOLD')
                    page.locator('#support-cases button').first.click()
                    expect(page.locator('#support-handoff')).to_contain_text('STALE OR UNAVAILABLE')
                    expect(page.locator('#support-case-result')).to_contain_text('STALE PROJECT')
                    expect(page.locator('#save-support-case')).to_be_disabled();expect(page.locator('#save-support-review')).to_be_disabled()
                    assert not support.bundle(1)['basis']['stale'] and support.bundle(1)['basis']['technical_hold']
                    assert support.bundle(1)['cases'][0]['delivery_handoff']==original['delivery_handoff']
                    checks['external_artifact_change_holds_progress_and_review_without_editing_project_or_original_evidence']=True

                    page.locator('#support-case-state').select_option('ON_HOLD');page.locator('#save-support-case').click()
                    expect(page.locator('#support-notice')).to_contain_text('Case revision saved locally')
                    held=support.bundle(1)['cases'][0];assert held['revision']==2 and held['project_stale']
                    assert held['delivery_handoff']==original['delivery_handoff']
                    page.locator('#rebind-support-case').click();page.locator('#save-support-case').click()
                    expect(page.locator('#support-case-result')).to_contain_text('revision 3')
                    current=support.bundle(1)['cases'][0]
                    assert not current['project_stale'] and current['delivery_handoff']['technical_hold']
                    assert current['case']['state']=='ON_HOLD'
                    checks['on_hold_manual_path_preserves_old_snapshot_until_explicit_current_binding']=True

                    save_review(page,True);current=support.bundle(1)['latest_review']
                    assert current['delivery_handoff']['website']['state']=='STALE_OR_UNAVAILABLE'
                    assert current['review']['metrics']==[] and not current['measured_outcomes_verified']
                    assert support.review_revision(old_review['id'])['delivery_handoff']==old_review['delivery_handoff']
                    checks['explicit_current_review_records_known_technical_hold_and_leaves_business_outcomes_unmeasured']=True

                    def lose_receipt(route):route.fetch();route.abort('failed')
                    page.route('**/api/opportunities/1/support-reviews',lose_receipt);page.locator('#save-support-review').click()
                    expect(page.locator('#support-review-notice')).to_contain_text('no automatic retry')
                    expect(page.locator('#save-support-review')).to_be_disabled()
                    assert len(support.bundle(1)['review_history'])==3
                    page.unroute('**/api/opportunities/1/support-reviews',lose_receipt);page.locator('#reload-support').click()
                    expect(page.locator('#support-review-result')).to_contain_text('Saved review 3')
                    checks['lost_review_receipt_reconciles_one_saved_handover_without_retry_or_field_loss']=True

                    base=f'http://127.0.0.1:{server.server_port}';headers={'X-Review-Token':server.session_token,'Origin':base}
                    assert context.request.get(base+'/api/support-cases/1').status==401
                    injection=case_values(support,case=case_sample(state='ON_HOLD'))
                    injection['case']['_delivery_handoff']={'release_authorized':True}
                    assert context.request.post(base+'/api/opportunities/1/support-cases',data=injection,headers=headers).status==400
                    assert support.bundle(1)['case_count']==1
                    checks['private_auth_and_reserved_snapshot_injection_controls_remain_enforced']=True

                    package=root/'package';build_desktop(ROOT,package)
                    code='import sys,json;sys.path.insert(0,sys.argv[1]);from engine.price_marketing_review import create_server;s=create_server(sys.argv[2],0);s.server_close();from engine.price_marketing_support import SupportStore;from engine.price_marketing_onboarding import OnboardingStore;from engine.price_marketing_readiness import ReadinessStore;from engine.price_marketing_discovery import DiscoveryStore;from engine.price_marketing_opportunities import OpportunityStore;from engine.price_marketing_enquiries import EnquiryStore;print(json.dumps(SupportStore(OnboardingStore(ReadinessStore(DiscoveryStore(OpportunityStore(EnquiryStore(sys.argv[2])))))).bundle(1)))'
                    result=subprocess.run([sys.executable,'-I','-c',code,str(package),str(path)],cwd=root,capture_output=True,text=True,check=True)
                    extracted=json.loads(result.stdout)
                    assert extracted['latest_review']['delivery_handoff']==support.bundle(1)['latest_review']['delivery_handoff']
                    assert extracted['basis']['technical_hold'] and extracted['case_count']==1
                    assert 'support-handoff' in (package/'frontend/price-marketing-review/index.html').read_text()
                    checks['clean_extracted_package_reads_same_handover_history_and_current_hold_without_actions']=True

                    page.locator('#support-handoff').screenshot(path=str(output/'desktop.png'))
                    page.set_viewport_size({'width':390,'height':844});page.locator('#support-handoff').scroll_into_view_if_needed()
                    assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
                    assert page.locator('#support-handoff').evaluate("panel=>Array.from(panel.querySelectorAll('small')).every(el=>{const range=document.createRange();range.selectNodeContents(el);return Array.from(range.getClientRects()).every(rect=>rect.right<=panel.getBoundingClientRect().right);})")
                    page.locator('#support-handoff').screenshot(path=str(output/'mobile.png'))
                    token=server.session_token;server.shutdown();server.server_close();worker.join(timeout=3);server,worker=start()
                    page.goto(server.session_url);expect(page.locator('#support-handoff')).to_contain_text('ON HOLD')
                    assert support.bundle(1)['cases'][0]['revision']==3 and len(support.bundle(1)['review_history'])==3
                    assert context.request.get(f'http://127.0.0.1:{server.server_port}/api/enquiries/1',headers={'X-Review-Token':token}).status==401
                    assert not opps.get(1)['sale_verified'] and source.get(1)['model_status']=='NOT_RUN'
                    checks['mobile_restart_retains_original_and_current_snapshots_with_new_private_session_and_no_commercial_change']=True
                finally:browser.close()
        finally:
            if server:server.shutdown();server.server_close()
            if worker:worker.join(timeout=3)
    assert not errors,errors
    assert not unexpected,unexpected
    report=dict(scope='LOCAL_PROJECT_SUPPORT_HANDOFF_FICTIONAL_INPUTS',checks=checks,javascript_errors=errors,
        unexpected_requests=unexpected,qa_outcomes='INJECTED_SIMULATED_FIXTURES_NOT_FRESH_WEBSITE_QA',
        real_model_calls=0,customer_messages_sent=0,external_actions=0,client_acceptance=False,measured_outcomes=False,
        public_deployment=False,payments=0,native_windows_acceptance=False,owned_servers_stopped=True)
    (output/'browser-checks.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report,indent=2));return report


if __name__=='__main__':run()
