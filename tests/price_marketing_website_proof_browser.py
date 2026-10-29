"""Public proof to durable owner/sales handoff, with fictional inputs only."""
from __future__ import annotations

from functools import partial
from http.server import SimpleHTTPRequestHandler,ThreadingHTTPServer
import json
from pathlib import Path
import shutil
import sys
import tempfile
import threading
from urllib.parse import urlsplit
import zipfile

ROOT=Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:sys.path.insert(0,str(ROOT))
from tools.price_marketing_website_proof import SOURCES,build as build_proof,verify as verify_proof
from tools.build_price_marketing_website_release import build_release,verify_release,PUBLIC_ASSETS,ARCHIVE
from tools.build_price_marketing_desktop import build_desktop
from tools.price_marketing_preview import website,review


class Static(SimpleHTTPRequestHandler):
    def log_message(self,*args):pass


def main():
    from playwright.sync_api import expect,sync_playwright
    output=ROOT/'review_artifacts/price-marketing-website-proof';output.mkdir(parents=True,exist_ok=True)
    checks,errors,unexpected={},[],[];servers=[];workers=[];ports=set();posts=[]
    def start(server):
        servers.append(server);ports.add(server.server_port)
        worker=threading.Thread(target=server.serve_forever,kwargs={'poll_interval':.05},daemon=True);workers.append(worker);worker.start();return server
    with tempfile.TemporaryDirectory(prefix='price public proof browser ') as temporary:
        folder=Path(temporary);source=folder/'source';site=source/'business_setup/website';site.mkdir(parents=True)
        for name in (*PUBLIC_ASSETS,'release-handoff.md'):shutil.copyfile(ROOT/'business_setup/website'/name,site/name)
        secret='PRIVATE_CUSTOMER_TOKEN_FILESYSTEM_SENTINEL_DO_NOT_EXPORT'
        for relative in SOURCES.values():
            target=source/relative;target.parent.mkdir(parents=True,exist_ok=True)
            value=json.loads((ROOT/relative).read_text());value['private_free_text']={'email':secret,'token':secret,'absolute_path':secret}
            target.write_text(json.dumps(value))
        build_proof(source);candidate=folder/'candidate';build_release(source,candidate)
        extracted=folder/'public-extracted';extracted.mkdir()
        with zipfile.ZipFile(candidate/ARCHIVE) as archive:
            assert set(archive.namelist())==set(PUBLIC_ASSETS)
            assert secret.encode() not in b''.join(archive.read(name) for name in archive.namelist())
            archive.extractall(extracted)
        assert verify_release(candidate)['verified'] and verify_proof(source)['verified']
        checks['finite_six_asset_zip_contains_only_safe_proof_projection_despite_private_source_sentinels']=True
        static=start(ThreadingHTTPServer(('127.0.0.1',0),partial(Static,directory=str(extracted))))
        static_url=f'http://127.0.0.1:{static.server_port}/';db=folder/'fictional.sqlite3'
        web=start(website.create_server(db,0,asset_root=extracted));owner=start(review.create_server(db,0));store=review.EnquiryStore(db)
        url=f'http://127.0.0.1:{web.server_port}/'
        try:
            with sync_playwright() as p:
                browser=p.chromium.launch(headless=True,executable_path=shutil.which('chromium'))
                context=browser.new_context(viewport={'width':1365,'height':1000},reduced_motion='reduce')
                def route(request):
                    parsed=urlsplit(request.request.url)
                    if parsed.hostname=='127.0.0.1' and parsed.port in ports:request.continue_()
                    else:unexpected.append(request.request.url);request.abort()
                context.route('**/*',route)
                context.on('page',lambda page:page.on('pageerror',lambda error:errors.append(str(error))))
                context.on('request',lambda request:posts.append(request.post_data_json) if urlsplit(request.url).path=='/api/enquiries' and request.method=='POST' else None)
                page=context.new_page();page.goto(static_url)
                page.get_by_role('link',name='Local proof',exact=True).click()
                expect(page.locator('#tested-workflows')).to_be_visible()
                assert page.locator('[data-proof-state=RECORDED_LOCAL_TESTS]').count()==3
                assert page.locator('.proof-grid').evaluate('(e)=>getComputedStyle(e).gridTemplateColumns.split(" ").length')==3
                expect(page.locator('[data-proof=ai-rehearsal]')).to_contain_text('scripted fixtures')
                expect(page.locator('#tested-workflows')).to_contain_text('historical record')
                expect(page.locator('.demo-disclosure')).to_contain_text('not a live AI integration')
                assert not posts and not store.queue()
                page.locator('#tested-workflows').screenshot(path=str(output/'desktop-proof.png'))
                checks['static_desktop_proof_discloses_historical_fictional_checks_separately_from_prewritten_demo']=True

                for proof_id,interest in [('website-capture','Website build or improvement'),('website-checks','Website build or improvement'),('ai-rehearsal','AI workflow pilot')]:
                    page.goto(static_url+'#tested-workflows');page.locator('[data-proof='+proof_id+'] a').click()
                    expect(page.locator('#interest')).to_have_value(interest)
                    expect(page.locator('#capture-mode')).to_contain_text('Capture unavailable')
                    expect(page.locator('#submit-enquiry')).to_be_disabled()
                    assert not page.locator('[name=followup]').is_checked()
                checks['each_fixed_proof_cta_prefills_relevant_service_but_static_capture_stays_unavailable']=True
                def fill(business):
                    page.locator('[name=name]').fill('Alex Fictional Proof')
                    page.locator('[name=business]').fill(business)
                    page.locator('[name=email]').fill('alex@example.com')
                    page.locator('[name=challenge]').fill('Fictional proof acceptance: review one website enquiry workflow with the owner.')
                fill('Fictional Static Proof');page.locator('#copy-request').click()
                expect(page.locator('#request-text')).to_have_value(__import__('re').compile('Manual enquiry; not saved'))
                assert not posts and not store.queue()
                checks['static_proof_enquiry_manual_copy_reports_unsaved_and_sends_nothing']=True

                page.goto(url+'#tested-workflows');page.locator('[data-proof=ai-rehearsal] a').click();fill('Fictional Proof Optout')
                expect(page.locator('#submit-enquiry')).to_be_enabled();page.locator('#submit-enquiry').click()
                expect(page.locator('#form-status')).to_contain_text('Saved to the local owner-review queue')
                first=store.get(1);assert first['route']=='CONTACT_PERMISSION_REQUIRED' and first['enquiry']['contact_permission'] is False
                assert 'Service interest: AI workflow pilot' in first['enquiry']['message'] and first['model_status']=='NOT_RUN' and not first['can_send']
                checks['connected_proof_to_ai_enquiry_persists_exact_service_and_unchecked_optout_for_owner']=True

                page.goto(url+'#tested-workflows');page.locator('[data-proof=website-checks] a').click();fill('Fictional Proof Discovery')
                page.locator('[name=followup]').check();expect(page.locator('#submit-enquiry')).to_be_enabled();page.locator('#submit-enquiry').click()
                expect(page.locator('#form-status')).to_contain_text('Reference PM-000002')
                record=store.get(2);assert record['enquiry']['contact_permission'] and 'Website build or improvement' in record['enquiry']['message']
                original=posts[-1]
                repeated=context.request.post(url+'api/enquiries',headers={'Origin':url.rstrip('/')},data=original)
                assert repeated.status==200 and repeated.json()['duplicate'] and len(store.queue())==2
                private=context.new_page();private.goto(owner.session_url)
                private.locator('.queue-item').filter(has_text='Fictional Proof Discovery').click()
                expect(private.locator('#business-name')).to_have_text('Fictional Proof Discovery')
                private.locator('#disposition').select_option('READY_FOR_DISCOVERY');private.locator('#note').fill('Fictional owner review only; no contact or sale.')
                private.locator('#save').click();expect(private.locator('#record-version')).to_contain_text('2')
                opportunities=review.OpportunityStore(store)
                opp=opportunities.create(2,expected_enquiry_version=2,owner='Fictional proof owner',next_action='Review scope before any authorized discovery contact.',next_action_due_date='2026-10-29',note='Fictional connected proof test only.')['record']
                assert not opp['sale_verified'] and store.get(2)['model_status']=='NOT_RUN' and not store.get(2)['can_send']
                checks['permitted_proof_enquiry_deduplicates_reaches_private_owner_and_owned_sales_next_action_without_sale']=True

                for path in ('/business_setup/verification/scoped-ai-delivery-local.json','/workspace.sqlite3','/site-manifest.json','/configuration.json'):
                    assert context.request.get(url.rstrip('/')+path).status==404
                assert context.request.get(f'http://127.0.0.1:{owner.server_port}/api/enquiries').status==401
                checks['public_projection_exposes_no_raw_reports_configuration_database_or_private_owner_access']=True

                web.shutdown();web.server_close();workers[-2].join(3);owner.shutdown();owner.server_close();workers[-1].join(3)
                web=start(website.create_server(db,0,asset_root=extracted));owner=start(review.create_server(db,0))
                url=f'http://127.0.0.1:{web.server_port}/'
                page.goto(url+'#tested-workflows');page.set_viewport_size({'width':390,'height':844})
                assert page.locator('.proof-grid').evaluate('(e)=>getComputedStyle(e).gridTemplateColumns.split(" ").length')==1
                assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+1')
                page.locator('#tested-workflows-title').click()
                page.locator('#tested-workflows').screenshot(path=str(output/'mobile-proof.png'))
                assert store.get(2)['status']=='READY_FOR_DISCOVERY' and opportunities.for_enquiry(2)['id']==opp['id']
                assert len(store.queue())==2 and len(posts)==2
                checks['mobile_layout_and_restart_keep_proof_original_enquiries_and_owned_next_action']=True

                # Changing only private source bytes invalidates provenance until explicit regeneration.
                evidence=source/SOURCES['ai-rehearsal'];value=json.loads(evidence.read_text());value['private_free_text']['token']=secret+'CHANGED';evidence.write_text(json.dumps(value))
                try:build_release(source,folder/'stale-candidate')
                except ValueError:pass
                else:raise AssertionError('Stale proof was packaged')
                assert not (folder/'stale-candidate').exists()
                value['verification']['browser_suites']['scoped_ai_delivery']['checks']={'unrelated':True};evidence.write_text(json.dumps(value))
                build_proof(source);unavailable=folder/'unavailable';build_release(source,unavailable)
                fallback=start(ThreadingHTTPServer(('127.0.0.1',0),partial(Static,directory=str(unavailable/'public'))))
                page.goto(f'http://127.0.0.1:{fallback.server_port}/#tested-workflows')
                expect(page.locator('[data-proof=ai-rehearsal]')).to_contain_text('Local record unavailable')
                expect(page.locator('[data-proof=ai-rehearsal]')).not_to_contain_text('Nine scripted exercises')
                assert page.locator('[data-proof=ai-rehearsal]').get_attribute('data-record-sha256')==''
                checks['stale_record_holds_release_and_explicit_unavailable_projection_removes_unsupported_claims']=True

                desktop=build_desktop(ROOT,folder/'desktop')
                with zipfile.ZipFile(desktop['archive']) as archive:
                    names=[name for name in archive.namelist() if '/business_setup/website/' in name]
                    assert len(names)==6 and all(Path(n).name in PUBLIC_ASSETS for n in names)
                    home=next(n for n in names if n.endswith('/index.html'))
                    assert b'id="tested-workflows"' in archive.read(home)
                assert not errors and not unexpected,(errors,unexpected)
                checks['current_desktop_keeps_same_six_public_assets_and_no_js_errors_unexpected_requests_real_ai_or_external_actions']=True
                browser.close()
        finally:
            for server,worker in reversed(list(zip(servers,workers))):
                if worker.is_alive():server.shutdown()
                server.server_close();worker.join(3)
    report=dict(scope='LOCAL_PUBLIC_PROOF_STATIC_CONNECTED_OWNER_SALES_FICTIONAL_INPUTS',checks=checks,javascript_errors=errors,
        unexpected_requests=unexpected,real_model_calls=0,customer_messages_sent=0,external_crm_connected=False,
        public_deployment=False,payments=0,sale_verified=False,client_acceptance_verified=False,buyer_demand_verified=False,
        native_windows_verified=False,owned_servers_stopped=True)
    (output/'browser-report.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report,indent=2))


if __name__=='__main__':main()
