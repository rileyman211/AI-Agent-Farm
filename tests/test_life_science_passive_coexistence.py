import ast
import unittest
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]

class LifeSciencePassiveCoexistenceTests(unittest.TestCase):
    def test_cleanup_preserves_passive_pipeline(self):
        path=ROOT/"tools"/"life_science_queue_cleanup.py"
        source=path.read_text(encoding="utf-8")
        tree=ast.parse(source)
        allowed=None
        for node in tree.body:
            if isinstance(node,ast.Assign) and any(isinstance(t,ast.Name) and t.id=="allowed" for t in node.targets):
                allowed=ast.literal_eval(node.value)
                break
        self.assertIsNotNone(allowed)
        for pack_id in (
            "active_cash_buyer_scout",
            "active_cash_microservice",
            "passive_income_factory",
            "passive_distribution_prep",
            "content_affiliate_pilot",
        ):
            self.assertIn(pack_id,allowed)

if __name__=="__main__":
    unittest.main()
