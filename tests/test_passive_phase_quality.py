import tempfile
import unittest
from pathlib import Path

from engine.passive_phase_quality import evaluate_passive_phase, materialize_passive_research, passive_research_source_candidates, sanitize_passive_strategy_text, semantic_revise_is_wrong_phase
from engine.permissions import CapabilityRegistry
from engine.workspace import WorkspaceManager

ROOT = Path(__file__).resolve().parents[1]


class PassivePhaseQualityTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.permissions = CapabilityRegistry(ROOT / "config" / "agents.json")
        self.workspace = WorkspaceManager(self.base / "runs", self.permissions)
        self.mid = "m1"

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, agent, rel, text):
        self.workspace.write_text(self.mid, agent, rel, text)

    def test_research_gate_rejects_old_failure_shape_and_future_readiness_claims(self):
        self.write(
            "oracle",
            "intelligence/passive_niche_research.md",
            """## B2B Sales Lead Qualification Niche Research
Businesses struggle with lead qualification. 43% spend >20 hours/month.
### Product
Instant download via Stripe.
Case Study: How XYZ Company Increased B2B Sales by 40%.
""",
        )
        report = evaluate_passive_phase(self.workspace, self.mid, "research_qa")
        self.assertEqual(report["decision"], "REVISE")
        text = " ".join(report["reasons"]).lower()
        self.assertIn("4 direct opened source urls", text)
        self.assertIn("provider/readiness", text)
        self.assertIn("quantified", text)

    def test_research_gate_passes_phase_complete_research_without_production_files(self):
        rows = []
        for i in range(1, 5):
            rows.append(
                f"""## Niche {i}
Buyer/problem: narrow B2B pain {i}
Direct source URL: https://example.com/source-{i}
Checked: 2026-10-06
Commercial signal: paid alternative is visible on the opened page.
Recurring pain: repeated operational need.
Distribution access: public buyer community.
Maintenance burden: low.
UNKNOWN: exact conversion rate.
"""
            )
        rows.append(
            """## Chosen Niche
Niche 2 has the clearest observable commercial signal.
"""
        )
        self.write("oracle", "intelligence/passive_niche_research.md", "\n".join(rows))
        report = evaluate_passive_phase(self.workspace, self.mid, "research_qa")
        self.assertEqual(report["decision"], "PASS", report)

    def test_strategy_gate_rejects_fake_results_custom_service_and_ready_stripe(self):
        self.write("oracle", "intelligence/passive_niche_research.md", "verified research placeholder")
        self.write(
            "vector",
            "plans/passive_catalog_strategy.md",
            """PRIMARY BUYER: B2B sales operations teams
EVIDENCE: opened research
ASSUMPTIONS / UNKNOWN: willingness to pay
PRODUCT 1: reusable qualification workbook
PRODUCT 2: reusable vendor scorecard plus 1-hour consulting call
LEAD MAGNET: sample worksheet
BUNDLE: both products
SAME PRIMARY BUYER: yes
$0-UPFRONT FIRST-SALE PATH: direct outreach
PLANNED CHECKOUT / FULFILLMENT AFTER APPROVAL: Stripe-integrated landing page
Case study: XYZ Company increased revenue by 40%.
""",
        )
        report = evaluate_passive_phase(self.workspace, self.mid, "scope_qa")
        self.assertEqual(report["decision"], "REVISE")
        text = " ".join(report["reasons"]).lower()
        self.assertIn("custom-service-heavy", text)
        self.assertIn("fake/unsupported", text)
        self.assertIn("readiness", text)

    def test_strategy_gate_passes_plan_without_requiring_output_files(self):
        self.write("oracle", "intelligence/passive_niche_research.md", "verified research placeholder")
        self.write(
            "vector",
            "plans/passive_catalog_strategy.md",
            """PRIMARY BUYER: laboratory operations managers at small biotech firms
EVIDENCE: opened-source research shows recurring vendor-comparison work.
ASSUMPTIONS / UNKNOWN: exact willingness to pay remains unknown.
PRODUCT 1: reusable vendor intake and comparison workbook.
PRODUCT 2: reusable vendor risk and renewal decision toolkit.
LEAD MAGNET: one-page vendor intake checklist.
BUNDLE: Product 1 + Product 2 + lead magnet.
SAME PRIMARY BUYER: every asset serves laboratory operations managers.
$0-UPFRONT FIRST-SALE PATH: direct owned landing page plus manual outreach using free channels.
PLANNED CHECKOUT / FULFILLMENT AFTER APPROVAL: direct Stripe checkout is planned only after human approval and operator verification; it is not configured by this plan.
Pricing rationale: hypothesis to test, not a proven market fact.
Support/update burden: quarterly template review.
Why this beats a generic ChatGPT answer: structured reusable fields, scoring rules, and repeatable decision records.
""",
        )
        report = evaluate_passive_phase(self.workspace, self.mid, "scope_qa")
        self.assertEqual(report["decision"], "PASS", report)

    def test_strategy_sanitizer_removes_unsupported_percentages_but_keeps_discount(self):
        raw = """## EVIDENCE
- Source A: 68% adoption claim
- Source B: 72% outcome claim
## BUNDLE
- Pricing: $97 (15% discount for bundle)
"""
        clean = sanitize_passive_strategy_text(raw)
        self.assertNotIn("68%", clean)
        self.assertNotIn("72%", clean)
        self.assertIn("15% discount", clean)
        self.assertIn("omitted pending direct source verification", clean)

    def test_strategy_gate_allows_pricing_discount_and_planned_stripe_before_keyword(self):
        self.write("oracle", "intelligence/passive_niche_research.md", "verified research placeholder")
        self.write(
            "vector",
            "plans/passive_catalog_strategy.md",
            """PRIMARY BUYER: B2B consultants
EVIDENCE: opened-source research only.
ASSUMPTIONS / UNKNOWN: exact willingness to pay remains unknown.
PRODUCT 1: reusable discovery worksheet.
PRODUCT 2: reusable competitive scorecard.
LEAD MAGNET: free checklist.
BUNDLE: both products with an assumed 15% pricing discount.
SAME PRIMARY BUYER: every asset serves B2B consultants.
$0-UPFRONT FIRST-SALE PATH: owned landing page using free channels.
PLANNED CHECKOUT / FULFILLMENT AFTER APPROVAL: Stripe checkout may be configured only after human approval and operator verification.
""",
        )
        report = evaluate_passive_phase(self.workspace, self.mid, "scope_qa")
        self.assertEqual(report["decision"], "PASS", report)

    def test_scope_semantic_request_for_quantified_metrics_is_wrong_phase(self):
        semantic = {
            "decision": "REVISE",
            "reasons": ["Quantify value propositions with source-derived metrics"],
            "instructions": "Add quantified metrics before production",
        }
        self.assertTrue(semantic_revise_is_wrong_phase("scope_qa", semantic))

    def test_materializer_uses_only_successful_host_fetch_receipts(self):
        payload = {
            "chosen_niche": "Procurement Managers",
            "discovery": [
                {"trigger": f"problem {i}", "source": f"https://search.example/{i}", "decision_maker": f"Buyer {i}"}
                for i in range(1, 5)
            ],
        }
        receipts = [
            {
                "tool": "web.fetch", "ok": True, "url": f"https://example.com/source-{i}",
                "_passive_query": f"problem {i}", "_passive_title": f"Source {i}", "_passive_buyer": f"Buyer {i}",
            }
            for i in range(1, 5)
        ]
        for row in receipts:
            row["content"] = "Buyer-facing template evidence from the opened public page."
        text = materialize_passive_research(payload, receipts, "2026-10-06")
        self.assertIsNotNone(text)
        self.assertEqual(text.count("## Niche "), 4)
        self.assertEqual(text.count("Checked: 2026-10-06"), 4)
        self.assertIn("## Chosen Niche", text)
        self.assertIn("HOST-FETCHED", text)
        self.assertIn("Observed source excerpt:", text)
        self.assertIn("Buyer-facing template evidence", text)
        self.assertNotIn("40%", text)

    def test_source_candidate_fallback_takes_one_result_per_search_query(self):
        host = [
            {"tool":"web.search","ok":True,"query":f"query {i}","results":[{"url":f"https://example.com/{i}","title":f"T{i}"}]}
            for i in range(1, 5)
        ]
        rows = passive_research_source_candidates({}, host)
        self.assertEqual(len(rows), 4)
        self.assertEqual({x["query"] for x in rows}, {f"query {i}" for i in range(1, 5)})

    def test_source_candidate_prefers_commercial_result_over_dictionary(self):
        host = [{
            "tool":"web.search","ok":True,"query":"vendor scorecard template pricing",
            "results":[
                {"url":"https://en.wikipedia.org/wiki/Procurement","title":"Procurement - Wikipedia"},
                {"url":"https://example.com/vendor-scorecard-template","title":"Vendor Scorecard Template Pricing"},
            ],
        }]
        rows = passive_research_source_candidates({}, host)
        self.assertEqual(rows[0]["url"], "https://example.com/vendor-scorecard-template")

    def test_only_wrong_phase_semantic_revisions_are_override_eligible(self):
        wrong = {
            "decision":"REVISE",
            "reasons":["Missing functional Excel files and Stripe implementation"],
            "instructions":"Build the product files now",
        }
        legitimate = {
            "decision":"REVISE",
            "reasons":["The opened sources do not demonstrate a commercial buyer signal"],
            "instructions":"Find stronger direct evidence",
        }
        mixed = {
            "decision":"REVISE",
            "reasons":[
                "The opened sources do not demonstrate a commercial buyer signal",
                "Missing memory_candidates for pattern recognition",
            ],
            "instructions":"Validate the source evidence and add memory_candidates",
        }
        scope_policy_conflicts = {
            "decision":"REVISE",
            "reasons":[
                "Product pricing assumptions are quantified claims without source-backed justification",
                "Stripe mention appears before approval",
                "Assumptions about buyer needs remain unvalidated",
            ],
        }
        self.assertTrue(semantic_revise_is_wrong_phase("research_qa", wrong))
        self.assertFalse(semantic_revise_is_wrong_phase("research_qa", legitimate))
        self.assertFalse(semantic_revise_is_wrong_phase("research_qa", mixed))
        self.assertTrue(semantic_revise_is_wrong_phase("scope_qa", scope_policy_conflicts))


if __name__ == "__main__":
    unittest.main()