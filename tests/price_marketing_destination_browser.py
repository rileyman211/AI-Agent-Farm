"""Real local browser/CLI acceptance with fictional records and a fake destination."""
from __future__ import annotations

import json
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import uuid
import zipfile

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0,str(ROOT))
from engine.price_marketing_enquiries import EnquiryStore
from engine.price_marketing_review import create_server
from tools.build_price_marketing_desktop import build_desktop


def main():
    from playwright.sync_api import expect, sync_playwright
    checks,errors,unexpected = {},[],[]
    artifacts = ROOT/'review_artifacts/price-marketing-destination'; artifacts.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='price fake destination browser ') as temporary:
        folder = Path(temporary); path = folder/'workspace.sqlite3'; fake = folder/'fake.sqlite3'
        server = create_server(path,0)
        store = EnquiryStore(path)
        sample = dict(source='synthetic_destination',event_id='browser-one',business_name='Fictional Website Co',
            contact_name='Alex Fixture',email='alex@example.com',message='Please review our website enquiry. <img src=x onerror=alert(1)>',
            contact_permission=True,sensitive_data=False,data_kind='SYNTHETIC')
        store.ingest(sample)
        store.review(1,expected_version=1,disposition='READY_FOR_DISCOVERY',owner='Fictional owner',note='Synthetic local test, no customer contact.')
        worker = threading.Thread(target=server.serve_forever,kwargs={'poll_interval':.05},daemon=True); worker.start()
        def cli(command,*args,tool=ROOT/'tools/price_marketing_destination.py',ok=0):
            result = subprocess.run([sys.executable,'-I',str(tool),command,*map(str,args)],capture_output=True,text=True,timeout=15,cwd=tool.parent)
            assert result.returncode==ok,(result.returncode,result.stderr)
            return json.loads(result.stdout if ok==0 else result.stderr)
        def arguments(row):
            return ['--db',path,'--intent',row['intent_id'],'--revision',row['revision'],'--action-sha256',row['action_sha256'],
                    '--owner','Fictional owner','--note','Explicit synthetic local test']
        def fake_count():
            with sqlite3.connect(fake) as db:
                return db.execute('SELECT count(*) FROM fake_records').fetchone()[0]
        try:
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(headless=True,executable_path=shutil.which('chromium') or shutil.which('google-chrome'))
                context = browser.new_context(viewport={'width':1365,'height':1000})
                context.on('page',lambda page:page.on('pageerror',lambda error:errors.append(str(error))))
                # Inspect actual page requests; allow only this test's owned listener.
                context.route('**/*',lambda route: route.continue_() if route.request.url.startswith(f'http://127.0.0.1:{server.server_port}/') else (unexpected.append(route.request.url),route.abort())[-1])
                page = context.new_page(); page.goto(server.session_url)
                expect(page.locator('#destination-handoffs')).to_contain_text('No local fake handoff recorded')
                assert cli('inspect','--db',path,'--enquiry',1)['handoffs']==[]
                assert not fake.exists()
                checks['private_read_does_not_create_fake_or_intent_or_execute_customer_instructions'] = True
                cli('fake-create','--fake-db',fake)
                key = str(uuid.uuid4())
                prepare = ['--db',path,'--enquiry',1,'--version',2,'--fake-db',fake,'--run-key',key,
                           '--owner','Fictional owner','--note','Review exact original synthetic request']
                prepared = cli('prepare',*prepare)
                assert prepared['status']=='PREPARED' and fake_count()==0
                page.reload(); expect(page.locator('#destination-handoffs')).to_contain_text('prepared')
                checks['explicit_source_cli_prepares_exact_reviewed_intent_without_destination_write'] = True
                uncertain = cli('dispatch',*arguments(prepared),'--fake-db',fake,'--scenario','lost-ack')
                assert uncertain['status']=='UNCERTAIN' and fake_count()==1
                page.reload(); page.locator('#destination-handoffs > details > summary').click()
                expect(page.locator('#destination-handoffs')).to_contain_text('Reconciliation/manual review required')
                expect(page.locator('#destination-handoffs')).to_contain_text('SIMULATED_FIXTURE')
                for _ in range(2):
                    page.reload(); assert cli('inspect','--db',path,'--enquiry',1)['handoffs'][0]['revision']==uncertain['revision']
                assert fake_count()==1
                checks['lost_ack_persists_uncertain_and_private_reloads_never_retry'] = True
                # The HTTP owner interface provides no destination mutation endpoint.
                response = context.request.post(f'http://127.0.0.1:{server.server_port}/api/enquiries/1/destination',
                    headers={'X-Review-Token':server.session_token,'Origin':f'http://127.0.0.1:{server.server_port}'},data={})
                assert response.status==404
                assert context.request.get(f'http://127.0.0.1:{server.server_port}/api/enquiries/1').status==401
                checks['private_auth_required_and_http_cannot_dispatch_or_forge_destination_receipt'] = True
                applied = cli('reconcile',*arguments(uncertain),'--fake-db',fake)
                assert applied['status']=='APPLIED' and applied['receipt']['run_key']==key and fake_count()==1
                assert cli('prepare',*prepare)['revision']==applied['revision']
                assert cli('dispatch',*arguments(applied),'--fake-db',fake)['revision']==applied['revision']
                page.reload(); page.locator('#destination-handoffs > details > summary').click()
                expect(page.locator('#destination-handoffs')).to_contain_text('MATCHED_FAKE_RECEIPT')
                expect(page.locator('#destination-handoffs')).to_contain_text(applied['action_sha256'])
                assert fake_count()==1 and store.get(1)['model_status']=='NOT_RUN' and not store.get(1)['can_send']
                checks['explicit_readonly_reconciliation_matches_saved_receipt_and_exact_replays_do_not_write'] = True
                page.screenshot(path=str(artifacts/'matched-receipt.png'),full_page=True)
                server.shutdown(); server.server_close(); worker.join(3)
                server = create_server(path,0); worker = threading.Thread(target=server.serve_forever,kwargs={'poll_interval':.05},daemon=True);worker.start()
                mobile = context.new_page(); mobile.set_viewport_size({'width':390,'height':844})
                # Update request allowlist by closure: current server only.
                mobile.goto(server.session_url); mobile.locator('#destination-handoffs > details > summary').click()
                expect(mobile.locator('#destination-handoffs')).to_contain_text('applied')
                assert mobile.evaluate('document.documentElement.scrollWidth<=innerWidth+1')
                latest = cli('inspect','--db',path,'--enquiry',1)['handoffs'][0]
                assert latest['receipt']==applied['receipt'] and latest['attempt_count']==1
                checks['restart_and_mobile_private_review_retain_receipt_without_live_acceptance'] = True
                mobile.screenshot(path=str(artifacts/'mobile-receipt.png'),full_page=True)
                # New extracted package must carry the whole independent CLI contract.
                built = build_desktop(ROOT,folder/'build'/'Price Marketing Connected')
                with zipfile.ZipFile(built['archive']) as archive:
                    archive.extractall(folder/'extract')
                tool = folder/'extract/Price Marketing Connected/tools/price_marketing_destination.py'
                sample['event_id']='browser-package'; store.ingest(sample)
                store.review(2,expected_version=1,disposition='READY_FOR_DISCOVERY',owner='Fictional package owner',note='Synthetic extracted CLI acceptance')
                second = cli('prepare','--db',path,'--enquiry',2,'--version',2,'--fake-db',fake,'--run-key',str(uuid.uuid4()),
                    '--owner','Fictional package owner','--note','Synthetic extracted CLI acceptance',tool=tool)
                package_result = cli('dispatch',*arguments(second),'--fake-db',fake,tool=tool)
                assert package_result['status']=='APPLIED' and fake_count()==2
                assert cli('inspect','--db',path,'--enquiry',2,tool=tool)['handoffs'][0]['receipt']==package_result['receipt']
                assert not list((tool.parents[1]).rglob('*.sqlite3'))
                checks['clean_extracted_package_cli_persists_one_fake_receipt_outside_package'] = True
                assert not errors and not unexpected,(errors,unexpected)
                checks['no_javascript_errors_external_requests_model_calls_messages_payments_or_publication'] = True
                browser.close()
        finally:
            server.shutdown(); server.server_close(); worker.join(3)
    report = dict(scope='LOCAL_SYNTHETIC_DESTINATION_CONTRACT_BROWSER_CLI',checks=checks,javascript_errors=errors,
        unexpected_requests=unexpected,real_model_calls=0,customer_messages_sent=0,external_crm_connected=False,
        payments_or_publication=0,client_acceptance_verified=False,native_windows_verified=False,owned_servers_stopped=True)
    (artifacts/'browser-report.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps(report,indent=2))


if __name__=='__main__':
    main()
