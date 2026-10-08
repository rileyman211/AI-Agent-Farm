import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from engine.runner import WorkflowEngine


class PriceScoutEmptyLoopGuardTests(unittest.TestCase):
    def test_source_empty_scout_is_identified_as_blocker(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            (root/"intelligence").mkdir()
            (root/"output").mkdir()
            (root/"intelligence"/"candidate_research.json").write_text(
                json.dumps({"candidates":[],"research_sources":[{"url":"https://example.com/irrelevant"}]}),
                encoding="utf-8"
            )
            (root/"output"/"prospect_shortlist.json").write_text(
                json.dumps({"strong_leads":[],"possibilities":[],"skips":[]}),
                encoding="utf-8"
            )
            fake=SimpleNamespace(workspace=SimpleNamespace(root=lambda _id: root))
            self.assertTrue(WorkflowEngine._price_scout_empty_discovery(fake,"mission"))
            (root/"intelligence"/"candidate_research.json").write_text(
                json.dumps({"candidates":[{"business_name":"Business","sources":[{"url":"https://example.com"}]}]}),
                encoding="utf-8"
            )
            self.assertFalse(WorkflowEngine._price_scout_empty_discovery(fake,"mission"))

    def test_missing_or_invalid_discovery_does_not_fake_zero_result(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            fake=SimpleNamespace(workspace=SimpleNamespace(root=lambda _id: root))
            self.assertFalse(WorkflowEngine._price_scout_empty_discovery(fake,"mission"))

    def test_local_search_queries_quote_geography(self):
        mission={"workflow_id":"price_marketing_scout",
                 "workflow_pack":{"params":{"area":"St. Petersburg / Pinellas County, FL"}}}
        actions=WorkflowEngine._fallback_web_search_actions(mission)
        queries=[x["query"] for x in actions if x.get("tool")=="web.search"]
        self.assertGreaterEqual(len(queries),2)
        self.assertTrue(all('"St. Petersburg"' in q or '"Pinellas Park"' in q for q in queries))
        self.assertTrue(all('-jobs' in q for q in queries))
        self.assertTrue(any('alterations' in q for q in queries))
        self.assertTrue(any('restaurant' in q for q in queries))

    def test_local_fetch_does_not_spend_slots_on_stmicroelectronics(self):
        receipts=[{"ok":True,"tool":"web.search","results":[
            {"url":"https://www.st.com/content/st_com/en.html",
             "title":"STMicroelectronics Our technology starts with you",
             "snippet":"Microchips and embedded electronics"},
            {"url":"https://local-business.example/alterations",
             "title":"Le's Alterations St Petersburg FL",
             "snippet":"343 39th Avenue North, 727 phone"}
        ]}]
        actions=WorkflowEngine._fallback_web_fetch_actions(receipts,local_business_mode=True,max_actions=3)
        urls=[x["url"] for x in actions]
        self.assertNotIn("https://www.st.com/content/st_com/en.html",urls)
        self.assertIn("https://local-business.example/alterations",urls)


if __name__ == '__main__':
    unittest.main()
