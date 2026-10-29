"""Local readiness UI acceptance with fictional proposal and operator references."""
from __future__ import annotations

import json
import shutil
import sys
import tempfile
import threading
import uuid
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:sys.path.insert(0,str(ROOT))

from engine.price_marketing_review import create_server
from engine.price_marketing_readiness import ReadinessStore, COMMERCIAL_TEXT, INTAKE_TEXT
from test_price_marketing_readiness import setup_proposal


def main():
    from playwright.sync_api import expect,sync_playwright
    artifacts=ROOT/'review_artifacts/price-marketing-readiness';artifacts.mkdir(parents=True,exist_ok=True)
    checks,errors={},[]
    with tempfile.TemporaryDirectory(prefix='price readiness browser ') as temporary:
        store,opps,discovery,draft=setup_proposal(Path(temporary)/'fictional.sqlite3')
        readiness=ReadinessStore(discovery);server=create_server(store.path,0)
        worker=threading.Thread(target=server.serve_forever,kwargs={'poll_interval':0.05},daemon=True);worker.start()
        try:
            with sync_playwright() as playwright:
                executable=shutil.which('chromium') or shutil.which('google-chrome')
                browser=playwright.chromium.launch(headless=True,**({'executable_path':executable} if executable else {}))
                try:
                    context=browser.new_context(viewport={'width':1365,'height':1000},reduced_motion='reduce')
                    context.on('page',lambda page:page.on('pageerror',lambda error:errors.append(str(error))))
                    page=context.new_page();page.goto(server.session_url)
                    expect(page.locator('#readiness-card')).to_be_visible()
                    expect(page.locator('#check-readiness')).to_be_disabled()
                    expect(page.locator('#ready-setup_fee_cents')).to_have_value('')
                    page.locator('#save-readiness').click()
                    expect(page.locator('#readiness-notice')).to_contain_text('Readiness revision saved locally')
                    assert readiness.bundle(1)['latest']['proposal_sha256']==draft['body_sha256']
                    expect(page.locator('#readiness-blockers')).to_contain_text('Proposed amount required before work')
                    assert not readiness.bundle(1)['latest']['can_start_delivery']
                    checks['partial_record_binds_proposal_without_assumed_price_or_verified_gates']=True

                    for index in (0,1):page.locator('#readiness-form details').nth(index).locator('summary').click()
                    for key in COMMERCIAL_TEXT:page.locator('#ready-'+key).fill('Fictional reference: '+key)
                    for key in INTAKE_TEXT:page.locator('#ready-'+key).fill('Fictional intake: '+key)
                    page.locator('#ready-setup_fee_cents').fill('123.456')
                    page.locator('#ready-monthly_support_cents').fill('0.00')
                    page.locator('#ready-amount_due_cents').fill('61.72')
                    page.locator('#save-readiness').click()
                    expect(page.locator('#readiness-notice')).to_contain_text('at most two decimal places')
                    assert readiness.bundle(1)['latest']['revision']==1
                    page.locator('#ready-setup_fee_cents').fill('123.45')
                    page.locator('#save-readiness').click()
                    expect(page.locator('#readiness-summary')).to_contain_text('Readiness revision 2')
                    value=readiness.bundle(1)['latest']
                    assert value['readiness']['commercial']['setup_fee_cents']==12345
                    assert value['readiness']['commercial']['amount_due_cents']==6172
                    assert value['missing_fields']==[] and not value['payment_verified']
                    checks['proposed_amounts_are_exact_cents_and_entered_references_stay_unverified']=True

                    page.locator('#check-readiness').click()
                    expect(page.locator('#readiness-notice')).to_contain_text('Live delivery remains blocked')
                    result=readiness.bundle(1)['latest_check']
                    assert result['result']['evidence_mode']=='NOT_CONNECTED' and not result['simulation_complete']
                    assert not result['agreement_verified'] and not result['payment_verified'] and not result['can_start_delivery']
                    expect(page.locator('#readiness-check-state')).to_contain_text('gates remain blocked')
                    checks['explicit_evidence_check_records_disconnected_sources_without_release']=True

                    def lose_receipt(route):route.fetch();route.abort('failed')
                    page.locator('#ready-baseline').fill('Fictional baseline explicitly not measured.')
                    page.route('**/api/opportunities/1/readiness',lose_receipt)
                    page.locator('#save-readiness').click()
                    expect(page.locator('#readiness-notice')).to_contain_text('Reload saved readiness')
                    expect(page.locator('#save-readiness')).to_be_disabled()
                    expect(page.locator('#ready-baseline')).to_have_value('Fictional baseline explicitly not measured.')
                    assert readiness.bundle(1)['latest']['revision']==3
                    page.unroute('**/api/opportunities/1/readiness',lose_receipt)
                    page.locator('#reload-readiness').click()
                    expect(page.locator('#readiness-summary')).to_contain_text('Readiness revision 3')
                    assert len(readiness.bundle(1)['history'])==3
                    page.locator('#use-saved-readiness').click()
                    expect(page.locator('#check-readiness')).to_be_enabled()
                    checks['lost_revision_receipt_preserves_fields_and_reconciles_one_record']=True

                    before=len(readiness.bundle(1)['check_history'])
                    page.route('**/api/opportunities/1/readiness-check',lose_receipt)
                    page.locator('#check-readiness').click()
                    expect(page.locator('#check-readiness')).to_be_disabled()
                    expect(page.locator('#readiness-notice')).to_contain_text('No automatic retry')
                    assert len(readiness.bundle(1)['check_history'])==before+1
                    page.unroute('**/api/opportunities/1/readiness-check',lose_receipt)
                    page.locator('#reload-readiness').click()
                    expect(page.locator('#readiness-check-state')).to_contain_text('gates remain blocked')
                    assert len(readiness.bundle(1)['check_history'])==before+1
                    checks['lost_check_acknowledgement_is_read_back_without_redispatch']=True

                    class Crash(BaseException):pass
                    class CrashSource:
                        def observe(self,*_args):raise Crash()
                    try:readiness.check(1,expected_revision=3,owner='Riley',check_key=str(uuid.uuid4()),observer=CrashSource())
                    except Crash:pass
                    page.reload()
                    expect(page.locator('#readiness-check-state')).to_contain_text('running or unconfirmed')
                    before=len(readiness.bundle(1)['check_history'])
                    assert readiness.bundle(1)['latest_check']['status']=='RUNNING'
                    page.locator('#check-readiness').click()
                    expect(page.locator('#readiness-check-state')).to_contain_text('gates remain blocked')
                    assert len(readiness.bundle(1)['check_history'])==before+1
                    checks['interrupted_check_remains_visible_until_explicit_new_check']=True
                    page.locator('#readiness-card .readiness-gates').screenshot(path=str(artifacts/'desktop-gates.png'))

                    page.locator('#readiness-unresolved').fill('Preserve this internal issue while reloading.')
                    store.review(1,expected_version=2,disposition='NEEDS_INFORMATION',owner='Other reviewer',note='Fictional source changed.')
                    page.locator('#save-readiness').click()
                    expect(page.locator('#readiness-notice')).to_contain_text('Reload saved readiness')
                    expect(page.locator('#save-readiness')).to_be_disabled()
                    expect(page.locator('#readiness-unresolved')).to_have_value('Preserve this internal issue while reloading.')
                    page.locator('#reload-readiness').click()
                    expect(page.locator('#readiness-summary')).to_contain_text('STALE')
                    expect(page.locator('#readiness-unresolved')).to_have_value('Preserve this internal issue while reloading.')
                    assert readiness.bundle(1)['latest']['stale']
                    checks['changed_source_holds_stale_record_without_discarding_edits']=True

                    phone_context=browser.new_context(viewport={'width':390,'height':844},reduced_motion='reduce')
                    phone_context.on('page',lambda page:page.on('pageerror',lambda error:errors.append(str(error))))
                    phone=phone_context.new_page();phone.goto(server.session_url)
                    expect(phone.locator('#readiness-summary')).to_contain_text('Readiness revision 3')
                    assert phone.evaluate('document.documentElement.scrollWidth <= innerWidth')
                    phone.locator('#readiness-card .readiness-gates').screenshot(path=str(artifacts/'mobile-gates.png'))
                    phone.locator('#readiness-form details').first.locator('summary').click()
                    expect(phone.locator('#ready-setup_fee_cents')).to_have_value('123.45')
                    phone.locator('#readiness-form').screenshot(path=str(artifacts/'mobile-form.png'))
                    checks['mobile_readiness_persists_exact_values_without_overflow']=True
                    assert not errors
                    assert opps.get(1)['stage']=='DISCOVERY_TO_ARRANGE' and store.get(1)['model_status']=='NOT_RUN'
                    assert discovery.draft(draft['id'])['price_status']=='NOT_QUOTED'
                    assert not readiness.bundle(1)['live_release_enabled']
                    checks['no_javascript_errors_model_calls_price_approval_or_commercial_completion']=True
                finally:browser.close()
        finally:
            server.shutdown();server.server_close();worker.join(timeout=5)
    result={'scope':'LOCAL_READINESS_FICTIONAL_INPUTS','checks':checks,'javascript_errors':errors,'real_model_calls':0,
        'customer_messages_sent':0,'charge_or_delivery_actions':0,'live_commercial_evidence_verified':False,'owned_server_stopped':not worker.is_alive()}
    (artifacts/'browser-checks.json').write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(result));return 0


if __name__=='__main__':raise SystemExit(main())
