import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class AgentSupervisorWiringTests(unittest.TestCase):
    def test_runtime_wires_supervisor_once(self):
        text = (ROOT / "runtime.py").read_text(encoding="utf-8")
        self.assertIn("from engine.agent_supervisor import AgentSupervisor", text)
        self.assertIn("agent_supervisor = AgentSupervisor", text)
        self.assertIn("agent_supervisor.start()", text)
        self.assertIn("'/api/agent-supervisor'", text)
        self.assertIn("agent_supervisor.stop()", text)
        self.assertEqual(text.count("'agent_supervisor': True"), 1)

    def test_chat_status_exposes_supervisor(self):
        text = (ROOT / "ULTRON_CHAT_CONTROL_WINDOWS.py").read_text(encoding="utf-8")
        self.assertIn('request_json("/api/agent-supervisor"', text)
        self.assertIn('"agent_supervisor": {', text)


if __name__ == "__main__":
    unittest.main()
