import json
import tempfile
import unittest
from pathlib import Path

from engine.price_marketing_learning import PriceMarketingConversionLearning


VERIFIED = 'SUCCESSFUL_LIVE_PAYMENT_OBSERVED'
SEND_AT = '2026-10-08T12:00:00+00:00'
SALE_AT = '2026-10-08T13:00:00+00:00'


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
            'minimum_observed_sends_for_priority_boost': 5,
            'minimum_positive_replies_for_priority_boost': 2,
            'minimum_attributed_paid_sales_for_priority_boost': 2,
            'outreach_sale_attribution_window_days': 14,
            'exploration_share': 0.25,
            'outcome_ranking_weights': {
                'qualified_segment': 4,
                'qualified_offer': 2,
                'suppressed_segment': -4,
            },
            'review_compression': {
                'active_review_limit': 3,
                'require_exact_draft_match': True,
                'require_recorded_gmail_draft': True,
                'defer_overflow_without_resolving': True,
            },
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

    def handoff(self, i, *, status='SEND_OBSERVED', outcome='', sent_at=SEND_AT):
        row = {
            'recipient': f'b{i}@example.com',
            'status': status,
            'sent_observed_at': sent_at,
            'send_approval': {'valid_for_current_draft': True},
        }
        if outcome:
            row['reply_outcome'] = outcome
        return row

    def sale(self, i, *, ref=None, offer='same_day_promo_pack_49', event_at=SALE_AT, email=None):
        return {
            'payment_reference': ref or f'p{i}',
            'customer_email': email or f'b{i}@example.com',
            'offer_id': offer,
            'cash_truth': VERIFIED,
            'provider_event_at': event_at,
            'provider_event_kind': 'stripe_checkout_session_created',
        }

    def test_seven_unapproved_drafts_pause_next_batch_and_do_not_learn(self):
        engine = self.make_engine([self.prospect(i) for i in range(7)])
        snap = engine.snapshot({}, {'sales': []})
        self.assertEqual(snap['next_batch']['status'], 'PAUSED_REVIEW_BACKLOG')
        self.assertEqual(snap['next_batch']['max_new_drafts'], 0)
        self.assertEqual(snap['next_batch']['exploit_slots'], 0)
        self.assertEqual(snap['next_batch']['exploration_slots'], 0)
        self.assertEqual(snap['priority_segments'], [])
        self.assertEqual(snap['suppressed_segments'], [])
        self.assertEqual(snap['segment_stats'][0]['learning_state'], 'INSUFFICIENT_OUTCOME_DATA')

    def test_review_compression_limits_active_packet_without_resolving_overflow(self):
        prospects = []
        handoffs = []
        for i in range(5):
            p = self.prospect(i)
            p['gmail_draft_id'] = f'draft-{i}'
            prospects.append(p)
            handoffs.append({
                'id': i + 100,
                'recipient': f'b{i}@example.com',
                'gmail_draft_id': f'draft-{i}',
                'gmail_message_id': f'msg-{i}',
                'status': 'GMAIL_DRAFT_CREATED',
                'request_sha256': f'sha-{i}',
                'send_approval': {'valid_for_current_draft': False},
            })
        engine = self.make_engine(prospects)
        snap = engine.snapshot({'handoffs': handoffs}, {'sales': []})
        review = snap['review_compression']
        self.assertEqual(review['total_unapproved'], 5)
        self.assertEqual(review['active_review_count'], 3)
        self.assertEqual(review['deferred_review_count'], 2)
        self.assertEqual(review['hold_verify_count'], 0)
        self.assertEqual(len(review['exact_batch_approval_request']['items']), 3)
        self.assertTrue(all(x['review_lane'] == 'ACTIVE_REVIEW' for x in review['active_review']))
        self.assertTrue(all(x['review_lane'] == 'DEFERRED_REVIEW' for x in review['deferred_review']))
        self.assertEqual(snap['next_batch']['unapproved_review_backlog'], 5)

    def test_review_compression_holds_non_exact_drafts_out_of_batch_approval(self):
        p = self.prospect(1)
        p['gmail_draft_id'] = 'draft-current'
        engine = self.make_engine([p])
        handoff = {
            'id': 99,
            'recipient': 'b1@example.com',
            'gmail_draft_id': 'draft-other',
            'gmail_message_id': 'msg-other',
            'status': 'GMAIL_DRAFT_CREATED',
            'request_sha256': 'sha-other',
            'send_approval': {'valid_for_current_draft': False},
        }
        snap = engine.snapshot({'handoffs': [handoff]}, {'sales': []})
        review = snap['review_compression']
        self.assertEqual(review['active_review_count'], 0)
        self.assertEqual(review['hold_verify_count'], 1)
        self.assertIsNone(review['exact_batch_approval_request'])
        self.assertEqual(review['hold_verify'][0]['review_lane'], 'HOLD_VERIFY')

    def test_official_site_evidence_ranks_above_third_party_when_other_factors_match(self):
        prospects = [
            self.prospect(1, source='third_party_current'),
            self.prospect(2, source='official_site_current'),
        ]
        engine = self.make_engine(prospects)
        snap = engine.snapshot({}, {'sales': []})
        self.assertEqual(snap['review_queue'][0]['business'], 'Business 2')
        self.assertGreater(
            snap['review_queue'][0]['baseline_priority_score'],
            snap['review_queue'][1]['baseline_priority_score'],
        )

    def test_low_reply_segment_suppresses_only_after_minimum_observed_sends(self):
        prospects = [self.prospect(i) for i in range(10)]
        handoffs = [self.handoff(i) for i in range(10)]
        engine = self.make_engine(prospects)
        snap = engine.snapshot({'handoffs': handoffs}, {'sales': []})
        self.assertIn('restaurant_catering', snap['suppressed_segments'])

    def test_positive_reply_data_can_prioritize_segment_after_sample_floor(self):
        prospects = [self.prospect(i) for i in range(5)]
        handoffs = [
            self.handoff(0, status='REPLY_OBSERVED', outcome='positive'),
            self.handoff(1, status='REPLY_OBSERVED', outcome='question'),
            self.handoff(2),
            self.handoff(3),
            self.handoff(4),
        ]
        engine = self.make_engine(prospects)
        snap = engine.snapshot({'handoffs': handoffs}, {'sales': []})
        self.assertIn('restaurant_catering', snap['priority_segments'])
        bucket = snap['segment_stats'][0]
        self.assertEqual(bucket['positive_replies'], 2)
        self.assertTrue(bucket['priority_eligible'])
        self.assertEqual(bucket['priority_signal_state'], 'QUALIFIED_SIGNAL')
        self.assertAlmostEqual(bucket['positive_reply_rate'], 0.4)

    def test_qualified_segment_gets_bounded_rank_boost_and_exploration_reserve(self):
        prospects = [
            self.prospect(i, segment='winner', offer=f'offer_{i}')
            for i in range(5)
        ]
        prospects += [
            self.prospect(5, segment='winner', offer='offer_pending'),
            self.prospect(6, segment='untested', offer='offer_explore'),
        ]
        handoffs = [
            self.handoff(0, status='REPLY_OBSERVED', outcome='positive'),
            self.handoff(1, status='REPLY_OBSERVED', outcome='question'),
            self.handoff(2),
            self.handoff(3),
            self.handoff(4),
        ]
        engine = self.make_engine(
            prospects,
            max_unapproved_review_backlog=20,
            max_new_drafts_when_below_cap=4,
        )
        snap = engine.snapshot({'handoffs': handoffs}, {'sales': []})
        winner = next(x for x in snap['review_queue'] if x['business'] == 'Business 5')
        explore = next(x for x in snap['review_queue'] if x['business'] == 'Business 6')
        self.assertEqual(winner['outcome_priority_adjustment'], 4)
        self.assertEqual(winner['adaptive_priority_score'], winner['baseline_priority_score'] + 4)
        self.assertEqual(winner['ranking_lane'], 'EXPLOIT')
        self.assertEqual(explore['outcome_priority_adjustment'], 0)
        self.assertEqual(explore['ranking_lane'], 'EXPLORE')
        self.assertEqual(snap['adaptive_ranking']['exploit_slots'], 3)
        self.assertEqual(snap['adaptive_ranking']['exploration_slots'], 1)
        self.assertEqual(snap['next_batch']['max_new_drafts'], 4)

    def test_low_sample_signal_cannot_change_rank_or_create_exploitation_slots(self):
        prospects = [self.prospect(1), self.prospect(2), self.prospect(3)]
        handoffs = [self.handoff(1), self.handoff(2)]
        sales = [self.sale(1), self.sale(2)]
        engine = self.make_engine(
            prospects,
            max_unapproved_review_backlog=20,
            max_new_drafts_when_below_cap=3,
        )
        snap = engine.snapshot({'handoffs': handoffs}, {'sales': sales})
        pending = next(x for x in snap['review_queue'] if x['business'] == 'Business 3')
        self.assertEqual(snap['segment_stats'][0]['priority_signal_state'], 'LOW_SAMPLE_SIGNAL')
        self.assertEqual(pending['outcome_priority_adjustment'], 0)
        self.assertEqual(pending['adaptive_priority_score'], pending['baseline_priority_score'])
        self.assertEqual(pending['ranking_lane'], 'EXPLORE')
        self.assertEqual(snap['adaptive_ranking']['exploit_slots'], 0)
        self.assertEqual(snap['adaptive_ranking']['exploration_slots'], 3)

    def test_qualified_offer_can_boost_without_any_qualified_segment(self):
        prospects = [
            self.prospect(i, segment=f'segment_{i}', offer='same_day_promo_pack_49')
            for i in range(5)
        ]
        prospects.append(self.prospect(5, segment='new_segment', offer='same_day_promo_pack_49'))
        handoffs = [
            self.handoff(0, status='REPLY_OBSERVED', outcome='positive'),
            self.handoff(1, status='REPLY_OBSERVED', outcome='question'),
            self.handoff(2),
            self.handoff(3),
            self.handoff(4),
        ]
        engine = self.make_engine(prospects, max_unapproved_review_backlog=20)
        snap = engine.snapshot({'handoffs': handoffs}, {'sales': []})
        pending = next(x for x in snap['review_queue'] if x['business'] == 'Business 5')
        self.assertIn('same_day_promo_pack_49', snap['priority_offers'])
        self.assertEqual(snap['priority_segments'], [])
        self.assertEqual(pending['outcome_priority_adjustment'], 2)
        self.assertEqual(pending['ranking_lane'], 'EXPLOIT')
        offer = snap['offer_stats'][0]
        self.assertTrue(offer['priority_eligible'])
        self.assertEqual(offer['priority_signal_state'], 'QUALIFIED_SIGNAL')

    def test_suppressed_segment_is_deprioritized_not_deleted(self):
        prospects = [self.prospect(i, segment='weak') for i in range(10)]
        prospects += [
            self.prospect(10, segment='weak'),
            self.prospect(11, segment='fresh'),
        ]
        handoffs = [self.handoff(i) for i in range(10)]
        engine = self.make_engine(prospects, max_unapproved_review_backlog=20)
        snap = engine.snapshot({'handoffs': handoffs}, {'sales': []})
        weak = next(x for x in snap['review_queue'] if x['business'] == 'Business 10')
        fresh = next(x for x in snap['review_queue'] if x['business'] == 'Business 11')
        self.assertIn('weak', snap['suppressed_segments'])
        self.assertEqual(weak['outcome_priority_adjustment'], -4)
        self.assertEqual(weak['ranking_lane'], 'SUPPRESSED')
        self.assertEqual(fresh['ranking_lane'], 'EXPLORE')
        self.assertIn(weak, snap['review_queue'])

    def test_sale_attribution_requires_exact_email_offer_and_causal_window(self):
        prospects = [self.prospect(1)]
        engine = self.make_engine(prospects)
        sales = [
            self.sale(1, ref='p1'),
            self.sale(1, ref='p2', email='other@example.com'),
            self.sale(1, ref='p3', offer='quick_marketing_audit_35'),
        ]
        snap = engine.snapshot({'handoffs': [self.handoff(1)]}, {'sales': sales})
        self.assertEqual(snap['review_queue'][0]['attributed_verified_sales'], 1)
        self.assertEqual(snap['sales_attribution']['unattributed_verified_sales'], 2)

    def test_matching_sale_without_observed_send_cannot_train(self):
        engine = self.make_engine([self.prospect(1)])
        snap = engine.snapshot({}, {'sales': [self.sale(1)]})
        self.assertEqual(snap['review_queue'][0]['attributed_verified_sales'], 0)
        self.assertEqual(snap['sales_attribution']['causal_rejections']['NO_SEND_TIMESTAMP'], 1)

    def test_pre_send_sale_cannot_train(self):
        engine = self.make_engine([self.prospect(1)])
        pre = self.sale(1, event_at='2026-10-08T11:59:59+00:00')
        snap = engine.snapshot({'handoffs': [self.handoff(1)]}, {'sales': [pre]})
        self.assertEqual(snap['review_queue'][0]['attributed_verified_sales'], 0)
        self.assertEqual(snap['sales_attribution']['causal_rejections']['PRE_SEND'], 1)

    def test_sale_outside_attribution_window_cannot_train(self):
        engine = self.make_engine([self.prospect(1)], outreach_sale_attribution_window_days=14)
        late = self.sale(1, event_at='2026-10-23T12:00:01+00:00')
        snap = engine.snapshot({'handoffs': [self.handoff(1)]}, {'sales': [late]})
        self.assertEqual(snap['review_queue'][0]['attributed_verified_sales'], 0)
        self.assertEqual(snap['sales_attribution']['causal_rejections']['OUTSIDE_WINDOW'], 1)
        self.assertEqual(snap['sales_attribution']['attribution_window_days'], 14)

    def test_missing_provider_timestamp_cannot_train(self):
        engine = self.make_engine([self.prospect(1)])
        sale = self.sale(1)
        sale['provider_event_at'] = ''
        snap = engine.snapshot({'handoffs': [self.handoff(1)]}, {'sales': [sale]})
        self.assertEqual(snap['review_queue'][0]['attributed_verified_sales'], 0)
        self.assertEqual(snap['sales_attribution']['causal_rejections']['NO_PROVIDER_TIMESTAMP'], 1)

    def test_unsupported_provider_event_cannot_train(self):
        engine = self.make_engine([self.prospect(1)])
        sale = self.sale(1)
        sale['provider_event_kind'] = 'unknown_event'
        snap = engine.snapshot({'handoffs': [self.handoff(1)]}, {'sales': [sale]})
        self.assertEqual(snap['review_queue'][0]['attributed_verified_sales'], 0)
        self.assertEqual(
            snap['sales_attribution']['causal_rejections']['UNSUPPORTED_PROVIDER_EVENT'],
            1,
        )

    def test_tracked_draft_does_not_learn_from_stale_draft_for_same_recipient(self):
        prospect = self.prospect(1)
        prospect['gmail_draft_id'] = 'draft-current'
        engine = self.make_engine([prospect])
        handoffs = [{
            'recipient': 'b1@example.com',
            'gmail_draft_id': 'draft-old',
            'status': 'REPLY_OBSERVED',
            'reply_outcome': 'positive',
            'sent_observed_at': SEND_AT,
            'send_approval': {'valid_for_current_draft': True},
        }]
        snap = engine.snapshot({'handoffs': handoffs}, {'sales': [self.sale(1)]})
        row = snap['review_queue'][0]
        self.assertFalse(row['send_observed'])
        self.assertEqual(row['attributed_verified_sales'], 0)
        self.assertEqual(row['handoff_match'], 'NO_EXACT_DRAFT_MATCH')

    def test_verified_sale_is_not_double_attributed_when_match_is_ambiguous(self):
        first = self.prospect(1)
        second = self.prospect(2)
        second['recipient'] = first['recipient']
        engine = self.make_engine([first, second])
        sale = self.sale(1, ref='p-ambiguous')
        snap = engine.snapshot({'handoffs': [self.handoff(1)]}, {'sales': [sale]})
        self.assertEqual(sum(x['attributed_verified_sales'] for x in snap['review_queue']), 0)
        self.assertEqual(snap['sales_attribution']['ambiguous_verified_sales'], 1)
        self.assertEqual(snap['sales_attribution']['unattributed_verified_sales'], 1)

    def test_unverified_sale_payload_cannot_train_conversion(self):
        engine = self.make_engine([self.prospect(1)])
        sale = {
            'payment_reference': 'p-unverified',
            'customer_email': 'b1@example.com',
            'offer_id': 'same_day_promo_pack_49',
            'provider_event_at': SALE_AT,
        }
        snap = engine.snapshot({'handoffs': [self.handoff(1)]}, {'sales': [sale]})
        self.assertEqual(snap['review_queue'][0]['attributed_verified_sales'], 0)
        self.assertEqual(snap['sales_attribution']['verified_sales_observed'], 0)
        self.assertEqual(snap['sales_attribution']['ignored_unverified_sales'], 1)

    def test_decline_replies_do_not_mask_a_zero_positive_reply_rate(self):
        prospects = [self.prospect(i) for i in range(10)]
        handoffs = [self.handoff(i, status='REPLY_OBSERVED', outcome='decline') for i in range(10)]
        engine = self.make_engine(prospects)
        snap = engine.snapshot({'handoffs': handoffs}, {'sales': []})
        bucket = snap['segment_stats'][0]
        self.assertAlmostEqual(bucket['reply_rate'], 1.0)
        self.assertAlmostEqual(bucket['positive_reply_rate'], 0.0)
        self.assertEqual(bucket['negative_replies'], 10)
        self.assertIn('restaurant_catering', snap['suppressed_segments'])

    def test_causal_rejection_counts_verified_sale_once_not_candidate_rows(self):
        first = self.prospect(1)
        second = self.prospect(2)
        second['recipient'] = first['recipient']
        engine = self.make_engine([first, second])
        sale = self.sale(1, ref='p-once')
        snap = engine.snapshot({}, {'sales': [sale]})
        self.assertEqual(snap['sales_attribution']['identity_matched_verified_sales'], 1)
        self.assertEqual(snap['sales_attribution']['causal_rejections']['NO_SEND_TIMESTAMP'], 1)
        self.assertEqual(snap['sales_attribution']['unattributed_verified_sales'], 1)

    def test_two_sales_on_tiny_sample_are_signal_not_priority(self):
        prospects = [self.prospect(1), self.prospect(2)]
        handoffs = [self.handoff(1), self.handoff(2)]
        sales = [self.sale(1), self.sale(2)]
        engine = self.make_engine(prospects)
        snap = engine.snapshot({'handoffs': handoffs}, {'sales': sales})
        bucket = snap['segment_stats'][0]
        self.assertEqual(bucket['attributed_verified_sales'], 2)
        self.assertFalse(bucket['priority_eligible'])
        self.assertEqual(bucket['priority_signal_state'], 'LOW_SAMPLE_SIGNAL')
        self.assertNotIn('restaurant_catering', snap['priority_segments'])


if __name__ == '__main__':
    unittest.main()
