import tempfile
import unittest
from pathlib import Path

from engine.passive_phase_quality import evaluate_passive_phase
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


if __name__ == "__main__":
    unittest.main()