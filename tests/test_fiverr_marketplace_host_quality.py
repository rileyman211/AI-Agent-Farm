"""Regression: WATCHDOG may not approve physically present but incorrect marketplace copy."""
from engine.quality import QualityGate

class FakeWS:
    def __init__(self, fiverr, etsy):
        self.fs=[
            {"path":"output/first_fiverr_gig.md","size":len(fiverr),"preview":fiverr,"sha256":"a"},
            {"path":"output/first_etsy_listing.md","size":len(etsy),"preview":etsy,"sha256":"b"},
        ]
        self.report={}
    def list_files(self, _id, include_preview=True):
        return self.fs
    def verify_inputs(self, _id, _inputs):
        return []
    def runtime_write_json(self, _id, path, body):
        self.report[path]=body

MISSION={"id":"test-market-qa","workflow_id":"fiverr_profile_quick_services","input_files":[],"tool_audit":[]}
WATCHDOG={"decision":"PASS","reasons":["Ready"],"inspected_paths":["output/first_fiverr_gig.md","output/first_etsy_listing.md"]}

def test_host_rejects_inaccurate_dimensions_and_wrong_fiverr_scope():
    ws=FakeWS("Basic $45 300 word copy; Standard $95; Premium $165",
              "12 SVG square posts 600x600, 12 story posts 600x1200, 24 PNG previews. Original. No Canva templates.")
    result=QualityGate(ws).evaluate(dict(MISSION),dict(WATCHDOG))
    assert result["decision"]=="REVISE"
    assert "marketplace_buyer_truth_contract" in result["hard_failures"]

def test_host_accepts_correct_descriptions_but_does_not_publish():
    ws=FakeWS(
       "PROVENANCE: Basic $45 includes 3 social captions and 1 Google Business post, "
       "Standard $95, Premium $165; 2-day delivery, one revision, no result guarantees.",
       "PROVENANCE: 12 original SVG square 1080x1080 posts plus 12 SVG story 1080x1920 posts, "
       "24 PNG previews, 12 original captions CSV. These are not Canva templates."
    )
    result=QualityGate(ws).evaluate(dict(MISSION),dict(WATCHDOG))
    assert result["decision"]=="PASS",result
    assert not result["hard_failures"]
