import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import ULTRON_FIRST_CASH_BRIDGE_WINDOWS as bridge
import ULTRON_MONETIZATION_MODE_WINDOWS as monetization


class MonetizationNoRecurringTests(unittest.TestCase):
    def test_bridge_uses_zero_specs_and_does_not_seed_when_monetizing(self):
        with tempfile.TemporaryDirectory() as td:
            marker = Path(td) / "first_cash_bridge.json"
            seen = {}
            def fake_configure(token, specs):
                seen["specs"] = list(specs)
                return [], ["legacy-schedule"]
            with patch.object(bridge, "MARKER", marker),                  patch.object(bridge, "start_hidden_runtime"),                  patch.object(bridge, "get_token", return_value="token"),                  patch.object(bridge, "start_sms_watcher_hidden", return_value={"enabled": True}),                  patch.object(bridge, "monetization_mode_active", return_value=True),                  patch.object(bridge, "configure_schedules", side_effect=fake_configure),                  patch.object(bridge, "enqueue_if_idle") as enqueue:
                bridge.main()
            self.assertEqual(seen["specs"], [])
            enqueue.assert_not_called()
            data = json.loads(marker.read_text(encoding="utf-8"))
            self.assertEqual(data["schedule_ids"], [])
            self.assertEqual(data["initial_jobs"], [])
            self.assertEqual(data["allocation"]["new_discovery"], 0)
            self.assertIn("no recurring discovery", data["cadence_ratio"])

    def test_monetization_launcher_overwrites_old_allocation_and_locks_discovery(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            marker = root / "data" / "monetization_mode.json"
            marker.parent.mkdir(parents=True)
            marker.write_text(json.dumps({
                "active": True,
                "mode": "MONETIZATION_MODE",
                "allocation": {"direct_cash_conversion": 60, "direct_digital_products": 25, "owned_content_distribution": 15}
            }), encoding="utf-8")
            ladder = root / "config" / "price_marketing_entry_ladder.json"
            ladder.parent.mkdir(parents=True)
            ladder.write_text(json.dumps({
                "version": 5,
                "status": "PARTIAL_LIVE",
                "readiness_gate": {"starter_29_advertising_enabled": True, "new_ladder_advertising_enabled": False},
                "tiers": [{
                    "id": "restaurant_starter_29",
                    "name": "Restaurant Direct-Order Starter Kit",
                    "price_usd": 29,
                    "status": "LIVE_AUTODELIVERY",
                    "checkout_url": "https://buy.stripe.com/cNi6oIbOA2ch7hh4m54F20c",
                    "stripe_payment_link_id": "plink_1UNxA8IVP6IwaaNgI4mDu5oC",
                    "delivery_url": "https://example.com/delivery",
                    "fulfillment_verified": True
                }]
            }), encoding="utf-8")
            fake_result = type("R", (), {"returncode": 0})()
            with patch.object(monetization, "ROOT", root),                  patch.object(monetization, "MARKER", marker),                  patch.object(monetization.subprocess, "run", return_value=fake_result),                  self.assertRaises(SystemExit) as cm:
                monetization.main()
            self.assertEqual(cm.exception.code, 0)
            data = json.loads(marker.read_text(encoding="utf-8"))
            self.assertEqual(data["allocation"], {
                "conversion_existing_opportunities": 80,
                "live_direct_product_sales": 20,
                "new_discovery": 0,
            })
            self.assertTrue(data["recurring_discovery_locked"])
            self.assertTrue(data["discovery_locked"])
            self.assertEqual(data["live_direct_product"]["stripe_payment_link_id"], "plink_1UNxA8IVP6IwaaNgI4mDu5oC")


if __name__ == "__main__":
    unittest.main()