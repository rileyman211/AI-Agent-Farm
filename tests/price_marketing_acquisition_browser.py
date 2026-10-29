"""Finite private acquisition review acceptance with fictional historical research."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
from urllib.parse import urlsplit
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT));sys.path.insert(0,str(ROOT/'tests'))
from playwright.sync_api import sync_playwright,expect
from engine.price_marketing_acquisition import AcquisitionStore,RESEARCH
from engine.price_marketing_enquiries import EnquiryStore
from engine.price_marketing_review import create_server
from engine.price_marketing_opportunities import _today
from tools.build_price_marketing_desktop import build_desktop
from test_price_marketing_acquisition import fixture_root,ID


def run():
    output=ROOT/'review_artifacts/price-marketing-acquisition';output.mkdir(parents=True,exist_ok=True)
    checks,errors,unexpected,ports={},[],[],set();server=worker=None
    with tempfile.TemporaryDirectory(prefix='price acquisition browser ') as temporary:
        root=Path(temporary);sources=root/'sources';sources.mkdir();fixture_root(sources);path=root/'workspace.sqlite3'
        def start():
            with patch('engine.price_marketing_review.AcquisitionStore',lambda store:AcquisitionStore(store,sources)):
                instance=create_server(path,0)
            ports.add(instance.server_port);thread=threading.Thread(target=instance.serve_forever,kwargs={'poll_interval':.05},daemon=True);thread.start();return instance,thread
        server,worker=start();store=AcquisitionStore(EnquiryStore(path),sources)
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
                    page.get_by_role('link',name='Research review').click();expect(page).to_have_title('Research review · Price Marketing')
                    page.locator('#acquisition-list button').first.click();expect(page.locator('#acquisition-name')).to_have_text('Fictional Research Business')
                    expect(page.locator('#acquisition-source')).to_contain_text('CURRENT CONTACT CLEARANCE UNKNOWN')
                    expect(page.locator('#acquisition-result')).to_contain_text('No review saved')
                    assert EnquiryStore(path).queue()==[] and not store.bundle(ID)['history']
                    assert page.locator('a[href^="mailto:"]').count()==0
                    checks['owner_navigation_loads_historical_research_separate_from_inbound_leads_and_contact_clearance']=True

                    page.locator('#acq-owner').fill('Fictional Riley');page.locator('#acq-next_action').fill('Reconcile the existing draft, replies and user exclusions internally.')
                    page.locator('#acq-next_action_due_date').fill(_today().isoformat())
                    page.locator('#acq-notes').fill('<img src=x onerror="window.injected=true"> Internal fixture uncertainty.')
                    page.locator('#acquisition-save').click();expect(page.locator('#acquisition-notice')).to_contain_text('Internal review saved locally')
                    row=store.bundle(ID)['latest'];assert row['revision']==1 and row['assessment']['buyer_interest']=='UNKNOWN'
                    assert not row['qualified_lead'] and not row['can_prepare_outreach'] and not row['can_send']
                    assert page.evaluate('window.injected===undefined')
                    checks['unknown_assessment_persists_owner_action_due_date_and_literal_notes_without_demand_or_outreach']=True

                    page.locator('#acq-decision').select_option('AI_HYPOTHESIS')
                    page.locator('#acquisition-form details summary').click()
                    page.locator('#acquisition-proofs').locator('input[data-proof=scoped_ai_delivery]').check()
                    page.locator('#acquisition-save').click();expect(page.locator('#acquisition-result')).to_contain_text('Saved revision 2')
                    row=store.bundle(ID)['latest'];assert row['proofs'][0]['id']=='scoped_ai_delivery' and not row['buyer_verified']
                    for decision in ('DECLINED','EXCLUDED'):
                        page.locator('#acq-decision').select_option(decision);page.locator('#acquisition-save').click()
                        expect(page.locator('#acquisition-result')).to_contain_text('HELD_INTERNAL_REVIEW')
                    assert len(store.bundle(ID)['history'])==4
                    checks['selected_scripted_proof_and_declined_excluded_decisions_remain_internal_and_contact_blocked']=True

                    page.locator('#acq-decision').select_option('HOLD')
                    def lose_receipt(route):route.fetch();route.abort('failed')
                    page.route('**/api/acquisition/*/reviews',lose_receipt);page.locator('#acquisition-save').click()
                    expect(page.locator('#acquisition-notice')).to_contain_text('no automatic retry');expect(page.locator('#acquisition-save')).to_be_disabled()
                    assert len(store.bundle(ID)['history'])==5
                    page.unroute('**/api/acquisition/*/reviews',lose_receipt);page.locator('#acquisition-reload').click()
                    expect(page.locator('#acquisition-result')).to_contain_text('Saved revision 5')
                    checks['lost_acknowledgement_reconciles_one_saved_review_and_keeps_fields_without_retry']=True

                    source=sources/RESEARCH;source.write_bytes(source.read_bytes()+b'\n');page.locator('#acquisition-reload').click()
                    expect(page.locator('#acquisition-result')).to_contain_text('STALE');expect(page.locator('#acquisition-save')).to_be_disabled()
                    page.locator('#acquisition-history button').last.click();assert json.loads(page.locator('#acquisition-snapshot').input_value())==store.bundle(ID)['history'][-1]
                    expect(page.locator('#acq-decision')).to_have_value('HOLD')
                    page.locator('#acquisition-reset').click();expect(page.locator('#acq-decision')).to_have_value('NEEDS_EVIDENCE')
                    expect(page.locator('#acq-owner')).to_have_value('')
                    checks['changed_source_holds_old_editor_and_preserves_original_history_until_explicit_current_reset']=True

                    source.unlink();page.locator('#acquisition-reload').click()
                    expect(page.locator('#acquisition-availability')).to_contain_text('unavailable');expect(page.locator('#acquisition-save')).to_be_disabled()
                    assert store.bundle(ID)['latest']['source']['business_name']=='Fictional Research Business'
                    assert ID in store.queue()['saved_research_ids']
                    checks['missing_source_keeps_original_reviews_readable_and_holds_new_saves']=True

                    base=f'http://127.0.0.1:{server.server_port}'
                    assert context.request.get(base+'/api/acquisition').status==401
                    assert context.request.get(base+'/business_setup/marketing/prospect-research.json').status==404
                    package=root/'package';build_desktop(ROOT,package)
                    code='import sys,json;sys.path.insert(0,sys.argv[1]);from engine.price_marketing_enquiries import EnquiryStore;from engine.price_marketing_acquisition import AcquisitionStore;print(json.dumps(AcquisitionStore(EnquiryStore(sys.argv[2]),sys.argv[3]).bundle(sys.argv[4])))'
                    result=subprocess.run([sys.executable,'-I','-c',code,str(package),str(path),str(sources),ID],cwd=root,capture_output=True,text=True,check=True)
                    assert len(json.loads(result.stdout)['history'])==5
                    assert (package/'frontend/price-marketing-review/acquisition.html').is_file()
                    assert len(list((package/'business_setup/website').iterdir()))==6
                    checks['private_auth_raw_source_exclusion_and_clean_extracted_review_history_are_verified']=True

                    page.locator('#acquisition-detail').screenshot(path=str(output/'desktop.png'))
                    page.set_viewport_size({'width':390,'height':844});page.locator('#acquisition-detail').scroll_into_view_if_needed()
                    assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
                    page.locator('#acquisition-detail').screenshot(path=str(output/'mobile.png'))
                    server.shutdown();server.server_close();worker.join(timeout=3);server,worker=start()
                    page.goto(server.session_url);page.get_by_role('link',name='Research review').click();page.locator('#acquisition-list button').first.click()
                    expect(page.locator('#acquisition-result')).to_contain_text('Saved revision 5')
                    expect(page.locator('#acquisition-save')).to_be_disabled();assert EnquiryStore(path).queue()==[]
                    checks['mobile_and_reopened_owner_session_preserve_all_reviews_without_creating_enquiries_or_sending']=True
                finally:browser.close()
        finally:
            if server:server.shutdown();server.server_close()
            if worker:worker.join(timeout=3)
    assert not errors,errors
    assert not unexpected,unexpected
    report=dict(scope='LOCAL_HISTORICAL_RESEARCH_OWNER_REVIEW_FICTIONAL_INPUTS',checks=checks,javascript_errors=errors,
        unexpected_requests=unexpected,real_model_calls=0,customer_messages_sent=0,external_drafts_created=0,
        inbound_enquiries_created=0,qualified_buyers_verified=0,public_deployment=False,payments=0,
        client_acceptance=False,measured_outcomes=False,native_windows_acceptance=False,owned_servers_stopped=True)
    (output/'browser-checks.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report,indent=2));return report


if __name__=='__main__':run()
