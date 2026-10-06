import unittest

from engine.runner import WorkflowEngine


class ContentOutputAliasCompatibilityTests(unittest.TestCase):
    def test_content_output_map_materializes_required_files(self):
        mission = {"workflow_id": "content_affiliate_pilot"}
        payload = {
            "output": {
                "guide.md": "PROVENANCE: test\nGuide",
                "social_post_1.md": "PROVENANCE: test\nOne",
                "social_post_2.md": "PROVENANCE: test\nTwo",
                "tracking_plan.md": "PROVENANCE: test\nCTA_STATUS=NONE_CONFIGURED",
                "publishing_checklist.md": "PROVENANCE: test\nChecklist",
            }
        }

        normalized, count = WorkflowEngine._normalize_passive_output_aliases(
            mission, "drafts", payload
        )

        self.assertEqual(count, 5)
        self.assertEqual(
            {row["path"] for row in normalized["writes"]},
            {
                "output/guide.md",
                "output/social_post_1.md",
                "output/social_post_2.md",
                "output/tracking_plan.md",
                "output/publishing_checklist.md",
            },
        )

    def test_content_alias_rejects_unexpected_paths(self):
        mission = {"workflow_id": "content_affiliate_pilot"}
        payload = {
            "output": {
                "guide.md": "PROVENANCE: test\nGuide",
                "../outside.txt": "should never materialize",
                "random.md": "not a required output",
            }
        }

        normalized, count = WorkflowEngine._normalize_passive_output_aliases(
            mission, "drafts", payload
        )

        self.assertEqual(count, 1)
        self.assertEqual(normalized["writes"][0]["path"], "output/guide.md")


if __name__ == "__main__":
    unittest.main()