"""Physical browser acceptance of unsent customer drafts; fictional inputs only."""
from __future__ import annotations

import json
from pathlib import Path
import re
import shutil
import sys
import tempfile
import threading
from urllib.parse import urlsplit
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT));sys.path.insert(0,str(ROOT/'tests'))
from playwright.sync_api import sync_playwright, expect
from engine.price_marketing_qualification import QualificationStore, PROOF_SOURCES, empty_assessment
from engine.price_marketing_review import create_server
from test_price_marketing_messages import setup_messages, review_values
from test_price_marketing_qualification import copy_proofs


def run():
    output=ROOT/'review_artifacts/price-marketing-messages';output.mkdir(parents=True,exist_ok=True)
    checks={};errors=[];unexpected=[];ports=set();worker=None;server=None
    with tempfile.TemporaryDirectory(prefix='price message browser ') as directory:
        root=Path(directory);proofs=root/'proofs';proofs.mkdir();copy_proofs(proofs);path=root/'fictional.sqlite3'
        store,opps,discovery,proposal,qualification,messages=setup_messages(path,proofs)
        with store._db() as db:db.execute('DELETE FROM price_service_qualifications')
        scope=discovery.bundle(1)['latest_discovery']['discovery']
        scope['problem']='<img src=x onerror="window.untrustedRan=true"> SECRET INTERNAL $1750 APPROVED'
        discovery.save(1,expected_revision=1,expected_opportunity_version=1,expected_enquiry_version=2,owner='Riley',discovery=scope)

        def start():
            instance=create_server(path,0);ports.add(instance.server_port)
            thread=threading.Thread(target=instance.serve_forever,kwargs={'poll_interval':.05},daemon=True);thread.start()
            return instance,thread

        def save_qualification():
            bundle=qualification.bundle(1);basis=bundle['basis'];value=empty_assessment('WEBSITE');value['proof_ids']=['website_capture']
            qualification.save(1,expected_revision=bundle['latest']['revision'] if bundle['latest'] else 0,
                expected_opportunity_version=1,expected_enquiry_version=2,expected_discovery_revision=basis['discovery_revision'],
                expected_proof_sha256=bundle['proof_sha256'],owner='Riley',assessment=value)

        with patch('engine.price_marketing_review.QualificationStore',side_effect=lambda value:QualificationStore(value,proofs)):
            server,worker=start()
            try:
                with sync_playwright() as playwright:
                    browser=playwright.chromium.launch(headless=True,executable_path=shutil.which('chromium') or shutil.which('google-chrome'))
                    try:
                        context=browser.new_context(viewport={'width':1365,'height':1000},reduced_motion='reduce')
                        context.on('page',lambda page:page.on('pageerror',lambda error:errors.append(str(error))))
                        def observe(request):
                            url=urlsplit(request.url)
                            if url.scheme in {'http','https'} and (url.hostname!='127.0.0.1' or url.port not in ports):unexpected.append(request.url)
                        context.on('request',observe)
                        page=context.new_page();page.goto(server.session_url)
                        expect(page.locator('#messages-card')).to_be_visible()
                        expect(page.locator('#messages-holds')).to_contain_text('save a current qualification')
                        expect(page.locator('#prepare-message')).to_be_disabled()
                        assert messages.bundle(1)['history']==[]
                        checks['missing_qualification_holds_preparation_without_creating_a_draft']=True

                        save_qualification();page.locator('#reload-messages').click()
                        expect(page.locator('#prepare-message')).to_be_disabled() # original missing-input editing basis
                        page.locator('#reset-messages').click();page.locator('#prepare-message').click()
                        expect(page.locator('#messages-notice')).to_contain_text('Unsent draft saved locally')
                        expect(page.locator('#messages-recipient')).to_have_value('alex@example.com')
                        row=messages.bundle(1)['latest'];assert row['revision']==1 and not row['can_send']
                        assert 'Hi Alex Demo,' in row['body_text'] and 'SECRET INTERNAL' not in row['body_text'] and '$1750' not in row['body_text']
                        assert page.locator('#messages-card img').count()==0 and page.evaluate('window.untrustedRan===undefined')
                        checks['reply_is_tailored_to_source_without_internal_notes_prices_or_html_execution']=True

                        first_body=page.locator('#messages-body').input_value()
                        page.locator('#messages-kind').select_option('DISCOVERY_INVITATION');page.locator('#messages-proof').check()
                        expect(page.locator('#messages-unsaved')).to_contain_text('Unsaved choices')
                        expect(page.locator('#messages-body')).to_have_value(first_body)
                        page.locator('#prepare-message').click();expect(page.locator('#messages-result')).to_contain_text('Saved draft 2')
                        row=messages.bundle(1)['latest'];assert row['options']['kind']=='DISCOVERY_INVITATION'
                        assert 'No meeting has been booked' in row['body_text'] and 'fictional inputs' in row['body_text']
                        assert 'connected client accounts' in row['body_text'] and row['qualification']['proof_snapshots'][0]['id']=='website_capture'
                        checks['invitation_asks_for_a_time_and_selected_proof_retains_local_limits']=True

                        page.locator('#message-review-disposition').select_option('REVIEWED_UNSENT')
                        page.locator('#message-review-note').fill('Fictional text review. Recipient consent and actual send authorization still need checking.')
                        page.locator('#save-message-review').click()
                        expect(page.locator('#messages-result')).to_contain_text('REVIEWED UNSENT')
                        row=messages.bundle(1)['latest'];assert row['authorization_status']=='NOT_AUTHORIZED' and row['messages_sent']==0
                        assert row['reviews'][0]['note'].startswith('Fictional text review')
                        checks['recorded_owner_review_never_approves_sending_or_meeting']=True

                        page.locator('#messages-kind').select_option('ENQUIRY_REPLY')
                        def lose_receipt(route):route.fetch();route.abort('failed')
                        page.route('**/api/opportunities/1/messages',lose_receipt);page.locator('#prepare-message').click()
                        expect(page.locator('#messages-notice')).to_contain_text('no automatic retry')
                        expect(page.locator('#prepare-message')).to_be_disabled();assert len(messages.bundle(1)['history'])==3
                        page.unroute('**/api/opportunities/1/messages',lose_receipt);page.locator('#reload-messages').click()
                        expect(page.locator('#messages-result')).to_contain_text('Saved draft 3');expect(page.locator('#messages-kind')).to_have_value('ENQUIRY_REPLY')
                        assert len(messages.bundle(1)['history'])==3
                        page.locator('#message-review-disposition').select_option('REVISE_REQUIRED');page.locator('#message-review-note').fill('Retain this note while a review receipt is lost.')
                        page.route('**/api/opportunities/1/message-review',lose_receipt);page.locator('#save-message-review').click()
                        expect(page.locator('#messages-notice')).to_contain_text('no automatic retry')
                        page.unroute('**/api/opportunities/1/message-review',lose_receipt);page.locator('#reload-messages').click()
                        expect(page.locator('#message-review-note')).to_have_value('Retain this note while a review receipt is lost.')
                        assert len(messages.bundle(1)['latest']['reviews'])==1
                        checks['lost_draft_and_review_receipts_reconcile_once_with_fields_preserved']=True

                        page.locator('#messages-card > details summary').click();page.locator('#messages-snapshots').select_option('2')
                        page.locator('#view-message-snapshot').click();expect(page.locator('#messages-snapshot-text')).to_have_value(re.compile('"revision": 2'))
                        historic=json.loads(page.locator('#messages-snapshot-text').input_value());assert historic['review_status']=='REVIEWED_UNSENT' and historic['superseded']
                        expect(page.locator('#messages-kind')).to_have_value('ENQUIRY_REPLY')
                        assert page.locator('#messages-card a[href^="mailto:"]').count()==0
                        checks['immutable_history_keeps_exact_text_and_review_without_replacing_editing_choices']=True

                        save_qualification();page.locator('#prepare-message').click()
                        expect(page.locator('#messages-notice')).to_contain_text('inputs changed')
                        page.locator('#reload-messages').click();expect(page.locator('#messages-result')).to_contain_text('STALE')
                        expect(page.locator('#prepare-message')).to_be_disabled()
                        page.locator('#message-review-disposition').select_option('REVIEWED_UNSENT');expect(page.locator('#save-message-review')).to_be_disabled()
                        page.locator('#reset-messages').click();page.locator('#prepare-message').click()
                        expect(page.locator('#messages-result')).to_contain_text('Saved draft 4')
                        checks['changed_qualification_holds_old_draft_until_explicit_current_input_review']=True

                        proof_path=proofs/PROOF_SOURCES['website_capture']['path'];proof_path.write_bytes(proof_path.read_bytes()+b'\n')
                        page.reload();expect(page.locator('#messages-result')).to_contain_text('STALE');expect(page.locator('#prepare-message')).to_be_disabled()
                        old=messages.snapshot(1,2);assert old['body_text']==historic['body_text']
                        save_qualification();page.locator('#reload-messages').click();page.locator('#reset-messages').click();page.locator('#prepare-message').click()
                        expect(page.locator('#messages-result')).to_contain_text('Saved draft 5')
                        checks['changed_proof_holds_preparation_and_preserves_original_selected_proof_snapshot']=True

                        page.set_viewport_size({'width':390,'height':844});page.locator('#messages-card').scroll_into_view_if_needed()
                        expect(page.locator('#messages-body')).to_have_value(messages.bundle(1)['latest']['body_text'])
                        assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth')
                        page.locator('#messages-card').screenshot(path=str(output/'mobile.png'))
                        page.set_viewport_size({'width':1365,'height':1000});page.locator('#messages-card').screenshot(path=str(output/'desktop.png'))
                        server.shutdown();server.server_close();worker.join(timeout=3);server,worker=start()
                        page.goto(server.session_url);expect(page.locator('#messages-result')).to_contain_text('Saved draft 5')
                        assert len(messages.bundle(1)['history'])==5 and len(messages.snapshot(1,2)['reviews'])==1
                        checks['responsive_reload_and_server_restart_keep_saved_drafts_and_reviews']=True

                        store.review(1,expected_version=2,disposition='CLOSED',owner='Riley',note='Fictional source closure')
                        page.locator('#reload-messages').click();expect(page.locator('#messages-holds')).to_contain_text('closed')
                        expect(page.locator('#prepare-message')).to_be_disabled()
                        page.locator('#message-review-disposition').select_option('DISCARDED');page.locator('#message-review-note').fill('Discard after fictional source closure; no follow-up.')
                        page.locator('#save-message-review').click();expect(page.locator('#messages-result')).to_contain_text('DISCARDED')
                        expect(page.locator('#save-message-review')).to_be_disabled()
                        assert messages.bundle(1)['latest']['messages_sent']==0 and not opps.get(1)['sale_verified']
                        checks['closed_source_holds_new_messages_and_allows_terminal_internal_discard']=True
                    finally:browser.close()
            finally:
                if server:server.shutdown();server.server_close()
                if worker:worker.join(timeout=3)
    assert not errors,errors
    assert not unexpected,unexpected
    report=dict(scope='LOCAL_UNSENT_CUSTOMER_MESSAGES_FICTIONAL_INPUTS',checks=checks,javascript_errors=errors,
        unexpected_requests=unexpected,model_calls=0,customer_messages_sent=0,public_deployments=0)
    (output/'browser-checks.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps(report,indent=2));return report


if __name__=='__main__':run()
