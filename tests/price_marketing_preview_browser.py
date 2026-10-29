"""Connected website-to-project acceptance through real local browser screens.

Default mode owns an isolated temporary preview. exercise() can also verify an
already running test preview with a separately selected fictional business name.
No live model, client, agreement, payment or release evidence is created.
"""
from __future__ import annotations

import json
from pathlib import Path
import shutil
import sys
import tempfile
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from tools.price_marketing_preview import ConnectedPreview
from engine.price_marketing_enquiries import EnquiryStore
from engine.price_marketing_opportunities import OpportunityStore
from engine.price_marketing_discovery import DiscoveryStore
from engine.price_marketing_readiness import ReadinessStore
from engine.price_marketing_onboarding import OnboardingStore


def exercise(browser, app, artifacts, business='Fictional Connected Acceptance'):
    from playwright.sync_api import expect
    checks, errors, unexpected = {}, [], []
    artifacts.mkdir(parents=True, exist_ok=True)
    context = browser.new_context(viewport={'width': 1365, 'height': 1000}, reduced_motion='reduce')
    context.on('page', lambda page: page.on('pageerror', lambda error: errors.append(str(error))))
    allowed = {urlsplit(app.website_url).port, urlsplit(app.review_url).port}
    def record_request(request):
        url = urlsplit(request.url)
        if url.scheme in {'http', 'https'} and (url.hostname != '127.0.0.1' or url.port not in allowed):
            unexpected.append(request.url)
    context.on('request', record_request)
    try:
        page = context.new_page()
        page.goto(app.website_url + 'websites.html')
        page.locator('main [data-service-cta]').first.click()
        expect(page.locator('#interest')).to_have_value('Website build or improvement')
        expect(page.locator('#capture-mode')).to_contain_text('Local preview')
        assert not page.locator('[name=followup]').is_checked()
        page.locator('[name=name]').fill('Alex Fictional')
        page.locator('[name=business]').fill(business)
        page.locator('[name=email]').fill('alex@example.com')
        page.locator('[name=challenge]').fill('Fictional connected test: route service enquiries to an accountable owner.')
        page.locator('[name=followup]').check()
        page.locator('#submit-enquiry').click()
        expect(page.locator('#form-status')).to_contain_text('Saved to the local owner-review queue')
        page.screenshot(path=str(artifacts / 'website-receipt.png'))
        checks['service_cta_submits_fictional_enquiry_with_explicit_consent'] = True

        owner = context.new_page()
        owner.goto(app.review_url)
        owner.locator('#queue-list button').filter(has_text=business).click()
        expect(owner.locator('#business-name')).to_have_text(business)
        owner.locator('#owner').fill('Riley')
        owner.locator('#disposition').select_option('READY_FOR_DISCOVERY')
        owner.locator('#note').fill('Fictional end-to-end acceptance only. No contact, buyer validation or sale.')
        owner.locator('#save').click()
        expect(owner.locator('#notice')).to_contain_text('Decision saved locally')
        checks['original_enquiry_reaches_private_review_and_owner_decision_persists'] = True

        owner.locator('#sales-owner').fill('Riley')
        owner.locator('#sales-due').fill('2026-10-28')
        owner.locator('#sales-action').fill('Review fictional page scope and acceptance cases.')
        owner.locator('#sales-note').fill('Fictional test opportunity; no buyer conversation or verified sale.')
        owner.locator('#sales-save').click()
        expect(owner.locator('#sales-notice')).to_contain_text('Opportunity saved locally')
        checks['owner_review_creates_owned_opportunity_with_next_action'] = True

        owner.locator('#discovery-owner').fill('Riley')
        owner.locator('#disc-service_kind').select_option('WEBSITE')
        owner.locator('#disc-evidence_reference').fill('Fictional test enquiry; internal preparation, no conversation.')
        owner.locator('#disc-problem').fill('Fictional site needs a reliable enquiry handoff.')
        owner.locator('#discovery-form details').nth(1).locator('summary').click()
        for key, value in {
            'deliverables': 'One agreed service page and local enquiry-to-owner handoff.',
            'acceptance': 'A valid enquiry reaches owner review once.\nSaved decisions survive restart.',
            'client_inputs': 'Approved copy, content rights and a named reviewer still required.',
            'support_handoff': 'Owner walkthrough and written maintenance scope still to agree.',
        }.items():
            owner.locator('#disc-' + key).fill(value)
        owner.locator('#save-discovery').click()
        expect(owner.locator('#discovery-notice')).to_contain_text('Discovery revision saved locally')
        owner.locator('#prepare-proposal').click()
        expect(owner.locator('#discovery-notice')).to_contain_text('Internal draft saved')
        text = owner.locator('#proposal-text').input_value()
        assert 'PREPARATION ONLY' in text and 'NOT QUOTED' in text
        checks['discovery_scope_produces_unpriced_unapproved_internal_proposal'] = True

        owner.locator('#save-readiness').click()
        expect(owner.locator('#readiness-notice')).to_contain_text('Readiness revision saved locally')
        owner.locator('#check-readiness').click()
        expect(owner.locator('#readiness-notice')).to_contain_text('Live delivery remains blocked')
        expect(owner.locator('#readiness-check-state')).to_contain_text('gates remain blocked')
        checks['proposal_bound_readiness_keeps_missing_agreement_payment_intake_blocked'] = True

        expect(owner.locator('#project-card')).to_be_visible()
        owner.locator('#save-project').click()
        expect(owner.locator('#project-notice')).to_contain_text('Draft project revision saved')
        expect(owner.locator('#project-summary')).to_contain_text('DELIVERY BLOCKED')
        owner.locator('#project-card').screenshot(path=str(artifacts / 'draft-project.png'))
        checks['saved_scope_reaches_draft_onboarding_without_starting_delivery'] = True

        owner.reload()
        owner.locator('.opportunity-item').filter(has_text=business).click()
        expect(owner.locator('#project-summary')).to_contain_text('revision 1')
        expect(owner.locator('#sales-action')).to_have_value('Review fictional page scope and acceptance cases.')
        owner.screenshot(path=str(artifacts / 'owner-workspace.png'))
        checks['browser_reload_retains_connected_opportunity_readiness_and_project'] = True

        page.goto(app.website_url)
        page.set_viewport_size({'width': 390, 'height': 844})
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
        page.screenshot(path=str(artifacts / 'website-mobile.png'))
        owner.set_viewport_size({'width': 390, 'height': 844})
        assert owner.evaluate('document.documentElement.scrollWidth <= innerWidth')
        checks['customer_and_owner_screens_fit_mobile_viewport'] = True
        assert not errors and not unexpected
        checks['no_javascript_errors_remote_requests_or_outgoing_actions'] = True
    finally:
        context.close()
    return dict(scope='LOCAL_CONNECTED_BROWSER_FICTIONAL_INPUT', checks=checks,
                javascript_errors=errors, unexpected_requests=unexpected, real_model_calls=0,
                customer_messages_sent=0, payments_or_deployments=0, live_client_acceptance_verified=False)


