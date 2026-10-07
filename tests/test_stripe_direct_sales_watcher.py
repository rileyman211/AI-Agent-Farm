import unittest
import ULTRON_STRIPE_DIRECT_SALES_WATCHER_WINDOWS as watcher


class StripeDirectSalesWatcherTests(unittest.TestCase):
    def setUp(self):
        self.calls = []
        self.original = watcher.request_json

        def fake(url, *, method="GET", headers=None, payload=None, timeout=20):
            self.calls.append({
                "url": url, "method": method, "headers": headers or {}, "payload": payload
            })
            return {"id": 1, "status": "PAYMENT_RECORDED_AUTO_DELIVERY_CONFIGURED"}

        watcher.request_json = fake

    def tearDown(self):
        watcher.request_json = self.original

    def base_session(self):
        return {
            "id": "cs_live_example",
            "livemode": True,
            "payment_status": "paid",
            "payment_link": watcher.PAYMENT_LINK_ID,
            "amount_total": watcher.EXPECTED_AMOUNT_CENTS,
            "currency": watcher.EXPECTED_CURRENCY,
            "payment_intent": "pi_live_example",
            "metadata": {"ultron_product_id": watcher.PRODUCT_ID},
            "customer_details": {"name": "Buyer", "email": "buyer@example.com"},
        }

    def test_exact_paid_live_session_records(self):
        result = watcher.record_paid_session("token", self.base_session())
        self.assertIsNotNone(result)
        self.assertEqual(len(self.calls), 1)
        payload = self.calls[0]["payload"]
        self.assertEqual(payload["confirm"], "RECORD VERIFIED LIVE DIRECT SALE")
        self.assertEqual(payload["amount_cents"], 2900)
        self.assertEqual(payload["payment_link_id"], watcher.PAYMENT_LINK_ID)

    def test_unpaid_session_is_ignored(self):
        row = self.base_session()
        row["payment_status"] = "unpaid"
        self.assertIsNone(watcher.record_paid_session("token", row))
        self.assertEqual(self.calls, [])

    def test_wrong_amount_is_ignored(self):
        row = self.base_session()
        row["amount_total"] = 4900
        self.assertIsNone(watcher.record_paid_session("token", row))
        self.assertEqual(self.calls, [])

    def test_testmode_session_is_ignored(self):
        row = self.base_session()
        row["livemode"] = False
        self.assertIsNone(watcher.record_paid_session("token", row))
        self.assertEqual(self.calls, [])


if __name__ == "__main__":
    unittest.main()