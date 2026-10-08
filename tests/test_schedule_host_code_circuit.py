import unittest

from engine.queueing import AutomationQueue


class ScheduleHostCodeCircuitTests(unittest.TestCase):
    def test_name_error_is_host_code_failure(self):
        sig = AutomationQueue._host_code_failure_signature("name 'Path' is not defined")
        self.assertTrue(sig)
        self.assertIn("path", sig)

    def test_transient_network_error_is_not_host_code_failure(self):
        self.assertEqual(
            AutomationQueue._host_code_failure_signature("connection reset by peer"),
            "",
        )


if __name__ == "__main__":
    unittest.main()
