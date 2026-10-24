"""Desktop/mobile local onboarding acceptance, with fictional records only."""
from __future__ import annotations
import json
import re
import shutil
import sys
import tempfile
import threading
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:sys.path.insert(0,str(ROOT))
from engine.price_marketing_review import create_server
from test_price_marketing_onboarding import setup_project


def main():
    from playwright.sync_api import expect,sync_playwright
    artifacts=ROOT/'review_artifacts/price-marketing-onboarding';artifacts.mkdir(parents=True,exist_ok=True)
    checks,errors={},[]
    with tempfile.TemporaryDirectory(prefix='price onboarding browser ') as temporary:
        store,opps,discovery,ready,projects,ready_values=setup_project(Path(temporary)/'fictional.sqlite3')
        server=create_server(store.path,0)
        worker=threading.Thread(target=server.serve_forever,kwargs={'poll_interval':0.05},daemon=True);worker.start()
        try:
            with sync_playwright() as playwright:
                executable=shutil.which('chromium') or shutil.which('google-chrome')
                browser=playwright.chromium.launch(headless=True,**({'executable_path':executable} if executable else {}))
                try:
                    context=browser.new_context(viewport={'width':1365,'height':1000},reduced_motion='reduce')
                    context.on('page',lambda page:page.on('pageerror',lambda error:errors.append(str(error))))
                    page=context.new_page();page.goto(server.session_url)
                    expect(page.locator('#project-card')).to_be_visible()
                    assert projects.bundle(1)['latest'] is None
                    expect(page.locator('#project-editing-basis')).to_contain_text('readiness 1')
                    page.locator('#save-project').click()
                    expect(page.locator('#project-notice')).to_contain_text('Draft project revision saved')
                    row=projects.bundle(1)['latest']
                    assert row['revision']==1 and row['status']=='DRAFT_BLOCKED' and not row['can_start_delivery']
                    expect(page.locator('#project-blockers')).to_contain_text('Training: recipient')
                    checks['read_does_not_create_project_and_explicit_partial_save_keeps_missing_start_gates']=True

                    page.locator('#project-form details').nth(1).locator('summary').click()
                    page.locator('#project-deliverable-0-owner').fill('Riley — fictional agency owner')
                    page.locator('#project-deliverable-0-date').fill('2026-11-02')
                    page.locator('#project-deliverable-0-dependency').fill('Fictional approved-copy review, due date to agree.')
                    page.locator('#project-form details').nth(2).locator('summary').click()
                    title='<img src=x onerror="window.unexpectedImage=true"> Fictional website'
                    page.locator('#project-project_title').fill(title)
                    page.locator('#project-training_plan').fill('Fictional owner walkthrough: intake, queue, pause and manual fallback.')
                    page.locator('#save-project').click()
                    expect(page.locator('#project-summary')).to_contain_text('revision 2')
                    row=projects.bundle(1)['latest']
                    assert row['scope']['deliverables']==['One agreed page.']
                    assert row['plan']['project_title']==title and row['plan']['deliverables'][0]['proposed_due_date']=='2026-11-02'
                    assert not page.evaluate('Boolean(window.unexpectedImage)') and page.locator('#project-card img').count()==0
                    checks['owners_dates_training_and_literal_text_save_against_read_only_scope']=True

                    page.locator('#project-form details').nth(3).locator('summary').click()
                    page.locator('#project-check-0-mode').select_option('SIMULATED_FIXTURE')
                    page.locator('#project-check-0-result').select_option('PASS_REPORTED')
                    page.locator('#save-project').click()
                    expect(page.locator('#project-notice')).to_contain_text('reported test needs owner')
                    assert projects.bundle(1)['latest']['revision']==2
                    page.locator('#project-check-0-owner').fill('Riley')
                    page.locator('#project-check-0-actual').fill('Synthetic enquiry persisted in isolated test database.')
                    page.locator('#project-check-0-reference').fill('fixture:local-scope-acceptance')
                    page.locator('#save-project').click()
                    expect(page.locator('#project-summary')).to_contain_text('revision 3')
                    assert projects.bundle(1)['latest']['plan']['checks'][0]['evidence_mode']=='SIMULATED_FIXTURE'
                    assert not projects.bundle(1)['latest']['client_acceptance_verified']
                    checks['qa_report_requires_actual_evidence_and_preserves_simulated_attribution']=True

                    def lose_receipt(route):route.fetch();route.abort('failed')
                    page.locator('#project-open_items').fill('Preserve this unresolved fictional dependency.')
                    page.route('**/api/opportunities/1/project',lose_receipt)
                    page.locator('#save-project').click()
                    expect(page.locator('#project-notice')).to_contain_text('Reload saved project before another save')
                    expect(page.locator('#save-project')).to_be_disabled()
                    assert projects.bundle(1)['latest']['revision']==4
                    page.unroute('**/api/opportunities/1/project',lose_receipt)
                    page.locator('#reload-project').click()
                    expect(page.locator('#project-summary')).to_contain_text('revision 4')
                    expect(page.locator('#project-open_items')).to_have_value('Preserve this unresolved fictional dependency.')
                    assert len(projects.bundle(1)['history'])==4
                    page.locator('#use-saved-project').click()
                    checks['lost_save_acknowledgement_reconciles_one_revision_without_auto_retry_or_lost_fields']=True

                    page.locator('#project-card > details').locator('summary').click()
                    page.locator('#project-snapshots').select_option('1')
                    page.locator('#view-project-snapshot').click()
                    expect(page.locator('#project-snapshot-text')).to_have_value(re.compile(r'"revision": 1'))
                    snapshot=json.loads(page.locator('#project-snapshot-text').input_value())
                    assert snapshot['plan']['checks'][0]['result']=='NOT_RUN' and snapshot['stale']
                    expect(page.locator('#project-open_items')).to_have_value('Preserve this unresolved fictional dependency.')
                    checks['historical_snapshot_keeps_original_test_state_and_does_not_replace_editing_fields']=True

                    page.locator('#project-open_items').fill('Keep these notes while readiness is revised.')
                    ready_values['expected_revision']=1;ready_values['readiness']['intake']['baseline']='Revised fictional baseline, not measured.'
                    ready.save(1,**ready_values)
                    page.locator('#save-project').click()
                    expect(page.locator('#project-notice')).to_contain_text('source changed')
                    assert projects.bundle(1)['latest']['revision']==4
                    page.locator('#reload-project').click()
                    expect(page.locator('#project-summary')).to_contain_text('STALE')
                    expect(page.locator('#project-open_items')).to_have_value('Keep these notes while readiness is revised.')
                    page.locator('#load-project-template').click()
                    expect(page.locator('#project-editing-basis')).to_contain_text('readiness 2')
                    expect(page.locator('#project-open_items')).to_have_value('')
                    page.locator('#save-project').click()
                    expect(page.locator('#project-summary')).to_contain_text('revision 5')
                    assert projects.bundle(1)['latest']['readiness_id']==ready.bundle(1)['latest']['id']
                    assert not projects.bundle(1)['latest']['stale']
                    checks['revised_readiness_requires_explicit_current_basis_and_preserves_prior_revisions']=True

                    page.reload()
                    expect(page.locator('#project-summary')).to_contain_text('revision 5')
                    assert len(projects.bundle(1)['history'])==5
                    page.locator('#project-card').screenshot(path=str(artifacts/'desktop-draft.png'))
                    page.locator('#project-form details').nth(2).locator('summary').click()
                    page.locator('#project-open_items').fill('Keep note while source is closed.')
                    store.review(1,expected_version=2,disposition='CLOSED',owner='Riley',note='Fictional review hold.')
                    page.locator('#save-project').click()
                    expect(page.locator('#project-notice')).to_contain_text('source changed')
                    page.locator('#reload-project').click()
                    expect(page.locator('#project-summary')).to_contain_text('STALE')
                    expect(page.locator('#project-open_items')).to_have_value('Keep note while source is closed.')
                    expect(page.locator('#load-project-template')).to_be_disabled()
                    checks['closed_source_holds_new_revisions_without_losing_notes_or_claiming_delivery']=True

                    phone_context=browser.new_context(viewport={'width':390,'height':844},reduced_motion='reduce')
                    phone_context.on('page',lambda page:page.on('pageerror',lambda error:errors.append(str(error))))
                    phone=phone_context.new_page();phone.goto(server.session_url)
                    phone.locator('.opportunity-item').click()
                    expect(phone.locator('#project-summary')).to_contain_text('revision 5')
                    assert phone.evaluate('document.documentElement.scrollWidth <= innerWidth')
                    phone.locator('#project-card').screenshot(path=str(artifacts/'mobile-draft.png'))
                    phone.locator('#project-form details').nth(3).locator('summary').click()
                    expect(phone.locator('#project-check-0-mode')).to_have_value('UNTESTED')
                    phone.locator('#project-form details').nth(3).screenshot(path=str(artifacts/'mobile-qa.png'))
                    checks['mobile_restart_reads_same_blocked_project_with_usable_fields_and_no_overflow']=True
                    assert not errors and store.get(1)['model_status']=='NOT_RUN'
                    assert opps.get(1)['stage']=='DISCOVERY_TO_ARRANGE' and not projects.bundle(1)['live_start_enabled']
                    checks['no_javascript_errors_model_calls_customer_sends_or_commercial_acceptance']=True
                finally:browser.close()
        finally:
            server.shutdown();server.server_close();worker.join(timeout=5)
    result={'scope':'LOCAL_ONBOARDING_FICTIONAL_INPUTS','checks':checks,'javascript_errors':errors,'real_model_calls':0,
        'customer_messages_sent':0,'client_production_or_deployments':0,'live_client_acceptance_verified':False,'owned_server_stopped':not worker.is_alive()}
    (artifacts/'browser-checks.json').write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(result));return 0


if __name__=='__main__':raise SystemExit(main())
