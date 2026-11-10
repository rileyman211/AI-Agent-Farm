import unittest
from tools.mission_route_selector import select_route


class SelectorTests(unittest.TestCase):
    def test_csv_does_not_use_qwen(self):
        r = select_route('csv_clean')
        self.assertEqual(r.model, 'none')
        self.assertIn('preserve string IDs', r.qa)

    def test_ambiguous_csv_review_required(self):
        r = select_route('csv_clean', ambiguity=True)
        self.assertEqual(r.model, 'qwen3:14b')
        self.assertTrue(r.requires_owner_approval)

    def test_pdf_uses_deterministic_layout(self):
        r = select_route('document_format')
        self.assertEqual(r.model, 'none')
        self.assertIn('PDF pages render', r.qa)

    def test_etsy_human_signoff(self):
        r = select_route('etsy_kit_review')
        self.assertTrue(r.requires_owner_approval)
        self.assertEqual(r.model, 'none')

    def test_lead_claims_need_sourcing(self):
        with self.assertRaises(ValueError):
            select_route('public_lead_research')
        self.assertEqual(select_route('public_lead_research', source_verified=True).model, 'qwen3:14b')

    def test_unknown_task_no_default_model(self):
        with self.assertRaises(ValueError):
            select_route('convert_pc_to_money')


if __name__ == '__main__':
    unittest.main()
