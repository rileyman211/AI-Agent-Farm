"""Browser acceptance from an extracted ZIP, not the source checkout.

Fictional records only. Uses installed Playwright/Chromium and no model/sends.
"""
from __future__ import annotations

import json
import importlib.util
from pathlib import Path
import shutil
import sys
import threading
from urllib.parse import urlsplit

ROOT=Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:sys.path.insert(0,str(ROOT))
from test_price_marketing_connected_desktop import ExtractedDesktopTests


def main():
    from playwright.sync_api import expect,sync_playwright
    artifacts=ROOT/'review_artifacts/price-marketing-connected-desktop'
    artifacts.mkdir(parents=True,exist_ok=True)
    checks,errors,unexpected_requests={},[],[]
    fixture=ExtractedDesktopTests('test_clean_extracted_package_intake_review_duplicate_and_restart_persistence')
    fixture.setUpClass();fixture.setUp()
    hub_server=hub_thread=None
    try:
        app=fixture.launch();allowed_ports={app['website_port'],app['review_port']}
        spec=importlib.util.spec_from_file_location('extracted_read_only_desktop',fixture.package/'desktop_preview.py')
        desktop=importlib.util.module_from_spec(spec);spec.loader.exec_module(desktop)
        hub_server=desktop.create_server(desktop.validate_package(fixture.package),0)
        hub_thread=threading.Thread(target=hub_server.serve_forever,kwargs={'poll_interval':.05},daemon=True);hub_thread.start()
        hub_url=f'http://127.0.0.1:{hub_server.server_port}/';allowed_ports.add(hub_server.server_port)
        with sync_playwright() as playwright:
            executable=shutil.which('chromium') or shutil.which('google-chrome')
            browser=playwright.chromium.launch(headless=True,**({'executable_path':executable} if executable else {}))
            try:
                context=browser.new_context(viewport={'width':1365,'height':1000},reduced_motion='reduce')
                context.on('page',lambda page:page.on('pageerror',lambda error:errors.append(str(error))))
                def record_request(request):
                    url=urlsplit(request.url)
                    if url.scheme in {'http','https'} and (url.hostname!='127.0.0.1' or url.port not in allowed_ports):unexpected_requests.append(request.url)
                context.on('request',record_request)
                hub=context.new_page();hub.goto(hub_url)
                expect(hub.locator('h1')).to_contain_text('connected local preview')
                hub.screenshot(path=str(artifacts/'package-home.png'))
                hub.goto(hub_url+'guide.html')
                expect(hub.locator('h1')).to_contain_text('connected desktop preview')
                hub.screenshot(path=str(artifacts/'package-guide.png'))
                checks['extracted_package_home_and_acceptance_guide_are_current']=True

                page=context.new_page();page.goto(app['website'])
                page.locator('.solution-card a').first.click()
                expect(page).to_have_title('Business websites — Price Marketing Co.')
                page.locator('main [data-service-cta]').first.click()
                expect(page.locator('#interest')).to_have_value('Website build or improvement')
                expect(page.locator('#capture-mode')).to_contain_text('Local preview')
                assert not page.locator('[name=followup]').is_checked()
                checks['packaged_homepage_service_links_and_cta_load_with_connected_capture']=True

                page.locator('[name=name]').fill('Alex Fictional')
                page.locator('[name=business]').fill('Fictional Extracted Website Buyer')
                page.locator('[name=email]').fill('alex@example.com')
                page.locator('[name=challenge]').fill('Fictional browser acceptance: connect our website enquiry to a named owner.')
                page.locator('[name=followup]').check()
                page.locator('#submit-enquiry').click()
                expect(page.locator('#form-status')).to_contain_text('Saved to the local owner-review queue')
                page.screenshot(path=str(artifacts/'website-receipt.png'))
                owner=context.new_page();owner.goto(app['review'])
                expect(owner.locator('#business-name')).to_have_text('Fictional Extracted Website Buyer')
                expect(owner.locator('#original-message')).to_contain_text('Website build or improvement')
                owner.locator('#owner').fill('Riley')
                owner.locator('#disposition').select_option('READY_FOR_DISCOVERY')
                owner.locator('#note').fill('Fictional packaged acceptance. No buyer conversation or sale recorded.')
                owner.locator('#save').click()
                expect(owner.locator('#notice')).to_contain_text('Decision saved locally')
                owner.screenshot(path=str(artifacts/'owner-review.png'))
                checks['packaged_javascript_saves_enquiry_and_owner_disposition_to_same_database']=True

                page.goto(app['website']+'ai-workflows.html')
                expect(page).to_have_title('AI workflow pilots — Price Marketing Co.')
                expect(page.locator('.service-brief')).to_contain_text('not live AI')
                page.locator('main [data-service-cta]').first.click()
                expect(page.locator('#interest')).to_have_value('AI workflow pilot')
                expect(page.locator('#capture-mode')).to_contain_text('Local preview')
                checks['packaged_ai_scope_page_and_service_selected_cta_work']=True

                fixture.stop(app['process'])
                app=fixture.launch(app['website_port'],app['review_port'])
                owner.goto(app['review'])
                expect(owner.locator('#business-name')).to_have_text('Fictional Extracted Website Buyer')
                expect(owner.locator('#disposition')).to_have_value('READY_FOR_DISCOVERY')
                expect(owner.locator('#previous-note')).to_contain_text('Fictional packaged acceptance')
                status,body=fixture.request(app['review_port'],'/api/enquiries/1',token=app['token'])
                assert status==200
                record=json.loads(body)['record']
                assert record['model_status']=='NOT_RUN' and not record['can_send']
                checks['same_ports_restart_retains_record_and_decision_with_new_private_session']=True

                phone_context=browser.new_context(viewport={'width':390,'height':844},reduced_motion='reduce')
                phone_context.on('page',lambda page:page.on('pageerror',lambda error:errors.append(str(error))))
                phone_context.on('request',record_request)
                phone=phone_context.new_page();phone.goto(app['website']+'websites.html')
                expect(phone.locator('h1')).to_contain_text('A website with')
                assert phone.evaluate('document.documentElement.scrollWidth <= innerWidth')
                phone.screenshot(path=str(artifacts/'website-mobile.png'))
                phone.goto(app['review'])
                expect(phone.locator('#business-name')).to_have_text('Fictional Extracted Website Buyer')
                assert phone.evaluate('document.documentElement.scrollWidth <= innerWidth')
                phone.screenshot(path=str(artifacts/'owner-mobile.png'))
                checks['extracted_service_and_persistent_owner_workspace_are_usable_on_mobile']=True
                assert not errors and not unexpected_requests
                checks['no_javascript_errors_farm_navigation_model_calls_or_external_business_actions']=True
            finally:browser.close()
    finally:
        if hub_server is not None:
            hub_server.shutdown();hub_server.server_close();hub_thread.join(timeout=3)
        fixture.doCleanups();fixture.tearDownClass()
    result=dict(scope='EXTRACTED_ZIP_LOCAL_BROWSER_FICTIONAL_INPUT',checks=checks,javascript_errors=errors,unexpected_requests=unexpected_requests,
                real_model_calls=0,customer_messages_sent=0,payments_or_publication=0,native_windows_acceptance=False,
                owned_processes_stopped=all(process.poll() is not None for process in fixture.processes) and not hub_thread.is_alive())
    (artifacts/'browser-checks.json').write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps(result));return 0


if __name__=='__main__':raise SystemExit(main())
