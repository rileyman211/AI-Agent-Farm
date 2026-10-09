import json
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class PriceMarketingRefillRuntimeTests(unittest.TestCase):
    def test_runtime_starts_refill_loop_and_exposes_status(self):
        runtime = (ROOT / 'runtime.py').read_text(encoding='utf-8')
        self.assertIn("name='price-marketing-refill'", runtime)
        self.assertIn('revenue.autonomous_refill_tick()', runtime)
        self.assertIn("payload['price_marketing_refill']=revenue.refill_snapshot()", runtime)
        self.assertIn("'/api/price-marketing-refill'", runtime)
        self.assertIn("'autonomous_price_marketing_refill': True", runtime)

    def test_refill_configuration_is_bounded_and_local_only(self):
        cfg = json.loads((ROOT / 'config' / 'prospect_finder.json').read_text(encoding='utf-8'))
        refill = cfg['autonomous_refill']
        self.assertTrue(refill['enabled'])
        self.assertGreaterEqual(refill['check_interval_seconds'], 15)
        self.assertLessEqual(refill['fresh_scout_quantity'], 20)
        self.assertGreaterEqual(refill['min_hours_between_fresh_scouts'], 1)
        rules = ' '.join(refill['rules']).lower()
        self.assertIn('reuse verified unprepared strong leads', rules)
        self.assertIn('one refill action per unchanged conversion-learning decision state', rules)
        self.assertIn('never authorizes email sends', rules)
        self.assertIn('spend', rules)

    def test_refill_engine_has_durable_decision_and_cooldown_guards(self):
        revenue = (ROOT / 'engine' / 'revenue.py').read_text(encoding='utf-8')
        self.assertIn('price_marketing_refill_state', revenue)
        self.assertIn('NO_CHANGE_ALREADY_ACTED', revenue)
        self.assertIn('HOLD_SCOUT_ALREADY_OPEN', revenue)
        self.assertIn('HOLD_FRESH_SCOUT_COOLDOWN', revenue)
        self.assertIn('HOLD_ERROR_RETRY_COOLDOWN', revenue)
        self.assertIn('PREPARED_EXISTING', revenue)
        self.assertIn('STARTED_FRESH_SCOUT', revenue)


if __name__ == '__main__':
    unittest.main()
