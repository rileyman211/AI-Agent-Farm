"""Synthetic pause/recovery acceptance. Provider calls below are fixtures only."""
import json
import io
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from engine.price_marketing_enquiries import EnquiryConflict, EnquiryError, EnquiryStore
from engine.price_marketing_enquiry_model import EnquiryModelProcessor
from engine.providers import ProviderResult
from tools.price_marketing_enquiries import main


class FixtureProvider:
    name, model, timeout = 'fixture', 'SIMULATED_RECOVERY', 1

    def __init__(self, fail=False, callback=None):
        self.fail, self.callback, self.calls = fail, callback, 0

    def generate(self, *_args, **_kwargs):
        self.calls += 1
        if self.callback:
            self.callback()
        if self.fail:
            raise TimeoutError('Synthetic provider interruption')
        return ProviderResult(text=json.dumps(dict(request_excerpt='Please organize enquiries.', detail_excerpts=[], uncertainties=[])))


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(); self.addCleanup(temporary.cleanup)
        self.path = Path(temporary.name) / 'local.sqlite3'
        self.store = EnquiryStore(self.path)
        self.processor = EnquiryModelProcessor(self.store)
        self.record = self.store.ingest(dict(source='synthetic_recovery', event_id='recovery-1', business_name='Fictional Example',
            contact_name='Alex Demo', email='alex@example.com', message='Please organize enquiries.',
            contact_permission=True, sensitive_data=False, data_kind='SYNTHETIC'))['record']

    def pause(self, value):
        current = self.processor.processing_control()
        return self.processor.set_processing_paused(paused=value, expected_version=current['version'], owner='Riley', note='Synthetic operator control')

    def resolve(self, disposition='AUTHORIZE_RETRY', **changes):
        run = self.processor.runs(1)[0]
        data = dict(run_id=run['id'], expected_attempt=run['attempt_count'], expected_version=self.store.get(1)['version'],
            request_sha256=run['request_sha256'], disposition=disposition, owner='Riley', note='Synthetic recovery decision',
            evidence_reference='fixture: prior attempt ended; no usable result remains', prior_attempt_resolved=True)
        data.update(changes)
        return self.processor.resolve_run(1, **data)

    def test_pause_survives_restart_and_preserves_intake_and_human_review(self):
        self.pause(True)
        restarted = EnquiryModelProcessor(EnquiryStore(self.path))
        provider = FixtureProvider()
        with self.assertRaises(EnquiryConflict):
            restarted.process(1, provider)
        self.assertEqual(provider.calls, 0)
        self.assertEqual(restarted.runs(1), [])
        self.assertTrue(restarted.processing_control()['paused'])
        reviewed = self.store.review(1, expected_version=1, disposition='NEEDS_INFORMATION', owner='Riley', note='Continue manually while paused')
        self.assertEqual(reviewed['status'], 'NEEDS_INFORMATION')

    def test_control_versions_reject_stale_changes_and_resume_never_dispatches(self):
        initial = self.processor.processing_control()
        paused = self.pause(True)
        with self.assertRaises(EnquiryConflict):
            self.processor.set_processing_paused(paused=False, expected_version=initial['version'], owner='Other', note='Stale control')
        self.assertTrue(self.processor.processing_control()['paused'])
        resumed = self.pause(False)
        self.assertFalse(resumed['paused'])
        self.assertEqual(len(resumed['history']), 2)
        self.assertEqual(self.processor.runs(1), [])
        self.assertEqual(paused['version'] + 1, resumed['version'])

    def test_pause_during_inference_holds_result_and_resume_does_not_release_or_retry(self):
        provider = FixtureProvider(callback=lambda: self.pause(True))
        run = self.processor.process(1, provider)
        self.assertEqual(run['status'], 'HELD_FOR_REVIEW')
        self.assertEqual(run['error_code'], 'PROCESSING_PAUSED')
        self.assertIsNotNone(run['proposal'])
        self.pause(False)
        self.assertEqual(self.processor.process(1, provider)['status'], 'HELD_FOR_REVIEW')
        self.assertEqual(provider.calls, 1)

    def test_retry_requires_exact_fresh_operator_evidence_and_does_not_call_provider(self):
        provider = FixtureProvider(fail=True); self.processor.process(1, provider)
        for change in ({'prior_attempt_resolved':False}, {'prior_attempt_resolved':'true'}, {'evidence_reference':''},
                       {'request_sha256':'0' * 64}, {'expected_attempt':2}, {'expected_version':1}):
            with self.subTest(change=change), self.assertRaises(EnquiryError):
                self.resolve(**change)
        authorized = self.resolve()
        self.assertEqual(authorized['status'], 'RETRY_AUTHORIZED')
        self.assertEqual(provider.calls, 1)
        self.assertIn('Operator attestation', authorized['resolution']['evidence_boundary'])

    def test_explicit_retry_keeps_original_failed_attempt_and_authorization(self):
        provider = FixtureProvider(fail=True); first = self.processor.process(1, provider)
        self.resolve(); provider.fail = False
        result = self.processor.process(1, provider)
        self.assertEqual(result['id'], first['id'])
        self.assertEqual(result['status'], 'READY_FOR_REVIEW')
        self.assertEqual(provider.calls, 2)
        attempts = self.processor.runs(1)[0]['attempt_history']
        self.assertEqual([a['status'] for a in attempts], ['FAILED','READY_FOR_REVIEW'])
        self.assertEqual(attempts[1]['authorization']['after_attempt'], 1)
        self.assertNotIn('claim_sha256', attempts[0])
        self.assertFalse(self.store.get(1)['can_send'])

    def test_three_attempt_limit_then_manual_fallback_retains_all_history(self):
        provider = FixtureProvider(fail=True)
        for attempt in range(1,4):
            if attempt > 1:
                self.resolve()
            self.assertEqual(self.processor.process(1, provider)['attempt_count'], attempt)
        with self.assertRaises(EnquiryConflict):
            self.resolve()
        result = self.resolve('CONTINUE_MANUALLY', prior_attempt_resolved=False)
        self.assertEqual(result['status'], 'RESOLVED_MANUALLY')
        self.assertEqual(self.processor.process(1, provider)['status'], 'RESOLVED_MANUALLY')
        self.assertEqual(provider.calls, 3)
        self.assertEqual(len(self.processor.runs(1)[0]['attempt_history']), 3)

    def test_uncertain_attempt_requires_resolution_and_pause_blocks_an_authorized_retry(self):
        provider = FixtureProvider(fail=True); self.processor.process(1, provider)
        with self.store._db() as db:
            db.execute("UPDATE price_enquiry_model_runs SET status='RUNNING',expires_at='2000-01-01T00:00:00+00:00'")
        self.processor.recover_expired()
        self.assertEqual(self.processor.runs(1)[0]['status'], 'UNCERTAIN')
        self.assertEqual(self.processor.process(1, provider)['status'], 'UNCERTAIN')
        self.resolve(); self.pause(True)
        with self.assertRaises(EnquiryConflict):
            self.processor.process(1, provider)
        self.assertEqual(provider.calls, 1)
        self.pause(False); provider.fail = False
        self.assertEqual(self.processor.process(1, provider)['attempt_count'], 2)

    def test_human_change_invalidates_authorized_retry_and_permission_can_be_revoked(self):
        provider = FixtureProvider(fail=True); self.processor.process(1, provider); self.resolve()
        current = self.store.get(1)
        self.store.review(1, expected_version=current['version'], disposition='AWAITING_REVIEW', owner='Riley', note='New operator context')
        with self.assertRaises(EnquiryConflict):
            self.processor.process(1, provider)
        self.assertEqual(self.resolve('CONTINUE_MANUALLY')['status'], 'RESOLVED_MANUALLY')
        self.assertEqual(provider.calls, 1)

    def test_resolution_audit_failure_rolls_back_permission_and_version(self):
        provider = FixtureProvider(fail=True); before = self.processor.process(1, provider)
        version = self.store.get(1)['version']
        with patch.object(self.store, '_event', side_effect=RuntimeError('Synthetic audit write failure')):
            with self.assertRaises(RuntimeError):
                self.resolve()
        self.assertEqual(self.processor.runs(1)[0]['status'], before['status'])
        self.assertEqual(self.store.get(1)['version'], version)

    def test_concurrent_retry_requests_share_one_second_attempt(self):
        provider = FixtureProvider(fail=True); self.processor.process(1, provider); self.resolve(); provider.fail = False
        entered, release = threading.Event(), threading.Event()
        def wait():
            entered.set()
            if not release.wait(5): raise TimeoutError('Fixture wait expired')
        provider.callback = wait
        with ThreadPoolExecutor(max_workers=1) as pool:
            pending = pool.submit(self.processor.process, 1, provider)
            self.assertTrue(entered.wait(5))
            try:
                other = EnquiryModelProcessor(EnquiryStore(self.path))
                self.assertEqual(other.process(1, provider)['status'], 'RUNNING')
                self.assertEqual(provider.calls, 2)
            finally:
                release.set()
            self.assertEqual(pending.result(timeout=5)['status'], 'READY_FOR_REVIEW')
        self.assertEqual(len(self.processor.runs(1)[0]['attempt_history']), 2)

    def test_historical_single_run_is_migrated_to_an_attempt_without_losing_result(self):
        provider = FixtureProvider(); before = self.processor.process(1, provider)
        with self.store._db() as db:
            db.execute('DROP TABLE price_enquiry_model_attempts')
            db.execute('ALTER TABLE price_enquiry_model_runs RENAME TO legacy_runs')
            db.execute('''CREATE TABLE price_enquiry_model_runs AS SELECT id,enquiry_id,record_version,provider,model,
                evidence_mode,request_sha256,claim_sha256,status,proposal_json,error_code,usage_json,created_at,
                expires_at,completed_at FROM legacy_runs''')
            db.execute('CREATE UNIQUE INDEX legacy_model_run_id ON price_enquiry_model_runs(id)')
            db.execute('CREATE UNIQUE INDEX legacy_model_enquiry ON price_enquiry_model_runs(enquiry_id)')
            db.execute('DROP TABLE legacy_runs')
        restarted = EnquiryModelProcessor(EnquiryStore(self.path))
        run = restarted.runs(1)[0]
        self.assertEqual(run['proposal'], before['proposal'])
        self.assertEqual(run['attempt_count'], 1)
        self.assertEqual(run['attempt_history'][0]['status'], 'READY_FOR_REVIEW')
        self.assertEqual(provider.calls, 1)

    def test_cli_control_and_resolution_do_not_dispatch_models(self):
        provider = FixtureProvider(fail=True); run = self.processor.process(1, provider)
        with redirect_stdout(io.StringIO()):
            self.assertEqual(main(['--db',str(self.path),'set-processing','--paused','true','--version','1','--owner','Riley','--note','CLI pause acceptance']),0)
            self.assertEqual(main(['--db',str(self.path),'processing-control']),0)
            self.assertEqual(main(['--db',str(self.path),'resolve-model','1','--run-id',str(run['id']),'--attempt','1',
                '--version',str(self.store.get(1)['version']),'--request-sha256',run['request_sha256'],
                '--disposition','CONTINUE_MANUALLY','--owner','Riley','--note','Use manual review',
                '--evidence','fixture: operator chooses manual handling']),0)
        self.assertTrue(self.processor.processing_control()['paused'])
        self.assertEqual(self.processor.runs(1)[0]['status'],'RESOLVED_MANUALLY')
        self.assertEqual(provider.calls,1)

    def test_late_previous_attempt_cannot_overwrite_a_retried_result(self):
        entered, release = threading.Event(), threading.Event()
        def late_receipt():
            entered.set()
            if not release.wait(5): raise TimeoutError('Synthetic late receipt wait')
        prior = FixtureProvider(callback=late_receipt)
        with ThreadPoolExecutor(max_workers=1) as pool:
            pending = pool.submit(self.processor.process,1,prior)
            self.assertTrue(entered.wait(5))
            try:
                with self.store._db() as db:
                    db.execute("UPDATE price_enquiry_model_runs SET expires_at='2000-01-01T00:00:00+00:00'")
                self.processor.recover_expired()
                self.resolve(evidence_reference='fixture controller: reconcile interrupted outcome; deliberately deliver old receipt late')
                replacement = FixtureProvider()
                latest = self.processor.process(1,replacement)
            finally:
                release.set()
            with self.assertRaises(EnquiryConflict):
                pending.result(timeout=5)
        self.assertEqual(self.processor.runs(1)[0]['status'],latest['status'])
        self.assertEqual([a['status'] for a in self.processor.runs(1)[0]['attempt_history']],['UNCERTAIN','READY_FOR_REVIEW'])


if __name__ == '__main__':
    unittest.main()
