from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any, Dict, List, Tuple


class ScoutError(ValueError):
    pass


def _slug(s: str) -> str:
    return re.sub(r'[^a-z0-9]+', '-', str(s or '').lower()).strip('-')


def _clamp_num(value: Any, low: float, high: float) -> float:
    try:
        n = float(value)
    except Exception:
        return 0.0
    return max(low, min(high, n))


def _as_list(value: Any) -> List[Any]:
    return value if isinstance(value, list) else []


def _unknownish(value: Any) -> bool:
    s = str(value or '').strip().lower()
    return s in {'', 'unknown', 'unknown / not verified', 'not verified', 'n/a', 'none'}


class ProspectFinderPolicy:
    """Host-side validator for Price Marketing scout output.

    This does not pretend to independently verify the web. It verifies that the agent's structured
    output follows the owner's screening law: bounded 10-point score, unknown != weakness, second-pass
    evidence on strong leads, local/independent active status, and a specific first project.
    """

    SCORE_FIELDS = {
        'website_conversion': 2,
        'branding_visual': 2,
        'google_local_discovery': 2,
        'reviews_reputation_visibility': 1,
        'photography_media': 1,
        'direct_revenue_opportunity': 2,
    }

    def __init__(self, config_path: Path):
        self.path = config_path
        self.config = json.loads(config_path.read_text(encoding='utf-8'))
        self.max_quantity = int(self.config.get('max_quantity', 50))
        scoring = self.config.get('scoring', {})
        self.strong_min = float(scoring.get('strong_lead_min', 6))
        self.possibility_min = float(scoring.get('possibility_min', 2))

    def source_policy_hash(self) -> str:
        canonical = json.dumps(self.config, sort_keys=True, separators=(',', ':')).encode('utf-8')
        return hashlib.sha256(canonical).hexdigest()

    @staticmethod
    def fingerprint(candidate: Dict[str, Any]) -> str:
        name = _slug(candidate.get('business_name'))
        loc = _slug(candidate.get('location') or candidate.get('address') or candidate.get('city'))
        return hashlib.sha256(f'{name}|{loc}'.encode('utf-8')).hexdigest()[:32]

    def score(self, candidate: Dict[str, Any]) -> Tuple[float, Dict[str, float]]:
        raw = candidate.get('component_scores') or {}
        scores: Dict[str, float] = {}
        for key, cap in self.SCORE_FIELDS.items():
            value = raw.get(key, 0)
            # Explicit unknown must never become a weakness score.
            if _unknownish(value):
                n = 0.0
            else:
                n = _clamp_num(value, 0, cap)
            scores[key] = n
        return round(sum(scores.values()), 2), scores

    def normalize_candidate(self, candidate: Dict[str, Any], bucket: str | None = None) -> Dict[str, Any]:
        if not isinstance(candidate, dict):
            raise ScoutError('candidate must be an object')
        name = str(candidate.get('business_name') or '').strip()
        if not name:
            raise ScoutError('candidate business_name is required')
        location = str(candidate.get('location') or candidate.get('address') or '').strip()
        category = str(candidate.get('category') or 'unknown').strip()
        status = str(candidate.get('status') or 'uncertain').strip().lower()
        chain = candidate.get('chain_or_franchise')
        if isinstance(chain, str):
            chain = chain.strip().lower() in {'yes', 'true', 'chain', 'franchise'}
        chain = bool(chain)
        polished = bool(candidate.get('polished_full_package', False))
        sources = [x for x in _as_list(candidate.get('sources')) if isinstance(x, dict) and str(x.get('url') or '').strip()]
        strengths = [str(x).strip() for x in _as_list(candidate.get('verified_strengths')) if str(x).strip()]
        gaps = [str(x).strip() for x in _as_list(candidate.get('verified_marketing_gaps')) if str(x).strip() and 'unknown' not in str(x).lower()]
        total, component_scores = self.score(candidate)
        first_project = str(candidate.get('best_first_project') or '').strip()
        spec_asset = str(candidate.get('spec_asset') or '').strip()
        pitch_angle = str(candidate.get('pitch_angle') or '').strip()
        second = candidate.get('second_pass') if isinstance(candidate.get('second_pass'), dict) else {}
        second_verdict = str(second.get('final_verdict') or '').strip().lower()
        second_complete = bool(second) and second_verdict not in {'', 'unknown', 'not_verified'}
        established = candidate.get('established_enough_to_pay')
        if isinstance(established, str):
            established = established.strip().lower() in {'yes','true','likely','appears established','established'}
        established = bool(established)
        major_gap = bool(candidate.get('major_sellable_gap', False))

        learning_cfg = self.config.get('conversion_learning') or {}
        allowed_pairs = learning_cfg.get('allowed_segment_offer_pairs') or {}
        claimed_segment = str(candidate.get('conversion_segment') or '').strip()
        claimed_offer = str(candidate.get('conversion_offer_id') or '').strip()
        fit_evidence = str(candidate.get('conversion_fit_evidence') or '').strip()
        conversion_notes = []
        if not claimed_segment and not claimed_offer:
            conversion_segment = ''
            conversion_offer_id = ''
            conversion_fit_evidence = ''
            conversion_learning_status = 'UNCLASSIFIED_EXPLORATION_ONLY'
        elif (
            claimed_segment
            and claimed_offer
            and allowed_pairs.get(claimed_segment) == claimed_offer
            and fit_evidence
        ):
            conversion_segment = claimed_segment
            conversion_offer_id = claimed_offer
            conversion_fit_evidence = fit_evidence[:1200]
            conversion_learning_status = 'SUPPORTED'
        else:
            conversion_segment = ''
            conversion_offer_id = ''
            conversion_fit_evidence = ''
            conversion_learning_status = 'INVALID_PAIR_EXPLORATION_ONLY'
            conversion_notes.append('conversion segment/offer claim was invalid or lacked fit evidence; forced to exploration only')

        skip_reasons = []
        if chain:
            skip_reasons.append('chain/franchise or corporate-controlled marketing')
        if status in {'closed', 'permanently_closed', 'inactive'}:
            skip_reasons.append('inactive/closed business')
        if polished:
            skip_reasons.append('polished across major marketing channels with no clear opening')
        if not sources:
            skip_reasons.append('no source URLs supplied')
        if not gaps and total > 0:
            skip_reasons.append('score asserts need but no verified marketing gaps were listed')
        if not first_project and not skip_reasons:
            skip_reasons.append('no specific first project')

        if skip_reasons:
            classification = 'Skip'
        elif second_verdict in {'skip','disqualify','disqualified','polished','remove'}:
            classification = 'Skip'
            skip_reasons.append('mandatory second pass disqualified the prospect')
        elif (total >= self.strong_min or (major_gap and first_project)) and established:
            classification = 'Strong Lead'
        elif total >= self.possibility_min and gaps:
            classification = 'Possibility'
        else:
            classification = 'Skip'
            skip_reasons.append('insufficient verified sellable need')

        # A Strong Lead must have the mandatory adversarial second pass completed.
        if classification == 'Strong Lead' and not second_complete:
            classification = 'Possibility'
            skip_reasons.append('downgraded: mandatory second research pass not complete')

        # Agent bucket/classification is advisory only. Host recomputes classification.
        return {
            **candidate,
            'business_name': name[:180],
            'location': location[:260],
            'category': category[:120],
            'status': status[:80],
            'chain_or_franchise': chain,
            'polished_full_package': polished,
            'verified_strengths': strengths[:20],
            'verified_marketing_gaps': gaps[:20],
            'sources': sources[:40],
            'component_scores': component_scores,
            'marketing_need_score': total,
            'classification': classification,
            'host_classification': classification,
            'agent_bucket': str(bucket or candidate.get('classification') or ''),
            'best_first_project': first_project[:400],
            'spec_asset': spec_asset[:400],
            'pitch_angle': pitch_angle[:1200],
            'second_pass': second,
            'agent_conversion_segment': claimed_segment[:120],
            'agent_conversion_offer_id': claimed_offer[:120],
            'conversion_segment': conversion_segment[:120],
            'conversion_offer_id': conversion_offer_id[:120],
            'conversion_fit_evidence': conversion_fit_evidence,
            'conversion_learning_status': conversion_learning_status,
            'host_notes': skip_reasons + conversion_notes,
            'fingerprint': self.fingerprint(candidate),
        }

    def validate_shortlist(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        if not isinstance(payload, dict):
            raise ScoutError('shortlist must be a JSON object')
        normalized = {'strong_leads': [], 'possibilities': [], 'skips': [], 'route_groups': _as_list(payload.get('route_groups'))}
        seen = set()
        for bucket in ('strong_leads','possibilities','skips'):
            for raw in _as_list(payload.get(bucket)):
                try:
                    c = self.normalize_candidate(raw, bucket)
                except ScoutError:
                    continue
                if c['fingerprint'] in seen:
                    continue
                seen.add(c['fingerprint'])
                dest = 'strong_leads' if c['classification'] == 'Strong Lead' else ('possibilities' if c['classification'] == 'Possibility' else 'skips')
                normalized[dest].append(c)
        normalized['strong_leads'].sort(key=lambda x: (-float(x.get('marketing_need_score') or 0), x.get('business_name','')))
        normalized['possibilities'].sort(key=lambda x: (-float(x.get('marketing_need_score') or 0), x.get('business_name','')))
        normalized['skips'].sort(key=lambda x: x.get('business_name',''))
        normalized['counts'] = {k: len(normalized[k]) for k in ('strong_leads','possibilities','skips')}
        normalized['policy_hash'] = self.source_policy_hash()
        return normalized