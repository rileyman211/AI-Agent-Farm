import json
import tempfile
import unittest
from pathlib import Path

from tools.configure_starnet_ollama_farm import patch_roster, patch_save, MODEL


class StarNetOllamaFarmConfigTests(unittest.TestCase):
    def test_roster_gets_all_ultron_roles_on_ollama(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "agent.roster.json"
            p.write_text(json.dumps({
                "version": 1,
                "agents": [{"agentId":"vector","name":"VECTOR","provider":"openrouter","model":"old"}]
            }), encoding="utf-8")
            rows = patch_roster(p)
            got = json.loads(p.read_text(encoding="utf-8"))
            roles = {a["name"]: a for a in got["agents"]}
            for name in ["ORACLE","VECTOR","FORGE","WATCHDOG","SHIPPING"]:
                self.assertEqual(roles[name]["provider"], "ollama")
                self.assertEqual(roles[name]["model"], MODEL)
                self.assertEqual(roles[name]["approvalMode"], "ask")
            self.assertEqual(len([a for a in rows if a["name"] in roles]), len(rows))

    def test_save_global_and_agent_selection_move_to_ollama(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "agent.save.json"
            p.write_text(json.dumps({
                "version": 1,
                "updatedAt": 1,
                "savedAt": 1,
                "doc": {
                    "updatedAt": 1,
                    "prov": "openrouter",
                    "agent": {"id":"agent","name":"VECTOR","provider":"openrouter","model":"old","docs":{"identity":"keep"}},
                    "agents": []
                }
            }), encoding="utf-8")
            patch_save(p)
            got = json.loads(p.read_text(encoding="utf-8"))
            self.assertEqual(got["doc"]["prov"], "ollama")
            self.assertEqual(got["doc"]["agent"]["id"], "vector")
            self.assertEqual(got["doc"]["agent"]["provider"], "ollama")
            self.assertEqual(got["doc"]["agent"]["model"], MODEL)
            self.assertEqual(got["doc"]["agent"]["docs"]["identity"], "keep")
            crew = {a["name"]: a for a in got["doc"]["agents"]}
            for name in ["ORACLE","FORGE","WATCHDOG","SHIPPING"]:
                self.assertEqual(crew[name]["provider"], "ollama")
                self.assertEqual(crew[name]["model"], MODEL)


if __name__ == "__main__":
    unittest.main()
