import unittest

from engine.cancel_policy import protected_cancel_requires_force


class PassiveCancelGuardTests(unittest.TestCase):
    def test_passive_pipeline_requires_explicit_force(self):
        for pack_id in (
            'passive_income_factory',
            'passive_distribution_prep',
            'content_affiliate_pilot',
        ):
            self.assertTrue(protected_cancel_requires_force(pack_id))

    def test_active_money_jobs_are_protected_from_accidental_cancel(self):
        for pack_id in ("active_cash_buyer_scout", "direct_employer_application_pack"):
            self.assertTrue(protected_cancel_requires_force(pack_id))

    def test_non_passive_jobs_keep_normal_cancel_behavior(self):
        for pack_id in ('active_cash_microservice', 'price_marketing_scout', ''):
            self.assertFalse(protected_cancel_requires_force(pack_id))


if __name__ == '__main__':
    unittest.main()
