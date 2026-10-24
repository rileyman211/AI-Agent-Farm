"""Optional Playwright acceptance with fictional data and simulated model output.

Run from the source checkout: python tests/price_marketing_review_browser.py
Requires an already installed Playwright package and Chromium; installs nothing.
"""
from __future__ import annotations

import json
import shutil
import sys
import tempfile
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine.price_marketing_enquiries import EnquiryStore
from engine.price_marketing_enquiry_model import EnquiryModelProcessor
from engine.price_marketing_review import create_server
from engine.providers import ProviderResult


class FixtureProvider:
    name, model, timeout = "fixture", "SIMULATED_BROWSER_ACCEPTANCE", 1
    calls = 0

    def generate(self, *_args, **_kwargs):
        self.calls += 1
        return ProviderResult(text=json.dumps(dict(request_excerpt="Please organize our catering enquiries.",
                                                   detail_excerpts=[], uncertainties=[])))


def main():
    from playwright.sync_api import expect, sync_playwright

    artifacts = ROOT / "review_artifacts/price-marketing-owner-review"
    artifacts.mkdir(parents=True, exist_ok=True)
    checks, errors = {}, []
    with tempfile.TemporaryDirectory(prefix="price review browser ") as temporary:
        store = EnquiryStore(Path(temporary) / "synthetic.sqlite3")
        original = 'Please organize our catering enquiries. <img src=x onerror="window.untrustedRan=true">'
        record = store.ingest(dict(source="synthetic_browser_acceptance", event_id="browser-1",
            business_name="Example Catering (fictional)", contact_name="Alex Demo", email="alex@example.com",
            message=original, contact_permission=True, sensitive_data=False, data_kind="SYNTHETIC"))["record"]
        second = store.ingest(dict(source="synthetic_browser_acceptance", event_id="browser-2",
            business_name="Example Harbour Cafe (fictional)", contact_name="Sam Demo", email="sam@example.com",
            message="We need help organizing requests.", contact_permission=False, sensitive_data=False,
            data_kind="SYNTHETIC"))["record"]
        provider = FixtureProvider()
        processor = EnquiryModelProcessor(store)
        processor.process(record["id"], provider)
        processor.process(second["id"], provider)
        recovery_record = store.ingest(dict(source='synthetic_browser_acceptance',event_id='browser-recovery',
            business_name='Example Recovery Desk (fictional)',contact_name='Taylor Demo',email='taylor@example.com',
            message='Please organize our catering enquiries.',contact_permission=True,sensitive_data=False,data_kind='SYNTHETIC'))['record']
        class FailureProvider(FixtureProvider):
            def generate(self,*_args,**_kwargs):
                self.calls += 1
                raise TimeoutError('Synthetic recovery browser fixture')
        failure = FailureProvider()
        processor.process(recovery_record['id'],failure)
        server = create_server(store.path, 0)
        worker = threading.Thread(target=lambda: server.serve_forever(poll_interval=0.05), daemon=True)
        worker.start()
        try:
            with sync_playwright() as playwright:
                executable = shutil.which("chromium") or shutil.which("google-chrome")
                browser = playwright.chromium.launch(headless=True, **({"executable_path": executable} if executable else {}))
                try:
                    context = browser.new_context(viewport={"width": 1365, "height": 1000})
                    page = context.new_page()
                    page.on("pageerror", lambda error: errors.append(str(error)))
                    page.goto(server.session_url)
                    expect(page.locator("#business-name")).to_have_text("Example Catering (fictional)")
                    expect(page.locator("#data-kind")).to_have_text("Synthetic record")
                    expect(page.locator("#model-runs")).to_contain_text("Simulated response")
                    expect(page.locator("#original-message")).to_have_text(original)
                    assert page.locator("#original-message img").count() == 0
                    assert page.evaluate("window.untrustedRan === undefined")
                    assert "session=" not in page.url
                    checks["desktop_original_proposal_attribution_and_text_rendering"] = True
                    page.screenshot(path=str(artifacts / "desktop.png"), full_page=True)

                    page.locator("#owner").fill("Riley")
                    page.locator("#disposition").select_option("NEEDS_INFORMATION")
                    page.locator("#note").fill("Ask which enquiry channel the owner uses.")
                    page.locator("#save").click()
                    expect(page.locator("#notice")).to_have_text("Decision saved locally. No customer message was sent.")
                    expect(page.locator("#save")).to_be_enabled()
                    assert store.get(record["id"])["status"] == "NEEDS_INFORMATION"
                    checks["browser_decision_persisted"] = True

                    current = store.get(record["id"])
                    store.review(current["id"], expected_version=current["version"], disposition="CLOSED",
                                 owner="Other reviewer", note="A newer decision from another session.")
                    page.locator("#disposition").select_option("READY_FOR_DISCOVERY")
                    page.locator("#note").fill("Preserve this unsaved note while reloading.")
                    page.locator("#save").click()
                    expect(page.locator("#reload-record")).to_be_visible()
                    expect(page.locator("#save")).to_be_disabled()
                    expect(page.locator("#note")).to_have_value("Preserve this unsaved note while reloading.")
                    page.locator("#reload-record").click()
                    expect(page.locator("#notice")).to_contain_text("Latest details loaded")
                    expect(page.locator("#note")).to_have_value("Preserve this unsaved note while reloading.")
                    page.locator("#save").click()
                    expect(page.locator("#notice")).to_have_text("Decision saved locally. No customer message was sent.")
                    expect(page.locator("#save")).to_be_enabled()
                    assert store.get(record["id"])["status"] == "READY_FOR_DISCOVERY"
                    checks["stale_review_requires_reload_and_preserves_note"] = True

                    previous_events = len(store.history(record["id"]))
                    def lose_receipt(route):
                        route.fetch()
                        route.abort("failed")
                    page.route("**/api/enquiries/*/review", lose_receipt)
                    page.locator("#disposition").select_option("NEEDS_INFORMATION")
                    page.locator("#note").fill("This save succeeds but its response is deliberately lost.")
                    page.locator("#save").click()
                    expect(page.locator("#notice")).to_contain_text("Save could not be confirmed")
                    expect(page.locator("#save")).to_be_disabled()
                    assert len(store.history(record["id"])) == previous_events + 1
                    page.unroute("**/api/enquiries/*/review", lose_receipt)
                    page.locator("#reload-record").click()
                    expect(page.locator("#previous-note")).to_contain_text("response is deliberately lost")
                    checks["uncertain_save_is_not_automatically_retried"] = True

                    def unreadable_receipt(route):
                        route.fetch()
                        route.fulfill(status=200, content_type="application/json", body="truncated JSON")
                    page.route("**/api/enquiries/*/review", unreadable_receipt)
                    page.locator("#note").fill("This save has an unreadable success response.")
                    page.locator("#save").click()
                    expect(page.locator("#notice")).to_contain_text("Save could not be confirmed")
                    expect(page.locator("#save")).to_be_disabled()
                    page.unroute("**/api/enquiries/*/review", unreadable_receipt)
                    page.locator("#reload-record").click()
                    expect(page.locator("#previous-note")).to_contain_text("unreadable success response")
                    checks["unreadable_success_requires_reconciliation"] = True

                    mobile = browser.new_context(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True)
                    phone = mobile.new_page()
                    phone.on("pageerror", lambda error: errors.append(str(error)))
                    phone.goto(server.session_url)
                    expect(phone.locator("#business-name")).to_have_text("Example Catering (fictional)")
                    phone.locator("#search").fill("Harbour")
                    expect(phone.locator(".queue-item")).to_have_count(1)
                    phone.locator(".queue-item").click()
                    expect(phone.locator("#business-name")).to_have_text("Example Harbour Cafe (fictional)")
                    expect(phone.locator("#model-status")).to_have_text("Held for review")
                    expect(phone.locator("#model-runs")).to_contain_text("Provider not called")
                    assert phone.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
                    phone.screenshot(path=str(artifacts / "mobile.png"), full_page=True)
                    checks["mobile_filter_selection_and_permission_hold"] = True

                    page.locator('#processing-owner').fill('Riley')
                    page.locator('#processing-reason').fill('Synthetic pause and restart acceptance')
                    page.locator('#processing-save').click()
                    expect(page.locator('#processing-state')).to_have_text('Processing paused')
                    page.reload()
                    expect(page.locator('#processing-state')).to_have_text('Processing paused')
                    page.locator('#processing-reason').fill('Synthetic operator permits processing again')
                    page.locator('#processing-save').click()
                    expect(page.locator('#processing-state')).to_have_text('Processing allowed')
                    assert not processor.processing_control()['paused']
                    checks['pause_control_persists_and_resume_does_not_dispatch'] = True

                    page.locator('#search').fill('Recovery Desk')
                    page.locator('.queue-item').click()
                    expect(page.locator('#model-status')).to_have_text('Processing failed')
                    page.locator('#recovery-decision').select_option('AUTHORIZE_RETRY')
                    page.locator('#recovery-evidence').fill('fixture: provider attempt ended and no usable result remains')
                    page.locator('#recovery-note').fill('Permit one explicit retry; do not start it from this screen.')
                    page.locator('#recovery-attestation').check()
                    page.screenshot(path=str(artifacts / 'recovery.png'),full_page=True)
                    page.locator('#recovery-save').click()
                    expect(page.locator('#model-status')).to_have_text('Retry permitted · not started')
                    assert failure.calls == 1
                    checks['recovery_permission_records_evidence_without_inference'] = True
                    page.locator('#recovery-evidence').fill('fixture: owner chooses manual fallback instead')
                    page.locator('#recovery-note').fill('Continue the enquiry review manually.')
                    page.locator('#recovery-save').click()
                    expect(page.locator('#model-status')).to_have_text('Continue manually')
                    expect(page.locator('#recovery-card')).to_be_hidden()
                    assert failure.calls == 1
                    assert processor.runs(recovery_record['id'])[0]['attempt_history'][0]['status'] == 'FAILED'
                    checks['manual_fallback_preserves_attempt_history'] = True

                    locked = browser.new_context()
                    locked_page = locked.new_page()
                    locked_page.goto(server.session_url.split("#", 1)[0])
                    expect(locked_page.locator("#notice")).to_contain_text("Open the private session link")
                    expect(locked_page.locator("#record-detail")).to_be_hidden()
                    checks["fresh_browser_without_session_sees_no_records"] = True
                    assert provider.calls == 1
                    assert not errors
                    checks["no_extra_provider_calls_or_javascript_errors"] = True
                finally:
                    browser.close()
        finally:
            server.shutdown()
            server.server_close()
            worker.join(timeout=5)
    result = {"scope":"SYNTHETIC_LOCAL_BROWSER_ACCEPTANCE", "checks":checks, "javascript_errors":errors,
              "real_model_calls":0, "messages_sent":0, "screenshots":[str(artifacts / "desktop.png"),str(artifacts / "mobile.png"),str(artifacts / 'recovery.png')],
              "owned_server_stopped":not worker.is_alive()}
    (artifacts / "browser-checks.json").write_text(json.dumps(result,indent=2)+"\n")
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
