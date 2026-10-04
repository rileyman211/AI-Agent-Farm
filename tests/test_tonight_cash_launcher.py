import unittest

import ULTRON_TONIGHT_CASH_WINDOWS as launcher


class TonightCashLauncherTests(unittest.TestCase):
    def test_accepts_exact_verified_two_job_plan(self):
        plan = {
            "jobs": [
                {
                    "pack_id": "active_cash_buyer_scout",
                    "priority": 100,
                    "params": {"quantity": "8", "auto_prepare_count": "8"},
                },
                {
                    "pack_id": "money_opportunity_scout",
                    "priority": 94,
                    "params": {},
                },
            ]
        }
        jobs = launcher.validate_plan(plan)
        self.assertEqual([x["pack_id"] for x in jobs], launcher.EXPECTED)

    def test_rejects_old_four_job_route(self):
        plan = {
            "jobs": [
                {"pack_id": "active_cash_buyer_scout", "priority": 100, "params": {"quantity": "8", "auto_prepare_count": "8"}},
                {"pack_id": "money_opportunity_scout", "priority": 94, "params": {}},
                {"pack_id": "content_affiliate_pilot", "priority": 78, "params": {}},
                {"pack_id": "digital_product_pilot", "priority": 65, "params": {}},
            ]
        }
        with self.assertRaises(RuntimeError):
            launcher.validate_plan(plan)

    def test_rejects_partial_buyer_preparation(self):
        plan = {
            "jobs": [
                {
                    "pack_id": "active_cash_buyer_scout",
                    "priority": 100,
                    "params": {"quantity": "8", "auto_prepare_count": "4"},
                },
                {"pack_id": "money_opportunity_scout", "priority": 94, "params": {}},
            ]
        }
        with self.assertRaises(RuntimeError):
            launcher.validate_plan(plan)


if __name__ == "__main__":
    unittest.main()
