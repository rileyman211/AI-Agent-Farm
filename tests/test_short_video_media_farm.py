import json
import unittest
from pathlib import Path

from engine.packs import WorkflowPackRegistry
from engine.workflows import WorkflowRegistry

ROOT = Path(__file__).resolve().parents[1]


class ShortVideoMediaFarmTests(unittest.TestCase):
    def test_lane_config_has_cross_platform_and_safety_controls(self):
        cfg = json.loads((ROOT / "config" / "short_video_media.json").read_text(encoding="utf-8"))
        self.assertEqual(cfg["lane_id"], "short_video_media_farm")
        ids = {p["id"] for p in cfg["platforms"]}
        self.assertEqual(ids, {"youtube_shorts", "tiktok", "instagram_reels", "facebook_reels"})
        self.assertFalse(cfg["guardrails"]["auto_publish"])
        self.assertFalse(cfg["guardrails"]["auto_spend"])
        self.assertFalse(cfg["guardrails"]["unlicensed_third_party_clips"])
        self.assertIn("Owned digital products or templates sold through an approved direct checkout", cfg["monetization_priority"])

    def test_workflow_loads_and_requires_originality_qa(self):
        workflows = WorkflowRegistry(ROOT / "config" / "workflows")
        wf = workflows.get("short_video_media_farm")
        ids = [s["id"] for s in wf["stages"]]
        self.assertEqual(ids, ["research", "strategy", "production", "qa", "ship"])
        production = next(s for s in wf["stages"] if s["id"] == "production")["instructions"]
        qa = next(s for s in wf["stages"] if s["id"] == "qa")["instructions"]
        self.assertIn("output/render_manifest.json", production)
        self.assertIn("ORIGINAL concepts", production)
        self.assertIn("unlicensed media/music", qa)
        self.assertIn("fabricated", qa.lower())

    def test_pack_compiles_to_new_workflow_and_keeps_external_actions_gated(self):
        packs = WorkflowPackRegistry(ROOT / "config" / "workflow_packs.json")
        compiled = packs.compile("short_video_media_farm", {
            "performance_feedback": "{\"observed_video_count\":2,\"total_observed_views\":70}"
        })
        self.assertEqual(compiled["workflow_id"], "short_video_media_farm")
        self.assertEqual(compiled["delivery_recipe_id"], None)
        self.assertIn("NO AUTO-PUBLISH", compiled["brief"])
        self.assertIn("AI Agent Farm", compiled["brief"])
        self.assertIn("YouTube Shorts", compiled["params"]["platforms"])
        self.assertIn("total_observed_views", compiled["brief"])


if __name__ == "__main__":
    unittest.main()
