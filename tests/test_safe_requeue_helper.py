import importlib.util
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "safe_requeue_helper",
    ROOT / "tools" / "requeue_latest_commander_safe_failures.py",
)
MODULE = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(MODULE)


class SafeRequeueHelperTests(unittest.TestCase):
    def test_winerror_10054_is_safe_transient(self):
        msg = "[WinError 10054] An existing connection was forcibly closed by the remote host"
        self.assertTrue(MODULE.safe_failure(msg, "passive_income_factory"))

    def test_socket_reset_still_respects_mission_safety(self):
        mission = {
            "status": "FAILED",
            "approval": {"status": "NOT_REQUESTED"},
            "steps": [],
            "error": "[WinError 10054] An existing connection was forcibly closed by the remote host",
        }
        ok, reason = MODULE.mission_safe(mission)
        self.assertTrue(ok, reason)

        mission["approval"] = {"status": "APPROVED"}
        ok, reason = MODULE.mission_safe(mission)
        self.assertFalse(ok)
        self.assertIn("approval", reason)


if __name__ == "__main__":
    unittest.main()
