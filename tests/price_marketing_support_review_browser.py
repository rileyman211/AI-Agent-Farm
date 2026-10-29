"""Monthly-review/renewal preparation with fictional counts and client details."""
from __future__ import annotations
import json
from pathlib import Path
import re
import shutil
import sys
import tempfile
import threading
from urllib.parse import urlsplit

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT));sys.path.insert(0,str(ROOT/'tests'))
from playwright.sync_api import sync_playwright,expect
from engine.price_marketing_review import create_server
from test_price_marketing_support import setup_support,case_values,case_sample
from test_price_marketing_onboarding import save_values


def run():
    output=ROOT/'review_artifacts/price-marketing-support';output.mkdir(parents=True,exist_ok=True)
    checks={};errors=[];unexpected=[];ports=set();server=None;worker=None
    with tempfile.TemporaryDirectory(prefix='price support review browser ') as directory:
        path=Path(directory)/'fictional.sqlite3';source,opps,discovery,ready,projects,ready_values,support=setup_support(path)
        case=support.save_case(1,**case_values(support))['record']
        def start():
            instance=create_server(path,0);ports.add(instance.server_port);thread=threading.Thread(target=instance.serve_forever,kwargs={'poll_interval':.05},daemon=True);thread.start();return instance,thread
        server,worker=start()
        try:
            with sync_playwright() as p:
                browser=p.chromium.launch(headless=True,executable_path=shutil.which('chromium'))
                try:
                    context=browser.new_context(viewport={'width':1365,'height':1000},reduced_motion='reduce')
                    context.on('page',lambda page:page.on('pageerror',lambda error:errors.append(str(error))))
                    def observe(request):
                        url=urlsplit(request.url)
                        if url.scheme in {'http','https'} and (url.hostname!='127.0.0.1' or url.port not in ports):unexpected.append(request.url)
                    context.on('request',observe);page=context.new_page();page.goto(server.session_url)
                    expect(page.locator('#support-review-card')).to_be_visible()
                    expect(page.locator('#support-review-result')).to_contain_text('No review saved')
                    page.locator('#save-support-review').click();expect(page.locator('#support-review-notice')).to_contain_text('Internal review saved locally')
                    first=support.bundle(1)['latest_review'];assert first['revision']==1 and first['review']['metrics']==[] and not first['measured_outcomes_verified']
                    assert first['case_snapshot'][0]['case_id']==case['case_id'] and first['case_snapshot'][0]['revision']==1
                    checks['empty_review_saves_unknown_metrics_with_exact_incident_and_project_snapshot']=True

                    page.locator('#support-review-form details summary').nth(0).click()
                    page.locator('#support-review-interpretation_limits').fill('Simulated fixture source counts only. No actual client result or causal improvement established.')
                    page.locator('#support-review-form details summary').nth(1).click();page.locator('#add-support-metric').click()
                    metric=page.locator('#support-review-metrics [data-metric]').first
                    field=lambda key:metric.locator('[data-metric-field='+key+']')
                    field('label').fill('<img src=x onerror="window.untrustedRan=true"> Fictional owner review rate')
                    page.locator('#save-support-review').click();expect(page.locator('#support-review-result')).to_contain_text('Saved review 2')
                    expect(page.locator('#support-review-metric-results')).to_contain_text('Not measured')
                    assert page.locator('#support-review-card img').count()==0 and page.evaluate('window.untrustedRan===undefined')
                    checks['unmeasured_metric_stays_blank_and_unsafe_looking_labels_render_as_text']=True

                    field('kind').select_option('RATE');field('evidence_mode').select_option('SIMULATED_FIXTURE')
                    for key,value in {'baseline_numerator':'1','baseline_denominator':'3','current_numerator':'1','current_denominator':'0','baseline_start':'2026-09-01','baseline_end':'2026-09-07','baseline_reference':'Fictional baseline source counts, no production data.','current_reference':'Fictional current-period source count only.','limits':'Simulated sample; no verified outcome or matching real client population.'}.items():field(key).fill(value)
                    page.locator('#save-support-review').click();expect(page.locator('#support-review-notice')).to_contain_text('numerator no greater than denominator')
                    assert support.bundle(1)['latest_review']['revision']==2
                    field('current_numerator').fill('0');page.locator('#save-support-review').click();expect(page.locator('#support-review-result')).to_contain_text('Saved review 3')
                    expect(page.locator('#support-review-metric-results')).to_contain_text('33.33%')
                    expect(page.locator('#support-review-metric-results')).to_contain_text('No eligible events; rate unavailable')
                    assert not support.bundle(1)['latest_review']['measured_outcomes_verified']
                    checks['reported_rate_requires_coherent_source_counts_and_zero_eligible_events_has_no_percentage']=True

                    page.locator('#support-review-form details summary').nth(2).click();page.locator('#support-review-renewal_preparation').select_option('PROPOSE_RENEWAL')
                    page.locator('#support-review-renewal_owner').fill('Fictional decision owner');page.locator('#support-review-renewal_decision_due_date').fill(page.locator('#support-review-period_end').input_value())
                    page.locator('#save-support-review').click();expect(page.locator('#support-review-notice')).to_contain_text('terms')
                    page.locator('#support-review-renewal_terms_reference').fill('Proposed bounded scope and terms for review; no contract, fee or payment accepted.')
                    page.locator('#save-support-review').click();expect(page.locator('#support-review-result')).to_contain_text('Saved review 4')
                    assert not support.bundle(1)['latest_review']['renewal_executed']
                    page.locator('#support-review-renewal_preparation').select_option('PROPOSE_OFFBOARDING');page.locator('#save-support-review').click()
                    expect(page.locator('#support-review-notice')).to_contain_text('scoped handover/access plan')
                    page.locator('#support-review-offboarding_plan').fill('Proposed client-owned export, retention and access review after separate authorization; no removal performed.')
                    page.locator('#save-support-review').click();expect(page.locator('#support-review-result')).to_contain_text('Saved review 5')
                    assert not support.bundle(1)['latest_review']['cancellation_verified']
                    checks['renewal_and_offboarding_require_owned_proposed_terms_or_plan_without_execution']=True

                    page.locator('#support-review-unresolved_items').fill('Preserve this fictional unresolved item after a lost review receipt.')
                    def lose_receipt(route):route.fetch();route.abort('failed')
                    page.route('**/api/opportunities/1/support-reviews',lose_receipt);page.locator('#save-support-review').click()
                    expect(page.locator('#support-review-notice')).to_contain_text('no automatic retry');expect(page.locator('#save-support-review')).to_be_disabled()
                    assert support.bundle(1)['latest_review']['revision']==6
                    page.unroute('**/api/opportunities/1/support-reviews',lose_receipt);page.locator('#reload-support').click()
                    expect(page.locator('#support-review-result')).to_contain_text('Saved review 6')
                    expect(page.locator('#support-review-unresolved_items')).to_have_value('Preserve this fictional unresolved item after a lost review receipt.')
                    assert len(support.bundle(1)['review_history'])==6
                    checks['lost_review_confirmation_reconciles_once_with_unsaved_fields_preserved']=True

                    page.locator('#support-review-card > details summary').click();page.locator('#support-review-snapshots').select_option(str(first['id']))
                    page.locator('#view-support-review-snapshot').click();expect(page.locator('#support-review-snapshot-text')).to_have_value(re.compile('"revision": 1'))
                    historical=json.loads(page.locator('#support-review-snapshot-text').input_value());assert historical['review']['metrics']==[] and historical['case_snapshot'][0]['revision']==1
                    expect(page.locator('#support-review-renewal_preparation')).to_have_value('PROPOSE_OFFBOARDING')
                    checks['historical_review_keeps_original_unknowns_cases_and_scope_without_replacing_editor']=True

                    support.save_case(1,**case_values(support,case_key=case['case_key'],expected_revision=1,case=case_sample(state='ON_HOLD')))
                    page.locator('#reload-support').click();expect(page.locator('#support-review-result')).to_contain_text('STALE');expect(page.locator('#save-support-review')).to_be_disabled()
                    page.locator('#reset-support-review').click();expect(page.locator('#support-review-renewal_preparation')).to_have_value('UNDECIDED')
                    assert page.locator('#support-review-metrics [data-metric]').count()==0
                    page.locator('#save-support-review').click();expect(page.locator('#support-review-result')).to_contain_text('Saved review 7')
                    assert support.bundle(1)['latest_review']['case_snapshot'][0]['revision']==2
                    checks['changed_incident_holds_old_review_until_explicit_blank_current_snapshot']=True

                    values=save_values(projects);values['plan']['maintenance_plan']='Revised fictional maintenance responsibilities; no live work.';projects.save(1,**values)
                    page.locator('#reload-support').click();expect(page.locator('#support-review-result')).to_contain_text('STALE');expect(page.locator('#save-support-review')).to_be_disabled()
                    page.locator('#reset-support-review').click();page.locator('#save-support-review').click();expect(page.locator('#support-review-result')).to_contain_text('Saved review 8')
                    assert support.bundle(1)['latest_review']['project_revision_id']!=first['project_revision_id']
                    checks['changed_project_requires_current_review_binding_and_retains_prior_history']=True

                    page.set_viewport_size({'width':390,'height':844});page.locator('#support-review-card').scroll_into_view_if_needed()
                    assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth');page.locator('#support-review-card').screenshot(path=str(output/'review-mobile.png'))
                    page.set_viewport_size({'width':1365,'height':1000});page.locator('#support-review-card').screenshot(path=str(output/'review-desktop.png'))
                    server.shutdown();server.server_close();worker.join(timeout=3);server,worker=start();page.goto(server.session_url)
                    expect(page.locator('#support-review-result')).to_contain_text('Saved review 8');assert len(support.bundle(1)['review_history'])==8
                    checks['responsive_reload_and_server_restart_keep_review_and_incident_snapshots']=True

                    source.review(1,expected_version=2,disposition='CLOSED',owner='Riley',note='Fictional withdrawal; no customer action.')
                    page.locator('#reload-support').click();expect(page.locator('#support-review-summary')).to_contain_text('stale');expect(page.locator('#save-support-review')).to_be_disabled();expect(page.locator('#reset-support-review')).to_be_disabled()
                    assert support.review_revision(first['id'])['review']['metrics']==[]
                    checks['closed_source_holds_new_reviews_without_sending_renewing_cancelling_or_charging']=True
                finally:browser.close()
        finally:
            if server:server.shutdown();server.server_close()
            if worker:worker.join(timeout=3)
    assert not errors,errors
    assert not unexpected,unexpected
    report=dict(scope='LOCAL_SUPPORT_REVIEWS_FICTIONAL_INPUTS',checks=checks,javascript_errors=errors,unexpected_requests=unexpected,external_actions=0,real_model_calls=0,measured_outcomes_verified=False,renewal_executed=False,cancellation_verified=False)
    (output/'review-browser-checks.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report,indent=2));return report


if __name__=='__main__':run()
