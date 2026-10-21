"""SQLite integration regressions; provider IDs below are local fixtures only."""
import sqlite3
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from engine.connector_work import ConnectorWorkError, ConnectorWorkQueue
from engine.outreach_bridge import OutreachBridgeError, OutreachConnectorBridge


class FixtureActiveCash:
    def get(self, opportunity_id):
        return {
            "id": opportunity_id, "name": "Fixture Buyer", "offer_id": "fixture_offer",
            "channel": "email", "contact_reference": "buyer@example.com",
        }


class FixtureCloser:
    def __init__(self):
        self.body = "A local fixture draft. No email is created or sent."

    def get(self, case_id):
        return {
            "id": case_id, "opportunity_id": 11, "status": "READY_FOR_REVIEW",
            "subject": "Fixture subject", "body": self.body, "sent_reference": "",
        }


class SimulatedCrash(BaseException):
    pass


class ReadInterleavingConnection:
    """Keep real SQLite behavior while interleaving immediately after one read."""
    def __init__(self, connection, query, interleave):
        self.connection = connection
        self.query = query
        self.interleave = interleave

    def __getattr__(self, name):
        return getattr(self.connection, name)

    def __enter__(self):
        self.connection.__enter__()
        return self

    def __exit__(self, *args):
        return self.connection.__exit__(*args)

    def execute(self, query, parameters=()):
        cursor = self.connection.execute(query, parameters)
        if query != self.query or self.interleave is None:
            return cursor
        interleave, self.interleave = self.interleave, None

        class ReadCursor:
            def fetchone(self):
                row = cursor.fetchone()
                interleave()
                return row

        return ReadCursor()


class ConnectorWorkTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.closer = FixtureCloser()
        self.cash = FixtureActiveCash()
        self.bridge = OutreachConnectorBridge(self.root / "outreach.sqlite3", self.cash, self.closer)
        self.queue = ConnectorWorkQueue(self.root / "connector.sqlite3", self.bridge)
        self.handoff = self.bridge.prepare({"case_id": 1})

    @staticmethod
    def receipt(suffix="one"):
        return {
            "draft_id": "fixture-draft-" + suffix,
            "message_id": "fixture-message-" + suffix,
            "thread_id": "fixture-thread-" + suffix,
            "account_reference": "owner@example.com",
            "web_url": "https://example.com/fixture-draft/" + suffix,
        }

    def enqueue(self):
        return self.queue.enqueue({"handoff_id": self.handoff["id"]})

    def leased(self):
        self.enqueue()
        return self.queue.lease({"worker": "fixture-worker"})["work"]

    def complete(self, work, *, receipt=None, queue=None, token=True):
        data = {
            "id": work["id"], "receipt": self.receipt() if receipt is None else receipt,
            "confirm": "RECORD CONNECTOR RECEIPT",
        }
        if token:
            data["lease_token"] = work["lease_token"]
        return (queue or self.queue).complete(data)

    def failure(self, work, *, queue=None, token=None):
        return (queue or self.queue).fail({
            "id": work["id"], "lease_token": work["lease_token"] if token is None else token,
            "error": "Fixture: provider outcome was not confirmed.",
            "confirm": "RECORD CONNECTOR FAILURE",
        })

    def proof(self, work):
        return {
            "id": work["id"], "confirm": "REQUEUE CONNECTOR JOB",
            "verified_no_side_effect": True,
            "evidence_reference": "fixture: execution was independently verified not to have started",
            "request_sha256": work["request_sha256"],
        }

    def set_expiration(self, work, value="2000-01-01T00:00:00+00:00"):
        with closing(self.queue.db()) as connection, connection:
            connection.execute(
                "UPDATE connector_work SET lease_expires_at=? WHERE id=?", (value, work["id"]),
            )

    def refresh_handoff(self):
        self.closer.body = "A refreshed local fixture draft."
        return self.bridge.prepare({"case_id": 1})

    def restarted(self):
        bridge = OutreachConnectorBridge(self.root / "outreach.sqlite3", self.cash, self.closer)
        return ConnectorWorkQueue(self.root / "connector.sqlite3", bridge), bridge

    def reconcile(self, work, queue=None):
        return (queue or self.queue).reconcile_receipt({
            "id": work["id"], "confirm": "RECONCILE CONNECTOR RECEIPT",
        })

    def test_queued_request_deduplicates_and_completed_request_never_dispatches_again(self):
        first = self.enqueue()
        self.assertEqual(self.enqueue()["id"], first["id"])
        work = self.queue.lease({"worker": "fixture-worker"})["work"]
        done = self.complete(work)
        self.assertEqual(done["status"], "COMPLETED")
        self.assertEqual(self.enqueue()["id"], first["id"])
        self.assertIsNone(self.queue.lease({"worker": "another-worker"})["work"])
        self.assertEqual(self.queue.get(first["id"])["attempts"], 1)
        handoff = self.bridge.get(self.handoff["id"])
        self.assertEqual(handoff["gmail_draft_id"], self.receipt()["draft_id"])
        self.assertEqual(handoff["cash_truth"], "NO_SEND_PROVED")
        self.assertFalse(handoff["send_approval"]["valid_for_current_draft"])

    def test_expired_lease_is_uncertain_not_a_second_provider_attempt(self):
        work = self.leased()
        self.set_expiration(work)
        restarted, _ = self.restarted()
        self.assertIsNone(restarted.lease({"worker": "replacement-worker"})["work"])
        uncertain = restarted.get(work["id"])
        self.assertEqual(uncertain["status"], "UNCERTAIN")
        self.assertEqual(uncertain["attempts"], 1)
        with self.assertRaises(ConnectorWorkError):
            restarted.retry({"id": work["id"], "confirm": "REQUEUE CONNECTOR JOB"})

        # The original attempt's real receipt may arrive after its lease expired.
        done = self.complete(work, queue=restarted)
        self.assertEqual(done["status"], "COMPLETED")
        self.assertEqual(done["attempts"], 1)

    def test_invalid_expiration_is_uncertain_and_cannot_be_automatically_leased(self):
        for expiration in (None, "not-a-timestamp"):
            with self.subTest(expiration=expiration):
                with tempfile.TemporaryDirectory() as td:
                    bridge = OutreachConnectorBridge(Path(td) / "outreach.sqlite3", self.cash, FixtureCloser())
                    queue = ConnectorWorkQueue(Path(td) / "work.sqlite3", bridge)
                    handoff = bridge.prepare({"case_id": 1})
                    queue.enqueue({"handoff_id": handoff["id"]})
                    work = queue.lease({"worker": "initial"})["work"]
                    with closing(queue.db()) as connection, connection:
                        connection.execute(
                            "UPDATE connector_work SET lease_expires_at=? WHERE id=?", (expiration, work["id"]),
                        )
                    self.assertIsNone(queue.lease({"worker": "replacement"})["work"])
                    self.assertEqual(queue.get(work["id"])["status"], "UNCERTAIN")

    def test_late_failure_cannot_downgrade_completed_work(self):
        work = self.leased()
        done = self.complete(work)
        late = self.failure(work, token="an-obsolete-or-invalid-token")
        self.assertEqual(late["status"], "COMPLETED")
        self.assertEqual(late["receipt_sha256"], done["receipt_sha256"])
        self.assertEqual(self.queue.get(work["id"])["receipt"], done["receipt"])
        with self.assertRaises(ConnectorWorkError):
            self.queue.retry(self.proof(work))

    def test_completed_receipt_is_idempotent_but_every_conflicting_fact_is_rejected(self):
        work = self.leased()
        done = self.complete(work)
        self.assertEqual(self.complete(work, token=False)["receipt_sha256"], done["receipt_sha256"])
        for key in ("draft_id", "message_id", "thread_id", "account_reference", "web_url"):
            with self.subTest(key=key):
                conflicting = dict(self.receipt(), **{key: "conflicting-" + key})
                with self.assertRaises(ConnectorWorkError):
                    self.complete(work, receipt=conflicting, token=False)
                self.assertEqual(self.queue.get(work["id"])["receipt_sha256"], done["receipt_sha256"])

    def assert_interrupted_receipt_recovers(self, *, after_apply, crash):
        work = self.leased()
        apply_receipt = self.bridge.record_draft_created

        def interrupted(data):
            if after_apply:
                apply_receipt(data)
            if crash:
                raise SimulatedCrash("fixture process stopped")
            raise OSError("fixture bridge persistence failure")

        with patch.object(self.bridge, "record_draft_created", side_effect=interrupted):
            with self.assertRaises(SimulatedCrash if crash else ConnectorWorkError):
                self.complete(work)
        journal = self.queue.get(work["id"])
        self.assertEqual(journal["status"], "RECEIPT_RECORDED")
        self.assertEqual(journal["receipt"], self.receipt())
        self.assertEqual(journal["attempts"], 1)
        if not crash:
            self.assertTrue(journal["last_error"])
        self.assertIsNone(self.queue.lease({"worker": "must-not-create-another-draft"})["work"])
        with self.assertRaises(ConnectorWorkError):
            self.complete(work, receipt=self.receipt("conflict"), token=False)

        restarted, bridge = self.restarted()
        done = self.reconcile(work, restarted)
        self.assertEqual(done["status"], "COMPLETED")
        self.assertEqual(done["receipt_sha256"], journal["receipt_sha256"])
        self.assertEqual(done["attempts"], 1)
        self.assertEqual(bridge.get(self.handoff["id"])["gmail_draft_id"], self.receipt()["draft_id"])
        self.assertIsNone(restarted.lease({"worker": "still-no-provider-replay"})["work"])
        self.assertEqual(self.reconcile(work, restarted)["status"], "COMPLETED")

    def test_crash_before_bridge_apply_recovers_the_stored_receipt_after_restart(self):
        self.assert_interrupted_receipt_recovers(after_apply=False, crash=True)

    def test_crash_after_bridge_apply_recovers_without_a_second_draft(self):
        self.assert_interrupted_receipt_recovers(after_apply=True, crash=True)

    def test_bridge_error_before_apply_keeps_a_reconcilable_receipt(self):
        self.assert_interrupted_receipt_recovers(after_apply=False, crash=False)

    def test_bridge_error_after_apply_keeps_a_reconcilable_receipt(self):
        self.assert_interrupted_receipt_recovers(after_apply=True, crash=False)

    def test_queued_stale_payload_is_cancelled_before_any_provider_attempt(self):
        old = self.enqueue()
        refreshed = self.refresh_handoff()
        self.assertNotEqual(refreshed["request_sha256"], self.handoff["request_sha256"])
        self.assertIsNone(self.queue.lease({"worker": "fixture-worker"})["work"])
        stale = self.queue.get(old["id"])
        self.assertEqual(stale["status"], "CANCELLED")
        self.assertEqual(stale["attempts"], 0)
        new = self.enqueue()
        self.assertNotEqual(new["id"], old["id"])
        self.assertEqual(new["payload"]["body"], self.closer.body)

    def test_enqueue_supersedes_only_an_unattempted_queued_request(self):
        old = self.enqueue()
        self.refresh_handoff()
        new = self.enqueue()
        self.assertNotEqual(new["id"], old["id"])
        self.assertEqual(self.queue.get(old["id"])["status"], "CANCELLED")
        self.assertEqual(self.queue.lease({"worker": "fixture-worker"})["work"]["id"], new["id"])

    def test_enqueue_blocks_refresh_while_prior_attempt_remains_unreconciled(self):
        for status in ("LEASED", "UNCERTAIN", "RECEIPT_RECORDED", "FAILED"):
            with self.subTest(status=status), tempfile.TemporaryDirectory() as td:
                closer = FixtureCloser()
                bridge = OutreachConnectorBridge(Path(td) / "outreach.sqlite3", self.cash, closer)
                queue = ConnectorWorkQueue(Path(td) / "work.sqlite3", bridge)
                handoff = bridge.prepare({"case_id": 1})
                queue.enqueue({"handoff_id": handoff["id"]})
                work = queue.lease({"worker": "initial"})["work"]
                if status == "RECEIPT_RECORDED":
                    with patch.object(bridge, "record_draft_created", side_effect=OSError("fixture")):
                        with self.assertRaises(ConnectorWorkError):
                            self.complete(work, queue=queue)
                elif status != "LEASED":
                    # Also exercise legacy durable failed/uncertain attempted rows.
                    with closing(queue.db()) as connection, connection:
                        connection.execute("UPDATE connector_work SET status=? WHERE id=?", (status, work["id"]))
                closer.body = "Refreshed while original external outcome is unresolved."
                bridge.prepare({"case_id": 1})
                with self.assertRaises(ConnectorWorkError):
                    queue.enqueue({"handoff_id": handoff["id"]})
                self.assertEqual(queue.snapshot()["summary"]["total"], 1)
                self.assertNotEqual(queue.get(work["id"])["status"], "CANCELLED")

    def test_explicit_no_action_retry_requires_true_evidence_and_exact_outer_hash(self):
        work = self.leased()
        self.failure(work)
        proof = self.proof(work)
        bad_proofs = [
            {key: value for key, value in proof.items() if key != "verified_no_side_effect"},
            dict(proof, verified_no_side_effect=False),
            dict(proof, verified_no_side_effect="true"),
            dict(proof, verified_no_side_effect=1),
            dict(proof, evidence_reference=""),
            dict(proof, request_sha256="wrong"),
            dict(proof, request_sha256=work["payload"]["request_sha256"]),
        ]
        for data in bad_proofs:
            with self.subTest(proof=data), self.assertRaises(ConnectorWorkError):
                self.queue.retry(data)
        self.assertIsNone(self.queue.lease({"worker": "cannot-blindly-replay"})["work"])
        queued = self.queue.retry(proof)
        self.assertEqual(queued["status"], "QUEUED")
        second = self.queue.lease({"worker": "explicitly-authorized-new-attempt"})["work"]
        self.assertEqual(second["id"], work["id"])
        self.assertEqual(second["attempts"], 2)
        self.assertNotEqual(second["lease_token"], work["lease_token"])

    def test_failure_keeps_original_attempt_identity_for_a_late_positive_receipt(self):
        work = self.leased()
        uncertain = self.failure(work)
        self.assertEqual(uncertain["status"], "UNCERTAIN")
        restarted, _ = self.restarted()
        self.assertIsNone(restarted.lease({"worker": "must-not-repeat-an-uncertain-attempt"})["work"])
        done = self.complete(work, queue=restarted)
        self.assertEqual(done["status"], "COMPLETED")
        self.assertEqual(done["attempts"], 1)

    def test_legacy_unproved_queued_retry_requires_new_no_action_evidence(self):
        work = self.leased()
        with closing(self.queue.db()) as connection, connection:
            connection.execute(
                "UPDATE connector_work SET status='QUEUED',lease_token_sha256='',lease_expires_at=NULL WHERE id=?",
                (work["id"],),
            )
            self.queue._event(connection, work["id"], "REQUEUED")
        restarted, _ = self.restarted()
        self.assertIsNone(restarted.lease({"worker": "must-not-trust-legacy-retry"})["work"])
        self.assertEqual(restarted.get(work["id"])["status"], "UNCERTAIN")
        self.assertEqual(restarted.retry(self.proof(work))["status"], "QUEUED")
        authorized = restarted.lease({"worker": "after-durable-no-action-proof"})["work"]
        self.assertEqual(authorized["attempts"], 2)

    def test_legacy_unproved_queued_retry_blocks_replacement_before_lease_sweep(self):
        work = self.leased()
        with closing(self.queue.db()) as connection, connection:
            connection.execute("UPDATE connector_work SET status='QUEUED' WHERE id=?", (work["id"],))
            self.queue._event(connection, work["id"], "REQUEUED")
        self.refresh_handoff()
        with self.assertRaises(ConnectorWorkError):
            self.enqueue()
        self.assertEqual(self.queue.get(work["id"])["attempts"], 1)
        self.assertNotEqual(self.queue.get(work["id"])["status"], "CANCELLED")

    def test_no_action_proof_cancels_superseded_work_without_replaying_old_payload(self):
        work = self.leased()
        self.failure(work)
        self.refresh_handoff()
        resolved = self.queue.retry(self.proof(work))
        self.assertEqual(resolved["status"], "CANCELLED")
        self.assertIsNone(self.queue.lease({"worker": "must-not-replay-old-content"})["work"])
        new = self.enqueue()
        self.assertNotEqual(new["id"], work["id"])
        self.assertEqual(new["payload"]["body"], self.closer.body)

    def test_stale_handoff_cas_keeps_receipt_without_attaching_it_to_refreshed_content(self):
        work = self.leased()
        apply_receipt = self.bridge.record_draft_created

        def refresh_between_queue_validation_and_bridge_write(data):
            self.refresh_handoff()
            return apply_receipt(data)

        with patch.object(self.bridge, "record_draft_created", side_effect=refresh_between_queue_validation_and_bridge_write):
            with self.assertRaises(ConnectorWorkError):
                self.complete(work)
        current = self.bridge.get(self.handoff["id"])
        self.assertEqual(current["status"], "HANDOFF_READY")
        self.assertEqual(current["gmail_draft_id"], "")
        self.assertNotEqual(current["request_sha256"], work["payload"]["request_sha256"])
        self.assertEqual(self.queue.get(work["id"])["status"], "RECEIPT_RECORDED")
        with self.assertRaises(ConnectorWorkError):
            self.reconcile(work)
        with self.assertRaises(ConnectorWorkError):
            self.enqueue()

    def test_bridge_hash_bound_receipt_rejects_a_conflicting_existing_draft(self):
        data = {
            "id": self.handoff["id"], "request_sha256": self.handoff["request_sha256"],
            **self.receipt(), "confirm": "RECORD GMAIL DRAFT CREATED",
        }
        first = self.bridge.record_draft_created(data)
        self.assertEqual(self.bridge.record_draft_created(data)["gmail_draft_id"], first["gmail_draft_id"])
        with self.assertRaises(OutreachBridgeError):
            self.bridge.record_draft_created(dict(data, **self.receipt("different")))
        self.assertEqual(self.bridge.get(self.handoff["id"])["gmail_draft_id"], first["gmail_draft_id"])

    def test_bridge_read_write_race_never_attaches_old_receipt_to_refreshed_content(self):
        _, other_bridge = self.restarted()
        other_db = other_bridge.db

        def immediate_db():
            connection = other_db()
            connection.execute("PRAGMA busy_timeout=0")
            return connection

        self.closer.body = "Content changed in a concurrent bridge instance."
        outcome = {}

        def refresh_after_receipt_read():
            try:
                other_bridge.prepare({"case_id": 1})
                outcome["refresh_committed"] = True
            except sqlite3.OperationalError as exc:
                self.assertIn("locked", str(exc))
                outcome["refresh_committed"] = False

        original_db = self.bridge.db
        first_connection = True

        def receipt_read_hook():
            nonlocal first_connection
            connection = original_db()
            if not first_connection:
                return connection
            first_connection = False
            return ReadInterleavingConnection(
                connection, "SELECT * FROM outreach_handoffs WHERE id=?", refresh_after_receipt_read,
            )

        data = {
            "id": self.handoff["id"], "request_sha256": self.handoff["request_sha256"],
            **self.receipt(), "confirm": "RECORD GMAIL DRAFT CREATED",
        }
        with patch.object(other_bridge, "db", side_effect=immediate_db):
            with patch.object(self.bridge, "db", side_effect=receipt_read_hook):
                try:
                    self.bridge.record_draft_created(data)
                except OutreachBridgeError:
                    self.assertTrue(outcome["refresh_committed"])
        current = self.bridge.get(self.handoff["id"])
        self.assertIn("refresh_committed", outcome)
        if outcome["refresh_committed"]:
            self.assertNotEqual(current["request_sha256"], self.handoff["request_sha256"])
            self.assertEqual(current["gmail_draft_id"], "")
        else:
            self.assertEqual(current["request_sha256"], self.handoff["request_sha256"])
            self.assertEqual(current["gmail_draft_id"], self.receipt()["draft_id"])

    def test_concurrent_prepare_never_erases_a_receipt_committed_after_its_read(self):
        _, other_bridge = self.restarted()
        other_db = other_bridge.db

        def immediate_db():
            connection = other_db()
            connection.execute("PRAGMA busy_timeout=0")
            return connection

        data = {
            "id": self.handoff["id"], "request_sha256": self.handoff["request_sha256"],
            **self.receipt(), "confirm": "RECORD GMAIL DRAFT CREATED",
        }
        outcome = {}

        def receipt_after_prepare_read():
            try:
                other_bridge.record_draft_created(data)
                outcome["receipt_committed"] = True
            except sqlite3.OperationalError as exc:
                self.assertIn("locked", str(exc))
                outcome["receipt_committed"] = False

        original_db = self.bridge.db
        first_connection = True

        def prepare_read_hook():
            nonlocal first_connection
            connection = original_db()
            if not first_connection:
                return connection
            first_connection = False
            return ReadInterleavingConnection(
                connection, "SELECT * FROM outreach_handoffs WHERE case_id=?", receipt_after_prepare_read,
            )

        self.closer.body = "The refreshed local content must not erase a committed provider receipt."
        with patch.object(other_bridge, "db", side_effect=immediate_db):
            with patch.object(self.bridge, "db", side_effect=prepare_read_hook):
                self.bridge.prepare({"case_id": 1})
        current = self.bridge.get(self.handoff["id"])
        self.assertIn("receipt_committed", outcome)
        if outcome["receipt_committed"]:
            self.assertEqual(current["status"], "GMAIL_DRAFT_CREATED")
            self.assertEqual(current["gmail_draft_id"], self.receipt()["draft_id"])
            self.assertEqual(current["request_sha256"], self.handoff["request_sha256"])
        else:
            self.assertEqual(current["status"], "HANDOFF_READY")
            self.assertEqual(current["gmail_draft_id"], "")

    def test_distinct_queue_instances_can_issue_only_one_lease_for_a_request(self):
        work = self.enqueue()
        second, _ = self.restarted()
        barrier = threading.Barrier(2)

        def lease(queue, worker):
            barrier.wait(timeout=5)
            return queue.lease({"worker": worker})["work"]

        with ThreadPoolExecutor(max_workers=2) as executor:
            first_future = executor.submit(lease, self.queue, "first")
            second_future = executor.submit(lease, second, "second")
            results = [first_future.result(timeout=10), second_future.result(timeout=10)]
        claimed = [row for row in results if row is not None]
        self.assertEqual(len(claimed), 1)
        self.assertEqual(claimed[0]["id"], work["id"])
        self.assertEqual(self.queue.get(work["id"])["attempts"], 1)

    def test_late_failure_from_another_instance_cannot_erase_a_receipt_journal(self):
        work = self.leased()
        second, _ = self.restarted()
        entered = threading.Event()
        release = threading.Event()
        apply_receipt = self.bridge.record_draft_created

        def delayed_bridge(data):
            entered.set()
            if not release.wait(timeout=5):
                raise OSError("fixture bridge wait timed out")
            return apply_receipt(data)

        with patch.object(self.bridge, "record_draft_created", side_effect=delayed_bridge):
            with ThreadPoolExecutor(max_workers=1) as executor:
                future = executor.submit(self.complete, work)
                try:
                    self.assertTrue(entered.wait(timeout=5))
                    journal = second.get(work["id"])
                    self.assertEqual(journal["status"], "RECEIPT_RECORDED")
                    try:
                        self.failure(work, queue=second)
                    except ConnectorWorkError:
                        pass
                    self.assertEqual(second.get(work["id"])["receipt_sha256"], journal["receipt_sha256"])
                    self.assertEqual(second.get(work["id"])["status"], "RECEIPT_RECORDED")
                finally:
                    release.set()
                self.assertEqual(future.result(timeout=10)["status"], "COMPLETED")


if __name__ == "__main__":
    unittest.main()
