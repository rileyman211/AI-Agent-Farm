import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

class PassiveQualityPolicyTests(unittest.TestCase):
    def test_workflow_policy(self):
        wf = json.loads((ROOT/"config"/"workflows"/"passive_income_factory.json").read_text(encoding="utf-8"))
        stages = {s["id"]: s for s in wf["stages"]}
        self.assertIn("broad AI productivity", stages["research"]["instructions"])
        self.assertIn("DIRECT STRIPE FIRST", stages["production"]["instructions"])
        self.assertIn("do not rewrite production files", stages["qa"]["instructions"])
        self.assertIn("inspected_paths", stages["qa"]["instructions"])

    def test_commander_defaults(self):
        cfg = json.loads((ROOT/"config"/"workflow_packs.json").read_text(encoding="utf-8"))
        pack = next(p for p in cfg["packs"] if p["id"] == "passive_income_factory")
        self.assertIn("owned/direct landing page", pack["brief_template"].lower())
        defaults = {p["name"]: p.get("default","") for p in pack["parameters"]}
        self.assertIn("existing live Stripe", defaults["distribution_constraints"])
        self.assertIn("avoid generic AI productivity", defaults["audience_hint"])

    def test_host_quality_policy(self):
        text = (ROOT/"engine"/"quality.py").read_text(encoding="utf-8")
        self.assertIn("passive_income_factory_no_unsupported_commercial_promises", text)
        self.assertIn("passive_income_factory_narrow_buyer", text)
        self.assertIn("passive_income_factory_owned_stripe_route", text)
        self.assertIn("'output/lead_magnet.md': 1800", text)

if __name__ == "__main__":
    unittest.main()
