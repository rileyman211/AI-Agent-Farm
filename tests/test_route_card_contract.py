import copy
import unittest
from tools.route_card_contract import validate_route_card

CARD = {
    "task": "Create verified synthetic CSV cleanup demo",
    "inputs": ["synthetic generated data only"],
    "steps": [
        {"component": "chatgpt", "model": "gpt-6", "tool": "review", "action": "define field meanings", "why": "ambiguity", "output": "rules"},
        {"component": "python", "model": "none", "tool": "csv", "action": "clean rows", "why": "deterministic", "output": "clean.csv"},
        {"component": "qa", "model": "none", "tool": "assertions", "action": "check IDs and counts", "why": "independent verification", "output": "report.json"}
    ],
    "expected_outputs": ["clean.csv", "report.json"],
    "qa": ["reopen clean.csv", "verify exact original IDs"],
    "permissions": {"scope": "isolated development", "requires_owner_approval": False, "prohibited_actions": ["production write", "customer outreach", "paid API"]},
    "cost": {"paid_api_allowed": False, "local_gpu": "none"},
    "failure_policy": "Stop, report exact failing test; no replay of previous job",
    "next_action": "Run isolated local test"
}


class RouteCardTests(unittest.TestCase):
    def test_valid_card(self):
        self.assertEqual(validate_route_card(CARD), [])

    def test_missing_evidence(self):
        bad = copy.deepcopy(CARD)
        bad["qa"] = []
        self.assertTrue(any("qa" in x for x in validate_route_card(bad)))

    def test_deterministic_must_not_use_llm(self):
        bad = copy.deepcopy(CARD)
        bad["steps"][1]["model"] = "qwen3:14b"
        self.assertTrue(any("deterministic" in x for x in validate_route_card(bad)))

    def test_approval_field_required(self):
        bad = copy.deepcopy(CARD)
        del bad["permissions"]["requires_owner_approval"]
        self.assertTrue(any("permissions.requires_owner_approval" in x for x in validate_route_card(bad)))

    def test_tool_cannot_be_implicit(self):
        bad = copy.deepcopy(CARD)
        bad["steps"][0]["tool"] = ""
        self.assertTrue(any("steps[0].tool" in x for x in validate_route_card(bad)))

    def test_plan_is_bounded(self):
        bad = copy.deepcopy(CARD)
        bad["steps"] *= 5
        self.assertTrue(any("exceeds 12" in x for x in validate_route_card(bad)))


if __name__ == "__main__":
    unittest.main()
