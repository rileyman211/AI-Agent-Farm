import json
import tempfile
import unittest
from pathlib import Path

from tools.short_video_render import RenderManifestError, load_manifest, materialize


class ShortVideoRenderTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def _manifest(self, data):
        path = self.root / "manifest.json"
        path.write_text(json.dumps(data), encoding="utf-8")
        return path

    def valid_data(self):
        return {
            "version": 1,
            "videos": [
                {
                    "id": "ultron_001",
                    "title": "I gave my AI farm one job",
                    "width": 1080,
                    "height": 1920,
                    "fps": 30,
                    "scenes": [
                        {"duration_seconds": 1.5, "text": "I gave 5 AI agents one job.", "voiceover": "I gave five AI agents one job."},
                        {"duration_seconds": 3.5, "text": "Then the queue failed.", "voiceover": "Then the queue failed."}
                    ]
                }
            ]
        }

    def test_valid_manifest_parses(self):
        videos = load_manifest(self._manifest(self.valid_data()))
        self.assertEqual(len(videos), 1)
        self.assertEqual(videos[0].video_id, "ultron_001")
        self.assertEqual(len(videos[0].scenes), 2)

    def test_rejects_horizontal_and_unsafe_paths(self):
        data = self.valid_data()
        data["videos"][0]["width"] = 1920
        data["videos"][0]["height"] = 1080
        with self.assertRaises(RenderManifestError):
            load_manifest(self._manifest(data))

        data = self.valid_data()
        data["videos"][0]["scenes"][0]["asset_path"] = "../secret.png"
        with self.assertRaises(RenderManifestError):
            load_manifest(self._manifest(data))

    def test_materialize_creates_frames_concat_and_plan_without_claiming_render(self):
        video = load_manifest(self._manifest(self.valid_data()))[0]
        plan = materialize(video, self.root / "renders")
        video_dir = self.root / "renders" / "ultron_001"
        self.assertTrue((video_dir / "frames" / "scene_001.png").exists())
        self.assertTrue((video_dir / "frames" / "scene_002.png").exists())
        self.assertTrue((video_dir / "scenes.ffconcat").exists())
        self.assertTrue((video_dir / "render_plan.json").exists())
        self.assertTrue((video_dir / "voiceover.txt").exists())
        concat = (video_dir / "scenes.ffconcat").read_text(encoding="utf-8")
        self.assertIn("frames/scene_001.png", concat)
        self.assertNotIn(str(video_dir).replace("\\\\", "/") + "/frames", concat)
        self.assertIn("I gave five AI agents one job.", (video_dir / "voiceover.txt").read_text(encoding="utf-8"))
        self.assertFalse(plan["rendered"])
        self.assertFalse(Path(plan["output_path"]).exists())
        self.assertEqual(plan["frame_count"], 2)
        self.assertAlmostEqual(plan["duration_seconds"], 5.0)


if __name__ == "__main__":
    unittest.main()
