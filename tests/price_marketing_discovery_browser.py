"""Actual local discovery/proposal UI acceptance. Fictional records; no model/sends."""
from __future__ import annotations

import json
import re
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
from engine.price_marketing_discovery import DiscoveryStore
from engine.price_marketing_review import create_server


def main():
    from playwright.sync_api import expect,sync_playwright

    artifacts=ROOT/'review_artifacts/price-marketing-discovery';artifacts.mkdir(parents=True,exist_ok=True)
    checks,errors={},[]
    with tempfile.TemporaryDirectory(prefix='price discovery browser ') as temporary:
        store=EnquiryStore(Path(temporary)/'fictional.sqlite3')
        store.ingest(dict(source='synthetic_discovery_browser',event_id='one',business_name='Fictional Website Buyer',contact_name='Alex Demo',
            email='alex@example.com',message='Please review our website enquiry route.',contact_permission=True,sensitive_data=False,data_kind='SYNTHETIC'))
        store.review(1,expected_version=1,disposition='READY_FOR_DISCOVERY',owner='Riley',note='Fictional internal review.')
        opportunities=OpportunityStore(store);opportunities.create(1,expected_enquiry_version=2,owner='Riley',next_action='Prepare scope notes.',
            next_action_due_date='2026-10-28',note='Fictional discovery preparation.')
        discovery=DiscoveryStore(opportunities)
        server=create_server(store.path,0);worker=threading.Thread(target=server.serve_forever,kwargs={'poll_interval':0.05},daemon=True);worker.start()
        try:
            with sync_playwright() as playwright:
                executable=shutil.which('chromium') or shutil.which('google-chrome')
                browser=playwright.chromium.launch(headless=True,**({'executable_path':executable} if executable else {}))
                try:
                    context=browser.new_context(viewport={'width':1365,'height':1000},reduced_motion='reduce')
                    context.on('page',lambda page:page.on('pageerror',lambda error:errors.append(str(error))))
                    page=context.new_page();page.goto(server.session_url)
                    expect(page.locator('#discovery-card')).to_be_visible()
                    expect(page.locator('#prepare-proposal')).to_be_disabled()
                    expect(page.locator('#discovery-summary')).to_contain_text('No discovery saved')
                    page.locator('#discovery-owner').fill('Riley')
                    page.locator('#disc-evidence_reference').fill('Fictional source enquiry and internal scope ideas. No actual conversation.')
                    problem='Fictional website needs an enquiry handoff. <img src=x onerror="window.untrustedRan=true">'
                    page.locator('#disc-problem').fill(problem)
                    page.locator('#discovery-form details').nth(1).locator('summary').click()
                    for key,value in {'deliverables':'One service page and a named enquiry destination.','acceptance':'Valid enquiries reach owner once.\nDestination failure does not show false success.',
                        'client_inputs':'Approved service copy and a named reviewer.','support_handoff':'Walkthrough and maintenance scope to agree.'}.items():
                        page.locator('#disc-'+key).fill(value)
                    page.locator('#save-discovery').click()
                    expect(page.locator('#discovery-notice')).to_contain_text('Discovery revision saved locally')
                    assert discovery.bundle(1)['latest_discovery']['revision']==1
                    assert not discovery.bundle(1)['latest_discovery']['conversation_verified']
                    expect(page.locator('#prepare-proposal')).to_be_enabled()
                    checks['preparation_scope_saves_without_inventing_conversation']=True

                    page.locator('#prepare-proposal').click()
                    expect(page.locator('#discovery-notice')).to_contain_text('Internal draft saved')
                    expect(page.locator('#proposal-text')).to_have_value(re.compile('PREPARATION ONLY'))
                    expect(page.locator('#proposal-text')).to_have_value(re.compile('NOT QUOTED'))
                    first=discovery.bundle(1)['latest_draft']
                    assert first['body_text']==page.locator('#proposal-text').input_value()
                    assert not first['stale'] and first['approval_status']=='NOT_APPROVED'
                    assert '$1,750' not in first['body_text'] and '$700' not in first['body_text']
                    assert page.locator('#discovery-card img').count()==0 and page.evaluate('window.untrustedRan === undefined')
                    assert opportunities.get(1)['stage']=='DISCOVERY_TO_ARRANGE'
                    checks['template_draft_is_unpriced_unapproved_source_snapshot_and_safe_text']=True

                    page.locator('#disc-problem').fill('Updated fictional operator-recorded problem.')
                    expect(page.locator('#prepare-proposal')).to_be_disabled()
                    page.locator('#disc-evidence_kind').select_option('OPERATOR_NOTES')
                    expect(page.locator('#conversation-fields')).to_be_visible()
                    page.locator('#disc-participant').fill('Fictional Alex Demo')
                    page.locator('#disc-conversation_date').fill('2026-01-01')
                    page.locator('#disc-evidence_reference').fill('Simulated conversation notes for browser acceptance only.')
                    page.locator('#save-discovery').click()
                    expect(page.locator('#discovery-summary')).to_contain_text('Saved revision 2')
                    expect(page.locator('#proposal-state')).to_contain_text('STALE')
                    expect(page.locator('#copy-proposal')).to_be_disabled()
                    page.locator('#prepare-proposal').click()
                    expect(page.locator('#discovery-notice')).to_contain_text('Internal draft saved')
                    expect(page.locator('#proposal-text')).to_have_value(re.compile('does not independently verify'))
                    second=discovery.bundle(1)['latest_draft']
                    page.locator('#proposal-history').select_option(str(first['id']))
                    expect(page.locator('#proposal-state')).to_contain_text('STALE')
                    expect(page.locator('#proposal-text')).to_have_value(first['body_text'])
                    expect(page.locator('#copy-proposal')).to_be_disabled()
                    page.locator('#proposal-history').select_option(str(second['id']))
                    expect(page.locator('#copy-proposal')).to_be_enabled()
                    checks['unsaved_edits_block_preparation_and_old_snapshots_remain_readable_stale']=True

                    page.locator('#disc-problem').fill('Preserve this discovery edit while reloading.')
                    opportunities.update(1,expected_version=1,expected_enquiry_version=2,owner='Taylor',next_action='Review revised scope.',
                        next_action_due_date='2026-10-29',note='Fictional newer opportunity version.',stage='DISCOVERY_TO_ARRANGE')
                    page.locator('#save-discovery').click()
                    expect(page.locator('#discovery-notice')).to_contain_text('Reload saved evidence')
                    expect(page.locator('#save-discovery')).to_be_disabled()
                    expect(page.locator('#disc-problem')).to_have_value('Preserve this discovery edit while reloading.')
                    page.locator('#reload-discovery').click()
                    expect(page.locator('#discovery-notice')).to_contain_text('Latest evidence loaded')
                    expect(page.locator('#disc-problem')).to_have_value('Preserve this discovery edit while reloading.')
                    expect(page.locator('#prepare-proposal')).to_be_disabled()
                    page.locator('#save-discovery').click()
                    expect(page.locator('#discovery-summary')).to_contain_text('Saved revision 3')
                    checks['stale_parent_requires_reload_preserves_edits_and_reviewed_revision']=True

                    def lose_receipt(route):
                        route.fetch();route.abort('failed')
                    page.locator('#disc-problem').fill('Saved locally with intentionally lost acknowledgement.')
                    page.route('**/api/opportunities/1/discovery',lose_receipt)
                    page.locator('#save-discovery').click()
                    expect(page.locator('#save-discovery')).to_be_disabled()
                    expect(page.locator('#discovery-notice')).to_contain_text('Reload saved evidence')
                    assert discovery.bundle(1)['latest_discovery']['revision']==4
                    page.unroute('**/api/opportunities/1/discovery',lose_receipt)
                    page.locator('#reload-discovery').click()
                    expect(page.locator('#discovery-summary')).to_contain_text('Saved revision 4')
                    assert len(discovery.bundle(1)['discovery_history'])==4
                    page.locator('#use-saved-discovery').click()
                    expect(page.locator('#prepare-proposal')).to_be_enabled()
                    checks['lost_discovery_receipt_reconciles_one_revision_without_auto_retry']=True

                    page.route('**/api/opportunities/1/proposal-draft',lose_receipt)
                    page.locator('#prepare-proposal').click()
                    expect(page.locator('#discovery-notice')).to_contain_text('Reload saved evidence')
                    expect(page.locator('#prepare-proposal')).to_be_disabled()
                    count=len(discovery.bundle(1)['draft_history'])
                    page.unroute('**/api/opportunities/1/proposal-draft',lose_receipt)
                    page.locator('#reload-discovery').click()
                    expect(page.locator('#proposal-state')).to_contain_text('Current input snapshot')
                    assert len(discovery.bundle(1)['draft_history'])==count
                    page.locator('#use-saved-discovery').click()
                    page.locator('#copy-proposal').click()
                    expect(page.locator('#discovery-notice')).to_contain_text('Internal draft')
                    checks['lost_draft_receipt_reconciles_existing_snapshot_and_copy_is_preparation_only']=True
                    page.locator('#discovery-card').screenshot(path=str(artifacts/'desktop-discovery.png'))
                    page.locator('.proposal-preparation').screenshot(path=str(artifacts/'desktop-proposal.png'))

                    store.review(1,expected_version=2,disposition='CLOSED',owner='Riley',note='Fictional source closure; do not arrange contact.')
                    page.locator('#copy-proposal').click()
                    expect(page.locator('#discovery-notice')).to_contain_text('Copy is held')
                    expect(page.locator('#copy-proposal')).to_be_disabled()
                    page.locator('#refresh').click()
                    expect(page.locator('#proposal-state')).to_contain_text('STALE')
                    expect(page.locator('#copy-proposal')).to_be_disabled()
                    expect(page.locator('#prepare-proposal')).to_be_disabled()
                    checks['source_closure_stales_draft_and_holds_preparation_controls']=True

                    phone_context=browser.new_context(viewport={'width':390,'height':844},reduced_motion='reduce')
                    phone_context.on('page',lambda page:page.on('pageerror',lambda error:errors.append(str(error))))
                    phone=phone_context.new_page();phone.goto(server.session_url)
                    expect(phone.locator('#opportunity-list button')).to_be_visible();phone.locator('#opportunity-list button').click()
                    expect(phone.locator('#discovery-summary')).to_contain_text('Saved revision 4')
                    assert phone.evaluate('document.documentElement.scrollWidth <= innerWidth')
                    phone.locator('.proposal-preparation').screenshot(path=str(artifacts/'mobile-proposal.png'))
                    assert not errors and store.get(1)['model_status']=='NOT_RUN'
                    assert not discovery.bundle(1)['latest_discovery']['conversation_verified']
                    assert not discovery.bundle(1)['latest_draft']['payment_verified']
                    checks['mobile_persistence_no_overflow_or_javascript_errors_and_no_live_evidence']=True
                finally:
                    browser.close()
        finally:
            server.shutdown();server.server_close();worker.join(timeout=5)
    result={'scope':'LOCAL_DISCOVERY_PROPOSAL_FICTIONAL_INPUTS','checks':checks,'javascript_errors':errors,
            'real_model_calls':0,'customer_messages_sent':0,'conversation_payment_or_sale_verified':False,
            'owned_server_stopped':not worker.is_alive()}
    (artifacts/'browser-checks.json').write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(result));return 0


if __name__=='__main__':
    raise SystemExit(main())
