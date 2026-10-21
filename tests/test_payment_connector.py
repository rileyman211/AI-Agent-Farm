"""Payment acceptance and recovery using local SQLite and synthetic provider facts."""
import json
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from engine.payment_connector import PaymentConnectorBridge, PaymentConnectorError
from engine.payment_router import PaymentCloseRouter, PaymentRouterError


class FixtureCash:
    def __init__(self):
        self.rows = {}
        self.events = []

    def get(self, opportunity_id):
        self.rows.setdefault(opportunity_id, {
            "id": opportunity_id, "name": "Synthetic Buyer", "offer_id": "fixture_offer",
            "offer_label": "Synthetic service", "status": "REPLIED_REPORTED",
            "payment_amount": 0.0, "payment_reference": "", "note": "Local fixture only.",
            "source_url": "https://example.com/fixture", "contact_reference": "fixture@example.com",
        })
        return dict(self.rows[opportunity_id])

    def update_status(self, data):
        row = self.get(data["id"])
        row["status"] = data["status"]
        if data["status"] == "PAID_RECORDED":
            if data.get("confirm") != "RECORD VERIFIED PAYMENT":
                raise ValueError("fixture payment confirmation required")
            row["payment_amount"] = data["payment_amount"]
            row["payment_reference"] = data["payment_reference"]
        self.rows[data["id"]] = row
        self.events.append(dict(data))
        return dict(row)


class FixtureAutomation:
    """Model AutomationQueue's durable idempotency contract without starting jobs."""
    def __init__(self):
        self.jobs = {}
        self.calls = []
        self.lock = threading.Lock()

    def enqueue(self, pack_id, params, inputs, *, priority=50, idempotency_key=None):
        with self.lock:
            self.calls.append(idempotency_key)
            if idempotency_key not in self.jobs:
                self.jobs[idempotency_key] = {
                    "id": "fixture-job-" + str(len(self.jobs) + 1), "pack_id": pack_id,
                    "params": dict(params), "priority": priority,
                    "idempotency_key": idempotency_key,
                }
            return dict(self.jobs[idempotency_key])


class FixtureCrash(BaseException):
    pass


class PaymentConnectorTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.config = self.root / "payment_router.json"
        self.config.write_text(json.dumps({
            "providers": ["stripe"], "currency": "USD",
            "fulfillment_packs": {"fixture_offer": "fixture_paid_fulfillment"},
            "truth_boundary": "Synthetic fixture receipts never prove production money.",
        }), encoding="utf-8")
        self.cash = FixtureCash()
        self.automation = FixtureAutomation()
        self.router, self.bridge = self.restarted()
        self.case = self.router.prepare({
            "opportunity_id": 1, "provider": "stripe", "amount": 35,
            "agreed_scope": "Deliver a synthetic test artifact after verified payment.",
        })
        self.handoff = self.bridge.prepare({"payment_case_id": self.case["id"], "mode": "live"})

    def restarted(self):
        router = PaymentCloseRouter(
            self.root / "router.sqlite3", self.config, self.cash, self.automation,
        )
        return router, PaymentConnectorBridge(self.root / "connector.sqlite3", router)

    def link_data(self, **changes):
        return {
            "id": self.handoff["id"], "stripe_context": "fixture:local-only",
            "product_id": "prod_fixture", "price_id": "price_fixture",
            "payment_link_id": "plink_fixture", "payment_url": "https://example.com/fixture-payment",
            "livemode": True, "confirm": "RECORD STRIPE PAYMENT LINK CREATED", **changes,
        }

    def settlement_data(self, **changes):
        return {
            "id": self.handoff["id"], "payment_reference": "pi_fixture_one",
            "payment_amount": 35, "currency": "USD", "livemode": True,
            "confirm": "RECORD VERIFIED STRIPE SETTLEMENT", **changes,
        }

    def link(self):
        return self.bridge.record_link_created(self.link_data())

    def settle(self):
        return self.bridge.record_settlement_observed(self.settlement_data())

    def reconcile(self, bridge=None):
        return (bridge or self.bridge).reconcile_settlement({"id": self.handoff["id"]})

    def assert_paid_once(self, out, router=None):
        self.assertEqual(out["settlement_receipt"]["status"], "APPLIED")
        case = (router or self.router).get(self.case["id"])
        self.assertEqual(case["status"], "FULFILLMENT_QUEUED")
        self.assertEqual(case["payment_observed_reference"], "pi_fixture_one")
        self.assertEqual(case["payment_observed_amount"], 35)
        self.assertEqual(self.cash.get(1)["payment_reference"], "pi_fixture_one")
        self.assertEqual(self.cash.get(1)["payment_amount"], 35)
        self.assertEqual(self.cash.get(1)["status"], "FULFILLMENT_RUNNING")
        self.assertEqual(len(self.automation.jobs), 1)
        self.assertIn("active-cash-paid:1:pi_fixture_one", self.automation.jobs)
        self.assertEqual(out["settlement_receipt"]["fulfillment_job_id"], case["fulfillment_job_id"])

    def test_link_receipt_replay_repairs_router_after_bridge_commit_and_restart(self):
        with patch.object(self.router, "record_request_created", side_effect=OSError("fixture router unavailable")):
            with self.assertRaises(OSError):
                self.link()
        self.assertEqual(self.bridge.get(self.handoff["id"])["status"], "STRIPE_LINK_CREATED")
        self.assertEqual(self.router.get(self.case["id"])["status"], "PAYMENT_HANDOFF_READY")
        router, bridge = self.restarted()
        bridge.record_link_created(self.link_data())
        self.assertEqual(router.get(self.case["id"])["status"], "PAYMENT_REQUEST_CREATED")
        self.assertEqual(self.cash.get(1)["status"], "PAYMENT_REQUESTED_REPORTED")
        self.assertFalse(self.automation.jobs)

    def test_link_replay_repairs_cash_after_router_commit(self):
        with patch.object(self.cash, "update_status", side_effect=OSError("fixture cash unavailable")):
            with self.assertRaises(OSError):
                self.link()
        self.assertEqual(self.router.get(self.case["id"])["status"], "PAYMENT_REQUEST_CREATED")
        self.assertEqual(self.cash.get(1)["status"], "REPLIED_REPORTED")
        router, bridge = self.restarted()
        bridge.record_link_created(self.link_data())
        self.assertEqual(router.get(self.case["id"])["provider_reference"], "stripe-payment-link:plink_fixture")
        self.assertEqual(self.cash.get(1)["status"], "PAYMENT_REQUESTED_REPORTED")

    def test_router_request_replay_itself_repairs_its_cash_projection(self):
        data = {
            "id": self.case["id"], "provider_reference": "stripe-payment-link:plink_fixture",
            "payment_url": "https://example.com/fixture-payment", "confirm": "RECORD EXTERNAL PAYMENT REQUEST",
        }
        with patch.object(self.cash, "update_status", side_effect=OSError("fixture cash unavailable")):
            with self.assertRaises(OSError):
                self.router.record_request_created(data)
        router, _ = self.restarted()
        router.record_request_created(data)
        self.assertEqual(self.cash.get(1)["status"], "PAYMENT_REQUESTED_REPORTED")

    def test_settlement_replay_repairs_paid_cash_before_queuing_fulfillment(self):
        self.link()
        update = self.cash.update_status

        def fail_paid(data):
            if data["status"] == "PAID_RECORDED":
                raise OSError("fixture stopped before cash payment commit")
            return update(data)

        with patch.object(self.cash, "update_status", side_effect=fail_paid):
            with self.assertRaises(OSError):
                self.settle()
        self.assertEqual(self.router.get(self.case["id"])["payment_observed_reference"], "pi_fixture_one")
        self.assertEqual(self.cash.get(1)["payment_reference"], "")
        self.assertFalse(self.automation.jobs)
        router, bridge = self.restarted()
        out = self.reconcile(bridge)
        self.assert_paid_once(out, router)

    def test_settlement_replay_repairs_final_cash_status_after_job_was_persisted(self):
        self.link()
        update = self.cash.update_status

        def fail_running(data):
            if data["status"] == "FULFILLMENT_RUNNING":
                raise OSError("fixture stopped before final cash status commit")
            return update(data)

        with patch.object(self.cash, "update_status", side_effect=fail_running):
            with self.assertRaises(OSError):
                self.settle()
        self.assertTrue(self.router.get(self.case["id"])["fulfillment_job_id"])
        self.assertEqual(self.cash.get(1)["status"], "PAID_RECORDED")
        router, bridge = self.restarted()
        self.assert_paid_once(self.reconcile(bridge), router)

    def assert_enqueue_interruption_recovers(self, *, after_enqueue, crash):
        self.link()
        enqueue = self.automation.enqueue

        def interrupted(*args, **kwargs):
            if after_enqueue:
                enqueue(*args, **kwargs)
            if crash:
                raise FixtureCrash("fixture process stopped")
            raise OSError("fixture automation persistence failed")

        with patch.object(self.automation, "enqueue", side_effect=interrupted):
            with self.assertRaises(FixtureCrash if crash else OSError):
                self.settle()
        pending = self.bridge.get(self.handoff["id"])
        self.assertEqual(pending["status"], "STRIPE_SETTLEMENT_PENDING")
        self.assertEqual(pending["settlement_receipt"]["payment_reference"], "pi_fixture_one")
        self.assertNotEqual(pending["settlement_receipt"]["status"], "APPLIED")
        router, bridge = self.restarted()
        self.assert_paid_once(self.reconcile(bridge), router)
        self.assert_paid_once(self.reconcile(bridge), router)

    def test_failure_before_fulfillment_enqueue_is_recoverable(self):
        self.assert_enqueue_interruption_recovers(after_enqueue=False, crash=False)

    def test_failure_after_fulfillment_enqueue_reuses_the_same_job(self):
        self.assert_enqueue_interruption_recovers(after_enqueue=True, crash=False)

    def test_crash_before_fulfillment_enqueue_recovers_from_receipt_journal(self):
        self.assert_enqueue_interruption_recovers(after_enqueue=False, crash=True)

    def test_crash_after_fulfillment_enqueue_never_duplicates_the_job(self):
        self.assert_enqueue_interruption_recovers(after_enqueue=True, crash=True)

    def test_real_cash_and_queue_stores_recover_after_committed_enqueue_and_full_reconstruction(self):
        from engine.active_cash import ActiveCashEngine
        from engine.packs import WorkflowPackRegistry
        from engine.queueing import AutomationQueue
        from engine.state import StateStore

        root = self.root / "real-stores"
        config = root / "config"
        config.mkdir(parents=True)
        offers = config / "offers.json"
        offers.write_text(json.dumps({"offers": [
            {"id": "fixture_offer", "label": "Synthetic service", "enabled": True},
        ]}), encoding="utf-8")
        packs_path = config / "packs.json"
        packs_path.write_text(json.dumps({"packs": [{
            "id": "fixture_paid_fulfillment", "workflow_id": "fixture_never_executed",
            "enabled": True, "title_template": "Synthetic paid fixture for {buyer}",
            "brief_template": "{scope}", "parameters": [
                {"name": name, "max_length": 5000} for name in
                ("buyer", "offer", "scope", "payment_reference", "source_context")
            ],
        }]}), encoding="utf-8")
        router_config = config / "router.json"
        router_config.write_text(self.config.read_text(encoding="utf-8"), encoding="utf-8")

        def construct_all():
            store = StateStore(root / "data/state.json", lambda: {
                "missions": [], "events": [], "metrics": {}, "event_seq": 0,
            })
            # No queue workers start, and the inert engine has no action methods.
            queue = AutomationQueue(
                root / "data/automation.sqlite3", WorkflowPackRegistry(packs_path), object(), store,
            )
            self.addCleanup(queue.stop)
            cash = ActiveCashEngine(root / "data/cash.sqlite3", offers)
            router = PaymentCloseRouter(root / "data/router.sqlite3", router_config, cash, queue)
            bridge = PaymentConnectorBridge(root / "data/connector.sqlite3", router)
            return store, queue, cash, router, bridge

        store, queue, cash, router, bridge = construct_all()
        opportunity = cash.create({
            "name": "Synthetic persisted buyer", "offer_id": "fixture_offer", "channel": "direct",
            "contact_reference": "fixture@example.com", "warmth": "inbound", "expected_value": 35,
        })
        cash.update_status({
            "id": opportunity["id"], "status": "REPLIED_REPORTED",
            "external_reference": "fixture: simulated buyer reply", "confirm": "RECORD EXTERNAL REPLY",
        })
        case = router.prepare({
            "opportunity_id": opportunity["id"], "provider": "stripe", "amount": 35,
            "agreed_scope": "Synthetic SQLite recovery acceptance; no production fulfillment.",
        })
        handoff = bridge.prepare({"payment_case_id": case["id"], "mode": "live"})
        bridge.record_link_created(self.link_data(id=handoff["id"]))
        enqueue = queue.enqueue

        def crash_after_durable_enqueue(*args, **kwargs):
            enqueue(*args, **kwargs)
            raise FixtureCrash("fixture stopped after real queue committed and before router stored job id")

        with patch.object(queue, "enqueue", side_effect=crash_after_durable_enqueue):
            with self.assertRaises(FixtureCrash):
                bridge.record_settlement_observed(self.settlement_data(id=handoff["id"]))
        original_job = queue.snapshot()["jobs"][0]
        self.assertEqual(original_job["state"], "QUEUED")
        self.assertEqual(router.get(case["id"])["fulfillment_job_id"], "")
        self.assertEqual(cash.get(opportunity["id"])["status"], "PAID_RECORDED")

        # Rebuild every component, including Cash, StateStore, the pack registry,
        # and AutomationQueue. Only files, not fixture dictionaries, survive.
        recovered_store, recovered_queue, recovered_cash, recovered_router, recovered_bridge = construct_all()
        for _ in range(2):
            result = recovered_bridge.reconcile_settlement({"id": handoff["id"]})
            self.assertEqual(result["settlement_receipt"]["status"], "APPLIED")
            self.assertEqual(result["settlement_receipt"]["fulfillment_job_id"], original_job["id"])
        jobs = recovered_queue.snapshot()["jobs"]
        self.assertEqual(len(jobs), 1)
        self.assertEqual(jobs[0]["id"], original_job["id"])
        self.assertEqual(jobs[0]["state"], "QUEUED")
        self.assertEqual(jobs[0]["idempotency_key"], f"active-cash-paid:{opportunity['id']}:pi_fixture_one")
        self.assertEqual(recovered_router.get(case["id"])["fulfillment_job_id"], original_job["id"])
        recovered_opportunity = recovered_cash.get(opportunity["id"])
        self.assertEqual(recovered_opportunity["payment_reference"], "pi_fixture_one")
        self.assertEqual(recovered_opportunity["payment_amount"], 35)
        self.assertEqual(recovered_opportunity["status"], "FULFILLMENT_RUNNING")
        self.assertEqual(recovered_store.state["missions"], [])
        self.assertIsNone(queue.thread)
        self.assertIsNone(recovered_queue.thread)

    def test_router_success_before_connector_applied_commit_recovers_after_restart(self):
        self.link()
        mark = self.bridge._mark_receipt

        def stop_before_applied(handoff_id, status, **kwargs):
            if status == "APPLIED":
                raise FixtureCrash("fixture connector stopped before APPLIED commit")
            return mark(handoff_id, status, **kwargs)

        with patch.object(self.bridge, "_mark_receipt", side_effect=stop_before_applied):
            with self.assertRaises(FixtureCrash):
                self.settle()
        router, bridge = self.restarted()
        self.assert_paid_once(self.reconcile(bridge), router)

    def test_duplicate_settlement_never_duplicates_paid_fulfillment(self):
        self.link()
        first = self.settle()
        self.assert_paid_once(first)
        second = self.settle()
        self.assert_paid_once(second)
        self.assertEqual(first["settlement_receipt"]["id"], second["settlement_receipt"]["id"])
        self.assertEqual(self.bridge.snapshot()["summary"]["settlements_recorded"], 1)

    def test_conflicting_settlement_never_replaces_journal_or_payment_truth(self):
        self.link()
        self.settle()
        for change in ({"payment_reference": "pi_different"}, {"payment_amount": 34}, {"currency": "EUR"}, {"livemode": False}):
            with self.subTest(change=change), self.assertRaises(PaymentConnectorError):
                self.bridge.record_settlement_observed(self.settlement_data(**change))
        self.assertEqual(self.bridge.get(self.handoff["id"])["settlement_receipt"]["payment_reference"], "pi_fixture_one")
        self.assertEqual(self.cash.get(1)["payment_reference"], "pi_fixture_one")
        self.assertEqual(len(self.automation.jobs), 1)

    def test_amount_currency_and_test_activity_cannot_create_settlement_truth(self):
        self.link()
        for change in ({"payment_amount": 34.99}, {"payment_amount": 35.01}, {"currency": "EUR"}, {"livemode": False}):
            with self.subTest(change=change), self.assertRaises(PaymentConnectorError):
                self.bridge.record_settlement_observed(self.settlement_data(**change))
        self.assertIsNone(self.bridge.get(self.handoff["id"])["settlement_receipt"])
        self.assertEqual(self.cash.get(1)["payment_reference"], "")
        self.assertFalse(self.automation.jobs)

    def test_test_link_is_neither_payment_request_nor_settlement(self):
        handoff = self.bridge.prepare({"payment_case_id": self.case["id"], "mode": "test"})
        self.bridge.record_link_created(self.link_data(id=handoff["id"], livemode=False))
        self.assertEqual(self.bridge.get(handoff["id"])["cash_truth"], "TESTMODE_LINK_ONLY")
        self.assertEqual(self.router.get(self.case["id"])["status"], "PAYMENT_HANDOFF_READY")
        with self.assertRaises(PaymentConnectorError):
            self.settle()
        self.assertFalse(self.automation.jobs)
        self.assertEqual(self.cash.get(1)["payment_reference"], "")

    def test_conflicting_link_receipt_never_replaces_provider_evidence(self):
        self.link()
        for key in ("stripe_context", "product_id", "price_id", "payment_link_id", "payment_url"):
            value = "https://example.com/different" if key == "payment_url" else "different-" + key
            with self.subTest(key=key), self.assertRaises(PaymentConnectorError):
                self.bridge.record_link_created(self.link_data(**{key: value}))
        self.assertEqual(self.bridge.get(self.handoff["id"])["stripe_payment_link_id"], "plink_fixture")
        self.assertFalse(self.automation.jobs)

    def test_exact_link_replay_after_settlement_preserves_paid_and_fulfillment_truth(self):
        self.link()
        first = self.settle()
        router, bridge = self.restarted()
        bridge.record_link_created(self.link_data())
        self.assert_paid_once(bridge.get(self.handoff["id"]), router)
        self.assertEqual(router.get(self.case["id"])["fulfillment_job_id"], first["settlement_receipt"]["fulfillment_job_id"])

    def test_livemode_requires_native_boolean_provider_evidence(self):
        for flag in ("false", "true", 0, 1, None):
            with self.subTest(stage="link", livemode=flag), self.assertRaises(PaymentConnectorError):
                self.bridge.record_link_created(self.link_data(livemode=flag))
        self.assertEqual(self.bridge.get(self.handoff["id"])["status"], "HANDOFF_READY")
        self.link()
        for flag in ("false", "true", 0, 1, None):
            with self.subTest(stage="settlement", livemode=flag), self.assertRaises(PaymentConnectorError):
                self.bridge.record_settlement_observed(self.settlement_data(livemode=flag))
        self.assertIsNone(self.bridge.get(self.handoff["id"])["settlement_receipt"])
        self.assertFalse(self.automation.jobs)

    def test_router_rejects_nonfinite_request_or_observed_amounts(self):
        for amount in (float("nan"), float("inf"), float("-inf"), 0, -1):
            with self.subTest(stage="prepare", amount=amount), self.assertRaises(PaymentRouterError):
                self.router.prepare({
                    "opportunity_id": 1, "provider": "stripe", "amount": amount,
                    "agreed_scope": "Synthetic fixture scope.",
                })
        self.link()
        for amount in (float("nan"), float("inf"), float("-inf"), 0, -1):
            with self.subTest(stage="observed", amount=amount), self.assertRaises(PaymentRouterError):
                self.router.record_payment_observed({
                    "id": self.case["id"], "payment_amount": amount, "payment_reference": "pi_invalid_amount",
                    "confirm": "RECORD VERIFIED PAYMENT",
                })
        self.assertEqual(self.router.get(self.case["id"])["payment_observed_reference"], "")
        self.assertFalse(self.automation.jobs)

    def test_connector_rejects_nonfinite_settlement_amounts(self):
        self.link()
        for amount in (float("nan"), float("inf"), float("-inf")):
            with self.subTest(amount=amount), self.assertRaises(PaymentConnectorError):
                self.bridge.record_settlement_observed(self.settlement_data(payment_amount=amount))
        self.assertIsNone(self.bridge.get(self.handoff["id"])["settlement_receipt"])
        self.assertFalse(self.automation.jobs)

    def test_router_requires_exact_requested_amount_before_payment_truth(self):
        self.link()
        for amount in (34.99, 35.01):
            with self.subTest(amount=amount), self.assertRaises(PaymentRouterError):
                self.router.record_payment_observed({
                    "id": self.case["id"], "payment_amount": amount, "payment_reference": "pi_wrong_amount",
                    "confirm": "RECORD VERIFIED PAYMENT",
                })
        self.assertEqual(self.cash.get(1)["payment_reference"], "")
        self.assertEqual(self.router.get(self.case["id"])["payment_observed_reference"], "")
        self.assertFalse(self.automation.jobs)

    def test_recorded_link_cannot_advance_router_after_request_terms_changed(self):
        # Refresh local terms after the connector request was prepared, before
        # the provider receipt arrives for the original $35 request.
        self.router.prepare({
            "opportunity_id": 1, "provider": "stripe", "amount": 40,
            "agreed_scope": "A different amount was agreed after handoff creation.",
        })
        with self.assertRaises((PaymentConnectorError, PaymentRouterError)):
            self.link()
        router, bridge = self.restarted()
        with self.assertRaises((PaymentConnectorError, PaymentRouterError)):
            bridge.record_link_created(self.link_data())
        self.assertEqual(router.get(self.case["id"])["status"], "PAYMENT_HANDOFF_READY")
        self.assertEqual(router.get(self.case["id"])["requested_amount"], 40)
        self.assertEqual(self.cash.get(1)["status"], "REPLIED_REPORTED")
        self.assertFalse(self.automation.jobs)

    def test_optional_router_link_terms_reject_changed_amount_or_currency(self):
        data = {
            "id": self.case["id"], "provider_reference": "stripe-payment-link:plink_fixture",
            "payment_url": self.link_data()["payment_url"], "confirm": "RECORD EXTERNAL PAYMENT REQUEST",
            "expected_amount": 35, "expected_currency": "USD",
        }
        for changes in ({"expected_amount": 40}, {"expected_currency": "EUR"}):
            with self.subTest(changes=changes), self.assertRaises(PaymentRouterError):
                self.router.record_request_created(dict(data, **changes))
        self.assertEqual(self.router.get(self.case["id"])["status"], "PAYMENT_HANDOFF_READY")
        self.assertEqual(self.cash.get(1)["status"], "REPLIED_REPORTED")

    def test_conflicting_cash_payment_stops_fulfillment_before_and_after_restart(self):
        self.link()
        self.cash.rows[1].update({
            "status": "PAID_RECORDED", "payment_amount": 35, "payment_reference": "pi_other_evidence",
        })
        with self.assertRaises((PaymentConnectorError, PaymentRouterError)):
            self.settle()
        router, bridge = self.restarted()
        with self.assertRaises((PaymentConnectorError, PaymentRouterError)):
            self.reconcile(bridge)
        self.assertEqual(self.cash.get(1)["payment_reference"], "pi_other_evidence")
        self.assertFalse(self.automation.jobs)
        self.assertNotEqual(bridge.get(self.handoff["id"])["settlement_receipt"]["status"], "APPLIED")

    def test_router_conflicting_payment_stops_receipt_reconciliation(self):
        self.link()
        self.router.record_payment_observed({
            "id": self.case["id"], "payment_amount": 35, "payment_reference": "pi_existing_evidence",
            "confirm": "RECORD VERIFIED PAYMENT",
        })
        with self.assertRaises(PaymentConnectorError):
            self.settle()
        self.assertEqual(self.bridge.get(self.handoff["id"])["settlement_receipt"]["status"], "CONFLICT")
        self.assertEqual(self.router.get(self.case["id"])["payment_observed_reference"], "pi_existing_evidence")
        self.assertEqual(self.cash.get(1)["payment_reference"], "pi_existing_evidence")
        self.assertEqual(len(self.automation.jobs), 1)

    def test_legacy_applied_receipt_replay_repairs_missing_cash_payment_projection(self):
        self.link()
        self.settle()
        self.cash.rows[1].update({
            "status": "PAYMENT_REQUESTED_REPORTED", "payment_amount": 0, "payment_reference": "",
        })
        router, bridge = self.restarted()
        self.assert_paid_once(self.reconcile(bridge), router)
        self.assertEqual(len(self.automation.jobs), 1)

    def test_paid_replays_preserve_later_fulfilled_status(self):
        self.link()
        self.settle()
        self.cash.rows[1]["status"] = "FULFILLED_RECORDED"
        router, bridge = self.restarted()
        self.reconcile(bridge)
        bridge.record_link_created(self.link_data())
        self.assertEqual(self.cash.get(1)["status"], "FULFILLED_RECORDED")
        self.assertEqual(self.cash.get(1)["payment_reference"], "pi_fixture_one")
        self.assertEqual(router.get(self.case["id"])["status"], "FULFILLMENT_QUEUED")
        self.assertEqual(len(self.automation.jobs), 1)

    def second_case(self):
        case = self.router.prepare({
            "opportunity_id": 2, "provider": "stripe", "amount": 35,
            "agreed_scope": "A second synthetic buyer scope.",
        })
        return case

    def test_shared_provider_request_reference_does_not_imply_payment_for_either_case(self):
        self.link()
        other = self.second_case()
        self.router.record_request_created({
            "id": other["id"], "provider_reference": "stripe-payment-link:plink_fixture",
            "payment_url": self.link_data()["payment_url"], "confirm": "RECORD EXTERNAL PAYMENT REQUEST",
        })
        for case_id, opportunity_id in ((self.case["id"], 1), (other["id"], 2)):
            self.assertEqual(self.router.get(case_id)["status"], "PAYMENT_REQUEST_CREATED")
            self.assertEqual(self.cash.get(opportunity_id)["status"], "PAYMENT_REQUESTED_REPORTED")
            self.assertEqual(self.cash.get(opportunity_id)["payment_reference"], "")
        self.assertFalse(self.automation.jobs)

    def test_payment_reference_cannot_settle_two_router_cases(self):
        self.link()
        self.settle()
        other = self.second_case()
        self.router.record_request_created({
            "id": other["id"], "provider_reference": "stripe-payment-link:plink_second",
            "payment_url": "https://example.com/fixture-second", "confirm": "RECORD EXTERNAL PAYMENT REQUEST",
        })
        with self.assertRaises(PaymentRouterError):
            self.router.record_payment_observed({
                "id": other["id"], "payment_reference": "pi_fixture_one", "payment_amount": 35,
                "confirm": "RECORD VERIFIED PAYMENT",
            })
        self.assertEqual(self.cash.get(2)["payment_reference"], "")
        self.assertEqual(len(self.automation.jobs), 1)

    def test_settlement_reference_cannot_bind_two_connector_handoffs(self):
        self.link()
        self.settle()
        other = self.second_case()
        handoff = self.bridge.prepare({"payment_case_id": other["id"], "mode": "live"})
        self.bridge.record_link_created(self.link_data(
            id=handoff["id"], payment_link_id="plink_second", payment_url="https://example.com/fixture-second",
        ))
        with self.assertRaises(PaymentConnectorError):
            self.bridge.record_settlement_observed(self.settlement_data(id=handoff["id"]))
        self.assertIsNone(self.bridge.get(handoff["id"])["settlement_receipt"])
        self.assertEqual(self.cash.get(2)["payment_reference"], "")
        self.assertEqual(len(self.automation.jobs), 1)

    def test_distinct_router_instances_cannot_concurrently_bind_the_same_payment(self):
        self.link()
        other = self.second_case()
        self.router.record_request_created({
            "id": other["id"], "provider_reference": "stripe-payment-link:plink_second",
            "payment_url": "https://example.com/fixture-second", "confirm": "RECORD EXTERNAL PAYMENT REQUEST",
        })
        second_router, _ = self.restarted()
        barrier = threading.Barrier(2)

        def observe(router, case_id):
            barrier.wait(timeout=5)
            try:
                return router.record_payment_observed({
                    "id": case_id, "payment_reference": "pi_one_concurrent_fixture", "payment_amount": 35,
                    "confirm": "RECORD VERIFIED PAYMENT",
                })
            except PaymentRouterError:
                return None

        with ThreadPoolExecutor(max_workers=2) as executor:
            futures = [executor.submit(observe, self.router, self.case["id"]), executor.submit(observe, second_router, other["id"])]
            results = [future.result(timeout=10) for future in futures]
        self.assertEqual(sum(result is not None for result in results), 1)
        self.assertEqual(len(self.automation.jobs), 1)

    def payout_data(self, **changes):
        return {
            "payout_reference": "po_fixture", "settlement_payment_reference": "pi_fixture_one",
            "external_reference": "fixture: observed payout record", "status": "PAID",
            "amount": 33.5, "currency": "USD", "confirm": "RECORD OBSERVED STRIPE PAYOUT", **changes,
        }

    def test_payout_requires_applied_settlement_and_remains_separate_from_payment_truth(self):
        self.link()
        with self.assertRaises(PaymentConnectorError):
            self.bridge.record_payout_observed(self.payout_data())
        self.settle()
        cash_before = self.cash.get(1)
        payout = self.bridge.record_payout_observed(self.payout_data())
        repeated = self.bridge.record_payout_observed(self.payout_data())
        self.assertEqual(repeated["id"], payout["id"])
        self.assertEqual(self.cash.get(1), cash_before)
        self.assertEqual(len(self.automation.jobs), 1)
        summary = self.bridge.payout_snapshot()
        self.assertEqual(summary["summary"]["paid"], 1)
        self.assertIn("not proof of bank deposit", summary["truth_boundary"])
        for change in ({"amount": 99}, {"currency": "EUR"}, {"external_reference": "different"}):
            with self.subTest(change=change), self.assertRaises(PaymentConnectorError):
                self.bridge.record_payout_observed(self.payout_data(**change))

    def test_payout_rejects_nonfinite_amounts_without_advancing_payment_truth(self):
        self.link()
        self.settle()
        cash = self.cash.get(1)
        for amount in (float("nan"), float("inf"), float("-inf"), 0, -1):
            with self.subTest(amount=amount), self.assertRaises(PaymentConnectorError):
                self.bridge.record_payout_observed(self.payout_data(amount=amount))
        self.assertEqual(self.bridge.payout_snapshot()["summary"]["observed"], 0)
        self.assertEqual(self.cash.get(1), cash)
        self.assertEqual(len(self.automation.jobs), 1)


if __name__ == "__main__":
    unittest.main()
