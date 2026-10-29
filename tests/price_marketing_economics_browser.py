"""Actual local internal-costing screens. Fictional scopes, no model/quote/send."""
from __future__ import annotations
import json
import re
from pathlib import Path
import shutil
import sys
import tempfile
import threading
from unittest.mock import patch
from urllib.parse import urlsplit

ROOT=Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:sys.path.insert(0,str(ROOT))
from engine.price_marketing_economics import CATALOG,EconomicsStore
from engine.price_marketing_review import create_server
from test_price_marketing_readiness import setup_proposal


def main():
    from playwright.sync_api import expect,sync_playwright
    artifacts=ROOT/'review_artifacts/price-marketing-economics';artifacts.mkdir(parents=True,exist_ok=True)
    checks,errors,unexpected={},[],[]
    with tempfile.TemporaryDirectory(prefix='price economics browser ') as temporary:
        root=Path(temporary);catalog=root/'offers.json';catalog.write_bytes(CATALOG.read_bytes())
        store,opps,discovery,draft=setup_proposal(root/'fictional.sqlite3');economics=EconomicsStore(discovery,catalog)
        with patch('engine.price_marketing_review.EconomicsStore',lambda d:EconomicsStore(d,catalog)):
            server=create_server(store.path,0)
        worker=threading.Thread(target=server.serve_forever,kwargs={'poll_interval':.05},daemon=True);worker.start()
        try:
            with sync_playwright() as playwright:
                executable=shutil.which('chromium') or shutil.which('google-chrome')
                browser=playwright.chromium.launch(headless=True,**({'executable_path':executable} if executable else {}))
                try:
                    context=browser.new_context(viewport={'width':1365,'height':1000},reduced_motion='reduce')
                    context.on('page',lambda page:page.on('pageerror',lambda error:errors.append(str(error))))
                    def observe(request):
                        url=urlsplit(request.url)
                        if url.scheme in {'http','https'} and (url.hostname!='127.0.0.1' or url.port!=server.server_port):unexpected.append(request.url)
                    context.on('request',observe)
                    page=context.new_page();page.goto(server.session_url)
                    expect(page.locator('#economics-card')).to_be_visible()
                    expect(page.locator('#economics-offer')).to_have_value('website_starter')
                    assert page.locator('#economics-offer option').count()==2
                    expect(page.locator('#economics-offer-scope')).to_contain_text('Up to four pages')
                    assert economics.bundle(1)['latest'] is None
                    page.locator('#save-economics').click()
                    expect(page.locator('#economics-notice')).to_contain_text('Internal estimate saved')
                    expect(page.locator('#economics-result')).to_contain_text('$1,900.00')
                    expect(page.locator('#economics-result')).to_contain_text('$760.00')
                    row=economics.bundle(1)['latest'];assert row['revision']==1 and not row['price_approved']
                    assert discovery.draft(draft['id'])['body_sha256']==draft['body_sha256']
                    checks['bounded_options_cost_saved_scope_without_pricing_or_changing_proposal']=True

                    page.locator('#economics-offer').select_option('website_care')
                    page.locator('#reset-economics').click()
                    expect(page.locator('#economics-offer')).to_have_value('website_care')
                    expect(page.locator('#economics-offer-scope')).to_contain_text('Optional bounded website care')
                    expect(page.locator('#economics-result')).to_contain_text('Saved result: Scoped business website starter · one-time scope')
                    page.locator('#economics-offer').select_option('website_starter')
                    checks['unsaved_option_changes_keep_saved_offer_and_billing_period_attribution']=True

                    page.locator('#economics-form > fieldset > details').nth(1).locator('summary').click()
                    page.locator('#economics-processing_fee_bp').fill('2.90')
                    page.locator('#economics-fixed_fees_cents').fill('0.30')
                    page.locator('#economics-review_price_cents').fill('1000.00')
                    expect(page.locator('#economics-unsaved')).to_contain_text('Unsaved inputs')
                    page.locator('#economics-form > fieldset > details').nth(2).locator('summary').click()
                    page.locator('#economics-mix-website_starter').fill('2')
                    page.locator('#economics-mix-ai_care').fill('10')
                    page.locator('#save-economics').click()
                    expect(page.locator('#economics-result')).to_contain_text('Saved revision 2')
                    expect(page.locator('#economics-result')).to_contain_text('21.07%')
                    expect(page.locator('#economics-result')).to_contain_text('OVER CAPACITY')
                    expect(page.locator('#economics-warnings')).to_contain_text('below the modeled target')
                    row=economics.bundle(1)['latest'];assert row['result']['processing_fees_cents']==2930 and row['result']['capacity']['remaining_minutes']==-240
                    checks['entered_price_fees_low_margin_and_hypothetical_overcapacity_are_visible']=True

                    page.locator('#economics-review_price_cents').fill('1250.00')
                    def lose_receipt(route):route.fetch();route.abort('failed')
                    page.route('**/api/opportunities/1/economics',lose_receipt)
                    page.locator('#save-economics').click()
                    expect(page.locator('#economics-notice')).to_contain_text('no automatic retry')
                    expect(page.locator('#save-economics')).to_be_disabled()
                    assert len(economics.bundle(1)['history'])==3
                    page.unroute('**/api/opportunities/1/economics',lose_receipt)
                    page.locator('#reload-economics').click()
                    expect(page.locator('#economics-result')).to_contain_text('Saved revision 3')
                    expect(page.locator('#economics-review_price_cents')).to_have_value('1250.00')
                    assert len(economics.bundle(1)['history'])==3
                    page.locator('#use-saved-economics').click()
                    checks['lost_save_receipt_reconciles_one_immutable_revision_and_preserves_inputs']=True

                    page.locator('#economics-card > details').locator('summary').click()
                    page.locator('#economics-snapshots').select_option('1')
                    page.locator('#view-economics-snapshot').click()
                    expect(page.locator('#economics-snapshot-text')).to_have_value(re.compile('"revision": 1'))
                    original=json.loads(page.locator('#economics-snapshot-text').input_value())
                    assert original['assumptions']['review_price_cents'] is None
                    expect(page.locator('#economics-review_price_cents')).to_have_value('1250.00')
                    checks['historical_scope_catalog_and_costs_do_not_replace_editing_inputs']=True

                    notes=discovery.bundle(1)['latest_discovery']['discovery'];notes['deliverables']=['Changed fictional page scope for re-estimation.']
                    discovery.save(1,expected_revision=1,expected_opportunity_version=1,expected_enquiry_version=2,owner='Riley',discovery=notes)
                    page.locator('#save-economics').click()
                    expect(page.locator('#economics-notice')).to_contain_text('scope changed')
                    page.locator('#reload-economics').click()
                    expect(page.locator('#economics-result')).to_contain_text('STALE')
                    expect(page.locator('#save-economics')).to_be_disabled()
                    expect(page.locator('#economics-review_price_cents')).to_have_value('1250.00')
                    page.locator('#reset-economics').click()
                    expect(page.locator('#economics-editing-basis')).to_contain_text('revision 2')
                    page.locator('#save-economics').click()
                    expect(page.locator('#economics-result')).to_contain_text('Saved revision 4')
                    assert economics.bundle(1)['latest']['discovery_revision']==2
                    checks['changed_scope_holds_old_costing_until_explicit_current_basis_reload']=True

                    changed=json.loads(catalog.read_text());changed['offers']['website_starter']['direct_tools_cents']=6100
                    changed['offers']['website_starter']['name']='<img src=x onerror="window.untrustedRan=true"> Internal template'
                    changed['offers']['website_starter']['tasks'][0].update(id='revised_scope',label='Revised scope effort',minutes=120)
                    catalog.write_text(json.dumps(changed))
                    page.reload()
                    expect(page.locator('#economics-result')).to_contain_text('STALE')
                    expect(page.locator('#save-economics')).to_be_disabled()
                    page.locator('#use-saved-economics').click()
                    expect(page.locator('#economics-task-discovery')).to_have_value('1.5')
                    assert page.locator('#economics-task-revised_scope').count()==0
                    expect(page.locator('#economics-task-discovery')).to_be_disabled()
                    expect(page.locator('#economics-offer-scope')).to_contain_text('Scoped business website starter')
                    page.locator('#reset-economics').click()
                    expect(page.locator('#economics-task-revised_scope')).to_have_value('2')
                    expect(page.locator('#economics-offer-scope')).to_contain_text('<img src=x')
                    assert page.locator('#economics-card img').count()==0 and page.evaluate('window.untrustedRan===undefined')
                    page.locator('#save-economics').click()
                    expect(page.locator('#economics-result')).to_contain_text('Saved revision 5')
                    expect(page.locator('#economics-result')).to_contain_text('$1,965.00')
                    assert economics.snapshot(1,1)['result']['modeled_target_price_cents']==190000
                    assert economics.bundle(1)['latest']['catalog_sha256']!=original['catalog_sha256']
                    checks['catalog_changes_hold_old_estimates_and_render_literal_safe_text']=True

                    page.locator('#economics-card').screenshot(path=str(artifacts/'desktop.png'))
                    page.reload()
                    expect(page.locator('#economics-result')).to_contain_text('Saved revision 5')
                    page.set_viewport_size({'width':390,'height':844})
                    assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
                    page.locator('#economics-card').screenshot(path=str(artifacts/'mobile.png'))
                    checks['saved_internal_estimates_survive_browser_reload_and_fit_mobile']=True

                    store.review(1,expected_version=2,disposition='CLOSED',owner='Riley',note='Fictional source hold.')
                    page.locator('#reload-economics').click()
                    expect(page.locator('#economics-summary')).to_contain_text('Source changed')
                    expect(page.locator('#save-economics')).to_be_disabled()
                    expect(page.locator('#reset-economics')).to_be_disabled()
                    assert not errors and not unexpected
                    assert store.get(1)['model_status']=='NOT_RUN' and not opps.get(1)['sale_verified']
                    checks['closed_source_blocks_new_estimates_with_no_model_send_charge_or_js_errors']=True
                finally:browser.close()
        finally:server.shutdown();server.server_close();worker.join(timeout=3)
    result=dict(scope='LOCAL_INTERNAL_ECONOMICS_FICTIONAL_SCOPE',checks=checks,javascript_errors=errors,unexpected_requests=unexpected,
        real_model_calls=0,customer_messages_sent=0,prices_approved=0,quotes_or_billing_changed=0,public_deployments=0,live_commercial_validation=False,owned_test_server_stopped=not worker.is_alive())
    (artifacts/'browser-checks.json').write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(result));return 0


if __name__=='__main__':raise SystemExit(main())
