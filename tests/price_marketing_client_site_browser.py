"""Generated fictional client site through durable owner review; no live release."""
from __future__ import annotations
import http.client
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re
import shutil
import sys
import tempfile
import threading

ROOT=Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:sys.path.insert(0,str(ROOT))
from engine.price_marketing_client_site import build_site,create_client_server
from engine.price_marketing_enquiries import EnquiryStore
from engine.price_marketing_review import create_server as review_server


def main():
    from playwright.sync_api import expect,sync_playwright
    artifacts=ROOT/'review_artifacts/price-marketing-client-site';artifacts.mkdir(parents=True,exist_ok=True)
    checks,errors,unexpected={ },[],[];servers=[];workers=[]
    with tempfile.TemporaryDirectory(prefix='fictional client browser ') as folder:
        site=Path(folder)/'generated';db=Path(folder)/'private'/'enquiries.sqlite3'
        result=build_site(ROOT/'business_setup/client_website/fictional-config.json',site)
        def start():
            public=create_client_server(site,db,0);owner=review_server(db,0)
            for server in (public,owner):
                worker=threading.Thread(target=server.serve_forever,kwargs={'poll_interval':.02},daemon=True);worker.start();servers.append(server);workers.append(worker)
            return public,owner
        def stop():
            for server in servers:server.shutdown();server.server_close()
            for worker in workers:worker.join(timeout=5)
            servers.clear();workers.clear()
        public,owner=start();ports={public.server_port,owner.server_port}
        def fill(page,business):
            page.locator('[name=name]').fill('Alex Fictional');page.locator('[name=business]').fill(business)
            page.locator('[name=email]').fill('alex@example.com');page.locator('[name=challenge]').fill('Fictional project planning request for local acceptance testing.')
        try:
            with sync_playwright() as playwright:
                browser=playwright.chromium.launch(headless=True,executable_path=shutil.which('chromium') or shutil.which('google-chrome'))
                try:
                    context=browser.new_context(viewport={'width':1365,'height':1000},reduced_motion='reduce')
                    def observe(page):page.on('pageerror',lambda error:errors.append(str(error)))
                    context.on('page',observe)
                    def request(req):
                        from urllib.parse import urlsplit
                        url=urlsplit(req.url)
                        if url.scheme in {'http','https'} and (url.hostname!='127.0.0.1' or url.port not in ports):unexpected.append(req.url)
                    context.on('request',request)
                    page=context.new_page();page.goto(public.local_url)
                    expect(page.locator('#capture-mode')).to_contain_text('Local preview')
                    expect(page.locator('.brand')).to_contain_text('Fieldwork Studio')
                    expect(page.locator('.sample-banner')).to_contain_text('Fictional')
                    assert page.locator('[name=interest] option').all_text_contents()==['Project planning','Content organisation']
                    page.locator('nav a[href="services.html"]').click();expect(page.locator('h1')).to_contain_text('starting point')
                    page.locator('nav a[href="about.html"]').click();expect(page.locator('h1')).to_have_text('Fieldwork Studio')
                    page.locator('nav a[href="index.html"]').click();expect(page.locator('#capture-mode')).to_contain_text('Local preview')
                    page.screenshot(path=str(artifacts/'desktop.png'),full_page=True)
                    checks['generated_service_scope_navigation_content_and_local_capture_work']=True

                    fill(page,'Fictional <img src=x onerror=alert(1)> Buyer');page.locator('[name=interest]').select_option('Content organisation')
                    assert not page.locator('[name=followup]').is_checked();page.locator('[name=followup]').check()
                    def lose_receipt(route):route.fetch();route.abort('failed')
                    page.route('**/api/enquiries',lose_receipt);page.locator('#submit-enquiry').click()
                    expect(page.locator('#form-status')).to_contain_text('could not be confirmed')
                    expect(page.locator('[name=business]')).to_be_disabled()
                    assert len(EnquiryStore(db).queue())==1
                    page.unroute('**/api/enquiries',lose_receipt);page.locator('#submit-enquiry').click()
                    expect(page.locator('#form-status')).to_contain_text('Saved to the local owner-review queue')
                    assert len(EnquiryStore(db).queue())==1 and len(EnquiryStore(db).history(1))==1
                    checks['lost_receipt_replays_same_event_once_with_locked_original_fields']=True

                    review=context.new_page();review.goto(owner.session_url)
                    expect(review.locator('#business-name')).to_have_text('Fictional <img src=x onerror=alert(1)> Buyer')
                    expect(review.locator('#original-message')).to_contain_text(result['config_sha256'])
                    expect(review.locator('#original-message')).to_contain_text('Content organisation')
                    assert review.locator('#business-name img').count()==0
                    review.locator('#disposition').select_option('READY_FOR_DISCOVERY');review.locator('#note').fill('Fictional client-site review only. No buyer contact or sale.')
                    review.locator('#save').click();expect(review.locator('#notice')).to_contain_text('Decision saved locally')
                    review.screenshot(path=str(artifacts/'private-owner.png'))
                    checks['private_queue_preserves_exact_site_scope_and_safe_literal_text']=True

                    page.locator('#new-enquiry').click();fill(page,'Fictional Optout Buyer');page.locator('#submit-enquiry').click()
                    expect(page.locator('#form-status')).to_contain_text('Saved to the local owner-review queue')
                    assert EnquiryStore(db).get(2)['route']=='CONTACT_PERMISSION_REQUIRED'
                    checks['optional_permission_remains_unchecked_and_durable_optout_is_held']=True

                    page.locator('#new-enquiry').click();fill(page,'Fictional Outage Buyer')
                    def outage(route):route.abort('failed')
                    page.route('**/api/enquiries',outage)
                    for attempt in range(1,4):
                        page.locator('#submit-enquiry').click();expect(page.locator('#retry-note')).to_contain_text('attempts: '+str(attempt)+' of 3')
                    expect(page.locator('#submit-enquiry')).to_be_disabled();page.locator('#copy-request').click()
                    expect(page.locator('#request-text')).to_have_value(re.compile('Submission reference:.*',re.S))
                    assert len(EnquiryStore(db).queue())==2
                    page.unroute('**/api/enquiries',outage)
                    checks['three_explicit_outage_attempts_stop_and_offer_reference_for_manual_reconciliation']=True

                    stop();public,owner=start();ports.update({public.server_port,owner.server_port});review.goto(owner.session_url)
                    review.get_by_role('button',name=re.compile('Fictional <img')).click()
                    expect(review.locator('#disposition')).to_have_value('READY_FOR_DISCOVERY')
                    expect(review.locator('#previous-note')).to_contain_text('Fictional client-site review only')
                    checks['restart_retains_source_scope_consent_and_owner_disposition']=True

                    phone_context=browser.new_context(viewport={'width':390,'height':844},reduced_motion='reduce');phone_context.on('page',observe);phone_context.on('request',request)
                    phone=phone_context.new_page();phone.goto(public.local_url)
                    expect(phone.locator('#capture-mode')).to_contain_text('Local preview');assert phone.evaluate('document.documentElement.scrollWidth <= innerWidth')
                    phone.screenshot(path=str(artifacts/'mobile.png'),full_page=True)
                    checks['mobile_generated_site_has_usable_labels_and_no_horizontal_overflow']=True

                    class StaticHandler(SimpleHTTPRequestHandler):
                        def __init__(self,*args,**kwargs):super().__init__(*args,directory=str(site/'public'),**kwargs)
                        def log_message(self,*args):pass
                    static_server=ThreadingHTTPServer(('127.0.0.1',0),StaticHandler)
                    static_worker=threading.Thread(target=static_server.serve_forever,kwargs={'poll_interval':.02},daemon=True)
                    static_worker.start();servers.append(static_server);workers.append(static_worker);ports.add(static_server.server_port)
                    static=context.new_page();static.goto('http://127.0.0.1:'+str(static_server.server_port)+'/')
                    expect(static.locator('#capture-mode')).to_contain_text('Capture unavailable')
                    expect(static.locator('#submit-enquiry')).to_be_disabled();fill(static,'Fictional Manual Copy')
                    static.locator('#copy-request').click();expect(static.locator('#request-text')).to_have_value(re.compile('Manual enquiry; not saved',re.S))
                    checks['static_only_http_preview_does_not_claim_capture_and_provides_manual_copy']=True
                    assert not errors and not unexpected
                    assert all(row['model_status']=='NOT_RUN' and not row['can_send'] for row in EnquiryStore(db).queue())
                    checks['no_javascript_errors_remote_requests_inference_or_customer_actions']=True
                finally:browser.close()
        finally:stop()
    report={'scope':'GENERATED_FICTIONAL_CLIENT_SITE_LOCAL_ACCEPTANCE','checks':checks,'javascript_errors':errors,'unexpected_requests':unexpected,
        'real_model_calls':0,'customer_messages_sent':0,'public_deployment':False,'payment_or_client_acceptance_verified':False,'owned_servers_stopped':True,
        'verification_limit':'Browser policy blocks file URLs. Static-only fallback was verified over a local HTTP static server; native file opening and Windows acceptance remain unverified.'}
    (artifacts/'browser-checks.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report));return 0


if __name__=='__main__':raise SystemExit(main())
