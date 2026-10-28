"""Private qualification screens with fictional scope and copied local proof only."""
from __future__ import annotations
import json
from pathlib import Path
import re
import shutil
import sys
import tempfile
import threading
from unittest.mock import patch
from urllib.parse import urlsplit

ROOT=Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:sys.path.insert(0,str(ROOT))
from engine.price_marketing_qualification import QualificationStore,PROOF_SOURCES
from engine.price_marketing_review import create_server
from test_price_marketing_readiness import setup_proposal


def main():
    from playwright.sync_api import expect,sync_playwright
    artifacts=ROOT/'review_artifacts/price-marketing-qualification';artifacts.mkdir(parents=True,exist_ok=True)
    checks,errors,unexpected={},[],[]
    with tempfile.TemporaryDirectory(prefix='price qualification browser ') as temporary:
        root=Path(temporary)
        for proof in PROOF_SOURCES.values():
            target=root/proof['path'];target.parent.mkdir(parents=True,exist_ok=True);target.write_bytes((ROOT/proof['path']).read_bytes())
        store,opps,discovery,draft=setup_proposal(root/'fictional.sqlite3')
        scope=discovery.bundle(1)['latest_discovery']['discovery'];scope.update(service_kind='WEBSITE_AND_AI',problem='Fictional service business needs a clearer enquiry handoff.')
        discovery.save(1,expected_revision=1,expected_opportunity_version=1,expected_enquiry_version=2,owner='Riley',discovery=scope)
        qualification=QualificationStore(discovery,root)
        with patch('engine.price_marketing_review.QualificationStore',lambda d:QualificationStore(d,root)):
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
                    expect(page.locator('#qualification-card')).to_be_visible()
                    assert qualification.bundle(1)['latest'] is None
                    expect(page.locator('#qualification-decision')).to_have_value('NEEDS_DISCOVERY')
                    page.locator('#save-qualification').click()
                    expect(page.locator('#qualification-notice')).to_contain_text('Assessment saved locally')
                    expect(page.locator('#qualification-result')).to_contain_text('NEEDS DISCOVERY')
                    row=qualification.bundle(1)['latest'];assert row['revision']==1 and row['assessment']['baseline']['enquiry_count'] is None
                    assert 'No local proof selected' in row['brief_text'] and not row['buyer_verified']
                    expect(page.locator('#qualification-next-action')).to_contain_text(opps.get(1)['next_action'])
                    checks['unknowns_save_as_discovery_gaps_without_invented_baseline_or_new_task']=True

                    page.locator('#qualification-decision').select_option('WEBSITE_ONLY')
                    for key in ('website_need','source_access','destination_access','data_permission','scope_fits'):
                        page.locator('#qualification-signal-'+key).select_option('REPORTED_YES')
                    page.locator('#qualification-signal-repeatable_task').select_option('REPORTED_NO')
                    details={'decision_contact':'Fictional Alex · owner role unverified','source_system':'Fictional website form','destination_system':'Fictional private owner queue','review_owner':'Riley','manual_fallback':'Owner checks the original enquiry manually. No automatic customer message.','open_questions':'<img src=x onerror="window.untrustedRan=true"> Fictional notes.'}
                    for key,value in details.items():page.locator('#qualification-detail-'+key).fill(value)
                    page.locator('#qualification-page_count').fill('3')
                    page.locator('#qualification-integration_count').fill('2')
                    page.locator('#qualification-form > fieldset > details').nth(3).locator('summary').click()
                    page.locator('#qualification-proof-website_capture').check()
                    page.locator('#save-qualification').click()
                    expect(page.locator('#qualification-result')).to_contain_text('CANDIDATE UNVERIFIED')
                    row=qualification.bundle(1)['latest'];assert row['revision']==2 and row['assessment']['details']['provider']==''
                    assert not row['result']['live_readiness_verified'] and not row['can_send']
                    assert page.locator('#qualification-card img').count()==0 and page.evaluate('window.untrustedRan===undefined')
                    checks['website_only_candidate_needs_no_ai_provider_and_keeps_literal_notes_unverified']=True

                    page.locator('#qualification-decision').select_option('AI_CANDIDATE')
                    expect(page.locator('#qualification-result')).to_contain_text('Saved route: Website only')
                    expect(page.locator('#qualification-unsaved')).to_contain_text('Unsaved assessment')
                    page.locator('#qualification-signal-repeatable_task').select_option('REPORTED_YES')
                    page.locator('#qualification-signal-provider_permission').select_option('REPORTED_YES')
                    page.locator('#qualification-detail-provider').fill('Fictional local model · not connected')
                    page.locator('#qualification-form > fieldset > details').nth(1).locator('summary').click()
                    page.locator('#qualification-baseline_mode').select_option('SIMULATED_FIXTURE')
                    for key,value in {'start_date':'2026-10-01','end_date':'2026-10-07','enquiry_count':'10','median_human_response_minutes':'30','unowned_count':'11','reference':'Simulated baseline only; no customer measurements.'}.items():page.locator('#qualification-baseline_'+key).fill(value)
                    page.locator('#save-qualification').click()
                    expect(page.locator('#qualification-notice')).to_contain_text('cannot exceed')
                    assert qualification.bundle(1)['latest']['revision']==2
                    page.locator('#qualification-baseline_unowned_count').fill('2')
                    page.locator('#qualification-proof-enquiry_review').check()
                    page.locator('#save-qualification').click()
                    expect(page.locator('#qualification-result')).to_contain_text('Saved revision 3')
                    expect(page.locator('#qualification-warnings')).to_contain_text('SIMULATED_FIXTURE')
                    row=qualification.bundle(1)['latest'];assert row['result']['status']=='CANDIDATE_UNVERIFIED' and not row['buyer_verified']
                    assert 'NO LIVE AI OR SALE' in row['brief_text'] and 'SIMULATED_FIXTURE' in row['brief_text']
                    original_proof=next(p for p in row['proof_snapshots'] if p['id']=='website_capture')
                    checks['ai_candidate_keeps_reported_permissions_and_coherent_fixture_baseline_distinct_from_live_ai']=True

                    page.locator('#qualification-detail-open_questions').fill('Preserve this fictional uncertainty while reconciling a lost receipt.')
                    def lose_receipt(route):route.fetch();route.abort('failed')
                    page.route('**/api/opportunities/1/qualification',lose_receipt)
                    page.locator('#save-qualification').click()
                    expect(page.locator('#qualification-notice')).to_contain_text('no automatic retry')
                    expect(page.locator('#save-qualification')).to_be_disabled()
                    assert len(qualification.bundle(1)['history'])==4
                    page.unroute('**/api/opportunities/1/qualification',lose_receipt)
                    page.locator('#reload-qualification').click()
                    expect(page.locator('#qualification-result')).to_contain_text('Saved revision 4')
                    expect(page.locator('#qualification-detail-open_questions')).to_have_value('Preserve this fictional uncertainty while reconciling a lost receipt.')
                    assert len(qualification.bundle(1)['history'])==4
                    page.locator('#use-saved-qualification').click()
                    checks['lost_acknowledgement_reconciles_one_revision_without_losing_fields_or_auto_retry']=True

                    page.locator('#qualification-card > details').locator('summary').click()
                    page.locator('#qualification-snapshots').select_option('1')
                    page.locator('#view-qualification-snapshot').click()
                    expect(page.locator('#qualification-snapshot-text')).to_have_value(re.compile('"revision": 1'))
                    historical=json.loads(page.locator('#qualification-snapshot-text').input_value())
                    assert historical['assessment']['baseline']['enquiry_count'] is None and historical['proof_snapshots']==[]
                    expect(page.locator('#qualification-detail-provider')).to_have_value('Fictional local model · not connected')
                    checks['historical_scope_assessment_and_proof_do_not_replace_current_editing_fields']=True

                    scope['problem']='A revised fictional problem requiring fresh review.'
                    discovery.save(1,expected_revision=2,expected_opportunity_version=1,expected_enquiry_version=2,owner='Riley',discovery=scope)
                    page.locator('#save-qualification').click()
                    expect(page.locator('#qualification-notice')).to_contain_text('scope/proof changed')
                    page.locator('#reload-qualification').click()
                    expect(page.locator('#qualification-result')).to_contain_text('STALE')
                    expect(page.locator('#save-qualification')).to_be_disabled()
                    page.locator('#reset-qualification').click()
                    expect(page.locator('#qualification-editing-basis')).to_contain_text('revision 3')
                    expect(page.locator('#qualification-decision')).to_have_value('NEEDS_DISCOVERY')
                    page.locator('#save-qualification').click()
                    expect(page.locator('#qualification-result')).to_contain_text('Saved revision 5')
                    checks['changed_discovery_holds_old_assessment_until_explicit_current_blank_review']=True

                    proof_path=root/PROOF_SOURCES['website_capture']['path'];proof=json.loads(proof_path.read_text());proof['verified_at_utc']='2026-10-26T00:00:00+00:00';proof_path.write_text(json.dumps(proof))
                    page.reload();expect(page.locator('#qualification-result')).to_contain_text('STALE')
                    expect(page.locator('#save-qualification')).to_be_disabled()
                    old=qualification.snapshot(1,3);assert next(p for p in old['proof_snapshots'] if p['id']=='website_capture')['sha256']==original_proof['sha256']
                    assert next(p for p in qualification.bundle(1)['proofs'] if p['id']=='website_capture')['sha256']!=original_proof['sha256']
                    checks['changed_proof_hash_holds_earlier_brief_and_retains_original_selected_reference']=True

                    proof_path.write_text('{}');page.reload()
                    page.locator('#reset-qualification').click()
                    page.locator('#qualification-form > fieldset > details').nth(3).locator('summary').click()
                    expect(page.locator('#qualification-proof-website_capture')).to_be_disabled()
                    expect(page.locator('#qualification-proofs')).to_contain_text('unavailable')
                    page.locator('#save-qualification').click()
                    expect(page.locator('#qualification-result')).to_contain_text('Saved revision 6')
                    assert qualification.bundle(1)['latest']['proof_snapshots']==[]
                    checks['invalid_unavailable_proof_is_not_selectable_but_partial_discovery_can_continue']=True

                    page.locator('#qualification-card').screenshot(path=str(artifacts/'desktop.png'))
                    page.reload();expect(page.locator('#qualification-result')).to_contain_text('Saved revision 6')
                    page.set_viewport_size({'width':390,'height':844})
                    assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
                    page.locator('#qualification-card').screenshot(path=str(artifacts/'mobile.png'))
                    checks['persistent_qualification_and_internal_brief_fit_mobile_without_overflow']=True

                    old_token=server.session_token
                    server.shutdown();server.server_close();worker.join(timeout=3)
                    with patch('engine.price_marketing_review.QualificationStore',lambda d:QualificationStore(d,root)):
                        server=create_server(store.path,0)
                    worker=threading.Thread(target=server.serve_forever,kwargs={'poll_interval':.05},daemon=True);worker.start()
                    page.goto(server.session_url)
                    expect(page.locator('#qualification-result')).to_contain_text('Saved revision 6')
                    assert server.session_token!=old_token and len(qualification.bundle(1)['history'])==6
                    checks['server_restart_restores_same_assessment_history_with_a_new_private_session']=True

                    store.review(1,expected_version=2,disposition='CLOSED',owner='Riley',note='Fictional source hold.')
                    page.locator('#reload-qualification').click()
                    expect(page.locator('#qualification-summary')).to_contain_text('Source changed')
                    expect(page.locator('#save-qualification')).to_be_disabled();expect(page.locator('#reset-qualification')).to_be_disabled()
                    assert not errors and not unexpected and store.get(1)['model_status']=='NOT_RUN'
                    assert not opps.get(1)['sale_verified'] and discovery.draft(draft['id'])['body_sha256']==draft['body_sha256']
                    checks['closed_source_holds_new_assessments_with_no_js_errors_model_sends_or_commercial_change']=True
                finally:browser.close()
        finally:server.shutdown();server.server_close();worker.join(timeout=3)
    result=dict(scope='LOCAL_QUALIFICATION_FICTIONAL_INPUTS',checks=checks,javascript_errors=errors,unexpected_requests=unexpected,real_model_calls=0,customer_messages_sent=0,quotes_prices_or_payments_changed=0,public_deployments=0,live_buyer_validation=False,owned_test_server_stopped=not worker.is_alive())
    (artifacts/'browser-checks.json').write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(result));return 0


if __name__=='__main__':raise SystemExit(main())
