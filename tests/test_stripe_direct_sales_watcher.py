import json
import tempfile
import unittest
from pathlib import Path

import ULTRON_STRIPE_DIRECT_SALES_WATCHER_WINDOWS as watcher


class StripeDirectSalesWatcherTests(unittest.TestCase):
    def setUp(self):
        self.calls = []
        self.original = watcher.request_json

        def fake(url, *, method="GET", headers=None, payload=None, timeout=20):
            self.calls.append({
                "url": url, "method": method, "headers": headers or {}, "payload": payload
            })
            return {"id": 1, "status": "FULFILLMENT_QUEUED"}

        watcher.request_json = fake

    def tearDown(self):
        watcher.request_json = self.original

    def offer(self, offer_id="restaurant_starter_29", link="plink_29", amount=2900):
        return {
            "offer_id": offer_id,
            "stripe_payment_link_id": link,
            "expected_amount_cents": amount,
            "_currency": "usd",
        }

    def base_session(self, offer=None):
        offer = offer or self.offer()
        return {
            "id": "cs_live_example",
            "livemode": True,
            "payment_status": "paid",
            "payment_link": offer["stripe_payment_link_id"],
            "amount_total": offer["expected_amount_cents"],
            "currency": "usd",
            "payment_intent": "pi_live_example",
            "created": 1791475200,
            "metadata": {"ultron_offer": offer["offer_id"]},
            "customer_details": {"name": "Buyer", "email": "buyer@example.com"},
        }

    def test_exact_paid_live_starter_records(self):
        offer = self.offer()
        result = watcher.record_paid_session("token", self.base_session(offer), offer)
        self.assertIsNotNone(result)
        payload = self.calls[0]["payload"]
        self.assertEqual(payload["amount_cents"], 2900)
        self.assertEqual(payload["payment_link_id"], "plink_29")
        self.assertEqual(payload["confirm"], "RECONCILE VERIFIED LIVE STRIPE SALE")
        self.assertEqual(payload["provider_event_kind"], "stripe_checkout_session_created")
        self.assertEqual(payload["provider_event_at"], "2026-10-08T13:20:00+00:00")
        self.assertTrue(self.calls[0]["url"].endswith("/api/price-marketing-reconciliation/stripe-sale"))

    def test_service_custom_fields_become_intake(self):
        offer = self.offer("quick_marketing_audit_35", "plink_35", 3500)
        row = self.base_session(offer)
        row["custom_fields"] = [
            {"key": "website", "type": "text", "text": {"value": "https://example.com"}},
            {"key": "focus", "type": "text", "text": {"value": "Google profile"}},
        ]
        row["collected_information"] = {"business_name": "Acme LLC"}
        watcher.record_paid_session("token", row, offer)
        payload = self.calls[0]["payload"]
        self.assertEqual(payload["intake"]["website"], "https://example.com")
        self.assertEqual(payload["intake"]["focus"], "Google profile")
        self.assertEqual(payload["intake"]["business"], "Acme LLC")
        self.assertEqual(payload["buyer"], "Acme LLC")

    def test_promo_intake_captures_required_fields(self):
        offer = self.offer("same_day_promo_pack_49", "plink_49", 4900)
        row = self.base_session(offer)
        row["custom_fields"] = [
            {"key": "website", "text": {"value": "https://restaurant.example"}},
            {"key": "promo", "text": {"value": "Lunch special"}},
        ]
        watcher.record_paid_session("token", row, offer)
        payload = self.calls[0]["payload"]
        self.assertEqual(payload["intake"], {
            "website": "https://restaurant.example",
            "promo": "Lunch special",
        })

    def test_wrong_offer_metadata_is_ignored(self):
        offer = self.offer("same_day_promo_pack_49", "plink_49", 4900)
        row = self.base_session(offer)
        row["metadata"] = {"ultron_offer": "some_other_offer"}
        self.assertIsNone(watcher.record_paid_session("token", row, offer))
        self.assertEqual(self.calls, [])

    def test_unpaid_wrong_amount_and_testmode_are_ignored(self):
        offer = self.offer()
        for patch in [
            {"payment_status": "unpaid"},
            {"amount_total": 4900},
            {"livemode": False},
        ]:
            row = self.base_session(offer)
            row.update(patch)
            self.assertIsNone(watcher.record_paid_session("token", row, offer))
        self.assertEqual(self.calls, [])

    def test_load_offers_reads_all_configured_links(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "direct_sales.json"
            path.write_text(json.dumps({
                "currency": "USD",
                "offers": [
                    {"offer_id": "a", "stripe_payment_link_id": "plink_a", "expected_amount_cents": 2900},
                    {"offer_id": "b", "stripe_payment_link_id": "plink_b", "expected_amount_cents": 3500},
                    {"offer_id": "disabled_shape", "stripe_payment_link_id": "", "expected_amount_cents": 1},
                ],
            }), encoding="utf-8")
            offers = watcher.load_offers(path)
        self.assertEqual([x["offer_id"] for x in offers], ["a", "b"])
        self.assertTrue(all(x["_currency"] == "usd" for x in offers))


if __name__ == "__main__":
    unittest.main()
