import json
import tempfile
import unittest
from pathlib import Path

from engine.price_marketing_learning import PriceMarketingConversionLearning


class PriceMarketingConversionLearningTests(unittest.TestCase):
    def make_engine(self, prospects, **cfg_overrides):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        root = Path(td.name)
        queue = root / 'queue.json'
        config = root / 'config.json'
        queue.write_text(json.dumps({'prospects': prospects}), encoding='utf-8')
        cfg = {
            'mode': 'OBSERVED_OUTCOME_LEARNING_ONLY',
            'max_unapproved_review_backlog': 7,
            'max_new_drafts_when_below_cap': 3,
            'minimum_observed_sends_for_reply_rate': 5,
            'minimum_observed_sends_for_segment_suppression': 10,
            'suppression_reply_rate_below': 0.05,
            'minimum_positive_replies_for_priority_boost': 2,
            'minimum_attributed_paid_sales_for_priority_boost': 1,
            'evidence_weights': {
                'official_site_current': 4,
                'third_party_current': 2,
                'public_business_email': 2,
                'exact_offer_fit': 3,
                'specific_observation': 1,
            },
        }
        cfg.update(cfg_overrides)
        config.write_text(json.dumps(cfg), encoding='utf-8')
        return PriceMarketingConversionLearning(queue, config)

    def prospect(self, i, segment='restaurant_catering', source='official_site_current', offer='same_day_promo_pack_49'):
        return {
            'business': f'Business {i}',
            'recipient': f'b{i}@example.com',
            'selected_offer': offer,
            'segment': segment,
            'evidence_source_type': source,
            'exact_offer_fit': True,
            'verified_observation': 'Current public evidence.',
            'status': 'DRAFT_READY',
        }

    def test_seven_unapproved_drafts_pause_next_batch_and_do_not_learn(self):
        engine = self.make_engine([self.prospect(i) for i in range(7)])
        snap = engine.snapshot({}, {'sales': []})
        self.assertEqual(snap['next_batch']['status'], 'PAUSED_REVIEW_BACKLOG')
        self.assertEqual(snap['next_batch']['max_new_drafts'], 0)
        self.assertEqual(snap['priority_segments'], [])
        self.assertEqual(snap['suppressed_segments'], [])
        self.assertEqual(snap['segment_stats'][0]['learning_state'], 'INSUFFICIENT_OUTCOME_DATA')

    def test_official_site_evidence_ranks_above_third_party_when_other_factors_match(self):
        prospects = [
            self.prospect(1, source='third_party_current'),
            self.prospect(2, source='official_site_current'),
        ]
        engine = self.make_engine(prospects)
        snap = engine.snapshot({}, {'sales': []})
        self.assertEqual(snap['review_queue'][0]['business'], 'Business 2')
        self.assertGreater(snap['review_queue'][0]['baseline_priority_score'], snap['review_queue'][1]['baseline_priority_score'])

    def test_low_reply_segment_suppresses_only_after_minimum_observed_sends(self):
        prospects = [self.prospect(i) for i in range(10)]
        handoffs = [
            {'recipient': f'b{i}@example.com', 'status': 'SEND_OBSERVED', 'send_approval': {'valid_for_current_draft': True}}
            for i in range(10)
        ]
        engine = self.make_engine(prospects)
        snap = engine.snapshot({'handoffs': handoffs}, {'sales': []})
        self.assertIn('restaurant_catering', snap['suppressed_segments'])

    def test_positive_reply_data_can_prioritize_segment(self):
        prospects = [self.prospect(i) for i in range(5)]
        handoffs = [
            {'recipient': 'b0@example.com', 'status': 'REPLY_OBSERVED', 'reply_outcome': 'positive', 'send_approval': {'valid_for_current_draft': True}},
            {'recipient': 'b1@example.com', 'status': 'REPLY_OBSERVED', 'reply_outcome': 'question', 'send_approval': {'valid_for_current_draft': True}},
            {'recipient': 'b2@example.com', 'status': 'SEND_OBSERVED', 'send_approval': {'valid_for_current_draft': True}},
            {'recipient': 'b3@example.com', 'status': 'SEND_OBSERVED', 'send_approval': {'valid_for_current_draft': True}},
            {'recipient': 'b4@example.com', 'status': 'SEND_OBSERVED', 'send_approval': {'valid_for_current_draft': True}},
        ]
        engine = self.make_engine(prospects)
        snap = engine.snapshot({'handoffs': handoffs}, {'sales': []})
        self.assertIn('restaurant_catering', snap['priority_segments'])
        bucket = snap['segment_stats'][0]
        self.assertEqual(bucket['positive_replies'], 2)
        self.assertAlmostEqual(bucket['reply_rate'], 0.4)

    def test_sale_attribution_requires_exact_email_and_offer_match(self):
        prospects = [self.prospect(1)]
        engine = self.make_engine(prospects)
        sales = [
            {'payment_reference': 'p1', 'customer_email': 'b1@example.com', 'offer_id': 'same_day_promo_pack_49'},
            {'payment_reference': 'p2', 'customer_email': 'other@example.com', 'offer_id': 'same_day_promo_pack_49'},
            {'payment_reference': 'p3', 'customer_email': 'b1@example.com', 'offer_id': 'quick_marketing_audit_35'},
        ]
        snap = engine.snapshot({}, {'sales': sales})
        self.assertEqual(snap['review_queue'][0]['attributed_verified_sales'], 1)
        self.assertEqual(snap['sales_attribution']['unattributed_verified_sales'], 2)


if __name__ == '__main__':
    unittest.main()
