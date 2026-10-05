import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class ActiveCashApplyQueueTests(unittest.TestCase):
    def test_queue_merges_ultron_and_live_sources(self):
        payload = json.loads((ROOT / "config" / "active_cash_apply_queue.json").read_text(encoding="utf-8"))
        rows = payload["opportunities"]
        self.assertGreaterEqual(len(rows), 10)
        origins = {str(x.get("origin") or "") for x in rows}
        self.assertIn("ULTRON", origins)
        self.assertIn("LIVE_WEB+ULTRON", origins)
        titles = {x["title"] for x in rows}
        self.assertIn("B2B Prospect Researcher for Founder/Decision-Maker Lead List — No Outreach", titles)
        self.assertIn("Content Editor & QA Specialist for IT Marketing Content", titles)

    def test_top_four_are_apply_now_and_have_proposals(self):
        payload = json.loads((ROOT / "config" / "active_cash_apply_queue.json").read_text(encoding="utf-8"))
        rows = sorted(payload["opportunities"], key=lambda x: int(x["rank"]))
        for row in rows[:4]:
            self.assertEqual(row["status"], "APPLY_NOW")
            self.assertTrue(row["url"].startswith("https://"))
            proposal = ROOT / row["proposal_file"]
            self.assertTrue(proposal.is_file(), row["proposal_file"])

    def test_dashboard_exposes_job_and_proposal_links(self):
        html = (ROOT / "active_cash" / "APPLY_NOW.html").read_text(encoding="utf-8")
        self.assertIn("Tonight Cash — Apply Now", html)
        self.assertIn("ForgeForm", html)
        self.assertIn("Lead Research for Meta Ads", html)
        self.assertIn("Open Upwork Job", html)
        self.assertIn("Open Proposal", html)


if __name__ == "__main__":
    unittest.main()
