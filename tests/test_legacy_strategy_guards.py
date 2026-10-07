import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]

class LegacyStrategyGuardTests(unittest.TestCase):
    def test_legacy_strategy_writers_are_guarded(self):
        targets=[
            ROOT/"tools"/"reset_active_cash_focus.py",
            ROOT/"tools"/"life_science_cutover.py",
            ROOT/"tools"/"upgrade_direct_employer_yield.py",
            ROOT/"tools"/"upgrade_hourly_life_science_v2.py",
            ROOT/"tools"/"enable_zero_upfront_apps_tmp.py",
            ROOT/"_patch_pm_product_funnel.py",
        ]
        for p in targets:
            text=p.read_text(encoding="utf-8-sig")
            self.assertIn("LEGACY STRATEGY REVERSION GUARD",text,p.name)

    def test_reset_refuses_during_today_cash(self):
        env=dict(os.environ)
        env.pop("ULTRON_ALLOW_LEGACY_STRATEGY_REVERSION",None)
        p=subprocess.run([sys.executable,str(ROOT/"tools"/"reset_active_cash_focus.py")],
                         cwd=str(ROOT),env=env,capture_output=True,text=True)
        self.assertNotEqual(p.returncode,0)
        self.assertIn("REFUSED",p.stdout+p.stderr)

if __name__=="__main__":
    unittest.main()