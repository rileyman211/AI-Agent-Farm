import unittest
from unittest.mock import patch

import ULTRON_TONIGHT_CASH_WINDOWS as launcher


class TonightCashLauncherTests(unittest.TestCase):
    @patch.object(launcher, "start_runtime")
    @patch.object(launcher, "token", return_value="test-token")
    @patch.object(launcher, "request_json", return_value={"id": "job-1", "pack_id": "active_cash_buyer_scout"})
    def test_queues_one_verified_life_science_scout(self, request_json, token, start_runtime):
        self.assertEqual(launcher.main(), 0)
        start_runtime.assert_called_once()
        token.assert_called_once()
        request_json.assert_called_once()
        kwargs = request_json.call_args.kwargs
        self.assertEqual(request_json.call_args.args[0], "/api/automation/enqueue")
        self.assertEqual(kwargs["payload"]["pack_id"], "active_cash_buyer_scout")
        self.assertEqual(kwargs["payload"]["priority"], 100)
        self.assertEqual(kwargs["payload"]["params"]["quantity"], "30")
        self.assertEqual(kwargs["payload"]["params"]["auto_prepare_count"], "15")

    @patch.object(launcher, "start_runtime")
    @patch.object(launcher, "token", return_value="test-token")
    def test_rejects_partial_buyer_preparation_policy(self, token, start_runtime):
        bad = dict(launcher.BUYER_PARAMS)
        bad["auto_prepare_count"] = "4"
        with patch.object(launcher, "BUYER_PARAMS", bad):
            with self.assertRaisesRegex(RuntimeError, "30 found / 15 prepared"):
                launcher.main()

    def test_launcher_keeps_external_actions_human_gated(self):
        from pathlib import Path
        source = Path(launcher.__file__).read_text(encoding="utf-8")
        self.assertIn("External outreach, spending, account changes and payment actions remain human-gated", source)
        self.assertNotIn("money_opportunity_scout", source)


if __name__ == "__main__":
    unittest.main()