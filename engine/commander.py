from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List

from .state import utcnow


class CommanderBatchError(ValueError):
    pass


SAFE_BUILD_PACKS = {
    'money_opportunity_scout',
    'verified_production',
    'price_marketing_scout',
    'price_marketing_prospect',
    'price_marketing_online_outreach',
    'digital_product_pilot',
    'passive_income_factory',
    'content_affiliate_pilot',
    'active_cash_buyer_scout',
    'active_cash_white_label',
    'active_cash_microservice',
}

LIVE_MONEY_PACKS = set(SAFE_BUILD_PACKS) | {'price_client_acquisition'}


def _json_object(text: str) -> Dict[str, Any]:
    raw = str(text or '').strip()
    start, end = raw.find('{'), raw.rfind('}')
    if start < 0 or end <= start:
        raise CommanderBatchError('commander model did not return a JSON object')
    try:
        obj = json.loads(raw[start:end + 1])
    except Exception as exc:
        raise CommanderBatchError(f'commander JSON parse failed: {exc}')
    if not isinstance(obj, dict):
        raise CommanderBatchError('commander response must be a JSON object')
    return obj


class CommanderBatchRouter:
    """Fan one operator prompt into safe local workflow-pack jobs."""

    def __init__(self, data_path: Path, packs, automation, provider, store):
        self.data_path = data_path
        self.packs = packs
        self.automation = automation
        self.provider = provider
        self.store = store
        self.outbound_policy_path = self.data_path.parent.parent / 'config' / 'outbound_time_policy.json'
        self.data_path.parent.mkdir(parents=True, exist_ok=True)
        if not self.data_path.exists():
            self._save({'runs': []})

    def _load(self):
        try:
            raw = json.loads(self.data_path.read_text(encoding='utf-8'))
            return raw if isinstance(raw, dict) else {'runs': []}
        except Exception:
            return {'runs': []}

    def _save(self, payload):
        self.data_path.write_text(json.dumps(payload, indent=2), encoding='utf-8')

    def _outbound_policy(self):
        try:
            raw = json.loads(self.outbound_policy_path.read_text(encoding='utf-8'))
            return raw if isinstance(raw, dict) else {}
        except Exception:
            return {}

    def _safe_catalog(self, mode: str = 'build_only') -> List[Dict[str, Any]]:
        rows = []
        allowed = LIVE_MONEY_PACKS if mode == 'live_money' else SAFE_BUILD_PACKS
        for pack in self.packs.list():
            if not pack.get('enabled'):
                continue
            if pack.get('id') not in allowed:
                continue
            if pack.get('delivery_recipe_id'):
                continue
            rows.append({
                'id': pack.get('id'),
                'label': pack.get('label'),
                'description': pack.get('description'),
                'parameters': [{
                    'name': p.get('name'),
                    'required': bool(p.get('required')),
                    'default': p.get('default', ''),
                    'label': p.get('label', p.get('name')),
                } for p in pack.get('parameters', [])],
            })
        return rows

    @staticmethod
    def _explicit_lane_exclusions(prompt: str) -> Dict[str, bool]:
        p = str(prompt or '').lower()
        price_phrases = (
            'excluding price marketing', 'exclude price marketing', 'non-price-marketing',
            'non price marketing', 'do not prioritize price marketing', 'do not use price marketing',
            'skip price marketing', 'price marketing off',
        )
        etsy_phrases = (
            'excluding etsy', 'exclude etsy', 'non-etsy', 'non etsy',
            'do not use etsy', 'skip etsy', 'etsy off',
        )
        return {
            'price_marketing': any(x in p for x in price_phrases),
            'etsy': any(x in p for x in etsy_phrases),
        }

    def _simulation_plan(self, prompt: str, mode: str = 'build_only') -> Dict[str, Any]:
        p = prompt.lower()
        first_cash_bridge_mode = any(k in p for k in (
            'first cash bridge', 'first-cash bridge', 'first dollar', 'first-dollar',
            'first verified payment', '60/30/10',
        ))
        exclusions = self._explicit_lane_exclusions(prompt)
        passive_mode = any(k in p for k in (
            'passive income', 'semi-passive', 'repeatable income', 'sell repeatedly',
            'build once', 'digital product factory', 'traffic flywheel',
            'affiliate flywheel', 'compounding traffic', 'recurring paid',
        ))
        urgent_cash_mode = any(k in p for k in (
            'make money tonight', 'money tonight', 'cash tonight', 'earn tonight',
            'get paid tonight', 'tonight cash', 'paid tonight', 'revenue tonight',
        )) or (
            ('tonight' in p or 'next 24 hours' in p)
            and any(k in p for k in ('money', 'cash', 'paid', 'revenue', 'earn'))
        )
        urgent_live_money = mode == 'live_money' and urgent_cash_mode
        online_price_mode = (not exclusions['price_marketing']) and any(k in p for k in (
            'price marketing online', 'online prospect', 'online prospects',
            'email prospect', 'email prospects', 'emailing prospects',
            'cold email', 'cold outreach', 'find businesses and email',
            'find business and email', 'automate prospecting',
        ))
        jobs = []
        if mode == 'live_money' and first_cash_bridge_mode:
            jobs.extend([
                {
                    'pack_id': 'active_cash_buyer_scout',
                    'priority': 100,
                    'params': {
                        'query': 'FIRST CASH BRIDGE / 60% ACTIVE CASH: find fresh, legitimate, zero-upfront current buyer demand ULTRON can substantially fulfill, especially B2B prospect research, qualified lead lists, company/contact research, competitor/market research, spreadsheet/data cleanup, research briefs, AI workflow/research assistance, presentations/documents, copy/content, audits, and similar fast-turn knowledge work. Prefer source-backed public requests from the last 72 hours and normally reject older than 14 days unless explicitly open. Prefer free professional application/contact paths; reject paid Connects, application fees, deposits, account purchases, paid training, paid software required before earning, paid marketplaces, Etsy, Upwork paid bidding, Fiverr, Price Marketing acquisition, and obvious scams. B2B life-science opportunities remain preferred when buyer intent is stronger. Rank for probability of payment x payout / human effort / time to payment. Prepare tailored response/application, proof sample when practical, realistic $49-$99 starter scope with a path to $150-$300+ follow-on work, and exact human gate.',
                        'buyer_types': 'current source-backed employers, agencies, consultants, creators, B2B teams, life-science companies/services, online businesses, and small businesses with a free professional application/contact path',
                        'quantity': '8',
                        'auto_prepare_count': '5',
                    },
                    'reason': '60% FIRST CASH BRIDGE lane: prioritize legitimate current buyer demand and productized research/lead services with zero upfront spend.',
                },
                {
                    'pack_id': 'passive_income_factory',
                    'priority': 85,
                    'params': {
                        'goal': '30% FIRST CASH BRIDGE lane: build ONE narrow evidence-backed direct digital product/catalog aimed at a real buyer problem, with finished buyer-ready assets, entry product, premium/bundle path, landing-page copy, FAQs, delivery instructions, free distribution assets, and a tested purchase-to-delivery workflow',
                        'audience_hint': 'Choose a narrow current source-backed buyer/problem with observable commercial intent; prefer overlap with validated cash-service research when useful and avoid generic AI-productivity, hobbyist, or broad consumer audiences',
                        'product_constraints': 'Digital-only, reusable, actual buyer-ready files rather than outlines; low support burden; no inventory; no paid ads; no paid software required before first sale; no fabricated demand, metrics, outcomes, testimonials, guarantees, page counts, savings claims, or provider-readiness claims',
                        'distribution_constraints': 'Owned/direct landing page plus configured live Stripe and any already-approved PayPal payment links after required approval; $0 upfront; free promotional/distribution channels; Etsy, Upwork dependency, paid marketplaces, paid ads, and Price Marketing storefront are excluded; never invent checkout readiness, publication, sales, settlement, payout, or bank arrival',
                    },
                    'reason': '30% FIRST CASH BRIDGE lane: create a repeatable direct digital-product asset without letting speculative passive work outrank first-dollar cash.',
                },
                {
                    'pack_id': 'content_affiliate_pilot',
                    'priority': 60,
                    'params': {
                        'topic': '10% FIRST CASH BRIDGE groundwork: free buyer-intent content supporting the currently validated cash-service or direct-product problem',
                        'audience': 'The narrow source-backed buyer audience selected by the active cash/direct product lanes',
                        'content_id': 'FIRST-CASH-BRIDGE-10PCT',
                        'cta_url': '',
                        'evidence': 'Use only verified public evidence and configured/approved destinations. This lane is capped behind active cash and direct-product work until M6. If no approved affiliate program or destination exists, prepare publish-ready drafts and the exact human gate; never invent access, traffic, clicks, commissions, publication, or revenue.',
                    },
                    'reason': '10% FIRST CASH BRIDGE lane: build longer-term free content/affiliate groundwork without starving the first two cash lanes.',
                },
            ])
        elif online_price_mode:
            jobs.append({
                'pack_id': 'price_marketing_online_outreach',
                'priority': 100,
                'params': {
                    'area': 'St. Petersburg / Pinellas County, FL',
                    'quantity': '30',
                    'draft_count': '8',
                    'categories': 'restaurants, salons/barbers, specialty retail, repair/service shops, contractors',
                    'notes': 'Skip polished businesses and any business already contacted unless a follow-up is due. Require a verified public professional contact path.',
                },
                'reason': 'Shift Price Marketing toward repeatable online prospect discovery, proofed personalized assets, and Gmail-ready outreach drafts.',
            })
        elif urgent_live_money:
            jobs.append({
                'pack_id': 'active_cash_buyer_scout',
                'priority': 100,
                'params': {
                    'query': 'TONIGHT CASH SPRINT: current public buyer requests, freelance/job posts, agency overflow/capacity requests, creator/consultant help requests, and small-business requests from preferably the last 72 hours (normally no older than 14 days unless still explicitly open) that have a public professional application/contact path and request a fast-turn digital deliverable ULTRON can complete tonight: lead research/qualification, presentation or document cleanup, landing-page/copy work, website/marketing audit, simple promotional graphics, sales collateral, structured research, content/copy, or similar knowledge work. Rank for fastest credible path to a paid engagement, not long hiring cycles.',
                    'buyer_types': 'buyers with an explicit current need and a public professional application/contact path; small agencies, consultants, creators, online businesses, small-business owners, and current job/freelance posters',
                    'quantity': '8',
                    'auto_prepare_count': '8',
                },
                'reason': 'TONIGHT CASH SPRINT: find buyers already asking for work and prepare every verified fast-turn opportunity in the batch for human-approved response.',
            })
            jobs.append({
                'pack_id': 'money_opportunity_scout',
                'priority': 94,
                'params': {
                    'goal': 'Maximize the realistic chance of collecting at least $30 tonight or as soon as possible by acting on current buyer demand and direct fast-turn digital work; do not let slower passive-income projects displace immediate buyer opportunities',
                    'assets': 'ULTRON fast-turn research/copy/presentation/document/lead-generation production, existing live Stripe checkout capability when a buyer relationship legitimately reaches payment, direct digital fulfillment, and public buyer-intent research',
                    'budget': '$0 upfront preferred; do not spend without Commander approval',
                    'horizon': 'Tonight first; next 24 hours second',
                },
                'reason': 'Find only supplemental immediate-cash paths that can plausibly convert faster than content, affiliate, or product traffic plays.',
            })
        elif mode == 'live_money' and passive_mode:
            jobs.append({
                'pack_id': 'passive_income_factory',
                'priority': 100,
                'params': {
                    'goal': 'Build one narrow source-backed buyer niche into a reusable two-product catalog plus lead magnet, content cluster, owned storefront package and automated fulfillment plan',
                    'audience_hint': 'Choose a narrow current source-backed buyer with observable commercial intent; avoid generic AI productivity, productivity enthusiasts, hobbyists, and broad consumer audiences',
                    'product_constraints': 'Digital-only, reusable, buyer-ready actual assets rather than outlines; low support burden; no inventory; no paid ads; no fabricated metrics, outcomes, testimonials, guarantees, page counts, or provider-readiness claims',
                    'distribution_constraints': 'Owned/direct landing page + existing live Stripe after approval; $0 upfront preferred; third-party storefront only as fallback; no Etsy, no Upwork dependency, no Price Marketing storefront; external publish/payment actions remain gated',
                },
                'reason': 'Run one coherent evidence-led research-to-catalog factory so one-off cash scouts cannot hijack the passive-income mission.',
            })
        elif mode == 'live_money':
            jobs.append({
                'pack_id': 'active_cash_buyer_scout',
                'priority': 100,
                'params': {
                    'query': 'current public job posts, freelance requests, agency overflow/capacity requests, creator/consultant help requests, and small-business posts from preferably the last 72 hours (normally no older than 14 days unless still explicitly open) that request a fast-turn deliverable ULTRON can fulfill: marketing/website audit, promo graphic, sales collateral, lead research or qualification, copy/content, document or presentation cleanup, landing-page copy/spec, or similar digital knowledge work',
                    'buyer_types': 'job posters, small agencies, freelancers, consultants, creators, online businesses, small-business owners',
                    'quantity': '8',
                    'auto_prepare_count': '3',
                },
                'reason': 'Prioritize source-backed buyers who are already asking for work and prepare the top current opportunities for human-approved response.',
            })
            jobs.append({
                'pack_id': 'money_opportunity_scout',
                'priority': 72,
                'params': {
                    'goal': 'Generate at least $30 as quickly as practical without spending upfront, prioritizing current buyer demand over speculative channels',
                    'assets': 'Live Stripe checkout offers, ULTRON fast-turn production capability, direct digital-product capability, Wix sites/blogs, affiliate/referral research capability, and public buyer-intent research',
                    'budget': '$0 upfront preferred; do not spend without Commander approval',
                    'horizon': 'Now through the next 24 hours',
                },
                'reason': 'Find supplemental current-demand cash paths without distracting from the buyer-intent scout.',
            })
        if not exclusions['price_marketing'] and any(k in p for k in ('prospect', 'price marketing', 'local business', 'tomorrow')):
            jobs.append({
                'pack_id': 'price_marketing_scout',
                'priority': 90,
                'params': {
                    'area': 'Pinellas County, FL',
                    'quantity': '8',
                    'categories': 'restaurants, contractors, salons, automotive, local services',
                    'auto_prepare_count': '3',
                },
                'reason': 'Prepare verified local prospects and sales packs.',
            })
        if (not passive_mode) and any(k in p for k in ('cash', 'buyer', 'client', 'money', 'income', 'agency', 'freelancer')) and not any(j.get('pack_id') == 'active_cash_buyer_scout' for j in jobs):
            jobs.append({
                'pack_id': 'active_cash_buyer_scout',
                'priority': 95,
                'params': {
                    'query': 'current public job posts, freelance requests, agency overflow/capacity requests, creator/consultant help requests, and small-business posts from preferably the last 72 hours (normally no older than 14 days unless still explicitly open) that request a fast-turn digital deliverable ULTRON can fulfill',
                    'buyer_types': 'job posters, small agencies, freelancers, consultants, creators, online businesses, small-business owners',
                    'quantity': '8',
                    'auto_prepare_count': '3',
                },
                'reason': 'Find source-backed current buyers and prepare local proof packages.',
            })
        if not urgent_live_money and any(k in p for k in ('content', 'affiliate', 'blog', 'post')) and not any(j.get('pack_id') in {'content_affiliate_pilot','passive_income_factory'} for j in jobs):
            jobs.append({
                'pack_id': 'content_affiliate_pilot',
                'priority': 78,
                'params': {
                    'topic': 'Practical AI workflows, digital tools, and online income systems people can use immediately',
                    'audience': 'People and small businesses looking for practical digital tools, automation, and useful online workflows',
                    'content_id': 'NONPRICE-CONTENT-BATCH',
                    'cta_url': '',
                    'evidence': 'Use only verified non-Price-Marketing owned channels and approved affiliate/referral programs. If no destination or affiliate approval is verified, prepare publish-ready drafts and mark the exact HUMAN ACTION REQUIRED rather than inventing access.',
                },
                'reason': 'Create a source-backed non-Price-Marketing content/affiliate package without inventing publication or account readiness.',
            })
        if not urgent_live_money and any(k in p for k in ('product', 'digital', 'template', 'inventory', 'course', 'guide')) and not any(j.get('pack_id') in {'digital_product_pilot','passive_income_factory'} for j in jobs):
            jobs.append({
                'pack_id': 'digital_product_pilot',
                'priority': 65,
                'params': {
                    'product_name': 'Restaurant Direct-Order & Catering Marketing Kit',
                    'research_notes': 'Build the existing restaurant direct-order/catering template product as a non-Etsy direct-sale offer for owned channels or approved payment links. Treat demand as unvalidated unless supported by current research. Do not publish to Etsy or any marketplace without explicit authorization.',
                },
                'reason': 'Build reusable digital-product inventory locally.',
            })
        if not jobs:
            jobs.append({
                'pack_id': 'verified_production',
                'priority': 50,
                'params': {'subject': 'Commander batch request', 'instructions': prompt},
                'reason': 'General verified production request.',
            })
        label = 'LIVE MONEY' if mode == 'live_money' else 'BUILD ONLY'
        summary = (
            f'FIRST CASH BRIDGE Commander plan with {len(jobs)} lane job(s); durable allocation is 60% active cash / 30% direct product / 10% content until M6.'
            if mode == 'live_money' and first_cash_bridge_mode
            else f'{label} Commander plan with {len(jobs)} job(s). External account/payment actions still require explicit gates.'
        )
        return {
            'summary': summary,
            'jobs': jobs[:8],
        }

    def plan(self, prompt: str, *, mode: str = 'build_only') -> Dict[str, Any]:
        prompt = str(prompt or '').strip()
        if len(prompt) < 5:
            raise CommanderBatchError('commander prompt is too short')
        if len(prompt) > 12000:
            raise CommanderBatchError('commander prompt exceeds 12000 characters')
        mode = str(mode or 'build_only').strip().lower()
        if mode not in {'build_only', 'live_money'}:
            raise CommanderBatchError('commander mode must be build_only or live_money')

        catalog = self._safe_catalog(mode)
        exclusions = self._explicit_lane_exclusions(prompt)
        if exclusions['price_marketing']:
            catalog = [
                x for x in catalog
                if not (
                    str(x.get('id') or '').startswith('price_')
                    or str(x.get('id') or '').startswith('pm_')
                    or 'price marketing' in str(x.get('label') or '').lower()
                )
            ]
        if exclusions['etsy']:
            catalog = [
                x for x in catalog
                if 'etsy' not in str(x.get('id') or '').lower()
                and 'etsy' not in str(x.get('label') or '').lower()
            ]
        if not catalog:
            raise CommanderBatchError('no safe build packs are enabled')

        # Commander planning must stay available even when a local StarNet/Ollama
        # harness is slow or interrupted. In local-cash mode, use ULTRON's deterministic
        # safe-pack planner to enqueue the real work; worker missions still use the live
        # configured provider. This removes a redundant LLM call before any revenue work starts.
        local_plan = str(__import__('os').environ.get('ULTRON_COMMANDER_DETERMINISTIC', '')).strip().lower() in {'1','true','yes','on'}
        first_cash_bridge = any(k in prompt.lower() for k in ('first cash bridge', 'first-cash bridge', 'first dollar', 'first-dollar', 'first verified payment', '60/30/10'))
        if getattr(self.provider, 'name', '') == 'simulation' or local_plan or first_cash_bridge:
            raw_plan = self._simulation_plan(prompt, mode)
        else:
            request = {
                'role': 'ULTRON Commander batch planner',
                'objective': ('Prioritize current source-backed buyer intent for fast-turn cash work, then execute the highest-value monetization groundwork available now while respecting external approval/account gates.' if mode == 'live_money' else 'Convert one operator request into a small set of safe local build jobs.'),
                'hard_rules': [
                    'Return one JSON object only.',
                    'Use only pack IDs from catalog.',
                    'Maximum 8 jobs.',
                    'Prefer fewer high-value jobs over redundant work.',
                    'Honor explicit operator exclusions. Mentioning an excluded lane does not activate it. If Price Marketing is excluded, schedule no Price Marketing acquisition or service packs. If Etsy is excluded, schedule no Etsy-labeled workflow or marketplace action.',
                    'In LIVE MONEY mode, prefer explicit current buyer/job/outsourcing requests and fast-turn fixed-scope work over generic cold prospects or speculative traffic plays.',
                    'When FIRST CASH BRIDGE mode is requested, preserve the 60% active-cash / 30% direct-product / 10% content allocation until M6 (first verified payment), and never let passive/content work suppress current buyer-demand work.',
                    'Prefer sources posted or updated within 72 hours; normally reject buyer-intent evidence older than 14 days unless it is explicitly still open/current. Never invent source freshness.',
                    'Marketplace/job-board listings are application paths, not permission to bypass the platform or move a buyer off-platform.',
                    ('LIVE MONEY mode may prepare work intended for publishing/outreach and may choose packs that lead to later external-action gates, but it must never invent connector readiness, approvals, payments, accounts, or sales.' if mode == 'live_money' else 'No outreach sends, invoices, charging, publishing, marketplace account actions, spending, or approvals.'),
                    'Never spend money, create accounts, accept terms, or bypass identity/payment verification on the operator\'s behalf.',
                    'Any actual external write must remain behind the existing artifact approval and external-action approval gates and a configured connector.',
                    'Do not invent required facts; use defaults when sensible and keep unknowns explicit.',
                    'Every params object may contain only parameters declared by that pack.',
                    'Obey outbound_time_policy. Local businesses/workplaces are preparation-only overnight; do not treat a generic contact as an owner/manager/decision-maker. Current verified jobs/freelance gigs may remain active overnight when the operator has approved that lane.',
                ],
                'schema': {
                    'summary': 'short string',
                    'jobs': [{
                        'pack_id': 'allowed pack id',
                        'priority': 'integer 0-100',
                        'params': {'declared_parameter': 'string value'},
                        'reason': 'short string',
                    }],
                },
                'catalog': catalog,
                'outbound_time_policy': self._outbound_policy(),
                'operator_prompt': prompt,
            }
            result = self.provider.generate(json.dumps(request, indent=2), context={
                'agent': 'COMMANDER',
                'brief': prompt,
                'workflow_id': 'commander_batch',
            })
            raw_plan = _json_object(result.text)

        jobs = raw_plan.get('jobs') or []
        if not isinstance(jobs, list) or not jobs:
            raise CommanderBatchError('commander plan contained no jobs')

        validated = []
        safe_ids = {x['id'] for x in catalog}
        for item in jobs[:8]:
            if not isinstance(item, dict):
                continue
            pack_id = str(item.get('pack_id') or '')
            if pack_id not in safe_ids:
                continue
            params = item.get('params') or {}
            if not isinstance(params, dict):
                params = {}
            # Commander fan-out favors smaller reliable scout batches. Large prospect sets
            # remain available through the dedicated scout controls, but one Commander job
            # should not ask a small/local model to serialize dozens of researched records.
            if pack_id in {'price_marketing_scout', 'active_cash_buyer_scout'}:
                params = dict(params)
                try:
                    requested_quantity = int(params.get('quantity') or 8)
                except Exception:
                    requested_quantity = 8
                params['quantity'] = str(max(1, min(8, requested_quantity)))
                try:
                    requested_prepare = int(params.get('auto_prepare_count') or 0)
                except Exception:
                    requested_prepare = 0
                params['auto_prepare_count'] = str(max(0, min(int(params['quantity']), requested_prepare)))
            compiled = self.packs.compile(pack_id, params)
            priority = max(0, min(100, int(item.get('priority') or 50)))
            validated.append({
                'pack_id': pack_id,
                'pack_label': compiled.get('pack_label', pack_id),
                'priority': priority,
                'params': compiled.get('params') or {},
                'reason': str(item.get('reason') or '')[:500],
                'title': compiled.get('title'),
            })
        if not validated:
            raise CommanderBatchError('commander plan had no valid safe jobs')
        boundary = ('LIVE MONEY can research and prepare monetization work immediately. Actual publishing/outreach happens only through configured connectors and existing approval gates; spending, account creation, identity verification, charging, and self-approval remain prohibited.' if mode == 'live_money' else 'Local research and production only. Commander cannot send, publish, invoice, charge, spend, approve, or prove external outcomes.')
        return {
            'mode': mode,
            'summary': str(raw_plan.get('summary') or f'{len(validated)} jobs planned')[:1000],
            'jobs': validated,
            'truth_boundary': boundary,
        }

    def run(self, prompt: str, *, mode: str = 'build_only') -> Dict[str, Any]:
        plan = self.plan(prompt, mode=mode)
        queued = []
        for item in plan['jobs']:
            job = self.automation.enqueue(
                item['pack_id'], item.get('params') or {}, [],
                priority=item.get('priority', 50),
            )
            queued.append({
                'job_id': job.get('id'),
                'pack_id': item['pack_id'],
                'pack_label': item.get('pack_label'),
                'title': item.get('title'),
                'priority': item.get('priority'),
                'state': job.get('state'),
                'reason': item.get('reason'),
            })
        record = {
            'created_at': utcnow(),
            'prompt': prompt,
            'mode': plan['mode'],
            'summary': plan['summary'],
            'jobs': queued,
        }
        data = self._load()
        data.setdefault('runs', []).insert(0, record)
        data['runs'] = data['runs'][:40]
        self._save(data)
        self.store.event('COMMANDER', f'one-prompt batch queued {len(queued)} job(s)')
        return {
            'ok': True,
            'mode': plan['mode'],
            'summary': plan['summary'],
            'jobs': queued,
            'truth_boundary': plan['truth_boundary'],
        }

    def snapshot(self) -> Dict[str, Any]:
        data = self._load()
        auto = self.automation.snapshot(job_limit=200, event_limit=20)
        jobs_by_id = {j.get('id'): j for j in auto.get('jobs', [])}
        runs = []
        for run in data.get('runs', [])[:20]:
            row = dict(run)
            enriched = []
            for item in row.get('jobs', []):
                current = jobs_by_id.get(item.get('job_id')) or {}
                e = dict(item)
                e['state'] = current.get('state', e.get('state'))
                e['mission_id'] = current.get('mission_id')
                e['error'] = current.get('error')
                e['retry_count'] = int(current.get('retry_count') or 0)
                e['failure_kind'] = str(current.get('failure_kind') or '')
                e['recovery_state'] = str(current.get('recovery_state') or '')
                enriched.append(e)
            row['jobs'] = enriched
            runs.append(row)
        return {
            'modes': ['build_only', 'live_money'],
            'provider': getattr(self.provider, 'name', 'unknown'),
            'runs': runs,
            'safe_packs': [x['id'] for x in self._safe_catalog('build_only')],
            'live_money_packs': [x['id'] for x in self._safe_catalog('live_money')],
            'transient_retries': int(auto.get('transient_retries') or 0),
            'outbound_time_policy': self._outbound_policy(),
            'truth_boundary': 'One prompt may fan out work. LIVE MONEY can pursue monetization, but configured connectors, outbound-time policy, identity verification of contacts, and separate approvals are still required for external writes.',
        }