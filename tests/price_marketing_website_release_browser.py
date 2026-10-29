"""Extracted public ZIP, static failure and real local owner handoff. Fictional only."""
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
import re
from pathlib import Path
import shutil
import sys
import tempfile
import threading
from urllib.parse import urlsplit
import zipfile

ROOT=Path(__file__).resolve().parents[1]; sys.path.insert(0,str(ROOT))
from tools.build_price_marketing_website_release import build_release,verify_release,ARCHIVE,PUBLIC_ASSETS
from tools.price_marketing_preview import website,review
from playwright.sync_api import sync_playwright,expect


class StaticHandler(SimpleHTTPRequestHandler):
    def log_message(self,*args): pass


def run():
    output=ROOT/'review_artifacts/price-marketing-website-release'; output.mkdir(parents=True,exist_ok=True)
    checks={}; errors=[]; unexpected=[]; servers=[]; threads=[]; ports=set(); posts=[]
    def start(server):
        servers.append(server); ports.add(server.server_port)
        worker=threading.Thread(target=server.serve_forever,kwargs={'poll_interval':.05},daemon=True)
        worker.start(); threads.append(worker); return server
    with tempfile.TemporaryDirectory(prefix='price public browser ') as temporary:
        root=Path(temporary); candidate=root/'candidate'; build_release(ROOT,candidate)
        extracted=root/'extracted'; extracted.mkdir()
        with zipfile.ZipFile(candidate/ARCHIVE) as archive: archive.extractall(extracted)
        assert {p.name for p in extracted.iterdir()}==set(PUBLIC_ASSETS)
        assert all((extracted/name).read_bytes()==(candidate/'public'/name).read_bytes() for name in PUBLIC_ASSETS)
        assert verify_release(candidate)['verified']
        checks['verified_zip_extracts_exactly_six_unchanged_public_files']=True
        static=start(ThreadingHTTPServer(('127.0.0.1',0),partial(StaticHandler,directory=str(extracted))))
        static_url=f'http://127.0.0.1:{static.server_port}/'
        database=root/'fictional.sqlite3'
        connected=start(website.create_server(database,0,asset_root=extracted)); owner=start(review.create_server(database,0))
        store=review.EnquiryStore(database)
        try:
            with sync_playwright() as p:
                browser=p.chromium.launch(headless=True,executable_path=shutil.which('chromium'))
                try:
                    context=browser.new_context(viewport={'width':1365,'height':1000},reduced_motion='reduce')
                    def observe(request):
                        url=urlsplit(request.url)
                        if url.scheme in {'http','https'} and (url.hostname!='127.0.0.1' or url.port not in ports): unexpected.append(request.url)
                        if url.path=='/api/enquiries' and request.method=='POST': posts.append(request.post_data_json)
                    context.on('request',observe)
                    context.on('page',lambda page:page.on('pageerror',lambda error:errors.append(str(error))))
                    context.on('dialog',lambda dialog:dialog.accept())
                    page=context.new_page(); page.goto(static_url)
                    for name in ('websites.html','ai-workflows.html','privacy.html','index.html'):
                        page.goto(static_url+name); assert page.locator('h1').count()==1
                        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
                    expect(page.locator('#capture-mode')).to_contain_text('Capture unavailable')
                    expect(page.locator('#submit-enquiry')).to_be_disabled()
                    checks['static_pages_load_and_missing_backend_disables_capture']=True

                    for value,interest in (('website','Website build or improvement'),('ai','AI workflow pilot'),('combined','Website + AI workflow')):
                        page.goto(static_url+'index.html?service='+value+'#contact')
                        expect(page.locator('#interest')).to_have_value(interest)
                    def fill():
                        if not page.locator('#interest').input_value():
                            page.locator('#interest').select_option(label='Website build or improvement')
                        page.locator('[name=name]').fill('Fictional Alex Release')
                        page.locator('[name=business]').fill('Fictional Release Business')
                        page.locator('[name=email]').fill('alex@example.com')
                        page.locator('[name=challenge]').fill('Fictional acceptance only: route website enquiries to a named reviewer.')
                    fill(); page.locator('#copy-request').click()
                    expect(page.locator('#request-text')).to_have_value(re.compile('Manual enquiry; not saved by this page\\.'))
                    assert 'Permission to follow up by email about this enquiry: Not selected' in page.locator('#request-text').input_value()
                    assert posts==[] and store.queue()==[]
                    page.locator('#inquiry-form').screenshot(path=str(output/'static-fallback.png'))
                    checks['all_service_deep_links_and_manual_copy_do_not_save_or_send']=True

                    for scenario in ('complete','missing','duplicate'):
                        page.locator('#demo-case').select_option(scenario); page.locator('#run-demo').click()
                    expect(page.locator('.demo-disclosure')).to_contain_text('not a live AI integration')
                    assert posts==[] and store.queue()==[]
                    checks['prewritten_fictional_demo_performs_no_intake_or_inference']=True

                    for target in ('PRIVATE-HANDOFF.md','release-manifest.json','README.md','owner.sqlite3','engine/price_marketing_review.py','../PRIVATE-HANDOFF.md'):
                        assert page.request.get(static_url+target).status==404
                    checks['private_handoff_manifest_source_and_database_absent_from_static_root']=True

                    page.route('**/api/capture-status',lambda route:route.fulfill(status=200,json={'schema':1,'mode':'PRODUCTION','destination':'EXTERNAL_CRM'}))
                    page.reload(); expect(page.locator('#capture-mode')).to_contain_text('Capture unavailable')
                    expect(page.locator('#submit-enquiry')).to_be_disabled(); page.unroute('**/api/capture-status')
                    checks['incompatible_availability_fixture_cannot_claim_capture']=True

                    page.goto(connected.local_url+'websites.html'); page.locator('main [data-service-cta]').first.click()
                    expect(page.locator('#capture-mode')).to_contain_text('Local preview'); fill()
                    assert not page.locator('[name=followup]').is_checked()
                    page.locator('#submit-enquiry').click(); expect(page.locator('#form-status')).to_contain_text('Saved to the local owner-review queue')
                    assert len(store.queue())==1 and store.get(1)['enquiry']['contact_permission'] is False
                    assert store.get(1)['enquiry']['data_kind']=='LOCAL_UNVERIFIED'
                    owner_page=context.new_page(); owner_page.goto(owner.session_url)
                    expect(owner_page.locator('#business-name')).to_have_text('Fictional Release Business')
                    owner_page.locator('#owner').fill('Local acceptance reviewer')
                    owner_page.locator('#disposition').select_option('NEEDS_INFORMATION')
                    owner_page.locator('#note').fill('Fictional opt-out test; no communication authorized or sent.')
                    owner_page.locator('#save').click(); expect(owner_page.locator('#notice')).to_contain_text('Decision saved locally')
                    checks['extracted_website_reaches_real_durable_local_record_optout_and_owner_disposition']=True

                    # First request persists, but its acknowledgement is replaced by an invalid fixture.
                    # The explicit retry must return the existing record, not insert another one.
                    page.locator('#new-enquiry').click(); fill(); page.locator('[name=followup]').check()
                    seen=[]
                    def uncertain(route):
                        seen.append(route.request.post_data_json)
                        if len(seen)==1:
                            response=route.fetch(); assert response.status==201
                            route.fulfill(status=200,json={'saved':True,'receipt':'INVALID_FIXTURE'})
                        else: route.continue_()
                    page.route('**/api/enquiries',uncertain)
                    page.locator('#submit-enquiry').click(); expect(page.locator('#form-status')).to_contain_text('Save not confirmed')
                    assert len(store.queue())==2; expect(page.locator('[name=business]')).to_be_disabled()
                    page.locator('#submit-enquiry').click(); expect(page.locator('#form-status')).to_contain_text('no duplicate was created')
                    assert seen[0]==seen[1] and len(store.queue())==2
                    response=page.request.post(connected.local_url+'api/enquiries',headers={'Origin':connected.local_url.rstrip('/')},data={**seen[0],'business':'Conflicting fictional body'})
                    assert response.status==409 and len(store.queue())==2
                    page.unroute('**/api/enquiries')
                    checks['lost_acknowledgement_retries_exact_body_id_and_conflict_does_not_duplicate']=True

                    page.locator('#new-enquiry').click(); fill(); page.locator('#interest').select_option(label='AI workflow pilot')
                    outages=[]
                    def outage(route):
                        outages.append(route.request.post_data_json); route.fulfill(status=503,json={'error':'SIMULATED_DESTINATION_OUTAGE'})
                    page.route('**/api/enquiries',outage)
                    for attempt in range(3):
                        page.locator('#submit-enquiry').click(); expect(page.locator('#form-status')).to_contain_text('Save not confirmed')
                    expect(page.locator('#submit-enquiry')).to_be_disabled()
                    expect(page.locator('#form-status')).to_contain_text('Retry limit reached')
                    assert len(outages)==3 and outages[0]==outages[1]==outages[2] and len(store.queue())==2
                    assert page.locator('#request-text').input_value().find(outages[0]['event_id'])!=-1
                    checks['simulated_destination_outage_has_bounded_explicit_retry_and_reconciliation_copy']=True

                    owner_page.screenshot(path=str(output/'local-owner-record.png'))
                    mobile=browser.new_context(viewport={'width':390,'height':844},reduced_motion='reduce')
                    mobile.on('request',observe); mobile.on('page',lambda tab:tab.on('pageerror',lambda error:errors.append(str(error))))
                    phone=mobile.new_page()
                    for name in ('index.html','websites.html','ai-workflows.html','privacy.html'):
                        phone.goto(static_url+name); assert phone.evaluate('document.documentElement.scrollWidth <= innerWidth')
                    phone.goto(static_url+'index.html?service=ai#contact'); expect(phone.locator('#submit-enquiry')).to_be_disabled()
                    phone.locator('#inquiry-form').screenshot(path=str(output/'static-mobile.png'))
                    nojs=browser.new_context(java_script_enabled=False); nojs.on('request',observe)
                    plain=nojs.new_page(); plain.goto(static_url)
                    assert 'Please email or call Riley' in plain.locator('noscript').text_content()
                    expect(plain.locator('noscript')).to_be_visible()
                    expect(plain.locator('#submit-enquiry')).to_be_disabled()
                    checks['mobile_pages_and_javascript_disabled_manual_contact_remain_usable']=True

                    connected.shutdown();connected.server_close(); owner.shutdown();owner.server_close()
                    restarted=start(website.create_server(database,0,asset_root=extracted)); private=start(review.create_server(database,0))
                    page.goto(restarted.local_url); expect(page.locator('#capture-mode')).to_contain_text('Local preview')
                    owner_page.goto(private.session_url); expect(owner_page.locator('#queue-count')).to_contain_text('2 enquiries')
                    assert store.get(1)['status']=='NEEDS_INFORMATION' and all(store.get(i)['model_status']=='NOT_RUN' for i in (1,2))
                    assert private.session_token!=owner.session_token
                    checks['restart_preserves_local_records_disposition_and_unprocessed_model_state']=True
                finally: browser.close()
        finally:
            for server in reversed(servers): server.shutdown();server.server_close()
            for worker in threads: worker.join(timeout=3)
    assert not errors,errors; assert not unexpected,unexpected
    result={'scope':'EXTRACTED_PUBLIC_CANDIDATE_LOCAL_BROWSER_FICTIONAL_INPUTS','checks':checks,
            'javascript_errors':errors,'unexpected_requests':unexpected,'real_model_calls':0,'customer_messages_sent':0,
            'public_deployment':False,'external_crm_or_payment_verified':False,'owned_test_servers_stopped':all(not w.is_alive() for w in threads)}
    (output/'browser-checks.json').write_text(json.dumps(result,indent=2)+'\n'); print(json.dumps(result,indent=2));return result


if __name__=='__main__':run()