def main():
    from playwright.sync_api import expect, sync_playwright
    artifacts = ROOT / 'review_artifacts/price-marketing-connected-source'
    with tempfile.TemporaryDirectory(prefix='price connected browser ') as temporary:
        db = Path(temporary) / 'fictional.sqlite3'
        app = ConnectedPreview(db, 0, 0).start()
        try:
            with sync_playwright() as playwright:
                executable = shutil.which('chromium') or shutil.which('google-chrome')
                browser = playwright.chromium.launch(headless=True, **({'executable_path': executable} if executable else {}))
                try:
                    result = exercise(browser, app, artifacts)
                    ports = app.website.server_port, app.review.server_port
                    old_token = app.review.session_token
                    app.close()
                    app = ConnectedPreview(db, *ports).start()
                    owner = browser.new_page()
                    owner.goto(app.review_url)
                    owner.locator('.opportunity-item').click()
                    expect(owner.locator('#project-summary')).to_contain_text('revision 1')
                    store = EnquiryStore(db)
                    readiness = ReadinessStore(DiscoveryStore(OpportunityStore(store)))
                    project = OnboardingStore(readiness).bundle(1)['latest']
                    assert app.review.session_token != old_token
                    assert store.get(1)['model_status'] == 'NOT_RUN'
                    assert not project['can_start_delivery'] and not project['client_acceptance_verified']
                    result['checks']['same_ports_server_restart_retains_full_funnel_and_rotates_private_session'] = True
                    owner.close()
                finally:
                    browser.close()
        finally:
            workers = list(app.threads)
            app.close()
        result['owned_test_servers_stopped'] = all(not worker.is_alive() for worker in workers)
    (artifacts / 'browser-checks.json').write_text(json.dumps(result, indent=2) + '\n')
    print(json.dumps(result))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
