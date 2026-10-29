"""Optional local Playwright acceptance; fictional enquiries, no model or sends.

Uses already installed Playwright/Chromium. Starts and stops its own local servers.
"""
from __future__ import annotations

import json
import re
import shutil
import sys
import tempfile
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine.price_marketing_enquiries import EnquiryStore
from engine.price_marketing_review import create_server as review_server
from engine.price_marketing_website import ASSETS, create_server


def main():
    from playwright.sync_api import expect, sync_playwright

    artifacts = ROOT / 'review_artifacts/price-marketing-website-capture'
    artifacts.mkdir(parents=True, exist_ok=True)
    checks, errors, workers, servers = {}, [], [], []
    with tempfile.TemporaryDirectory(prefix='price website browser ') as temporary:
        path = Path(temporary) / 'fictional.sqlite3'
        website = create_server(path,0)
        owner = review_server(path,0)
        class QuietStatic(SimpleHTTPRequestHandler):
            def log_message(self,*_args):
                pass
        static = ThreadingHTTPServer(('127.0.0.1',0),partial(QuietStatic,directory=str(ASSETS)))
        servers.extend((website,owner,static))
        for server in servers:
            thread=threading.Thread(target=server.serve_forever,kwargs={'poll_interval':0.05},daemon=True)
            thread.start();workers.append(thread)
        store=EnquiryStore(path)
        try:
            with sync_playwright() as playwright:
                executable=shutil.which('chromium') or shutil.which('google-chrome')
                browser=playwright.chromium.launch(headless=True,**({'executable_path':executable} if executable else {}))
                try:
                    context=browser.new_context(viewport={'width':1365,'height':1000})
                    page=context.new_page(); page.on('pageerror',lambda error: errors.append(str(error)))
                    page.goto(website.local_url)
                    expect(page.locator('#capture-mode')).to_contain_text('Local preview')
                    expect(page.locator('#submit-enquiry')).to_be_enabled()
                    expect(page.locator('h1')).to_contain_text('A better website.')
                    assert not page.locator('[name=followup]').is_checked()
                    page.screenshot(path=str(artifacts/'desktop.png'),full_page=True)
                    page.screenshot(path=str(artifacts/'desktop-top.png'))
                    checks['ai_website_positioning_and_initial_consent_desktop']=True

                    def fill(business='Fictional Workshop'):
                        page.locator('[name=name]').fill('Alex Demo')
                        page.locator('[name=business]').fill(business)
                        page.locator('[name=email]').fill('alex@example.com')
                        page.locator('#interest').select_option('Website + AI workflow')
                        page.locator('[name=website]').fill('https://example.com')
                        page.locator('[name=challenge]').fill('Please connect our website enquiries. <img src=x onerror="window.untrustedRan=true">')

                    # Browser-native required fields stop a write before transport.
                    requests=[]
                    page.on('request',lambda req: requests.append(req) if req.method=='POST' else None)
                    page.locator('#submit-enquiry').click()
                    assert not requests
                    checks['incomplete_form_does_not_submit']=True

                    fill();page.locator('#submit-enquiry').click()
                    expect(page.locator('#form-status')).to_contain_text('Saved to the local owner-review queue')
                    expect(page.locator('#form-status')).to_contain_text('Follow-up permission was not selected')
                    assert len(store.queue())==1
                    assert store.get(1)['route']=='CONTACT_PERMISSION_REQUIRED'
                    assert store.get(1)['model_status']=='NOT_RUN'
                    assert page.evaluate('localStorage.length + sessionStorage.length')==0
                    checks['actual_browser_capture_durable_unchecked_permission_and_no_storage']=True

                    review=context.new_page();review.goto(owner.session_url)
                    expect(review.locator('#business-name')).to_have_text('Fictional Workshop')
                    expect(review.locator('#original-message')).to_contain_text('Website + AI workflow')
                    expect(review.locator('#submission-reference')).to_contain_text(store.get(1)['event_id'])
                    assert review.locator('#original-message img').count()==0
                    assert review.evaluate('window.untrustedRan === undefined')
                    review.locator('#search').fill(store.get(1)['event_id'])
                    expect(review.locator('#queue-count')).to_contain_text('1 enquiry shown')
                    review.locator('#owner').fill('Riley')
                    review.locator('#disposition').select_option('NEEDS_INFORMATION')
                    review.locator('#note').fill('Fictional test: permission is absent; no customer contact authorized.')
                    review.locator('#save').click()
                    expect(review.locator('#notice')).to_contain_text('Decision saved locally')
                    assert store.get(1)['status']=='NEEDS_INFORMATION'
                    checks['private_review_handoff_reference_search_safe_text_and_disposition']=True

                    # A real database commit followed by a lost network response.
                    page.locator('#new-enquiry').click();fill('Fictional Lost Receipt')
                    page.locator('[name=followup]').check()
                    def lose_receipt(route):
                        route.fetch();route.abort('failed')
                    page.route('**/api/enquiries',lose_receipt)
                    page.locator('#submit-enquiry').click()
                    expect(page.locator('#form-status')).to_contain_text('Save not confirmed')
                    expect(page.locator('[name=business]')).to_be_disabled()
                    expect(page.locator('#request-text')).to_have_value(re.compile(store.get(2)['event_id']))
                    assert len(store.queue())==2 and len(store.history(2))==1
                    # Let another event-loop tick complete; no automatic POST was made.
                    assert len(requests)==2
                    page.unroute('**/api/enquiries',lose_receipt)
                    page.locator('#submit-enquiry').click()
                    expect(page.locator('#form-status')).to_contain_text('original record was confirmed; no duplicate')
                    assert len(store.queue())==2 and len(store.history(2))==1
                    assert requests[-1].post_data==requests[-2].post_data
                    checks['lost_receipt_exact_replay_recovers_without_duplicate_or_auto_retry']=True

                    page.locator('#new-enquiry').click();fill('Fictional Unreadable Receipt')
                    def unreadable(route):
                        route.fetch();route.fulfill(status=201,content_type='application/json',body='not json')
                    page.route('**/api/enquiries',unreadable)
                    page.locator('#submit-enquiry').click()
                    expect(page.locator('#form-status')).to_contain_text('Save not confirmed')
                    page.unroute('**/api/enquiries',unreadable)
                    page.locator('#submit-enquiry').click()
                    expect(page.locator('#form-status')).to_contain_text('original record was confirmed')
                    assert len(store.queue())==3 and len(store.history(3))==1
                    checks['unreadable_receipt_is_held_and_reconciled']=True

                    page.locator('#new-enquiry').click();fill('Fictional Outage')
                    def outage(route):
                        route.fulfill(status=503,content_type='application/json',body=json.dumps({'error':'Synthetic destination outage'}))
                    page.route('**/api/enquiries',outage)
                    page.locator('#submit-enquiry').click()
                    expect(page.locator('#form-status')).to_contain_text('Save not confirmed')
                    assert len(store.queue())==3
                    page.locator('#submit-enquiry').click()
                    expect(page.locator('#form-status')).to_contain_text('Save not confirmed')
                    page.locator('#submit-enquiry').click()
                    expect(page.locator('#form-status')).to_contain_text('Retry limit reached')
                    expect(page.locator('#submit-enquiry')).to_be_disabled()
                    assert requests[-1].post_data==requests[-2].post_data==requests[-3].post_data
                    expect(page.locator('#request-text')).to_have_value(re.compile('SAVE UNCONFIRMED'))
                    checks['destination_outage_bounded_retry_and_manual_reference']=True
                    page.unroute('**/api/enquiries',outage)
                    # Leave uncertain data only in this test tab, with its copy fallback.
                    page.screenshot(path=str(artifacts/'uncertain.png'),full_page=True)

                    mobile_context=browser.new_context(viewport={'width':390,'height':844})
                    mobile=mobile_context.new_page();mobile.goto(website.local_url)
                    expect(mobile.locator('#capture-mode')).to_contain_text('Local preview')
                    assert mobile.evaluate('document.documentElement.scrollWidth <= innerWidth')
                    mobile.screenshot(path=str(artifacts/'mobile.png'),full_page=True)
                    mobile.locator('#run-demo').click()
                    expect(mobile.locator('#demo-status')).to_have_text('Ready for human review')
                    assert len(store.queue())==3
                    checks['mobile_layout_and_predefined_demo_no_record_side_effect']=True

                    fallback=context.new_page();fallback.goto(f'http://127.0.0.1:{static.server_port}/')
                    expect(fallback.locator('#capture-mode')).to_contain_text('Capture unavailable')
                    expect(fallback.locator('#submit-enquiry')).to_be_disabled()
                    assert len(store.queue())==3
                    checks['static_only_host_never_claims_capture']=True
                    assert not errors
                    checks['no_javascript_errors']=True
                finally:
                    browser.close()
        finally:
            for server in servers:
                server.shutdown();server.server_close()
            for thread in workers:
                thread.join(timeout=5)
    result={'scope':'LOCAL_BROWSER_ACCEPTANCE_FICTIONAL_INPUTS','checks':checks,'javascript_errors':errors,
            'real_model_calls':0,'messages_sent':0,'public_deployment':False,
            'owned_servers_stopped':all(not thread.is_alive() for thread in workers)}
    (artifacts/'browser-checks.json').write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps(result))
    return 0


if __name__=='__main__':
    raise SystemExit(main())
