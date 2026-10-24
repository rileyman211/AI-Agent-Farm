from __future__ import annotations

import re
from typing import Any, Dict, List
from urllib.parse import urlparse


PLACEHOLDER_PATTERNS = [
    re.compile(r'\bTKTK\b', re.I),
    re.compile(r'\bTODO\b', re.I),
    re.compile(r'\bFIXME\b', re.I),
    re.compile(r'\[\s*INSERT\b', re.I),
    re.compile(r'\bLOREM IPSUM\b', re.I),
]


class QualityGate:
    """Host-owned deterministic QA that sits underneath the model reviewer.

    WATCHDOG remains the semantic reviewer. This gate verifies facts the host can prove directly:
    file presence, hashes, immutable input integrity, review coverage, and obvious unfinished markers.
    Normally it only keeps/downgrades WATCHDOG decisions. For direct-employer application packs,
    it may normalize an empty REVISE to PASS when all host hard checks and truth-boundary checks pass.
    """

    def __init__(self, workspace):
        self.workspace = workspace

    @staticmethod
    def _check(checks: List[Dict[str, Any]], check_id: str, ok: bool, detail: str, *, severity='hard'):
        checks.append({'id': check_id, 'ok': bool(ok), 'severity': severity, 'detail': str(detail)})

    @staticmethod
    def _buyer_scout_honest_empty(root) -> bool:
        """Return True only when the latest physical scout files prove there is no verified handoff.

        WATCHDOG text can become stale across revisions. The host therefore trusts the current
        verification + shortlist JSON: an empty shortlist is safe only when no verification row
        still claims a current/open/fit opportunity.
        """
        import json as _json
        try:
            shortlist_path = root / 'output' / 'buyer_shortlist.json'
            verification_path = root / 'intelligence' / 'buyer_verification.json'
            if not shortlist_path.is_file() or not verification_path.is_file():
                return False
            shortlist = _json.loads(shortlist_path.read_text(encoding='utf-8'))
            verification = _json.loads(verification_path.read_text(encoding='utf-8'))
            if not isinstance(shortlist, dict) or not isinstance(verification, dict):
                return False
            qualified = shortlist.get('qualified')
            watchlist = shortlist.get('watchlist')
            rows = verification.get('verifications')
            if not isinstance(qualified, list) or not isinstance(watchlist, list) or not isinstance(rows, list):
                return False
            if qualified or watchlist:
                return False

            def _truthy_verdict(value):
                if value is True:
                    return True
                return str(value or '').strip().lower() in {
                    'true', 'verified', 'qualified', 'pass', 'open', 'current'
                }

            def _explicit_false(value):
                if value is False:
                    return True
                return str(value or '').strip().lower() in {
                    'false', 'rejected', 'closed', 'expired', 'invalid', 'not_current'
                }

            for row in rows:
                if not isinstance(row, dict):
                    continue
                if not _truthy_verdict(row.get('final_verdict')):
                    continue
                if _explicit_false(row.get('current_open')):
                    continue
                if _explicit_false(row.get('hard_requirement_fit')):
                    continue
                # A positive verdict with no explicit closed/fit failure is still a live
                # verified opportunity and must not be hidden by an empty shortlist.
                return False
            return True
        except Exception:
            return False

    @staticmethod
    def _content_affiliate_claim_violations(mission: Dict[str, Any], by_path: Dict[str, Dict[str, Any]]) -> List[str]:
        """Return host-verifiable risky commercial claims for owned-content conversion runs.

        This is intentionally narrow. It does not attempt semantic fact-checking; it blocks
        claim shapes that are unsafe without explicit evidence and exact product statements
        that contradict the Commander-supplied offer record.
        """
        if str(mission.get('workflow_id') or '') != 'content_affiliate_pilot':
            return []
        params = (mission.get('workflow_pack') or {}).get('params') or {}
        evidence = str(params.get('evidence') or mission.get('brief') or '')
        evidence_l = evidence.lower()
        paid_product = bool(
            re.search(r'\bproduct price is\s*\$?\d', evidence, re.I)
            or re.search(r'\b(?:usd\s*)?\$?\d+(?:\.\d{1,2})?\b[^\n]{0,80}\b(?:one[- ]time|product|kit)\b', evidence, re.I)
            or 'product is not free' in evidence_l
        )
        qr_not_included = bool(
            ('working qr codes are not included' in evidence_l)
            or ('photos and working qr codes are not included' in evidence_l)
            or ('buyers replace placeholders' in evidence_l and 'qr' in evidence_l)
        )
        output_paths = (
            'output/guide.md', 'output/social_post_1.md', 'output/social_post_2.md',
            'output/tracking_plan.md', 'output/publishing_checklist.md',
        )
        quantified_outcome = re.compile(
            r'\b(?:save|gain|recover|reduce|cut|increase|boost|grow|improve|raise|lower)\b'
            r'[^\n]{0,70}(?:\$\s*\d+(?:\.\d+)?|\d+(?:\.\d+)?\+?\s*(?:%|hours?|hrs?|minutes?|mins?|days?|weeks?|months?|years?|dollars?))',
            re.I,
        )
        outcome_claims = (
            re.compile(r'\b(?:boost|increase|grow|improve|drive|raise|generate)\s+(?:your\s+)?(?:direct\s+|walk[- ]in\s+)?(?:orders?|sales|revenue|conversions?|traffic|growth)\b', re.I),
            re.compile(r'\bsave\s+(?:time|money)(?:\s+and\s+(?:time|money))?\b', re.I),
            re.compile(r'\bimmediate\s+customer\s+conversion\b', re.I),
            re.compile(r'\border\s+lift\b', re.I),
            re.compile(r'\bdirect[- ]order\s+growth\b', re.I),
            re.compile(r'\bjust\s+results\b', re.I),
        )
        paid_free_terms = re.compile(r'\b(?:free|zero[- ]cost)\s+(?:marketing\s+)?(?:kit|toolkit|product|bundle|download|templates?|assets?)\b', re.I)
        qr_claims = (
            re.compile(r'\bqr[- ]?code[- ]enabled\b', re.I),
            re.compile(r'\bqr[- ]?code[- ]ready\b', re.I),
            re.compile(r'\breusable\s+qr\s+codes?\b', re.I),
            re.compile(r'\b(?:includes?|comes\s+with|contains?)\b[^\n]{0,60}\b(?:working\s+)?qr\s+codes?\b', re.I),
        )
        violations=[]
        for rel in output_paths:
            text=str((by_path.get(rel) or {}).get('preview') or '')
            if not text:
                continue
            if quantified_outcome.search(text):
                violations.append(f'{rel}: unsupported quantified outcome claim')
            if any(p.search(text) for p in outcome_claims):
                violations.append(f'{rel}: unsupported performance/order-improvement claim')
            if paid_product:
                for line in text.splitlines():
                    low=line.lower()
                    if paid_free_terms.search(line):
                        negated_free = re.search(
                            r'\bnot\s+(?:a\s+)?free\s+(?:marketing\s+)?(?:kit|toolkit|product|bundle|download|templates?|assets?)\b',
                            line, re.I,
                        )
                        if not negated_free:
                            violations.append(f'{rel}: paid product described as free/zero-cost')
                            break
            if qr_not_included and any(p.search(text) for p in qr_claims):
                violations.append(f'{rel}: working/included QR capability implied although not included')
        return sorted(set(violations))

    def evaluate(self, mission: Dict[str, Any], watchdog: Dict[str, Any]) -> Dict[str, Any]:
        mission_id = mission['id']
        files = self.workspace.list_files(mission_id, include_preview=True)
        by_path = {x['path']: x for x in files}
        output = [x for x in files if x['path'].startswith('output/')]
        checks: List[Dict[str, Any]] = []

        self._check(checks, 'output_present', bool(output), f'{len(output)} physical output file(s) found')
        nonempty = all(int(x.get('size', 0)) > 0 for x in output) if output else False
        self._check(checks, 'outputs_nonempty', nonempty, 'all output files contain bytes' if nonempty else 'one or more output files are empty')

        demand_prefix = {
            'etsy_demand_monitor': 'etsy',
            'service_demand_monitor': 'service',
        }.get(str(mission.get('workflow_id') or ''))
        if demand_prefix:
            # VECTOR owns plans and FORGE owns output. A production handoff must
            # preserve the actual ranking, not merely create a similarly named file.
            import json as _json
            handoff_ok = False
            try:
                canonical = []
                for prefix in ('plans', 'output'):
                    path = f'{prefix}/{demand_prefix}_demand_rankings.json'
                    body = _json.loads(self.workspace._resolve(mission_id, path).read_text(encoding='utf-8'))
                    if not isinstance(body, dict):
                        raise ValueError('ranking must be a JSON object')
                    # Canonical JSON preserves boolean/number distinctions that
                    # Python object equality would otherwise treat as identical.
                    canonical.append(_json.dumps(body, sort_keys=True, separators=(',', ':'), allow_nan=False))
                handoff_ok = canonical[0] == canonical[1]
            except (OSError, ValueError, TypeError, RuntimeError):
                pass
            self._check(
                checks, 'demand_ranking_handoff', handoff_ok,
                'local output ranking matches the current strategy ranking JSON'
                if handoff_ok else
                'ranking handoff is missing, malformed or differs between plans and output; rebuild from the current ranking plan',
            )

        input_checks = self.workspace.verify_inputs(mission_id, mission.get('input_files', []))
        inputs_ok = all(x.get('ok') for x in input_checks) if input_checks else True
        self._check(checks, 'input_integrity', inputs_ok, 'original staged input hashes still match' if inputs_ok else 'one or more staged inputs changed after intake')

        inspected = set(str(x) for x in (watchdog.get('inspected_paths') or []))
        covered = [x['path'] for x in output if x['path'] in inspected]
        coverage_ok = bool(output) and bool(covered)
        self._check(
            checks, 'watchdog_output_coverage', coverage_ok,
            f'WATCHDOG explicitly named {len(covered)} output file(s)' if coverage_ok else 'WATCHDOG did not explicitly name any physical output file in inspected_paths',
            severity=('warning' if mission.get('workflow_id') == 'passive_income_factory' else 'hard'),
        )

        if mission.get('workflow_id') == 'content_affiliate_pilot':
            claim_violations = self._content_affiliate_claim_violations(mission, by_path)
            self._check(
                checks, 'content_affiliate_claim_truth', not claim_violations,
                'owned-content copy contains no host-detectable unsupported commercial/product claims'
                if not claim_violations else '; '.join(claim_violations[:12]),
            )

        if mission.get('workflow_id') == 'active_cash_service':
            required = [
                'output/proof_sample.md', 'output/outreach_draft.md',
                'output/fulfillment_checklist.md', 'output/delivery_manifest.md',
            ]
            missing = [rel for rel in required if rel not in by_path]
            self._check(
                checks, 'active_cash_service_required_outputs', not missing,
                'all four Active Cash service outputs exist' if not missing else
                'missing Active Cash service output(s): ' + ', '.join(missing),
            )
            missing_prov = [
                rel for rel in required
                if rel in by_path and 'PROVENANCE:' not in str(by_path[rel].get('preview') or '')
            ]
            self._check(
                checks, 'active_cash_service_provenance', not missing_prov,
                'all Active Cash service outputs contain provenance' if not missing_prov else
                'missing provenance in: ' + ', '.join(missing_prov),
            )
            uncovered = [rel for rel in required if rel not in inspected]
            self._check(
                checks, 'active_cash_service_watchdog_coverage', not uncovered,
                'WATCHDOG named all four Active Cash service outputs' if not uncovered else
                'WATCHDOG did not name required Active Cash service output(s): ' + ', '.join(uncovered),
            )

        if mission.get('workflow_id') == 'money_opportunity_scout':
            required = ['output/opportunity_rankings.md', 'output/tonight_plan.md']
            missing = [rel for rel in required if rel not in by_path]
            self._check(
                checks, 'money_scout_required_outputs', not missing,
                'both Live Money output files exist' if not missing else
                'missing required Live Money output file(s): ' + ', '.join(missing),
            )
            uncovered = [rel for rel in required if rel not in inspected]
            self._check(
                checks, 'money_scout_watchdog_coverage', not uncovered,
                'WATCHDOG explicitly inspected both Live Money output files' if not uncovered else
                'WATCHDOG did not name required Live Money output file(s): ' + ', '.join(uncovered),
            )
            generic_only = 'output/deliverable.md' in by_path and all(rel not in by_path for rel in required)
            self._check(
                checks, 'money_scout_not_collapsed_to_generic_deliverable', not generic_only,
                'Live Money outputs were not collapsed into generic deliverable.md' if not generic_only else
                'generic output/deliverable.md cannot replace opportunity_rankings.md and tonight_plan.md',
            )

        if mission.get('workflow_id') == 'fiverr_profile_quick_services':
            # Host-owned contract: buyer-facing marketplace content must be both
            # physical and consistent with actual delivered inventory and offer scope.
            required = ['output/first_fiverr_gig.md', 'output/first_etsy_listing.md']
            missing = [rel for rel in required if rel not in by_path]
            self._check(
                checks, 'marketplace_required_physical_files', not missing,
                'both current marketplace approval drafts exist' if not missing
                else 'missing required marketplace files: ' + ', '.join(missing),
            )
            uncovered = [rel for rel in required if rel not in inspected]
            self._check(
                checks, 'marketplace_watchdog_complete_coverage', not uncovered,
                'WATCHDOG inspected both exact marketplace draft paths' if not uncovered
                else 'WATCHDOG did not inspect: ' + ', '.join(uncovered),
            )
            if not missing:
                ft = str(by_path['output/first_fiverr_gig.md'].get('preview') or '')
                et = str(by_path['output/first_etsy_listing.md'].get('preview') or '')
                violations = []
                if not all(v in ft for v in ('$45', '$95', '$165')):
                    violations.append('Fiverr promotional writing package price ladder differs from approved $45/$95/$165')
                if not re.search(r'\b3\s+(?:social\s+)?captions\b', ft, re.I):
                    violations.append('Basic Fiverr package must include 3 social captions')
                if not re.search(r'\bGoogle\s+Business\b', ft, re.I):
                    violations.append('Basic Fiverr package must include 1 Google Business post')
                if re.search(r'(?:request|get|solicit)\s+(?:a\s+)?5.star\s+reviews?|5.star prompts?', ft, re.I):
                    violations.append('biased 5-star review solicitation must not be offered')
                if 'https://github.com/rileyman211/AI-Agent-Farm' in ft:
                    violations.append('private repository cannot be advertised as public portfolio proof')
                if not all(v in et for v in ('1080', '12', '24', 'SVG', 'PNG')):
                    violations.append('Etsy description contradicts or omits verified 1080px/12/24 SVG/PNG asset inventory')
                if re.search(r'\b600\s*[x×]\s*(?:600|1200)\b', et, re.I):
                    violations.append('Etsy product files are 1080px wide, not 600px')
                if re.search(r'\beditable\s+in\s+Canva\b|\bCanva\s+link\s+included\b|(?<!not )\bCanva\s+templates\b', et, re.I):
                    violations.append('real delivered files are SVG/PNG, not Canva-editable templates')
                self._check(
                    checks, 'marketplace_buyer_truth_contract', not violations,
                    'Fiverr/Etsy copy matches verified packages and file inventory'
                    if not violations else '; '.join(violations),
                )

        if mission.get('workflow_id') == 'price_marketing_scout':
            required = [
                'intelligence/candidate_research.json', 'plans/prospect_screening.json',
                'intelligence/second_pass.json', 'output/prospect_shortlist.json',
            ]
            missing = [rel for rel in required if rel not in by_path]
            self._check(checks, 'price_marketing_scout_required_outputs', not missing,
                        'all four Price Marketing scout evidence files exist' if not missing else 'missing scout files: ' + ', '.join(missing))
            uncovered = [rel for rel in required if rel not in inspected]
            self._check(checks, 'price_marketing_scout_watchdog_coverage', not uncovered,
                        'WATCHDOG explicitly inspected the research, scoring, second-pass and shortlist files' if not uncovered else 'WATCHDOG did not name every required scout file: ' + ', '.join(uncovered))
            # Parse the final JSON so malformed model output cannot receive a host PASS.
            json_ok = False
            try:
                import json as _json
                shortlist_path = self.workspace.root(mission_id) / 'output' / 'prospect_shortlist.json'
                if shortlist_path.is_file() and shortlist_path.stat().st_size <= 2_000_000:
                    parsed = _json.loads(shortlist_path.read_text(encoding='utf-8'))
                    json_ok = isinstance(parsed, dict) and all(k in parsed for k in ('strong_leads','possibilities','skips'))
            except Exception:
                json_ok = False
            self._check(checks, 'price_marketing_scout_json_contract', json_ok,
                        'final scout shortlist is valid structured JSON' if json_ok else 'output/prospect_shortlist.json is not valid shortlist JSON')

        buyer_scout_honest_empty = False
        if mission.get('workflow_id') == 'active_cash_buyer_scout':
            required = [
                'intelligence/buyer_discovery.json', 'plans/buyer_qualification.json',
                'intelligence/buyer_verification.json', 'output/buyer_shortlist.json',
            ]
            missing = [rel for rel in required if rel not in by_path]
            self._check(checks, 'buyer_scout_required_outputs', not missing,
                        'all four buyer scout evidence files exist' if not missing else 'missing buyer scout files: ' + ', '.join(missing))
            uncovered = [rel for rel in required if rel not in inspected]
            self._check(checks, 'buyer_scout_watchdog_coverage', not uncovered,
                        'WATCHDOG explicitly inspected discovery, qualification, verification and shortlist files' if not uncovered else 'WATCHDOG did not name every buyer scout file: ' + ', '.join(uncovered))
            json_ok = False
            try:
                import json as _json
                shortlist_path = self.workspace.root(mission_id) / 'output' / 'buyer_shortlist.json'
                if shortlist_path.is_file() and shortlist_path.stat().st_size <= 2_000_000:
                    parsed = _json.loads(shortlist_path.read_text(encoding='utf-8'))
                    json_ok = isinstance(parsed, dict) and all(k in parsed for k in ('qualified','watchlist','skips'))
            except Exception:
                json_ok = False
            self._check(checks, 'buyer_scout_json_contract', json_ok,
                        'final buyer shortlist is valid structured JSON' if json_ok else 'output/buyer_shortlist.json is not valid buyer shortlist JSON')
            buyer_scout_honest_empty = bool(
                json_ok and self._buyer_scout_honest_empty(self.workspace.root(mission_id))
            )

        if mission.get('workflow_id') == 'direct_employer_application':
            required = [
                'intelligence/role_evidence.json',
                'plans/application_fit.md',
                'plans/human_inputs.json',
                'output/application_brief.md',
                'output/resume_tailoring.md',
                'output/cover_letter_draft.md',
                'output/proof_project.md',
                'output/application_checklist.md',
            ]
            missing = [rel for rel in required if rel not in by_path]
            self._check(
                checks, 'direct_application_required_files', not missing,
                'all direct-employer application evidence/plan/output files exist'
                if not missing else 'missing direct-employer application files: ' + ', '.join(missing)
            )
            uncovered = [rel for rel in required if rel not in inspected]
            self._check(
                checks, 'direct_application_watchdog_coverage', not uncovered,
                'WATCHDOG explicitly inspected all direct-employer application files'
                if not uncovered else 'WATCHDOG did not name every application file: ' + ', '.join(uncovered)
            )
            role_contract_ok = False
            try:
                import json as _json
                from urllib.parse import urlparse as _urlparse
                role_path = self.workspace.root(mission_id) / 'intelligence' / 'role_evidence.json'
                if role_path.is_file() and role_path.stat().st_size <= 1_000_000:
                    role = _json.loads(role_path.read_text(encoding='utf-8'))
                    app_url = str(role.get('application_url') or '').strip() if isinstance(role, dict) else ''
                    parsed = _urlparse(app_url)
                    role_contract_ok = bool(
                        isinstance(role, dict)
                        and str(role.get('employer') or '').strip()
                        and str(role.get('role_title') or '').strip()
                        and parsed.scheme in {'http', 'https'}
                        and parsed.netloc
                    )
            except Exception:
                role_contract_ok = False
            self._check(
                checks, 'direct_application_role_evidence_contract', role_contract_ok,
                'role evidence contains employer, role title and a valid direct application URL'
                if role_contract_ok else 'role evidence is missing employer/role title/direct application URL'
            )
            truth_boundary_ok = False
            host_normalization_ok = False
            human_inputs_ok = False
            try:
                root = self.workspace.root(mission_id)
                fit_text = (root / 'plans' / 'application_fit.md').read_text(encoding='utf-8')
                cover_text = (root / 'output' / 'cover_letter_draft.md').read_text(encoding='utf-8')
                proof_text = (root / 'output' / 'proof_project.md').read_text(encoding='utf-8')
                checklist_text = (root / 'output' / 'application_checklist.md').read_text(encoding='utf-8')
                human = _json.loads((root / 'plans' / 'human_inputs.json').read_text(encoding='utf-8'))
                required_human = set(str(x) for x in (human.get('required') or [])) if isinstance(human, dict) else set()
                human_inputs_ok = {
                    'education', 'work_authorization', 'sponsorship_need',
                    'employment_and_internship_history',
                    'years_and_type_of_relevant_experience',
                    'software_and_tools_proficiency',
                }.issubset(required_human)
                truth_boundary_ok = all([
                    '## User facts required before claiming fit' in fit_text,
                    '## Not claimable without separate evidence' in fit_text,
                    '[HUMAN INPUT REQUIRED:' in cover_text,
                    'not evidence of healthcare agency employment' in cover_text,
                    'does not prove a degree' in proof_text,
                    'ULTRON does not click Submit or certify legal statements' in checklist_text,
                ])
                audit_kinds = {
                    str(x.get('kind') or '')
                    for x in (mission.get('host_audit') or [])
                    if isinstance(x, dict)
                }
                host_normalization_ok = {
                    'DIRECT_APPLICATION_HOST_NORMALIZE_FIT',
                    'DIRECT_APPLICATION_HOST_NORMALIZE_BUILD',
                }.issubset(audit_kinds)
            except Exception:
                truth_boundary_ok = False
                host_normalization_ok = False
                human_inputs_ok = False
            self._check(
                checks, 'direct_application_human_input_contract', human_inputs_ok,
                'application plan explicitly gates education, work authorization, sponsorship, experience, and tool proficiency as human-supplied facts'
                if human_inputs_ok else 'application plan does not explicitly gate all high-risk applicant facts as human input'
            )
            self._check(
                checks, 'direct_application_truth_boundary', truth_boundary_ok,
                'fit plan, cover letter, proof project and checklist preserve applicant-fact and human-submit boundaries'
                if truth_boundary_ok else 'application drafts are missing required applicant-fact or human-submit truth boundaries'
            )
            self._check(
                checks, 'direct_application_host_normalization', host_normalization_ok,
                'host normalized both fit plan and final application drafts from verified role evidence'
                if host_normalization_ok else 'host normalization audit is missing for fit plan or final application drafts'
            )

        if mission.get('workflow_id') == 'price_marketing_revenue':
            required = [
                'output/asset_a_service_sheet.md', 'output/asset_b_media_concept.md',
                'output/asset_c_personalized_pitch.md', 'output/walk_in_script.md', 'output/follow_up_draft.md',
                'output/outreach_draft_v1.md', 'output/outreach_revised_v2.md',
                'plans/revision_notes.md', 'intelligence/preapproval_critique.md',
                'output/final_outreach.md', 'output/approval_packet.md',
            ]
            missing_required = [rel for rel in required if rel not in by_path]
            self._check(checks, 'price_marketing_required_outputs', not missing_required,
                        'all required Price Marketing sales-pack and pre-approval revision files exist' if not missing_required else 'missing required Price Marketing outputs: ' + ', '.join(missing_required))
            missing_prov = [rel for rel in required if rel in by_path and 'PROVENANCE:' not in str(by_path[rel].get('preview') or '')]
            self._check(checks, 'price_marketing_provenance', not missing_prov,
                        'all Price Marketing outputs carry explicit provenance' if not missing_prov else 'missing provenance in: ' + ', '.join(missing_prov))
            uncovered = [rel for rel in required if rel not in inspected]
            self._check(checks, 'price_marketing_watchdog_coverage', not uncovered,
                        'WATCHDOG explicitly inspected all five Price Marketing outputs' if not uncovered else 'WATCHDOG did not name every required Price Marketing output: ' + ', '.join(uncovered))
            pdf_required = ['output/asset_a_service_sheet.pdf','output/asset_b_media_concept.pdf','output/asset_c_personalized_pitch.pdf']
            png_required = ['output/asset_a_service_sheet.png','output/asset_b_media_concept.png','output/asset_c_personalized_pitch.png']
            missing_pdf = [rel for rel in pdf_required if rel not in by_path or int(by_path[rel].get('size',0)) < 500]
            missing_png = [rel for rel in png_required if rel not in by_path or int(by_path[rel].get('size',0)) < 1000]
            self._check(checks, 'price_marketing_pdf_render', not missing_pdf,
                        'host rendered all three separate Price Marketing asset PDFs' if not missing_pdf else 'missing/empty rendered sales PDFs: ' + ', '.join(missing_pdf))
            self._check(checks, 'price_marketing_png_render', not missing_png,
                        'host rendered all three separate 300-DPI Price Marketing asset PNGs' if not missing_png else 'missing/empty rendered sales PNGs: ' + ', '.join(missing_png))
            rendered_uncovered = [rel for rel in (pdf_required + png_required) if rel not in inspected]
            self._check(checks, 'price_marketing_rendered_watchdog_coverage', not rendered_uncovered,
                        'WATCHDOG explicitly named all three PDFs and all three PNG render outputs' if not rendered_uncovered else 'WATCHDOG did not name every rendered sales file: ' + ', '.join(rendered_uncovered))
            # Asset B is customer-facing advertising. Block obvious owner-sales leakage in the source copy.
            b_preview = str((by_path.get('output/asset_b_media_concept.md') or {}).get('preview') or '').lower()
            forbidden_b = [x for x in ('price marketing package','modeled revenue','roi analysis','30-day plan','owner growth proposal') if x in b_preview]
            self._check(checks, 'price_marketing_asset_b_customer_facing', not forbidden_b,
                        'Asset B contains no owner-sales/ROI/package language' if not forbidden_b else 'Asset B leaked owner-sales language: ' + ', '.join(forbidden_b))

        if (mission.get('workflow_pack') or {}).get('pack_id') == 'price_marketing_online_outreach':
            required = ['output/online_outreach_queue.json', 'output/online_outreach_review.md', 'output/media_manifest.json']
            missing = [rel for rel in required if rel not in by_path]
            self._check(
                checks, 'price_online_required_outputs', not missing,
                'online outreach queue, review file, and media manifest exist' if not missing else
                'missing online outreach output(s): ' + ', '.join(missing),
            )
            uncovered = [rel for rel in required if rel not in inspected]
            self._check(
                checks, 'price_online_watchdog_core_coverage', not uncovered,
                'WATCHDOG inspected the online outreach queue, review file, and media manifest' if not uncovered else
                'WATCHDOG did not inspect: ' + ', '.join(uncovered),
            )
            queue_ok = False
            queue_detail = 'output/online_outreach_queue.json is missing or invalid'
            asset_paths = []
            try:
                import json as _json
                import re as _re
                queue_path = self.workspace.root(mission_id) / 'output' / 'online_outreach_queue.json'
                parsed = _json.loads(queue_path.read_text(encoding='utf-8')) if queue_path.is_file() else None
                rows = parsed.get('prospects') if isinstance(parsed, dict) and isinstance(parsed.get('prospects'), list) else parsed
                from pathlib import Path as _Path
                configured = _Path(__file__).resolve().parents[1] / 'config' / 'price_marketing_online_outreach.json'
                outreach_policy = _json.loads(configured.read_text(encoding='utf-8'))
                expected_site = str((outreach_policy.get('sender') or {}).get('website') or '').strip()
                if not isinstance(rows, list):
                    raise ValueError('queue must be a list or an object with prospects[]')
                errors = []
                seen = set()
                for idx, row in enumerate(rows):
                    if not isinstance(row, dict):
                        errors.append(f'row {idx+1} is not an object')
                        continue
                    name = str(row.get('business_name') or '').strip()
                    recipient = str(row.get('to') or row.get('recipient') or row.get('contact_path') or '').strip()
                    source_url = str(row.get('source_url') or '').strip()
                    subject = str(row.get('subject') or '').strip()
                    body = str(row.get('body') or '')
                    a = str(row.get('asset_a_path') or '').strip()
                    b = str(row.get('asset_b_path') or '').strip()
                    c = str(row.get('asset_c_internal_path') or '').strip()
                    attachments = row.get('attachment_paths') or []
                    if not name: errors.append(f'row {idx+1} missing business_name')
                    if not recipient: errors.append(f'{name or idx+1}: missing public recipient/contact path')
                    if '@' in recipient and not _re.fullmatch(r'[^@\s]+@[^@\s]+\.[^@\s]+', recipient):
                        errors.append(f'{name or idx+1}: invalid email syntax')
                    if not source_url.startswith(('http://','https://')):
                        errors.append(f'{name or idx+1}: missing source_url proving contact path')
                    if not subject: errors.append(f'{name or idx+1}: missing subject')
                    if not expected_site or expected_site not in body:
                        errors.append(f'{name or idx+1}: current configured Price Marketing website missing from email body')
                    if len(body.split()) > 135:
                        errors.append(f'{name or idx+1}: email exceeds 135 words')
                    if not all(x.lower().endswith('.pdf') for x in (a,b,c) if x):
                        errors.append(f'{name or idx+1}: A/B/C must be PDFs')
                    if not a or not b or not c:
                        errors.append(f'{name or idx+1}: missing one of Asset A/B/C paths')
                    if not isinstance(attachments, list) or set(map(str, attachments)) != {a,b}:
                        errors.append(f'{name or idx+1}: cold email attachments must be exactly Asset A + Asset B')
                    if c and c in set(map(str, attachments)):
                        errors.append(f'{name or idx+1}: internal Asset C may not be attached')
                    for rel in (a,b,c):
                        if rel:
                            asset_paths.append(rel)
                            item = by_path.get(rel)
                            if not item or int(item.get('size',0) or 0) < 500:
                                errors.append(f'{name or idx+1}: missing/empty {rel}')
                    fingerprint = str(row.get('prospect_id') or row.get('fingerprint') or '').strip()
                    if fingerprint and fingerprint in seen:
                        errors.append(f'{name or idx+1}: duplicate prospect identifier')
                    if fingerprint: seen.add(fingerprint)
                queue_ok = not errors
                queue_detail = (
                    f'validated {len(rows)} online outreach prospect row(s), each with A/B/C and A+B-only attachments'
                    if queue_ok else '; '.join(errors[:12])
                )
            except Exception as exc:
                queue_detail = f'queue validation failed: {exc}'
            self._check(checks, 'price_online_queue_contract', queue_ok, queue_detail)

            manifest_errors = []
            try:
                import json as _json
                from .price_media import validate_media_manifest as _validate_manifest
                root = self.workspace.root(mission_id)
                manifest_path = root / 'output' / 'media_manifest.json'
                queue_path = root / 'output' / 'online_outreach_queue.json'
                manifest_data = _json.loads(manifest_path.read_text(encoding='utf-8'))
                queue_data = _json.loads(queue_path.read_text(encoding='utf-8'))
                queue_rows = (
                    queue_data.get('prospects') if isinstance(queue_data, dict) and
                    isinstance(queue_data.get('prospects'), list) else queue_data
                )
                if not isinstance(queue_rows, list):
                    raise ValueError('online outreach queue is not a list')
                expected_ids = [
                    str((row or {}).get('prospect_id') or (row or {}).get('fingerprint') or '').strip()
                    for row in queue_rows if isinstance(row, dict)
                ]
                manifest_errors = _validate_manifest(manifest_data, expected_ids)
            except Exception as exc:
                manifest_errors = [f'cannot verify media manifest: {exc}']
            self._check(
                checks, 'price_online_media_provenance_contract', not manifest_errors,
                'media manifest has consistent identity, source and rights declarations'
                if not manifest_errors else '; '.join(manifest_errors[:10]),
            )

            unique_assets = sorted(set(asset_paths))
            asset_coverage = [rel for rel in unique_assets if rel not in inspected]
            self._check(
                checks, 'price_online_asset_watchdog_coverage', not asset_coverage,
                f'WATCHDOG inspected all {len(unique_assets)} referenced A/B/C PDFs' if not asset_coverage else
                'WATCHDOG did not inspect referenced asset(s): ' + ', '.join(asset_coverage[:12]),
            )

        if (mission.get('workflow_pack') or {}).get('pack_id') == 'passive_income_factory':
            required = [
                'output/product_1.md', 'output/product_1_quick_start.md', 'output/product_1_sales_page.md',
                'output/product_2.md', 'output/product_2_quick_start.md', 'output/product_2_sales_page.md',
                'output/lead_magnet.md', 'output/content_cluster.md',
                'output/fulfillment_plan.md', 'output/storefront_bundle.md',
            ]
            missing = [rel for rel in required if rel not in by_path]
            self._check(
                checks, 'passive_income_factory_required_outputs', not missing,
                'all ten passive-income factory outputs exist' if not missing else
                'missing passive-income factory output(s): ' + ', '.join(missing),
            )
            missing_prov = [
                rel for rel in required
                if rel in by_path and 'PROVENANCE:' not in str(by_path[rel].get('preview') or '')
            ]
            self._check(
                checks, 'passive_income_factory_provenance', not missing_prov,
                'all passive-income factory outputs contain provenance' if not missing_prov else
                'missing provenance in: ' + ', '.join(missing_prov),
            )
            uncovered = [rel for rel in required if rel not in inspected]
            self._check(
                checks, 'passive_income_factory_watchdog_coverage', not uncovered,
                'WATCHDOG named all ten passive-income outputs' if not uncovered else
                'WATCHDOG did not name required passive-income output(s): ' + ', '.join(uncovered),
                severity='warning',
            )
            p1 = by_path.get('output/product_1.md') or {}
            p2 = by_path.get('output/product_2.md') or {}
            distinct = bool(p1 and p2 and p1.get('sha256') and p2.get('sha256') and p1.get('sha256') != p2.get('sha256'))
            self._check(
                checks, 'passive_income_factory_distinct_products', distinct,
                'Product 1 and Product 2 are physically distinct files' if distinct else
                'Product 1 and Product 2 are missing or byte-identical',
            )
            substantive = []
            minimums = {
                'output/product_1.md': 2200,
                'output/product_1_quick_start.md': 900,
                'output/product_1_sales_page.md': 1000,
                'output/product_2.md': 2600,
                'output/product_2_quick_start.md': 900,
                'output/product_2_sales_page.md': 1000,
                'output/lead_magnet.md': 1800,
                'output/content_cluster.md': 2400,
                'output/storefront_bundle.md': 1800,
                'output/fulfillment_plan.md': 1600,
            }
            for rel, minimum in minimums.items():
                item = by_path.get(rel) or {}
                if int(item.get('size', 0) or 0) < minimum:
                    substantive.append(f'{rel} under {minimum} bytes')
            self._check(
                checks, 'passive_income_factory_substantive_outputs', not substantive,
                'core passive-income outputs are substantive' if not substantive else '; '.join(substantive),
            )

            unsupported_claims = []
            risky_claim_patterns = [
                re.compile(r'\b(?:users?|customers?|freelancers?)\s+(?:using\s+[^\n]{0,80}\s+)?report\b', re.I),
                re.compile(r'\btop\s+\d{1,3}\s*%\b', re.I),
                re.compile(r'\b\d{1,3}\s*%\b', re.I),
                re.compile(r'\b\d+\s*[- ]page\b', re.I),
            ]
            passive_copy_files = (
                'output/product_1.md', 'output/product_1_quick_start.md', 'output/product_1_sales_page.md',
                'output/product_2.md', 'output/product_2_quick_start.md', 'output/product_2_sales_page.md',
                'output/lead_magnet.md', 'output/content_cluster.md', 'output/fulfillment_plan.md',
                'output/storefront_bundle.md',
            )
            for rel in passive_copy_files:
                preview = str((by_path.get(rel) or {}).get('preview') or '')
                if any(p.search(preview) for p in risky_claim_patterns):
                    unsupported_claims.append(rel)
            self._check(
                checks, 'passive_income_factory_no_unverified_performance_claims', not unsupported_claims,
                'passive-income copy contains no unsupported quantified outcome/page-count claims'
                if not unsupported_claims else
                'remove unsupported quantified outcome/page-count claims from: ' + ', '.join(sorted(set(unsupported_claims))),
            )

            unsupported_promises = []
            promise_patterns = [
                re.compile(r'\b24\s*/\s*7\b', re.I),
                re.compile(r'\bmoney[- ]back guarantee\b', re.I),
                re.compile(r'\bsatisfaction guarantee\b', re.I),
                re.compile(r'\bno hidden fees\b', re.I),
                re.compile(r'\bpre[- ]configured\s+stripe\b', re.I),
                re.compile(r'\bbacked by\b', re.I),
            ]
            for rel in passive_copy_files:
                preview = str((by_path.get(rel) or {}).get('preview') or '')
                if any(p.search(preview) for p in promise_patterns):
                    unsupported_promises.append(rel)
            self._check(
                checks, 'passive_income_factory_no_unsupported_commercial_promises', not unsupported_promises,
                'passive-income copy contains no unsupported support/refund/configuration/evidence promises'
                if not unsupported_promises else
                'remove unsupported commercial/evidence promises from: ' + ', '.join(sorted(set(unsupported_promises))),
            )

            strategy_preview = str((by_path.get('plans/passive_catalog_strategy.md') or {}).get('preview') or '')
            generic_preview = strategy_preview + '\n' + '\n'.join(
                str((by_path.get(rel) or {}).get('preview') or '') for rel in passive_copy_files
            )
            generic_patterns = [
                re.compile(r'\bAI[- ]powered productivity enthusiasts\b', re.I),
                re.compile(r'\bproductivity enthusiasts\b', re.I),
                re.compile(r'\bgeneric AI productivity\b', re.I),
            ]
            generic_hit = any(p.search(generic_preview) for p in generic_patterns)
            self._check(
                checks, 'passive_income_factory_narrow_buyer', not generic_hit,
                'passive catalog uses a specific buyer niche rather than a broad AI-productivity hobbyist audience'
                if not generic_hit else
                'replace the broad AI-productivity/productivity-enthusiast audience with a specific source-backed buyer niche',
            )

            route_preview = '\n'.join(
                str((by_path.get(rel) or {}).get('preview') or '')
                for rel in ('output/storefront_bundle.md', 'output/fulfillment_plan.md')
            )
            marketplace_first = bool(re.search(r'\b(?:gumroad|payhip|lemon\s*squeezy|ko-?fi)\b', route_preview, re.I))
            stripe_present = bool(re.search(r'\bstripe\b', route_preview, re.I))
            self._check(
                checks, 'passive_income_factory_owned_stripe_route', stripe_present and not marketplace_first,
                'storefront/fulfillment plan is owned/direct and Stripe-first'
                if stripe_present and not marketplace_first else
                'use the owned/direct storefront + Stripe-first route; third-party marketplaces belong only in later fallback comparison',
            )

            binary_required = [
                'output/product_1.pdf', 'output/product_1_quick_start.pdf',
                'output/product_2.pdf', 'output/product_2_quick_start.pdf',
                'output/lead_magnet.pdf',
                'output/PRODUCT_1_DOWNLOAD.zip', 'output/PRODUCT_2_DOWNLOAD.zip',
                'output/LEAD_MAGNET_DOWNLOAD.zip', 'output/PASSIVE_SELLER_LAUNCH.zip',
            ]
            binary_missing = [rel for rel in binary_required if rel not in by_path]
            self._check(
                checks, 'passive_income_factory_customer_packages', not binary_missing,
                'customer and seller packages exist' if not binary_missing else
                'missing rendered/package file(s): ' + ', '.join(binary_missing),
            )
            pdf_errors = []
            try:
                import fitz as _fitz
                root = self.workspace.root(mission_id)
                for rel in binary_required[:5]:
                    p = root / rel
                    if not p.is_file():
                        continue
                    with _fitz.open(p) as doc:
                        if len(doc) < 1:
                            pdf_errors.append(f'{rel} has no pages')
                        else:
                            pix = doc[0].get_pixmap(matrix=_fitz.Matrix(0.3, 0.3))
                            if pix.width <= 0 or pix.height <= 0:
                                pdf_errors.append(f'{rel} did not render')
            except Exception as exc:
                pdf_errors.append(str(exc))
            self._check(
                checks, 'passive_income_factory_pdf_render', not pdf_errors,
                'all customer PDFs open and render' if not pdf_errors else '; '.join(pdf_errors),
            )
            zip_errors = []
            try:
                import zipfile as _zipfile
                root = self.workspace.root(mission_id)
                expected = {
                    'output/PRODUCT_1_DOWNLOAD.zip': {'product_1.pdf', 'quick_start.pdf'},
                    'output/PRODUCT_2_DOWNLOAD.zip': {'product_2.pdf', 'quick_start.pdf'},
                    'output/LEAD_MAGNET_DOWNLOAD.zip': {'lead_magnet.pdf'},
                    'output/PASSIVE_SELLER_LAUNCH.zip': {
                        'downloads/PRODUCT_1_DOWNLOAD.zip',
                        'downloads/PRODUCT_2_DOWNLOAD.zip',
                        'downloads/LEAD_MAGNET_DOWNLOAD.zip',
                        'seller/product_1_sales_page.md',
                        'seller/product_2_sales_page.md',
                        'seller/storefront_bundle.md',
                        'seller/content_cluster.md',
                        'seller/fulfillment_plan.md',
                        'seller/passive_catalog_strategy.md',
                    },
                }
                for rel, names in expected.items():
                    p = root / rel
                    if not p.is_file():
                        continue
                    with _zipfile.ZipFile(p) as zf:
                        actual = set(zf.namelist())
                        if actual != names:
                            zip_errors.append(f'{rel} members mismatch: {sorted(actual ^ names)}')
                        corrupt = zf.testzip()
                        if corrupt:
                            zip_errors.append(f'{rel} CRC failure: {corrupt}')
            except Exception as exc:
                zip_errors.append(str(exc))
            self._check(
                checks, 'passive_income_factory_zip_structure', not zip_errors,
                'customer/seller ZIP structures verified' if not zip_errors else '; '.join(zip_errors),
            )

        if (mission.get('workflow_pack') or {}).get('pack_id') == 'passive_distribution_prep':
            required = [
                'output/distribution_channel_matrix.md',
                'output/primary_storefront_launch.md',
                'output/product_1_listing.md',
                'output/product_2_listing.md',
                'output/bundle_listing.md',
                'output/lead_magnet_capture.md',
                'output/payment_fulfillment_map.md',
                'output/publish_checklist.md',
            ]
            missing = [rel for rel in required if rel not in by_path]
            self._check(
                checks, 'passive_distribution_required_outputs', not missing,
                'all eight passive distribution outputs exist' if not missing else
                'missing passive distribution output(s): ' + ', '.join(missing),
            )
            missing_prov = [
                rel for rel in required
                if rel in by_path and 'PROVENANCE:' not in str(by_path[rel].get('preview') or '')
            ]
            self._check(
                checks, 'passive_distribution_provenance', not missing_prov,
                'all passive distribution outputs contain provenance' if not missing_prov else
                'missing provenance in: ' + ', '.join(missing_prov),
            )
            coverage_required = ['plans/distribution_strategy.md'] + required
            uncovered = [rel for rel in coverage_required if rel not in inspected]
            self._check(
                checks, 'passive_distribution_watchdog_coverage', not uncovered,
                'WATCHDOG named strategy plus all eight distribution outputs' if not uncovered else
                'WATCHDOG did not name required distribution path(s): ' + ', '.join(uncovered),
            )
            collapsed = 'output/deliverable.md' in by_path and not any(rel in by_path for rel in required)
            self._check(
                checks, 'passive_distribution_not_generic_deliverable', not collapsed,
                'distribution prep was not collapsed to generic deliverable.md' if not collapsed else
                'distribution prep was collapsed to output/deliverable.md',
            )
            substantive = []
            minimums = {
                'output/distribution_channel_matrix.md': 700,
                'output/primary_storefront_launch.md': 800,
                'output/payment_fulfillment_map.md': 700,
                'output/publish_checklist.md': 700,
            }
            for rel, minimum in minimums.items():
                if int((by_path.get(rel) or {}).get('size', 0) or 0) < minimum:
                    substantive.append(f'{rel} under {minimum} bytes')
            self._check(
                checks, 'passive_distribution_substantive', not substantive,
                'core distribution outputs are substantive' if not substantive else '; '.join(substantive),
            )
            payment_text = str((by_path.get('output/payment_fulfillment_map.md') or {}).get('preview') or '').lower()
            payment_terms = ('checkout', 'payment', 'settlement', 'payout', 'bank', 'delivery')
            missing_terms = [term for term in payment_terms if term not in payment_text]
            self._check(
                checks, 'passive_distribution_payment_truth_chain', not missing_terms,
                'payment/settlement/payout/bank/delivery truth chain is explicit' if not missing_terms else
                'payment fulfillment map is missing truth-chain term(s): ' + ', '.join(missing_terms),
            )
            strategy_text = str((by_path.get('plans/distribution_strategy.md') or {}).get('preview') or '')
            launch_text = str((by_path.get('output/primary_storefront_launch.md') or {}).get('preview') or '')
            import re as _re
            _marker = _re.compile(r'(?im)^\s*PRIMARY_PROVIDER\s*:\s*(direct_stripe_wix|gumroad|payhip|lemon_squeezy|ko_fi|other)\s*$')
            _sm = _marker.search(strategy_text)
            _lm = _marker.search(launch_text)
            _provider_ok = bool(_sm and _lm and _sm.group(1) == _lm.group(1))
            self._check(
                checks, 'passive_distribution_provider_marker', _provider_ok,
                'strategy and primary launch carry the same normalized PRIMARY_PROVIDER marker'
                if _provider_ok else
                'strategy and primary launch must carry the same normalized PRIMARY_PROVIDER marker',
            )
            checklist_text = str((by_path.get('output/publish_checklist.md') or {}).get('preview') or '')
            self._check(
                checks, 'passive_distribution_human_gate', 'HUMAN ACTION REQUIRED' in checklist_text,
                'publish checklist explicitly marks operator-only external gates'
                if 'HUMAN ACTION REQUIRED' in checklist_text else
                'publish checklist must explicitly mark HUMAN ACTION REQUIRED external gates',
            )

        if (mission.get('workflow_pack') or {}).get('pack_id') == 'digital_product_pilot':
            from .digital_product import validate, DESIGNS
            required = [f'output/{n}{ext}' for n in DESIGNS for ext in ('.svg', '.pdf')]
            required += ['output/' + n for n in ('product_brief.md', 'listing_draft.md',
                         'buyer_instructions.md', 'license.md', 'editability_check.md',
                         'listing_preview.png', 'BUYER_DOWNLOAD.zip')]
            missing = [p for p in required if p not in by_path]
            self._check(checks, 'digital_product_files', not missing,
                        'required digital-product files present' if not missing else 'missing: ' + ', '.join(missing))

            # Semantic WATCHDOG reviews readable product/listing/license/instruction copy. The host
            # separately validates every binary asset below, so we do not force the model to falsely
            # claim it visually inspected PDF/PNG/ZIP bytes.
            semantic_required = [
                'output/product_brief.md', 'output/listing_draft.md',
                'output/buyer_instructions.md', 'output/license.md',
                'output/editability_check.md',
            ]
            semantic_uncovered = [p for p in semantic_required if p not in inspected]
            self._check(checks, 'digital_product_coverage', not semantic_uncovered,
                        'WATCHDOG named all required readable digital-product documents'
                        if not semantic_uncovered else
                        'WATCHDOG did not name required readable documents: ' + ', '.join(semantic_uncovered))

            root = self.workspace.root(mission_id)
            svg_errors = []
            try:
                import xml.etree.ElementTree as _ET
                for name in DESIGNS:
                    p = root / 'output' / f'{name}.svg'
                    if not p.is_file():
                        svg_errors.append(f'{name}.svg missing')
                        continue
                    doc = _ET.fromstring(p.read_bytes())
                    if doc.tag != '{http://www.w3.org/2000/svg}svg':
                        svg_errors.append(f'{name}.svg invalid root')
            except Exception as exc:
                svg_errors.append(str(exc))
            self._check(checks, 'digital_product_svg_parse', not svg_errors,
                        'all editable SVG files parse as SVG XML' if not svg_errors else '; '.join(svg_errors))

            pdf_errors = []
            try:
                import fitz as _fitz
                for name in DESIGNS:
                    p = root / 'output' / f'{name}.pdf'
                    if not p.is_file():
                        pdf_errors.append(f'{name}.pdf missing')
                        continue
                    with _fitz.open(p) as doc:
                        if len(doc) != 1:
                            pdf_errors.append(f'{name}.pdf expected 1 page, found {len(doc)}')
                        else:
                            # Render one pixmap so a valid signature with broken page content cannot pass.
                            pix = doc[0].get_pixmap(matrix=_fitz.Matrix(0.4, 0.4))
                            if pix.width <= 0 or pix.height <= 0:
                                pdf_errors.append(f'{name}.pdf render failed')
            except Exception as exc:
                pdf_errors.append(str(exc))
            self._check(checks, 'digital_product_pdf_render', not pdf_errors,
                        'all PDF samples open and render' if not pdf_errors else '; '.join(pdf_errors))

            preview_ok = False
            preview_detail = 'listing preview missing or unreadable'
            try:
                from PIL import Image as _Image
                p = root / 'output' / 'listing_preview.png'
                with _Image.open(p) as im:
                    im.verify()
                with _Image.open(p) as im:
                    preview_ok = im.width >= 300 and im.height >= 200
                    preview_detail = f'listing preview verified at {im.width}x{im.height}'
            except Exception as exc:
                preview_detail = f'listing preview invalid: {exc}'
            self._check(checks, 'digital_product_listing_preview', preview_ok, preview_detail)

            archive = root / 'output/BUYER_DOWNLOAD.zip'
            zip_report = validate(archive)
            self._check(checks, 'digital_product_buyer_zip', zip_report['structural_check_passed'],
                        'buyer ZIP structure passed; human usability review still required' if zip_report['structural_check_passed'] else '; '.join(zip_report['errors']))
            content_matches = False
            if zip_report['structural_check_passed'] and not missing:
                import zipfile
                with zipfile.ZipFile(archive) as buyer:
                    pairs = [(f'editable_sources/{n}.svg', f'output/{n}.svg') for n in DESIGNS]
                    pairs += [(f'pdf_samples/{n}.pdf', f'output/{n}.pdf') for n in DESIGNS]
                    pairs += [('buyer_instructions.txt', 'output/buyer_instructions.md'), ('license.txt', 'output/license.md')]
                    content_matches = all(buyer.read(a) == (root / b).read_bytes() for a, b in pairs)
            self._check(checks, 'digital_product_zip_matches_reviewed_files', content_matches,
                        'buyer archive matches reviewed source files' if content_matches else 'buyer archive missing or differs from reviewed source files')

        # Detect drift from the last host-recorded agent write. A human edit is not assumed malicious, but it is
        # surfaced because chain-of-custody is no longer complete. This is warning-only by design.
        last_write = {}
        for action in mission.get('tool_audit', []) or []:
            if action.get('path') and action.get('sha256'):
                last_write[str(action['path'])] = str(action['sha256'])
        drift = []
        for rel, expected in last_write.items():
            item = by_path.get(rel)
            if item and item.get('sha256') != expected:
                drift.append(rel)
        self._check(checks, 'tracked_write_hashes', not drift, 'agent-written file hashes match the tool ledger' if not drift else 'untracked mutation detected: ' + ', '.join(drift[:8]), severity='warning')
        placeholder_hits = []
        for item in output:
            preview = str(item.get('preview') or '')
            for pat in PLACEHOLDER_PATTERNS:
                if pat.search(preview):
                    placeholder_hits.append({'path': item['path'], 'pattern': pat.pattern})
                    break
        self._check(
            checks, 'unfinished_markers', not placeholder_hits,
            'no obvious TODO/TKTK/FIXME/INSERT/lorem markers detected' if not placeholder_hits else 'possible unfinished marker(s): ' + ', '.join(x['path'] for x in placeholder_hits[:8]),
            severity='warning',
        )

        evidence_sources = (mission.get('evidence_ledger') or {}).get('sources', []) or []
        web_sources = [x for x in evidence_sources if x.get('type') == 'web_research']
        accepted_web_verifications = {
            'starnet_web_tool_backed_attestation',
            'ultron_host_web_tool_backed_attestation',
            'ultron_host_web_tool_backed_observation',
        }
        def _qa_canonical_url(value):
            raw = str(value or '').strip()
            if not raw:
                return ''
            try:
                parsed = urlparse(raw)
                return parsed._replace(fragment='').geturl()
            except Exception:
                return raw.split('#', 1)[0]
        host_fetch_urls = {
            _qa_canonical_url(x.get('url'))
            for x in (mission.get('host_tool_audit') or [])
            if isinstance(x, dict)
            and x.get('ok')
            and str(x.get('tool') or '').lower() == 'web.fetch'
            and str(x.get('url') or '').strip()
        }
        weak_web = [
            x for x in web_sources
            if (
                x.get('verification') not in accepted_web_verifications
                and _qa_canonical_url(x.get('url')) not in host_fetch_urls
            )
        ]
        self._check(
            checks, 'research_evidence_backing', not weak_web,
            'all recorded web-research sources are backed by observed provider or ULTRON host web-tool activity'
            if web_sources and not weak_web
            else ('no external web-research sources were recorded' if not web_sources else f'{len(weak_web)} web source(s) lack observable provider/host web-tool backing'),
            severity='warning',
        )

        hard_failures = [x for x in checks if x['severity'] == 'hard' and not x['ok']]
        watchdog_decision = str(watchdog.get('decision') or 'REVISE').upper()
        reasons = [str(x) for x in (watchdog.get('reasons') or []) if str(x).strip()]
        instructions = str(watchdog.get('instructions') or '').strip()
        direct_application_host_safe = bool(
            mission.get('workflow_id') == 'direct_employer_application'
            and not hard_failures
            and truth_boundary_ok
            and host_normalization_ok
            and human_inputs_ok
        )
        empty_watchdog_revise = bool(
            watchdog_decision == 'REVISE'
            and not reasons
            and not instructions
        )
        buyer_scout_empty_revise_override = bool(
            mission.get('workflow_id') == 'active_cash_buyer_scout'
            and buyer_scout_honest_empty
            and not hard_failures
            and watchdog_decision == 'REVISE'
        )
        host_empty_revise_override = bool(
            (direct_application_host_safe and empty_watchdog_revise)
            or buyer_scout_empty_revise_override
        )
        final_decision = 'PASS' if (
            not hard_failures
            and (
                watchdog_decision == 'PASS'
                or host_empty_revise_override
            )
        ) else 'REVISE'
        if direct_application_host_safe and empty_watchdog_revise:
            reasons.append(
                'HOST GATE: normalized empty WATCHDOG REVISE to PASS because all direct-application hard checks and truth-boundary checks passed.'
            )
        if buyer_scout_empty_revise_override:
            reasons.append(
                'HOST GATE: normalized stale buyer-scout WATCHDOG REVISE to PASS because the latest physical shortlist is empty and the latest physical verification file contains no still-verified/open opportunity.'
            )
        if hard_failures:
            reasons.extend('HOST GATE: ' + x['detail'] for x in hard_failures)
        if hard_failures:
            host_instruction = 'Fix host-verifiable QA failures before requesting PASS: ' + '; '.join(x['detail'] for x in hard_failures)
            instructions = (instructions + ' ' + host_instruction).strip()

        lineage = {
            'version': 1,
            'mission_id': mission_id,
            'workflow_id': mission.get('workflow_id'),
            'inputs': [
                {
                    'path': x.get('path'), 'size': x.get('size'), 'sha256': x.get('sha256'),
                    'integrity': next((c for c in input_checks if c.get('path') == x.get('path')), None),
                }
                for x in mission.get('input_files', [])
            ],
            'ingestion': mission.get('ingestion', []),
            'outputs': [
                {'path': x.get('path'), 'size': x.get('size'), 'sha256': x.get('sha256'), 'mime': x.get('mime')}
                for x in output
            ],
            'last_agent_writes': [
                {
                    'path': a.get('path'), 'sha256': a.get('sha256'), 'previous_sha256': a.get('previous_sha256'),
                    'agent_id': a.get('agent_id'), 'stage_id': a.get('stage_id'), 'ts': a.get('ts'),
                }
                for a in mission.get('tool_audit', []) if a.get('path')
            ],
            'watchdog_inspected_paths': sorted(inspected),
            'evidence_sources': evidence_sources,
        }
        report = {
            'version': 1,
            'mission_id': mission_id,
            'watchdog_decision': watchdog_decision,
            'decision': final_decision,
            'checks': checks,
            'hard_failures': [x['id'] for x in hard_failures],
            'warnings': [x['id'] for x in checks if x['severity'] == 'warning' and not x['ok']],
            'host_empty_revise_override': host_empty_revise_override,
            'reasons': reasons,
            'instructions': instructions,
        }
        self.workspace.runtime_write_json(mission_id, 'meta/lineage.json', lineage)
        self.workspace.runtime_write_json(mission_id, 'meta/quality_report.json', report)
        return report
