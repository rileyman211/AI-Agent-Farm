import unittest

import ULTRON_PASSIVE_INCOME_WINDOWS as launcher


class PassiveIncomeLauncherTests(unittest.TestCase):
    def valid_plan(self):
        return {
            "jobs": [{
                "pack_id": "passive_income_factory",
                "priority": 100,
                "params": {
                    "audience_hint": "Choose a narrow source-backed buyer; avoid generic AI productivity",
                    "product_constraints": "digital reusable buyer-ready assets; no fabricated metrics or outcomes",
                    "distribution_constraints": "Owned/direct landing page + existing live Stripe after approval; no Etsy; no Price Marketing storefront",
                },
            }]
        }

    def test_accepts_exact_passive_factory_route(self):
        jobs = launcher.validate_plan(self.valid_plan())
        self.assertEqual([x["pack_id"] for x in jobs], launcher.EXPECTED)
        self.assertEqual(jobs[0]["priority"], 100)

    def test_rejects_old_multi_job_passive_route(self):
        plan = self.valid_plan()
        plan["jobs"].append({"pack_id": "content_affiliate_pilot", "priority": 78, "params": {}})
        with self.assertRaises(RuntimeError):
            launcher.validate_plan(plan)

    def test_rejects_active_cash_hijack(self):
        plan = {"jobs": [{"pack_id": "active_cash_buyer_scout","priority": 100,"params": {"product_constraints": "digital", "distribution_constraints": "no Etsy"}}]}
        with self.assertRaises(RuntimeError):
            launcher.validate_plan(plan)

    def test_rejects_missing_lane_exclusions(self):
        plan = self.valid_plan()
        plan["jobs"][0]["params"]["distribution_constraints"] = "any marketplace"
        with self.assertRaises(RuntimeError):
            launcher.validate_plan(plan)

    def test_rejects_missing_owned_stripe_route(self):
        plan = self.valid_plan()
        plan["jobs"][0]["params"]["distribution_constraints"] = "no Etsy; no Price Marketing"
        with self.assertRaises(RuntimeError):
            launcher.validate_plan(plan)

    def test_rejects_generic_ai_route(self):
        plan = self.valid_plan()
        plan["jobs"][0]["params"]["audience_hint"] = "choose any broad audience"
        with self.assertRaises(RuntimeError):
            launcher.validate_plan(plan)


if __name__ == "__main__":
    unittest.main()
