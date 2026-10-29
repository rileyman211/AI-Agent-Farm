"""Optional actual owner-browser sales handoff with fictional records only."""
from __future__ import annotations

import json
import shutil
import sys
import tempfile
import threading
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0,str(ROOT))

from engine.price_marketing_enquiries import EnquiryStore
from engine.price_marketing_opportunities import OpportunityStore
from engine.price_marketing_review import create_server


def main():
    from playwright.sync_api import expect,sync_playwright

    artifacts=ROOT/'review_artifacts/price-marketing-sales-handoff';artifacts.mkdir(parents=True,exist_ok=True)
    checks,errors={},[]
    with tempfile.TemporaryDirectory(prefix='price sales browser ') as temporary:
        store=EnquiryStore(Path(temporary)/'fictional.sqlite3')
        for event,business,permission,ready in [('ready','Fictional Ready Sales',True,True),
                ('pending','Fictional Pending Sales',True,False),('optout','Fictional Optout Sales',False,True)]:
            record=store.ingest(dict(source='synthetic_sales_browser',event_id=event,business_name=business,
                contact_name='Alex Demo',email='alex@example.com',message='Please review the website enquiry journey.',
                contact_permission=permission,sensitive_data=False,data_kind='SYNTHETIC'))['record']
            if ready:store.review(record['id'],expected_version=1,disposition='READY_FOR_DISCOVERY',owner='Riley',note='Fictional source review only.')
        server=create_server(store.path,0);worker=threading.Thread(target=server.serve_forever,kwargs={'poll_interval':0.05},daemon=True);worker.start()
        opps=OpportunityStore(store)
        try:
            with sync_playwright() as playwright:
                executable=shutil.which('chromium') or shutil.which('google-chrome')
                browser=playwright.chromium.launch(headless=True,**({'executable_path':executable} if executable else {}))
                try:
                    context=browser.new_context(viewport={'width':1365,'height':1000},reduced_motion='reduce')
                    context.on('page',lambda page:page.on('pageerror',lambda error:errors.append(str(error))))
                    page=context.new_page();page.goto(server.session_url)
                    expect(page.locator('#business-name')).to_have_text('Fictional Ready Sales')
                    expect(page.locator('#opportunity-form')).to_be_visible()
                    assert opps.queue()==[]
                    page.locator('#sales-owner').fill('Riley')
                    page.locator('#sales-due').fill('2020-01-01')
                    action='Prepare questions. <img src=x onerror="window.untrustedRan=true">'
                    page.locator('#sales-action').fill(action)
                    page.locator('#sales-note').fill('Fictional internal handoff. No conversation held.')
                    page.locator('#sales-save').click()
                    expect(page.locator('#notice')).to_contain_text('Opportunity saved locally')
                    expect(page.locator('#sales-notice')).to_contain_text('Opportunity saved locally')
                    expect(page.locator('#opportunity-list')).to_contain_text('overdue')
                    assert opps.get(1)['owner']=='Riley' and opps.get(1)['source_enquiry']['data_kind']=='SYNTHETIC'
                    assert page.locator('#opportunity-list img').count()==0 and page.evaluate('window.untrustedRan === undefined')
                    checks['explicit_creation_with_owner_due_date_and_safe_text']=True

                    page.reload();expect(page.locator('#opportunity-title')).to_contain_text('Opportunity 1')
                    expect(page.locator('#sales-action')).to_have_value(action)
                    assert len(opps.queue())==1 and len(opps.history(1))==1
                    checks['browser_restart_reload_retains_one_linked_record']=True

                    page.locator('#sales-owner').fill('Taylor')
                    page.locator('#sales-due').fill('2026-10-28')
                    page.locator('#sales-note').fill('Preserve this unsaved sales note while reloading.')
                    store.review(1,expected_version=2,disposition='NEEDS_INFORMATION',owner='Other reviewer',note='Source no longer ready.')
                    page.locator('#sales-save').click()
                    expect(page.locator('#reload-opportunity')).to_be_visible()
                    expect(page.locator('#sales-save')).to_be_disabled()
                    expect(page.locator('#sales-note')).to_have_value('Preserve this unsaved sales note while reloading.')
                    page.locator('#reload-opportunity').click()
                    expect(page.locator('#opportunity-gate')).to_contain_text('source currently needs review')
                    expect(page.locator('#sales-note')).to_have_value('Preserve this unsaved sales note while reloading.')
                    page.locator('#sales-stage').select_option('ON_HOLD')
                    page.locator('#sales-save').click()
                    expect(page.locator('#notice')).to_contain_text('Opportunity saved locally')
                    assert opps.get(1)['stage']=='ON_HOLD' and opps.get(1)['owner']=='Taylor'
                    checks['stale_source_requires_reload_preserves_fields_and_allows_hold']=True

                    def lose_receipt(route):
                        route.fetch();route.abort('failed')
                    page.route('**/api/opportunities/1/update',lose_receipt)
                    page.locator('#sales-action').fill('Reconcile the previous saved outcome before another action.')
                    page.locator('#sales-note').fill('This local save succeeds but its response is deliberately lost.')
                    page.locator('#sales-save').click()
                    expect(page.locator('#reload-opportunity')).to_be_visible()
                    expect(page.locator('#sales-save')).to_be_disabled()
                    assert len(opps.history(1))==3
                    page.unroute('**/api/opportunities/1/update',lose_receipt)
                    page.locator('#reload-opportunity').click()
                    expect(page.locator('#opportunity-summary')).to_contain_text('Reconcile the previous saved outcome')
                    assert len(opps.history(1))==3
                    checks['lost_update_receipt_is_reconciled_without_automatic_write_retry']=True

                    page.locator('#sales-stage').select_option('CLOSED_NO_FIT')
                    page.locator('#sales-note').fill('Closed fictional opportunity; not a lost sale or customer conversation.')
                    page.locator('#sales-save').click()
                    expect(page.locator('#notice')).to_contain_text('Opportunity saved locally')
                    expect(page.locator('#opportunity-count')).to_contain_text('0 shown')
                    page.locator('#opportunity-include-closed').check()
                    expect(page.locator('#opportunity-list')).to_contain_text('Closed · not proceeding')
                    checks['closure_and_persistent_closed_board_filter']=True
                    page.screenshot(path=str(artifacts/'desktop.png'),full_page=True)

                    page.locator('#queue-list button').filter(has_text='Fictional Pending Sales').click()
                    expect(page.locator('#opportunity-form')).to_be_hidden()
                    page.locator('#disposition').select_option('READY_FOR_DISCOVERY')
                    page.locator('#note').fill('Fictional permission and details reviewed; prepare internal discovery next action.')
                    page.locator('#save').click();expect(page.locator('#notice')).to_contain_text('Decision saved locally')
                    expect(page.locator('#opportunity-form')).to_be_visible()
                    page.locator('#sales-owner').fill('Riley')
                    page.locator('#sales-due').fill('2026-10-29')
                    page.locator('#sales-action').fill('Prepare a scoped discovery worksheet for owner review.')
                    page.locator('#sales-note').fill('Fictional creation; intentionally lose the acknowledgement.')
                    page.route('**/api/enquiries/2/opportunity',lose_receipt)
                    page.locator('#sales-save').click()
                    expect(page.locator('#reload-opportunity')).to_be_visible()
                    assert len(opps.history(2))==1
                    page.unroute('**/api/enquiries/2/opportunity',lose_receipt)
                    page.locator('#reload-opportunity').click()
                    expect(page.locator('#opportunity-title')).to_contain_text('Opportunity 2')
                    assert len(opps.history(2))==1 and opps.for_enquiry(2)['id']==2
                    checks['review_gate_and_lost_creation_receipt_reconcile_existing_link']=True

                    page.locator('#queue-list button').filter(has_text='Fictional Optout Sales').click()
                    expect(page.locator('#opportunity-form')).to_be_hidden()
                    expect(page.locator('#opportunity-gate')).to_contain_text('follow-up permission')
                    assert opps.for_enquiry(3) is None
                    checks['optout_source_cannot_be_promoted_by_ready_label_alone']=True

                    phone_context=browser.new_context(viewport={'width':390,'height':844},reduced_motion='reduce')
                    phone_context.on('page',lambda page:page.on('pageerror',lambda error:errors.append(str(error))))
                    phone=phone_context.new_page();phone.goto(server.session_url)
                    expect(phone.locator('#opportunity-list')).to_contain_text('Fictional Pending Sales')
                    phone.locator('#opportunity-list button').click()
                    expect(phone.locator('#opportunity-title')).to_contain_text('Opportunity 2')
                    assert phone.evaluate('document.documentElement.scrollWidth <= innerWidth')
                    phone.locator('#opportunity-card').screenshot(path=str(artifacts/'mobile-opportunity.png'))
                    phone.locator('.opportunity-board').screenshot(path=str(artifacts/'mobile-board.png'))
                    checks['mobile_board_opens_persistent_opportunity_without_overflow']=True
                    assert not errors
                    assert all(store.get(index)['model_status']=='NOT_RUN' for index in (1,2,3))
                    assert not any(record['sale_verified'] or record['can_send'] for record in opps.queue(include_closed=True))
                    checks['no_javascript_errors_model_processing_or_commercial_evidence']=True
                finally:
                    browser.close()
        finally:
            server.shutdown();server.server_close();worker.join(timeout=5)
    result={'scope':'LOCAL_SALES_HANDOFF_FICTIONAL_INPUTS','checks':checks,'javascript_errors':errors,
            'real_model_calls':0,'customer_messages_sent':0,'payment_or_sale_evidence':'NONE',
            'owned_server_stopped':not worker.is_alive()}
    (artifacts/'browser-checks.json').write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(result))
    return 0


if __name__=='__main__':
    raise SystemExit(main())
