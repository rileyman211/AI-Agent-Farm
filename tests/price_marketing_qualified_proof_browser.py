"""Finite local owner acceptance for new proof choices and exact unsent drafts."""
from __future__ import annotations

import json
from pathlib import Path
import shutil
import sys
import tempfile
import threading
from urllib.parse import urlsplit
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT/'tests'))
from playwright.sync_api import expect, sync_playwright
from engine.price_marketing_qualification import QualificationStore, PROOF_SOURCES
from engine.price_marketing_review import create_server
from test_price_marketing_messages import setup_messages
from test_price_marketing_qualification import copy_proofs


def run():
    output = ROOT/'review_artifacts/price-marketing-qualified-proof'; output.mkdir(parents=True, exist_ok=True)
    checks, errors, unexpected, ports = {}, [], [], set(); server = worker = None
    with tempfile.TemporaryDirectory(prefix='price proof owner browser ') as temporary:
        root = Path(temporary); proofs = root/'proofs'; proofs.mkdir(); copy_proofs(proofs)
        path = root/'fictional.sqlite3'
        store, opps, discovery, proposal, qualification, messages = setup_messages(path, proofs)
        with store._db() as db: db.execute('DELETE FROM price_service_qualifications')
        scope = discovery.bundle(1)['latest_discovery']['discovery']
        scope.update(service_kind='WEBSITE_AND_AI', problem='PRIVATE_INTERNAL_NOT_FOR_CUSTOMER $1750 guaranteed')
        discovery.save(1, expected_revision=1, expected_opportunity_version=1, expected_enquiry_version=2, owner='Riley', discovery=scope)
        for proof_id in ('website_delivery_qa','scoped_ai_delivery'):
            target = proofs/PROOF_SOURCES[proof_id]['path']; value = json.loads(target.read_bytes())
            value['private'] = 'PRIVATE_REPORT_alex@private.invalid_TOKEN'; target.write_text(json.dumps(value))

        def start():
            with patch('engine.price_marketing_review.QualificationStore', lambda d: QualificationStore(d, proofs)):
                instance = create_server(path, 0)
            ports.add(instance.server_port)
            thread = threading.Thread(target=instance.serve_forever, kwargs={'poll_interval':.05}, daemon=True); thread.start()
            return instance, thread

        def reset_qualification(page, ids):
            page.locator('#reset-qualification').click()
            # The evidence choices live in the fourth details within the form.
            details = page.locator('#qualification-form > fieldset > details').nth(3)
            if details.get_attribute('open') is None: details.locator('summary').click()
            for proof_id in ids: page.locator('#qualification-proof-'+proof_id).check()
            page.locator('#save-qualification').click()
            expect(page.locator('#qualification-notice')).to_contain_text('Assessment saved locally')

        def prepare(page):
            page.locator('#reset-messages').click(); page.locator('#messages-proof').check()
            page.locator('#messages-kind').select_option('DISCOVERY_INVITATION')
            page.locator('#prepare-message').click()
            expect(page.locator('#messages-notice')).to_contain_text('Unsent draft saved locally')

        server, worker = start()
        try:
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(headless=True, executable_path=shutil.which('chromium') or shutil.which('google-chrome'))
                try:
                    context = browser.new_context(viewport={'width':1365,'height':1000}, reduced_motion='reduce')
                    context.on('page', lambda page: page.on('pageerror', lambda error: errors.append(str(error))))
                    def observe(request):
                        url = urlsplit(request.url)
                        if url.scheme in {'http','https'} and (url.hostname!='127.0.0.1' or url.port not in ports): unexpected.append(request.url)
                    context.on('request', observe)
                    page = context.new_page(); page.goto(server.session_url)
                    expect(page.locator('#qualification-proofs input')).to_have_count(6)
                    assert 'PRIVATE_REPORT' not in page.locator('#qualification-proofs').inner_text()
                    assert not messages.bundle(1)['history']
                    checks['six_finite_choices_use_safe_metadata_without_read_side_effects_or_report_prose'] = True

                    reset_qualification(page, ['website_delivery_qa','scoped_ai_delivery'])
                    selected = qualification.bundle(1)['latest']
                    assert {r['id'] for r in selected['proof_snapshots']} == {'website_delivery_qa','scoped_ai_delivery'}
                    assert not selected['can_send'] and not selected['buyer_verified']
                    expect(page.locator('#qualification-brief')).to_have_value(selected['brief_text'])
                    checks['both_new_proofs_save_exact_hashes_on_current_combined_scope_without_buyer_validation'] = True

                    prepare(page); first = messages.bundle(1)['latest']; original_body = first['body_text']
                    expect(page.locator('#messages-body')).to_have_value(original_body)
                    for text in ('nine scripted exercises','real model quality remains untested','not a complete accessibility audit','No public demonstration link'):
                        assert text in original_body
                    for text in ('PRIVATE_REPORT','PRIVATE_INTERNAL','$1750','http://','https://','business_setup/'):
                        assert text not in original_body
                    assert 'No meeting has been booked' in original_body
                    (output/'fictional-unsent-example.txt').write_text('UNSENT FICTIONAL EXAMPLE\nTo: '+first['recipient']+'\nSubject: '+first['subject']+'\n\n'+original_body+'\n')
                    page.locator('#message-review-disposition').select_option('REVIEWED_UNSENT')
                    page.locator('#message-review-note').fill('Fictional internal review. No external use authorized.')
                    page.locator('#save-message-review').click(); expect(page.locator('#messages-result')).to_contain_text('REVIEWED UNSENT')
                    checks['exact_invitation_limits_each_selected_proof_and_persists_owner_review_still_unsent'] = True

                    base = f'http://127.0.0.1:{server.server_port}'
                    headers = {'X-Review-Token':server.session_token, 'Origin':base}
                    payload = dict(expected_revision=0, expected_binding_sha256=first['basis']['binding_sha256'], owner=first['owner'], options=first['options'])
                    response = context.request.post(base+'/api/opportunities/1/messages', data=payload, headers=headers)
                    assert response.status==200 and response.json()['duplicate']
                    response = context.request.post(base+'/api/opportunities/1/messages', data={**payload,'owner':'Different owner'}, headers=headers)
                    assert response.status==409 and len(messages.bundle(1)['history'])==1
                    checks['private_http_duplicate_reconciles_same_draft_and_conflicting_preparation_is_held'] = True

                    source = proofs/PROOF_SOURCES['scoped_ai_delivery']['path']; source.write_bytes(source.read_bytes()+b'\n')
                    page.reload(); expect(page.locator('#messages-result')).to_contain_text('STALE')
                    expect(page.locator('#prepare-message')).to_be_disabled()
                    expect(page.locator('#qualification-proofs')).to_contain_text('Current local record changed')
                    expect(page.locator('#messages-body')).to_have_value(original_body)
                    assert len(messages.snapshot(1,1)['reviews'])==1
                    reset_qualification(page, ['website_delivery_qa','scoped_ai_delivery']); prepare(page)
                    assert len(messages.bundle(1)['history'])==2
                    checks['changed_proof_holds_original_draft_and_explicit_current_qualification_is_required'] = True

                    source.unlink(); page.reload()
                    expect(page.locator('#qualification-proofs')).to_contain_text('Current local record unavailable')
                    expect(page.locator('#qualification-proof-scoped_ai_delivery')).to_be_disabled()
                    expect(page.locator('#prepare-message')).to_be_disabled()
                    assert context.request.get(base+'/api/enquiries/1').status==401
                    for relative in ('business_setup/verification/scoped-ai-delivery-local.json','business_setup/verification/website-delivery-qa-local.json'):
                        assert context.request.get(base+'/'+relative, headers=headers).status==404
                    reset_qualification(page, ['website_delivery_qa']); prepare(page)
                    current = messages.bundle(1)['latest']; assert 'nine scripted exercises' not in current['body_text']
                    assert messages.snapshot(1,1)['body_text']==original_body
                    checks['withdrawal_disables_selection_and_requires_explicit_removal_without_rewriting_history_or_serving_reports'] = True

                    # Simulate only an acknowledgement loss, after a real local save.
                    page.locator('#messages-kind').select_option('ENQUIRY_REPLY')
                    def lose_receipt(route): route.fetch(); route.abort('failed')
                    page.route('**/api/opportunities/1/messages', lose_receipt); page.locator('#prepare-message').click()
                    expect(page.locator('#messages-notice')).to_contain_text('no automatic retry')
                    expect(page.locator('#prepare-message')).to_be_disabled(); assert len(messages.bundle(1)['history'])==4
                    page.unroute('**/api/opportunities/1/messages', lose_receipt); page.locator('#reload-messages').click()
                    expect(page.locator('#messages-result')).to_contain_text('Saved draft 4')
                    checks['lost_acknowledgement_keeps_choices_and_reconciles_one_persistent_draft_without_retry'] = True

                    page.locator('#messages-card').screenshot(path=str(output/'desktop.png'))
                    page.set_viewport_size({'width':390,'height':844}); page.locator('#messages-card').scroll_into_view_if_needed()
                    assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
                    page.locator('#messages-card').screenshot(path=str(output/'mobile.png'))
                    old_token = server.session_token
                    server.shutdown(); server.server_close(); worker.join(timeout=3); server, worker = start()
                    page.goto(server.session_url); expect(page.locator('#messages-result')).to_contain_text('Saved draft 4')
                    assert len(messages.bundle(1)['history'])==4 and len(messages.snapshot(1,1)['reviews'])==1
                    assert context.request.get(f'http://127.0.0.1:{server.server_port}/api/enquiries/1', headers={'X-Review-Token':old_token}).status==401
                    checks['mobile_layout_and_reopened_server_keep_exact_drafts_reviews_and_rotate_private_session'] = True

                    with store._db() as db:
                        row = db.execute('SELECT payload_json FROM price_enquiries WHERE id=1').fetchone()
                        value = json.loads(row['payload_json']); value['contact_permission'] = False
                        db.execute('UPDATE price_enquiries SET payload_json=?,version=version+1 WHERE id=1',(json.dumps(value),))
                    page.locator('#reload-messages').click(); expect(page.locator('#prepare-message')).to_be_disabled()
                    expect(page.locator('#messages-holds')).to_contain_text('opted out')
                    page.locator('#message-review-disposition').select_option('DISCARDED')
                    page.locator('#message-review-note').fill('Fictional opt-out: discard only, no customer message.')
                    page.locator('#save-message-review').click(); expect(page.locator('#messages-result')).to_contain_text('DISCARDED')
                    assert messages.bundle(1)['latest']['messages_sent']==0 and not opps.get(1)['sale_verified']
                    checks['later_optout_holds_preparation_and_allows_internal_discard_without_sending_or_sale'] = True
                finally: browser.close()
        finally:
            if server: server.shutdown(); server.server_close()
            if worker: worker.join(timeout=3)
    assert not errors, errors
    assert not unexpected, unexpected
    report = dict(scope='LOCAL_QUALIFIED_PROOF_TO_UNSENT_DRAFT_FICTIONAL_INPUTS', checks=checks,
        javascript_errors=errors, unexpected_requests=unexpected, model_calls=0, customer_messages_sent=0,
        public_deployment=False, payment=False, client_acceptance=False, buyer_demand=False, measured_outcomes=False,
        native_windows_acceptance=False, owned_servers_stopped=True)
    (output/'browser-checks.json').write_text(json.dumps(report,indent=2)+'\n'); print(json.dumps(report,indent=2)); return report


if __name__=='__main__': run()
