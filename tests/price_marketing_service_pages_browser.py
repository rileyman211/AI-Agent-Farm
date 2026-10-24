"""Local service-page -> durable enquiry -> owner disposition acceptance.

Fictional inputs only. Uses installed Playwright/Chromium; installs nothing.
"""
from __future__ import annotations

import json
import shutil
import sys
import tempfile
import threading
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine.price_marketing_enquiries import EnquiryStore
from engine.price_marketing_enquiry_model import EnquiryModelProcessor
from engine.price_marketing_review import create_server as review_server
from engine.price_marketing_website import create_server


def main():
    from playwright.sync_api import expect, sync_playwright

    artifacts=ROOT/'review_artifacts/price-marketing-service-pages'
    artifacts.mkdir(parents=True,exist_ok=True)
    checks,errors,external_requests={},[],[]
    with tempfile.TemporaryDirectory(prefix='price service pages ') as temporary:
        path=Path(temporary)/'fictional.sqlite3'
        website=create_server(path,0); owner=review_server(path,0)
        servers=[website,owner]; workers=[]
        for server in servers:
            thread=threading.Thread(target=server.serve_forever,kwargs={'poll_interval':0.05},daemon=True)
            thread.start();workers.append(thread)
        store=EnquiryStore(path)
        try:
            with sync_playwright() as playwright:
                executable=shutil.which('chromium') or shutil.which('google-chrome')
                browser=playwright.chromium.launch(headless=True,**({'executable_path':executable} if executable else {}))
                try:
                    context=browser.new_context(viewport={'width':1365,'height':1000},reduced_motion='reduce')
                    context.on('page',lambda page:page.on('pageerror',lambda error:errors.append(str(error))))
                    context.on('request',lambda request:external_requests.append(request.url) if urlsplit(request.url).scheme in {'http','https'} and urlsplit(request.url).hostname not in {'127.0.0.1','localhost'} else None)
                    page=context.new_page();page.goto(website.local_url)
                    page.locator('.solution-card a').first.click()
                    expect(page).to_have_title('Business websites — Price Marketing Co.')
                    expect(page.locator('h1')).to_contain_text('A website with')
                    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
                    page.screenshot(path=str(artifacts/'website-desktop.png'))
                    checks['homepage_opens_website_scope_page']=True

                    cta=page.locator('main [data-service-cta]').first
                    cta.focus();page.keyboard.press('Enter')
                    expect(page.locator('#interest')).to_have_value('Website build or improvement')
                    expect(page.locator('#capture-mode')).to_contain_text('Local preview')
                    assert not page.locator('[name=followup]').is_checked()
                    assert store.queue()==[]
                    checks['keyboard_cta_prefills_service_without_creating_lead']=True

                    def submit(business):
                        page.locator('[name=name]').fill('Alex Demo')
                        page.locator('[name=business]').fill(business)
                        page.locator('[name=email]').fill('alex@example.com')
                        page.locator('[name=challenge]').fill('Fictional acceptance: connect our website enquiries to a named reviewer.')
                        page.locator('[name=followup]').check()
                        page.locator('#submit-enquiry').click()
                        expect(page.locator('#form-status')).to_contain_text('Saved to the local owner-review queue')

                    submit('Fictional Website Buyer')
                    assert 'Service interest: Website build or improvement' in store.get(1)['enquiry']['message']
                    review=context.new_page();review.goto(owner.session_url)
                    expect(review.locator('#business-name')).to_have_text('Fictional Website Buyer')
                    expect(review.locator('#original-message')).to_contain_text('Website build or improvement')
                    review.locator('#owner').fill('Riley')
                    review.locator('#disposition').select_option('READY_FOR_DISCOVERY')
                    review.locator('#note').fill('Fictional test: discuss pages, reviewer and scope. No appointment, proposal or sale recorded.')
                    review.locator('#save').click()
                    expect(review.locator('#notice')).to_contain_text('Decision saved locally')
                    assert store.get(1)['status']=='READY_FOR_DISCOVERY'
                    checks['website_cta_to_actual_record_and_owner_disposition']=True

                    page.goto(website.local_url+'ai-workflows.html')
                    expect(page).to_have_title('AI workflow pilots — Price Marketing Co.')
                    expect(page.locator('.service-brief')).to_contain_text('not live AI')
                    page.screenshot(path=str(artifacts/'ai-desktop.png'))
                    page.locator('main [data-service-cta]').first.click()
                    expect(page.locator('#interest')).to_have_value('AI workflow pilot')
                    expect(page.locator('#capture-mode')).to_contain_text('Local preview')
                    submit('Fictional AI Pilot Buyer')
                    assert 'Service interest: AI workflow pilot' in store.get(2)['enquiry']['message']
                    assert store.get(2)['status']=='AWAITING_REVIEW'
                    checks['ai_scope_page_to_actual_unprocessed_review_record']=True

                    page.goto(website.local_url+'ai-workflows.html')
                    page.locator('a[href="index.html?service=combined#contact"]').click()
                    expect(page.locator('#interest')).to_have_value('Website + AI workflow')
                    expect(page.locator('#capture-mode')).to_contain_text('Local preview')
                    submit('Fictional Combined Buyer')
                    assert 'Service interest: Website + AI workflow' in store.get(3)['enquiry']['message']
                    assert len(store.queue())==3
                    checks['combined_service_choice_is_saved_in_original_request']=True

                    page.goto(website.local_url+'index.html?service=website#contact');page.reload()
                    expect(page.locator('#interest')).to_have_value('Website build or improvement')
                    expect(page.locator('#capture-mode')).to_contain_text('Local preview')
                    assert len(store.queue())==3
                    checks['deep_link_reload_does_not_submit']=True

                    mobile=browser.new_context(viewport={'width':390,'height':844},reduced_motion='reduce')
                    mobile.on('page',lambda page:page.on('pageerror',lambda error:errors.append(str(error))))
                    phone=mobile.new_page()
                    for name in ('websites.html','ai-workflows.html'):
                        phone.goto(website.local_url+name)
                        assert phone.evaluate('document.documentElement.scrollWidth <= innerWidth')
                        expect(phone.locator('.service-subnav')).to_be_visible()
                        phone.screenshot(path=str(artifacts/(name.removesuffix('.html')+'-mobile.png')))
                    phone.locator('main [data-service-cta]').first.click()
                    expect(phone.locator('#interest')).to_have_value('AI workflow pilot')
                    expect(phone.locator('#capture-mode')).to_contain_text('Local preview')
                    assert phone.evaluate('document.documentElement.scrollWidth <= innerWidth')
                    phone.locator('#inquiry-form').screenshot(path=str(artifacts/'mobile-form.png'))
                    checks['both_mobile_service_layouts_and_contact_handoff']=True
                    assert not errors and not external_requests
                    processor=EnquiryModelProcessor(store)
                    assert all(store.get(index)['model_status']=='NOT_RUN' and processor.runs(index)==[] for index in (1,2,3))
                    checks['no_javascript_errors_external_requests_or_model_runs']=True
                finally:
                    browser.close()
        finally:
            for server in servers:
                server.shutdown();server.server_close()
            for worker in workers:
                worker.join(timeout=5)
    result={'scope':'LOCAL_SERVICE_PAGE_ACCEPTANCE_FICTIONAL_INPUTS','checks':checks,'javascript_errors':errors,
            'external_requests':external_requests,'real_model_calls':0,'customer_messages_sent':0,
            'commercial_evidence':'NONE: a fixture review disposition is not discovery attendance, proposal, payment or sale.',
            'owned_servers_stopped':all(not worker.is_alive() for worker in workers)}
    (artifacts/'browser-checks.json').write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps(result))
    return 0


if __name__=='__main__':
    raise SystemExit(main())
