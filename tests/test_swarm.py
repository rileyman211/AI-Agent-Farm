import json
import tempfile
import unittest
from pathlib import Path

from engine.swarm import SwarmRegistry


class SwarmRegistryTests(unittest.TestCase):
    def make_registry(self):
        tmp = tempfile.TemporaryDirectory()
        path = Path(tmp.name) / "swarm.json"
        path.write_text(json.dumps({
            "enabled": True,
            "physical_concurrency": 2,
            "default_model": "qwen3:8b",
            "light_model": "qwen3:1.7b",
            "money_lanes": [
                {"id":"cash","pack_ids":["buyer_scout"],"priority_boost":100,"allocation_percent":70},
                {"id":"passive","pack_ids":["passive"],"priority_boost":20,"allocation_percent":30}
            ],
            "low_priority_pack_ids": ["legacy"],
            "low_priority_boost": -50,
            "pools": [
                {"id": "scout", "workflow_ids": ["buyers"], "stage_ids": ["discover"], "agent_ids": ["oracle"], "logical_slots": 24, "model": "qwen3:8b", "specialty": "research"},
                {"id": "verify", "workflow_ids": ["buyers"], "stage_ids": ["verify"], "agent_ids": ["oracle"], "logical_slots": 16, "model": "qwen3:8b", "specialty": "verification"},
                {"id": "generic_oracle", "agent_ids": ["oracle"], "logical_slots": 6, "model": "qwen3:8b"}
            ]
        }), encoding="utf-8")
        return tmp, SwarmRegistry(path)

    def test_summary_separates_logical_from_physical_capacity(self):
        tmp, swarm = self.make_registry()
        self.addCleanup(tmp.cleanup)
        summary = swarm.summary()
        self.assertTrue(summary["enabled"])
        self.assertEqual(summary["physical_concurrency"], 2)
        self.assertEqual(summary["logical_slots"], 46)
        self.assertEqual(summary["pools"], 3)

    def test_money_lane_priority_is_config_driven(self):
        tmp, swarm = self.make_registry()
        self.addCleanup(tmp.cleanup)
        self.assertEqual(swarm.lane_for_pack("buyer_scout")["id"], "cash")
        self.assertEqual(swarm.effective_priority("buyer_scout", 10), 110)
        self.assertEqual(swarm.effective_priority("passive", 80), 100)
        self.assertEqual(swarm.effective_priority("legacy", 100), 50)
        self.assertEqual(len(swarm.summary()["money_lanes"]), 2)

    def test_current_swarm_keeps_152_slots_and_four_money_lanes(self):
        swarm = SwarmRegistry(Path(__file__).resolve().parents[1] / "config" / "swarm.json")
        summary = swarm.summary()
        self.assertEqual(summary["logical_slots"], 152)
        self.assertEqual(len(summary["money_lanes"]), 4)
        self.assertEqual(sum(x["allocation_percent"] for x in summary["money_lanes"]), 100)
        active = swarm.select(mission_id="m-cash", workflow_id="active_cash_service", stage_id="build", agent_id="forge", pack_id="active_cash_microservice")
        self.assertEqual(active["pool_id"], "active_service_build")

    def test_worker_assignment_is_deterministic_and_stage_specific(self):
        tmp, swarm = self.make_registry()
        self.addCleanup(tmp.cleanup)
        args = dict(mission_id="abc123", workflow_id="buyers", agent_id="oracle", pack_id="")
        first = swarm.select(stage_id="discover", **args)
        again = swarm.select(stage_id="discover", **args)
        verify = swarm.select(stage_id="verify", **args)
        self.assertEqual(first, again)
        self.assertEqual(first["pool_id"], "scout")
        self.assertTrue(first["worker_id"].startswith("scout_"))
        self.assertEqual(first["model"], "qwen3:8b")
        self.assertEqual(verify["pool_id"], "verify")
        self.assertTrue(1 <= first["slot"] <= 24)
        self.assertTrue(1 <= verify["slot"] <= 16)

    def test_generic_role_pool_is_safe_fallback(self):
        tmp, swarm = self.make_registry()
        self.addCleanup(tmp.cleanup)
        row = swarm.select(mission_id="m2", workflow_id="other", stage_id="research", agent_id="oracle")
        self.assertEqual(row["pool_id"], "generic_oracle")
        self.assertEqual(row["logical_slots"], 6)


if __name__ == "__main__":
    unittest.main()