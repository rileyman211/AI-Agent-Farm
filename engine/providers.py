from __future__ import annotations

import hashlib
import json
import os
import re
import socket
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Dict
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import HTTPRedirectHandler, Request, build_opener, urlopen

from .provider_context import admit_ollama_prompt
from .ollama_structured import output_format


class _RefuseRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


@dataclass
class ProviderResult:
    text: str
    input_tokens: int = 0
    output_tokens: int = 0
    metadata: Dict[str, Any] = field(default_factory=dict)


class ProviderResultRejected(RuntimeError):
    """Observed provider usage whose content must not be applied."""

    def __init__(self, message, observed_result):
        super().__init__(message)
        self.observed_result = observed_result


class BaseProvider:
    name = 'base'
    model = 'UNKNOWN'

    def generate(self, prompt: str, *, context=None) -> ProviderResult:
        raise NotImplementedError

    def status(self) -> Dict[str, Any]:
        return {'ok': True, 'provider': self.name, 'model': self.model}

    def reconcile_run(self, request):
        raise RuntimeError('provider does not support read-only run reconciliation')


class SimulationProvider(BaseProvider):
    name = 'simulation'
    model = 'SIMULATION'

    def generate(self, prompt: str, *, context=None) -> ProviderResult:
        context = context or {}
        agent = context.get('agent', 'AGENT')
        brief = str(context.get('brief', '')).strip()
        revision = int(context.get('revision', 0))
        qa_feedback = str(context.get('qa_feedback', '')).strip()
        workspace = str(context.get('workspace_snapshot', ''))
        input_names = context.get('input_names', []) or []
        ingestion = context.get('ingestion', []) or []
        rich = [r for r in ingestion if r.get('sidecar_path')]
        workflow_id = str(context.get('workflow_id') or '')
        event_sink = context.get('event_sink')
        if callable(event_sink):
            event_sink({'event': 'run.started', 'run_id': 'simulation', 'provider': self.name})

        if workflow_id == 'price_marketing_revenue':
            payload = self._price_marketing_payload(agent, brief, revision, qa_feedback, workspace, input_names, context)
        elif agent == 'ORACLE':
            content = (
                '# ORACLE Intake Packet\n\n'
                f'Objective: {brief}\n\n'
                f'Local input files: {", ".join(input_names) if input_names else "none"}\n\n'
                f'Semantically extracted rich inputs: {len(rich)}\n\n'
                '## Ground rules\n'
                '- Only the local workspace is treated as evidence in simulation mode.\n'
                '- Rich-file extraction sidecars under input/_extracted/ are evidence derived locally from originals.\n'
                '- Unknowns remain explicitly unknown.\n'
                '- No browsing or account access is claimed.\n'
            )
            payload = {
                'summary': 'Parsed the mission and staged a truthful local intake packet.',
                'writes': [{'path': 'intelligence/intake.md', 'content': content}],
                'research_sources': [],
                'memory_candidates': [
                    {'kind': 'operating-lesson', 'text': 'Treat locally staged source files and their hashes as primary evidence before using outside research.', 'tags': ['evidence', 'local-inputs'], 'confidence': 0.9}
                ],
            }
        elif agent == 'VECTOR':
            content = (
                '# VECTOR Production Plan\n\n'
                '## Objective\n'
                f'{brief}\n\n'
                '## Execution contract\n'
                '1. Preserve the mission objective and local source material.\n'
                '2. Produce one concrete deliverable in `output/deliverable.md`.\n'
                '3. Include a `PROVENANCE:` line before shipping.\n'
                '4. WATCHDOG must verify the physical output file before OUTBOX.\n\n'
                '## Acceptance criteria\n'
                '- output/deliverable.md exists\n'
                '- output references the actual local inputs when present\n'
                '- explicit provenance statement exists\n'
            )
            payload = {
                'summary': 'Converted intake into a file-level production plan and acceptance criteria.',
                'writes': [{'path': 'plans/production_plan.md', 'content': content}],
                'memory_candidates': [
                    {'kind': 'planning-pattern', 'text': 'Use explicit physical-file acceptance criteria so production and QA can be evaluated against the same contract.', 'tags': ['planning', 'qa'], 'confidence': 0.86}
                ],
            }
        elif agent == 'FORGE':
            # V0.8 proof path: an elevated/full-power simulated FORGE requests one real host shell probe.
            # The host must execute/deny it; the provider cannot claim success until results are fed back.
            if str(context.get('power_tier') or 'NORMAL') != 'NORMAL' and int(context.get('host_tool_round') or 0) == 0:
                payload = {
                    'summary': 'Requesting one host execution probe before final production.',
                    'writes': [],
                    'host_actions': [{'tool': 'shell.exec', 'command': 'python -c "print(\'ULTRON_POWER_PROBE_OK\')"', 'cwd': 'workspace:'}],
                }
                if callable(event_sink): event_sink({'event': 'run.completed', 'run_id': 'simulation', 'provider': self.name})
                return ProviderResult(text=json.dumps(payload, indent=2), metadata={'provider': self.name, 'model': self.model, 'transport': 'simulation'})
            source_note = f"Inputs observed: {', '.join(input_names)}" if input_names else 'No attached input files were supplied.'
            if revision == 0:
                content = (
                    '# FORGE Deliverable\n\n'
                    f'{brief}\n\n'
                    f'{source_note}\n\n'
                    'This is the first local workspace draft. It intentionally omits the required provenance line so the physical-file QA loop can be exercised.\n'
                )
            else:
                content = (
                    '# FORGE Deliverable\n\n'
                    f'{brief}\n\n'
                    f'{source_note}\n\n'
                    f'QA corrections applied: {qa_feedback or "required verification corrections"}\n\n'
                    'PROVENANCE: Generated locally by the ULTRON Replica runtime from the mission brief and files physically present in this mission workspace. Simulation mode performed no browsing, publishing, or external account actions.\n'
                )
            payload = {
                'summary': 'Built the canonical deliverable file in the mission workspace.',
                'writes': [{'path': 'output/deliverable.md', 'content': content}],
                'memory_candidates': [
                    {'kind': 'production-pattern', 'text': 'A deliverable should include explicit provenance when the workflow requires evidence-backed shipping.', 'tags': ['production', 'provenance'], 'confidence': 0.82}
                ],
            }
        elif agent == 'WATCHDOG':
            marker = '--- output/deliverable.md'
            has_output = marker in workspace
            output_block = ''
            if has_output:
                output_block = workspace.split(marker, 1)[1]
                if '\n\n--- ' in output_block:
                    output_block = output_block.split('\n\n--- ', 1)[0]
            has_provenance = 'PROVENANCE:' in output_block
            decision = 'PASS' if has_output and has_provenance else 'REVISE'
            reasons = []
            if not has_output:
                reasons.append('Canonical physical file output/deliverable.md is missing.')
            if not has_provenance:
                reasons.append('Physical deliverable is missing the required PROVENANCE line.')
            inspected_paths = ['output/deliverable.md', 'plans/production_plan.md']
            if 'HOST REQUIRED SOURCE REVIEW:' in workspace:
                # Simulation exercises the same host coverage contract without
                # asserting real model comprehension or claiming truncated text.
                inspected_paths = sorted(set(inspected_paths + re.findall(
                    r'^--- ((?:input|intelligence|plans|output)/[^\n]+?) \([^\n]*; complete text\) ---$',
                    workspace, re.M)))
            payload = {
                'decision': decision,
                'reasons': reasons or ['Physical deliverable exists and contains explicit provenance.'],
                'instructions': 'Add an explicit PROVENANCE line to output/deliverable.md and preserve the mission objective.' if decision == 'REVISE' else 'Request Commander approval before SHIPPING.',
                'inspected_paths': inspected_paths,
                'writes': [{
                    'path': 'qa/latest_report.md',
                    'content': '# WATCHDOG QA Report\n\nDecision: ' + decision + '\n\n' + '\n'.join(f'- {r}' for r in (reasons or ['Physical deliverable verified.'])) + '\n',
                }],
                'memory_candidates': [
                    {'kind': 'qa-pattern', 'text': 'A QA PASS must name the physical output paths inspected and still requires a separate host quality gate.', 'tags': ['qa', 'verification'], 'confidence': 0.92}
                ],
            }
        else:
            action_recipes = []
            selected_recipe = str(context.get('delivery_recipe_id') or '').strip()
            if selected_recipe:
                if selected_recipe == 'automation_handoff':
                    params = {'instruction': brief, 'tags': ['simulation', 'approved-delivery']}
                elif selected_recipe == 'github_issue_delivery':
                    params = {'title': str(context.get('title') or 'ULTRON delivery'), 'body': brief}
                elif selected_recipe == 'github_issue_comment':
                    params = {'issue_number': 1, 'body': brief}
                elif selected_recipe == 'approved_email_delivery':
                    params = {'recipient_alias': 'example_client', 'subject': str(context.get('title') or 'ULTRON delivery'), 'body': brief, 'attachment_paths': ['output/deliverable.md']}
                else:
                    params = {'instruction': brief, 'tags': ['simulation']}
                action_recipes = [{'recipe_id': selected_recipe, 'params': params}]
            payload = {
                'summary': 'Prepared the human-approved delivery package. Any action recipe below is a proposal only and requires a second Commander approval after host compilation.',
                'writes': [{
                    'path': 'shipping/delivery_notes.md',
                    'content': '# SHIPPING Delivery Notes\n\nCommander artifact approval was verified by the host before this stage ran.\n\nDelivery mode: VERIFIED LOCAL OUTBOX BUNDLE' + (' + HOST-DEFINED ACTION RECIPE' if action_recipes else '') + '\n\nNo external action is considered executed unless the host compiles the recipe and records a connector receipt.\n',
                }],
                'action_recipes': action_recipes,
                'memory_candidates': [
                    {'kind': 'shipping-pattern', 'text': 'Prefer host-defined action recipes over raw external actions; keep artifact approval separate from external-action approval.', 'tags': ['shipping', 'approval', 'recipes'], 'confidence': 0.97}
                ],
            }
        if callable(event_sink):
            event_sink({'event': 'run.completed', 'run_id': 'simulation', 'provider': self.name})
        return ProviderResult(text=json.dumps(payload, indent=2), metadata={'provider': self.name, 'model': self.model, 'transport': 'simulation'})

    @staticmethod
    def _price_marketing_payload(agent, brief, revision, qa_feedback, workspace, input_names, context):
        provenance = ('PROVENANCE: Generated from the Price Marketing mission brief, upstream evidence files, '
                      'and physically staged local inputs. Simulation mode did not browse or verify unknown prospect facts.')
        fields = {}
        for raw in brief.splitlines():
            if ':' in raw:
                k,v=raw.split(':',1)
                key=k.strip().upper().replace(' / ','_').replace(' ','_')
                if key and len(key)<80: fields[key]=v.strip()
        biz=fields.get('BUSINESS','Prospect')
        category=fields.get('CATEGORY','unknown')
        city=fields.get('CITY_AREA') or fields.get('CITY_/_AREA') or fields.get('CITY') or 'unknown'
        website=fields.get('KNOWN_WEBSITE_STATUS','unknown')
        logo=fields.get('KNOWN_LOGO_STATUS','unknown')
        google=fields.get('KNOWN_GOOGLE_PRESENCE','unknown')
        reviews=fields.get('KNOWN_REVIEW_COUNT','unknown')
        rating=fields.get('KNOWN_RATING','unknown')
        photos=fields.get('KNOWN_CURRENT_PHOTOS','unknown')
        avg=fields.get('AVERAGE_TICKET_(OPTIONAL,_SUPPLIED_ESTIMATE)') or fields.get('AVERAGE_TICKET','unknown')
        notes_block = brief.split('NOTES / OBSERVATIONS:',1)[1] if 'NOTES / OBSERVATIONS:' in brief else ''
        notes_lines=[x.strip() for x in notes_block.splitlines() if x.strip()]
        package_line=next((x.split(':',1)[1].strip() for x in notes_lines if x.startswith('STARTING PACKAGE RECOMMENDATION:')), 'Research first')
        qual_reasons=next((x.split(':',1)[1].strip() for x in notes_lines if x.startswith('QUALIFICATION REASONS:')), '')
        external_notes=[x for x in notes_lines if not x.startswith(('HOST QUALIFICATION:','STARTING PACKAGE RECOMMENDATION:','QUALIFICATION REASONS:','Use the host Price Marketing'))]

        if agent == 'ORACLE':
            content = (
                '# Price Marketing Prospect Research\n\n'
                f'Business: {biz}\nCategory: {category}\nLocation: {city}\n\n'
                '## Supplied / locally staged facts\n'
                f'- Website status: {website}\n- Logo status: {logo}\n- Google presence: {google}\n'
                f'- Review count: {reviews}\n- Rating: {rating}\n- Current photos: {photos}\n- Average ticket: {avg}\n\n'
                '## Notes\n' + ('\n'.join('- '+x for x in external_notes) if external_notes else '- No additional supplied notes.') + '\n\n'
                '## Evidence discipline\n- UNKNOWN fields remain UNKNOWN.\n- No owner, menu, product, contact detail, or performance result is invented.\n- Simulation mode performed no live Google/website/social research.\n\n'
                'PROVENANCE: Local mission brief and physically staged workspace inputs only.\n'
            )
            return {'summary':'Created a truth-preserving prospect research packet; unknown business facts remain unknown.',
                    'writes':[{'path':'intelligence/prospect_research.md','content':content}], 'research_sources':[],
                    'memory_candidates':[{'kind':'sales-research-pattern','text':'Preserve unknown prospect fields rather than filling sales collateral with guessed facts.','tags':['price-marketing','sales','evidence'],'confidence':0.96}]}
        if agent == 'VECTOR':
            content = (
                '# Price Marketing Opportunity Audit\n\n'
                f'Prospect: {biz}\nStarting package: {package_line}\n\n'
                '## Evidence-backed opportunity\n' + ('- '+qual_reasons.replace(';','\n- ') if qual_reasons else '- Research is still needed before asserting a specific deficiency.') + '\n\n'
                '## Sales strategy\n- Lead with one concrete observed gap, not a generic marketing pitch.\n- Show the prepared collateral on iPad before discussing a broader scope.\n- Confirm the decision-maker instead of guessing.\n- Treat financial upside as an estimate only when real assumptions are supplied.\n\n'
                '## Required production contract\n- output/asset_a_service_sheet.md\n- output/asset_b_media_concept.md\n- output/asset_c_personalized_pitch.md\n- output/walk_in_script.md\n- output/follow_up_draft.md\n- every file contains PROVENANCE:\n- no invented owner/testimonial/review/website facts\n'
            )
            return {'summary':'Converted prospect evidence into a bounded sales strategy and five-file acceptance contract.',
                    'writes':[{'path':'plans/opportunity_audit.md','content':content},{'path':'plans/sales_strategy.md','content':content}],
                    'memory_candidates':[{'kind':'sales-strategy-pattern','text':'Recommend packages from evidence-backed gaps and label financial scenarios as estimates rather than promises.','tags':['price-marketing','offer-fit'],'confidence':0.93}]}
        if agent == 'FORGE':
            if str(context.get('power_tier') or 'NORMAL') != 'NORMAL' and int(context.get('host_tool_round') or 0) == 0:
                return {'summary':'Requesting one host execution probe before final production.', 'writes':[],
                        'host_actions':[{'tool':'shell.exec','command':'python -c "print(\'ULTRON_POWER_PROBE_OK\')"','cwd':'workspace:'}]}
            opportunity = qual_reasons or f'Website: {website}; Google presence: {google}; review count: {reviews}.'
            strengths=[]
            if str(logo).lower() in {'good','strong','professional'}: strengths.append(f'Supplied branding/logo status: {logo}.')
            if str(rating).lower() not in {'unknown','none',''}: strengths.append(f'Supplied Google rating: {rating}.')
            if str(photos).lower() in {'yes','current','good','strong'}: strengths.append('Supplied information indicates current photos are present.')
            if not strengths: strengths.append('Preserve what is already working; simulation mode cannot verify additional strengths.')
            try:
                avg_num=float(str(avg).replace('$','').replace(',',''))
            except Exception:
                avg_num=None
            if avg_num and avg_num > 0:
                scenarios=[]
                for n in (10,20,30):
                    scenarios.append(f'- {n} additional transactions/month x ${avg_num:,.2f} supplied average ticket = ${n*avg_num:,.0f}/month modeled gross sales')
                revenue=('## Illustrative revenue opportunity\n'+'\n'.join(scenarios)+'\n\n'
                         'Illustrative example only. Actual results vary based on pricing, demand, seasonality, execution, and owner-confirmed data.\n')
            else:
                revenue=('## Illustrative revenue opportunity\nRevenue scenarios are intentionally omitted until a verified or owner-confirmed average ticket/value is available.\n')
            asset_a=(
                f'# Asset A - Owner Growth Proposal\n\n## {biz}\n{category} - {city}\n\n'
                '## What already works\n' + '\n'.join('- '+x for x in strengths) + '\n\n'
                f'## The conversion gap\n{opportunity}\n\n'
                '## 3 specific growth moves\n'
                '1. **Clarify the customer path** - Make the primary order, booking, quote, call, or visit action obvious.\n'
                '2. **Package one specific revenue opportunity** - Turn the verified gap into one concrete customer offer or conversion asset.\n'
                '3. **Strengthen local conversion proof** - Put verified reviews, photography, credentials, menu/service proof, and CTA together where customers decide.\n\n'
                + revenue + '\n'
                '## 30-day action plan\n- Week 1 - Verify business facts, offer, conversion path, decision maker, and baseline.\n- Week 2 - Build the approved customer path and collateral.\n- Week 3 - Launch only after owner approval.\n- Week 4 - Measure calls, orders, bookings, or leads using owner-confirmed data.\n\n'
                '## What Price Marketing will build\n- One focused conversion page/path or campaign asset\n- One customer-facing media piece\n- CTA/contact consistency cleanup\n- Google/local conversion recommendations\n- Follow-up and measurement checklist\n\n'
                f'## Recommended starting scope\n**{package_line}**\n\n{provenance}\n'
            )
            # Asset B is deliberately written as customer advertising, not as instructions to the owner.
            customer_headline=f'{biz} - {category.title()} in {city}' if category != 'unknown' else f'{biz} - Local Business in {city}'
            customer_points=[f'{category.title() if category != "unknown" else "Local business"} serving {city}', f'Visit {biz} in {city}']
            asset_b=(
                f'# Asset B - Customer Media Piece\n\n## {biz}\n{city}\n\n'
                f'## {customer_headline}\n'
                f'Looking for a local {category if category != "unknown" else "business"} in {city}? Start with {biz}.\n\n'
                '## Local and easy to find\n' + '\n'.join('- '+x for x in customer_points) + '\n\n'
                '## Plan your visit\n'
                f'{biz} - {city}\n\n'
                f'{provenance}\n'
            )
            if 'restaurant' in category.lower() or any(x in category.lower() for x in ('cafe','deli','bakery','pizza','food')):
                visit='Estimated best visit window - not a confirmed owner schedule: between major meal rushes, commonly mid-afternoon when operations permit.'
            elif any(x in category.lower() for x in ('auto','mechanic','tire','repair')):
                visit='Estimated best visit window - not a confirmed owner schedule: mid-morning or early afternoon, avoiding opening rush and late-day pickups.'
            else:
                visit='Estimated best visit window - not a confirmed owner schedule: a non-peak mid-morning or early-afternoon period; verify business-specific traffic before visiting.'
            asset_c=(
                f'# Asset C - Personalized Pitch Sheet\n\n## Business snapshot\nBusiness: {biz}\nCategory: {category}\nLocation: {city}\nYears in business: UNKNOWN until verified.\nFamily-owned: UNKNOWN until verified.\n\n'
                '## Owner / decision maker\nPrimary decision-maker name: UNKNOWN until publicly verified or confirmed in person.\nConfidence: Possible / needs confirmation.\nAsk: “Is the owner or person who handles marketing here today?”\n\n'
                f'## Best estimated owner / decision-maker window\n{visit}\n\n'
                '## What they may care about\nEvidence-based: preserve what already works and address the verified conversion gap.\nLikely sales hypothesis: make the customer path easier and focus the first project on a measurable business action; confirm this with the owner before treating it as fact.\n\n'
                f'## Lead with\n{opportunity}\n\n## Do not lead with\nA generic “you need a new website” pitch unless the verified research specifically supports it.\n\n'
                f'## Personalized opening pitch\n“Hey, I’m with Price Marketing. I looked at {biz} before I came in and one thing stood out: {opportunity} I mocked up what a focused improvement could look like. Could I show you for two minutes?”\n\n'
                '## What to show first\nShow Asset A first when the evidence-backed business case is the strongest hook. Show Asset B first when the finished customer visual is more likely to make the opportunity obvious. Use this Asset C privately for prep; do not hand it over by default.\n\n'
                '## Questions to ask\n- Which customer action matters most right now: calls, orders, bookings, quotes, or repeat business?\n- How do customers normally complete that action today?\n- Is there a higher-value service/order type you would like more of?\n- Who normally handles the website, Google listing, and promotional material?\n\n'
                '## Likely objections\n- “We already have a website.” Response: focus on the specific conversion opportunity rather than replacing what works.\n- “We are already busy.” Response: focus on higher-value actions, repeat customers, or making existing demand easier to convert.\n\n'
                f'## Recommended starting point\n**{package_line}**\n\n'
                '## The close\nAsk for the best phone/email for the decision maker and a specific follow-up time. If they are busy, ask when to return.\n\n'
                f'{provenance}\n'
            )
            walk=(f'# Walk-In Script\n\n“Hey, I’m with Price Marketing. I was looking at {biz} and noticed one specific thing that may be leaving calls/orders/leads on the table. I made an owner proposal and a customer-facing mockup specifically for the business. Is the owner or person who handles marketing around for two minutes?”\n\nIf they ask what you noticed, lead with ONE evidence-backed item: {opportunity}\n\nUse Asset C privately for prep. Show the prospect Asset A and/or Asset B only; do not hand them Asset C unless the Commander explicitly requests a client-facing version. Confirm the real decision-maker; do not guess.\n\n{provenance}\n')
            follow=(f'# Follow-Up Draft\n\nSubject: Ideas I put together for {biz}\n\nThanks for taking a minute to look at the ideas. I built the concepts around the specific opportunity we reviewed, with {package_line} as a starting scope rather than a locked recommendation. If the direction makes sense, I can send the exact scope and agreement.\n\n- Price Marketing Co.\n727-337-8964\npricemarketing727@gmail.com\n\n{provenance}\n')
            writes=[{'path':'output/asset_a_service_sheet.md','content':asset_a},{'path':'output/asset_b_media_concept.md','content':asset_b},{'path':'output/asset_c_personalized_pitch.md','content':asset_c},{'path':'output/walk_in_script.md','content':walk},{'path':'output/follow_up_draft.md','content':follow}]
            if revision == 0:
                writes[2]['content']=writes[2]['content'].replace('\n\n'+provenance+'\n','\n')
            return {'summary':'Built the five-file Price Marketing prospect sales pack under the A/B/C audience separation standard.', 'writes':writes,
                    'memory_candidates':[{'kind':'sales-production-pattern','text':'Owner proposal, customer advertising, and internal field intelligence must remain separate artifacts with separate audiences and truth standards.','tags':['price-marketing','assets','truthfulness'],'confidence':0.98}]}
        if agent == 'WATCHDOG':
            required=['output/asset_a_service_sheet.md','output/asset_b_media_concept.md','output/asset_c_personalized_pitch.md','output/walk_in_script.md','output/follow_up_draft.md']
            rendered=['output/asset_a_service_sheet.pdf','output/asset_b_media_concept.pdf','output/asset_c_personalized_pitch.pdf','output/asset_a_service_sheet.png','output/asset_b_media_concept.png','output/asset_c_personalized_pitch.png']
            missing=[]; no_prov=[]
            for rel in required:
                marker='--- '+rel
                if marker not in workspace: missing.append(rel); continue
                block=workspace.split(marker,1)[1]
                if '\n\n--- ' in block: block=block.split('\n\n--- ',1)[0]
                if 'PROVENANCE:' not in block: no_prov.append(rel)
            decision='PASS' if not missing and not no_prov else 'REVISE'; reasons=[]
            if missing: reasons.append('Missing required files: '+', '.join(missing))
            if no_prov: reasons.append('Missing PROVENANCE: '+', '.join(no_prov))
            if not reasons: reasons=['All five sales-pack outputs exist and contain explicit provenance.']
            return {'decision':decision,'reasons':reasons,'instructions':'Restore all five required files and add explicit provenance without inventing prospect facts.' if decision=='REVISE' else 'Request Commander review of the complete Price Marketing sales pack.',
                    'inspected_paths':required+rendered+['intelligence/prospect_research.md','plans/opportunity_audit.md','plans/sales_strategy.md'],
                    'writes':[{'path':'qa/sales_pack_report.md','content':'# Price Marketing Sales Pack QA\n\nDecision: '+decision+'\n\n'+'\n'.join('- '+r for r in reasons)+'\n'}],
                    'memory_candidates':[{'kind':'sales-qa-pattern','text':'A prospect sales pack must verify every required output and reject unsupported or invented business claims.','tags':['price-marketing','qa'],'confidence':0.97}]}
        return {'summary':'Prepared the Commander-approved Price Marketing local sales package for presentation/follow-up.',
                'writes':[{'path':'shipping/delivery_notes.md','content':'# Price Marketing Delivery Notes\n\nArtifact approval was verified by the host. Present the sales pack on iPad / in person or use the separately approved follow-up workflow. No outreach was automatically sent.\n'}],
                'memory_candidates':[{'kind':'sales-shipping-pattern','text':'Keep prospect outreach human-approved; package the verified sales kit separately from sending it.','tags':['price-marketing','shipping'],'confidence':0.95}]}


class OpenAIProvider(BaseProvider):
    name = 'openai'

    def __init__(self):
        self.model = os.environ.get('OPENAI_MODEL', 'gpt-5.6')
        self.key = os.environ.get('OPENAI_API_KEY', '').strip()
        if not self.key:
            raise RuntimeError('ULTRON_MODE=openai requires OPENAI_API_KEY')

    @staticmethod
    def _extract_text(payload):
        chunks = []
        for item in payload.get('output', []) or []:
            for content in item.get('content', []) or []:
                if content.get('type') == 'output_text' and content.get('text'):
                    chunks.append(content['text'])
        return '\n'.join(chunks).strip()

    def generate(self, prompt: str, *, context=None) -> ProviderResult:
        body = json.dumps({'model': self.model, 'input': prompt, 'max_output_tokens': 2200}).encode('utf-8')
        req = Request(
            'https://api.openai.com/v1/responses', data=body, method='POST',
            headers={'Authorization': f'Bearer {self.key}', 'Content-Type': 'application/json'},
        )
        try:
            with urlopen(req, timeout=180) as resp:
                payload = json.loads(resp.read().decode('utf-8'))
        except HTTPError as exc:
            detail = exc.read().decode('utf-8', 'replace')
            raise RuntimeError(f'OpenAI HTTP {exc.code}: {detail[:600]}') from exc
        text = self._extract_text(payload)
        if not text:
            raise RuntimeError('OpenAI response contained no output_text')
        usage = payload.get('usage', {}) or {}
        return ProviderResult(
            text=text,
            input_tokens=int(usage.get('input_tokens', 0) or 0),
            output_tokens=int(usage.get('output_tokens', 0) or 0),
            metadata={'provider': self.name, 'model': self.model, 'transport': 'responses'},
        )


class OllamaProvider(BaseProvider):
    name = 'ollama'
    MODEL_METADATA_BYTES = 262144

    def __init__(self):
        self.model = os.environ.get('OLLAMA_MODEL', 'llama3.2')
        self.url = os.environ.get('OLLAMA_URL', 'http://127.0.0.1:11434/api/generate')
        try:
            self.timeout = max(30, min(300, int(os.environ.get('OLLAMA_TIMEOUT', '150') or 150)))
        except Exception:
            self.timeout = 150

    @staticmethod
    def _model_tag(value):
        name = str(value or '').strip()
        return name + ':latest' if name and ':' not in name.rsplit('/', 1)[-1] else name

    @classmethod
    def _response_model_identity(cls, selected, payload):
        # Tags are opaque, case-sensitive ASCII tokens. Only the documented
        # implicit :latest spelling is equivalent; aliases/digests are not inferred.
        def bounded(value):
            return isinstance(value, str) and 1 <= len(value) <= 256 and all(33 <= ord(c) <= 126 for c in value)
        observed = payload.get('model')
        if 'model' not in payload:
            status = 'RESPONSE_MODEL_MISSING'
        elif not bounded(observed):
            status = 'INVALID_RESPONSE_MODEL'
        elif bounded(selected) and cls._model_tag(selected) == cls._model_tag(observed):
            status = 'TAG_MATCH'
        else:
            status = 'TAG_MISMATCH'
        return {'status': status, 'requested_model': selected if bounded(selected) else None,
                'response_model': observed if bounded(observed) else None,
                'tag_match_verified': status == 'TAG_MATCH',
                'atomic_model_identity_verified': False}

    def _read_model_metadata(self, response, deadline):
        parts, size = [], 0
        reader = getattr(response, 'read1', response.read)
        while True:
            if time.monotonic() >= deadline:
                raise TimeoutError('model metadata deadline exceeded')
            chunk = reader(min(16384, self.MODEL_METADATA_BYTES + 1 - size))
            if time.monotonic() >= deadline:
                raise TimeoutError('model metadata deadline exceeded')
            if not chunk:
                return b''.join(parts)
            size += len(chunk)
            if size > self.MODEL_METADATA_BYTES:
                raise ValueError('model metadata exceeds bound')
            parts.append(chunk)

    @staticmethod
    def _decode_model_metadata(raw):
        """Require unambiguous JSON facts before using advertised eligibility.

        The terminal inspector applies the same duplicate/nonfinite rejection.
        Never resolve contradictory capacity/capability fields by last-value wins.
        """
        def unique_fields(pairs):
            result = {}
            for key, value in pairs:
                if key in result:
                    raise ValueError('duplicate model metadata field')
                result[key] = value
            return result

        def finite_constant(value):
            raise ValueError('nonfinite model metadata constant')

        payload = json.loads(raw.decode('utf-8'), object_pairs_hook=unique_fields,
                             parse_constant=finite_constant)
        if not isinstance(payload, dict):
            raise ValueError('model metadata must be an object')
        return payload

    def _verify_model_context(self, model, admission):
        """Check advertised eligibility, without loading/generating/pulling a model.

        Re-read the selected tag for each call: tags can change between calls.
        This is server metadata, not hardware, tokenizer or retention evidence.
        """
        from .provider_context import ProviderContextError, model_metadata_facts

        admission['model_metadata_checked'] = False
        request = Request(self.url.rsplit('/api/', 1)[0] + '/api/show',
                          data=json.dumps({'model': model, 'verbose': False}).encode('utf-8'),
                          method='POST', headers={'Content-Type': 'application/json'})
        try:
            deadline = time.monotonic() + 3
            with urlopen(request, timeout=3) as response:
                raw = self._read_model_metadata(response, deadline)
            payload = self._decode_model_metadata(raw)
            facts = model_metadata_facts(payload)
        except Exception:
            # Metadata may contain private system/template text. Never retain it
            # or include response/error bodies in receipts or diagnostics.
            raise ProviderContextError(
                'CONTEXT_ADMISSION_BLOCKED: selected model metadata is unavailable, invalid or oversized. '
                'No generation request was sent; inspect the local model/server metadata.', admission,
            ) from None
        capacity = facts['advertised_model_context']
        admission.update(advertised_model_context=capacity, model_metadata_checked=True,
                         completion_capability_advertised=facts['completion_capability_advertised'])
        if not facts['completion_capability_advertised']:
            raise ProviderContextError('CONTEXT_ADMISSION_BLOCKED: selected model does not advertise completion capability. '
                                       'No generation request was sent.', admission)
        if admission['num_ctx'] > capacity:
            raise ProviderContextError(
                f"CONTEXT_ADMISSION_BLOCKED: declared num_ctx={admission['num_ctx']} exceeds the selected model's "
                f"advertised context={capacity}. No limit was changed or generation request sent. "
                'Metadata does not prove hardware capacity, tokenizer behavior or input retention.', admission)

    def status(self) -> Dict[str, Any]:
        try:
            tags_url = self.url.rsplit('/api/', 1)[0] + '/api/tags'
            req = Request(tags_url, method='GET')
            deadline = time.monotonic() + 3
            with urlopen(req, timeout=3) as resp:
                raw = self._read_model_metadata(resp, deadline)
            payload = self._decode_model_metadata(raw)
            models = [str(x.get('name') or '') for x in (payload.get('models') or []) if isinstance(x, dict)]
            present = bool(self._model_tag(self.model)) and any(
                self._model_tag(m) == self._model_tag(self.model) for m in models)
            admission = admit_ollama_prompt('', self.model)
            if present:
                self._verify_model_context(self.model, admission)
            return {
                'ok': present,
                'provider': self.name,
                'model': self.model,
                'models': models,
                'base_url': self.url,
                'projection': 'direct local Ollama JSON-mode inference',
                'context_admission': admission,
            }
        except Exception as exc:
            return {'ok': False, 'provider': self.name, 'model': self.model, 'base_url': self.url, 'error': str(exc)}

    def generate(self, prompt: str, *, context=None) -> ProviderResult:
        context = context or {}
        selected_model = str(context.get('model') or self.model).strip() or self.model
        admission = admit_ollama_prompt(prompt, selected_model)
        from .provider_context import bound_ollama_call_to_remaining_budget
        bound_ollama_call_to_remaining_budget(admission, context)
        self._verify_model_context(selected_model, admission)
        # ULTRON workers are required to return structured action envelopes. Ollama's
        # native JSON mode materially improves reliability for small local models and
        # prevents truncated prose/markdown from being mistaken for an action payload.
        body_obj = {
            'model': selected_model,
            'prompt': prompt,
            'stream': False,
            'format': output_format(context, os.environ.get('ULTRON_OLLAMA_OUTPUT_FORMAT', 'json')),
            # Recent Ollama versions can refuse template/context overflow instead
            # of truncating or shifting it. The local byte admission above runs
            # first; these flags alone are not proof that an older server obeys.
            'truncate': False,
            'shift': False,
            'options': {
                'temperature': float(os.environ.get('OLLAMA_TEMPERATURE', '0.1') or 0.1),
                'num_ctx': admission['num_ctx'],
                'num_predict': admission['num_predict'],
            },
        }
        body = json.dumps(body_obj).encode('utf-8')
        req = Request(self.url, data=body, method='POST', headers={'Content-Type': 'application/json'})
        try:
            with urlopen(req, timeout=self.timeout) as resp:
                payload = json.loads(resp.read().decode('utf-8'))
        except (HTTPError, URLError, TimeoutError, socket.timeout) as exc:
            raise RuntimeError(f'Ollama unavailable at {self.url}: {exc}') from exc
        text = str(payload.get('response', '')).strip()
        identity = self._response_model_identity(selected_model, payload)
        # Zero is a reported count only when the server actually supplies an
        # integer zero. Missing/malformed counters remain unavailable; retain
        # any valid counter as a reported lower bound, never coerce booleans,
        # numeric strings or fractional/negative values into measured usage.
        counts = [payload.get(key) for key in ('prompt_eval_count', 'eval_count')]
        reported = [type(value) is int and value >= 0 for value in counts]
        result = ProviderResult(
            text=text,
            input_tokens=counts[0] if reported[0] else 0,
            output_tokens=counts[1] if reported[1] else 0,
            metadata={
                'provider': self.name,
                'token_usage_observed': all(reported),
                # Legacy endpoints retain the requested routing label, with an
                # explicit missing/unverified identity receipt. A supplied tag
                # records what was actually observed, including rejected results.
                'model': selected_model if identity['status'] == 'RESPONSE_MODEL_MISSING' else identity['response_model'],
                'model_identity': identity, 'transport': 'generate',
                'context_admission': admission,
                **{key: payload[key] for key in ('done', 'done_reason') if key in payload},
            },
        )
        if identity['status'] in ('TAG_MISMATCH', 'INVALID_RESPONSE_MODEL'):
            raise ProviderResultRejected('Ollama response model identity did not match the selected model', result)
        # A balanced JSON envelope is not proof that the generation finished.
        # Reject explicit incomplete/unknown completion receipts before the engine
        # can apply writes, tools or QA decisions; retain every observed token.
        # Older compatible endpoints may omit these fields altogether.
        if 'done' in payload and payload['done'] is not True:
            raise ProviderResultRejected('Ollama generation did not report completion', result)
        if 'done_reason' in payload and payload['done_reason'] != 'stop':
            raise ProviderResultRejected('Ollama generation did not finish normally: ' + str(payload['done_reason']), result)
        if not text:
            raise ProviderResultRejected('Ollama response was empty', result)
        return result


class StarNetProvider(BaseProvider):
    """StarNet-native provider using the supported external-harness /v1 surface.

    V0.8 prefers POST /v1/runs + GET /v1/runs/{id}/events so ULTRON sees the same truthful
    lifecycle StarNet exposes on its own station floor. A sync chat-completions fallback is kept
    only for older StarNet builds that do not expose async runs.
    """

    name = 'starnet'
    TERMINAL_EVENTS = {
        'run.completed', 'run.failed', 'run.cancelled', 'run.interrupted',
        'run.limited', 'run.awaiting_input', 'run.refused',
    }

    def __init__(self):
        self.base_url = os.environ.get('STARNET_BASE_URL', 'http://127.0.0.1:8787').rstrip('/')
        self.key = (os.environ.get('STARNET_API_KEY') or os.environ.get('STARNET_V1_KEY') or '').strip()
        if len(self.key) < 16:
            raise RuntimeError('ULTRON_MODE=starnet requires STARNET_API_KEY (or STARNET_V1_KEY) with at least 16 characters, matching StarNet /v1 safety requirements')
        self.model = os.environ.get('STARNET_MODEL', 'starnet-agent').strip() or 'starnet-agent'
        vector_target = os.environ.get('STARNET_AGENT_VECTOR', '').strip()
        self.agent_map = {
            'oracle': os.environ.get('STARNET_AGENT_ORACLE', '').strip(),
            'vector': vector_target,
            'forge': os.environ.get('STARNET_AGENT_FORGE', '').strip(),
            'watchdog': os.environ.get('STARNET_AGENT_WATCHDOG', '').strip(),
            'shipper': os.environ.get('STARNET_AGENT_SHIPPING', os.environ.get('STARNET_AGENT_SHIPPER', '')).strip(),
            # Commander is orchestration/strategy work. Unless explicitly overridden,
            # route it through VECTOR rather than the generic starnet-agent fallback,
            # which StarNet treats as an unmatched target and may send to OpenRouter.
            'commander': os.environ.get('STARNET_AGENT_COMMANDER', vector_target).strip(),
        }
        self.prefer_async = os.environ.get('STARNET_ASYNC_RUNS', '1').strip().lower() not in {'0', 'false', 'off', 'no'}
        self.max_run_seconds = max(30, int(os.environ.get('STARNET_RUN_TIMEOUT', '360') or 360))
        self.sse_read_timeout = max(2, int(os.environ.get('STARNET_SSE_READ_TIMEOUT', '5') or 5))
        self._last_models = []

    def _headers(self, extra=None):
        out = {'Authorization': f'Bearer {self.key}', 'Content-Type': 'application/json'}
        if extra:
            out.update(extra)
        return out

    def _request_json(self, path: str, *, method='GET', body=None, headers=None, timeout=180, max_bytes=None, allow_redirects=True):
        data = None if body is None else json.dumps(body).encode('utf-8')
        req = Request(self.base_url + path, data=data, method=method, headers=self._headers(headers))
        deadline = time.monotonic() + timeout
        try:
            open_request = urlopen if allow_redirects else build_opener(_RefuseRedirect()).open
            with open_request(req, timeout=timeout) as resp:
                if max_bytes is None:
                    raw = resp.read()
                else:
                    chunks, size = [], 0
                    while size <= max_bytes:
                        chunk = resp.read1(min(65536, max_bytes + 1 - size))
                        if time.monotonic() >= deadline:
                            raise RuntimeError('StarNet status read exceeded its deadline')
                        if not chunk:
                            break
                        chunks.append(chunk)
                        size += len(chunk)
                    raw = b''.join(chunks)
                if max_bytes is not None and len(raw) > max_bytes:
                    raise RuntimeError('StarNet response exceeded the bounded status-read limit')
                raw = raw.decode('utf-8', 'replace')
                return json.loads(raw or '{}')
        except HTTPError as exc:
            detail = exc.read(800).decode('utf-8', 'replace')
            err = RuntimeError(f'StarNet HTTP {exc.code}: {detail[:800]}')
            setattr(err, 'http_code', exc.code)
            raise err from exc
        except URLError as exc:
            raise RuntimeError(f'StarNet unavailable at {self.base_url}: {exc}') from exc

    def reconciliation_identity(self):
        # Bind to the exact configured endpoint/credential scope without saving
        # either a credential or a URL that might embed one. This is not a claim
        # about a provider's human account identity or key-rotation equivalence.
        scope = ('ultron-provider-scope-v1\0' + self.base_url + '\0' + self.key).encode()
        return {'provider': self.name, 'scope_sha256': hashlib.sha256(scope).hexdigest()}

    def reconcile_run(self, request):
        identity = self.reconciliation_identity()
        if request.get('provider_identity') != identity:
            raise RuntimeError('provider endpoint/credential identity is missing or changed')
        if request.get('transport') != 'async_runs':
            raise RuntimeError('only a known native async run supports status reconciliation')
        run_id = request.get('run_id')
        if not isinstance(run_id, str) or not run_id or len(run_id) > 512 or run_id in {'.', '..'}:
            raise RuntimeError('run identity is unknown; no supported request-identity lookup exists')
        if not request.get('request_id') or not request.get('session_id'):
            raise RuntimeError('request/session identity is missing; legacy evidence remains fenced')
        try:
            response = self._request_json('/v1/runs/' + quote(run_id, safe=''), timeout=3,
                max_bytes=1024 * 1024, allow_redirects=False)
        except Exception as exc:
            # Neither a 404, authentication failure nor a lost GET proves that
            # the run is absent or terminal. Do not surface a raw response body.
            raise RuntimeError('provider status read failed; unresolved request unchanged') from exc
        if identity != self.reconciliation_identity():
            raise RuntimeError('provider endpoint/credential identity changed during status read')
        if not isinstance(response, dict) or response.get('run_id') != run_id:
            raise RuntimeError('status response has no matching run identity')
        for key in ('session_id', 'model'):
            if key in response and response[key] != request.get(key):
                raise RuntimeError('status response ' + key + ' identity mismatch')
        status = response.get('status')
        terminal = 'run.' + status if isinstance(status, str) else ''
        if terminal not in self.TERMINAL_EVENTS and status not in {'queued', 'started', 'running', 'stopping'}:
            raise RuntimeError('status response is not a recognized lifecycle observation')
        ext = response.get('starnet')
        if ext is not None and (not isinstance(ext, dict) or ('status' in ext and ext['status'] != status)):
            raise RuntimeError('status response contains conflicting lifecycle evidence')
        return {'run_id': run_id, 'provider_identity': identity, 'status': status,
                'terminal_verified': terminal in self.TERMINAL_EVENTS,
                'source': 'authenticated_run_status'}

    @staticmethod
    def _casefold_map(models):
        return {str(x).casefold(): str(x) for x in models if x}

    def _fetch_models(self):
        payload = self._request_json('/v1/models', timeout=5)
        models = [m.get('id') for m in (payload.get('data') or []) if isinstance(m, dict) and m.get('id')]
        self._last_models = models
        return models

    def resolved_agent_map(self, models=None):
        models = list(models if models is not None else (self._last_models or []))
        folded = self._casefold_map(models)
        out = {}
        aliases = {
            'oracle': ('oracle',), 'vector': ('vector',), 'forge': ('forge',),
            'watchdog': ('watchdog',), 'shipper': ('shipping', 'shipper'),
            'commander': ('vector', 'commander'),
        }
        for aid in ('oracle', 'vector', 'forge', 'watchdog', 'shipper', 'commander'):
            explicit = self.agent_map.get(aid)
            if explicit:
                out[aid] = explicit
                continue
            # If the StarNet roster already contains the same named specialist, bind automatically.
            for alias in aliases.get(aid, (aid,)):
                auto = folded.get(alias.casefold())
                if auto:
                    out[aid] = auto
                    break
        return out

    def status(self) -> Dict[str, Any]:
        try:
            req = Request(self.base_url + '/health', method='GET')
            with urlopen(req, timeout=3) as resp:
                health = json.loads(resp.read().decode('utf-8', 'replace') or '{}')
            models = self._fetch_models()
            try:
                capabilities = self._request_json('/v1/capabilities', timeout=5)
            except Exception:
                capabilities = {}
            resolved = self.resolved_agent_map(models)
            required = ('oracle', 'vector', 'forge', 'watchdog', 'shipper')
            missing = [aid.upper() for aid in required if aid not in resolved]
            return {
                'ok': True,
                'provider': self.name,
                'base_url': self.base_url,
                'health': health,
                'models': models,
                'model': self.model,
                'agent_map': resolved,
                'explicit_agent_map': {k: v for k, v in self.agent_map.items() if v},
                'floor_roles_ready': not missing,
                'missing_floor_roles': missing,
                'async_runs': self.prefer_async and bool((capabilities.get('endpoints') or {}).get('runs', '/v1/runs')),
                'capabilities': capabilities,
                'projection': 'native StarNet /v1 runs broadcast to station floor',
            }
        except Exception as exc:
            return {'ok': False, 'provider': self.name, 'base_url': self.base_url, 'error': str(exc)}

    def _target_model(self, aid: str) -> str:
        # Mission execution must not depend on someone having opened the SYSTEM status screen first.
        # Lazily discover the StarNet roster before the first role run when no explicit mapping exists.
        if not self.agent_map.get(aid) and not self._last_models:
            try:
                self._fetch_models()
            except Exception:
                # Keep the supported generic starnet-agent fallback if roster discovery is temporarily unavailable.
                pass
        resolved = self.resolved_agent_map()
        return resolved.get(aid) or self.agent_map.get(aid) or self.model

    @staticmethod
    def _emit(context, event):
        sink = (context or {}).get('event_sink')
        if callable(sink):
            try:
                sink(event)
            except Exception:
                if event.get('event') in {
                    'ultron.provider.request_started', 'ultron.provider.run_created',
                    'ultron.provider.stop_requested',
                }:
                    # These callbacks persist side-effect intent/identity, not
                    # optional telemetry. Never dispatch when that save failed.
                    raise

    @staticmethod
    def _cancel_requested(context) -> bool:
        fn = (context or {}).get('cancel_check')
        if callable(fn):
            try:
                return fn() is True
            except Exception:
                return False
        return False

    def _stop_run(self, run_id: str):
        try:
            return self._request_json(f'/v1/runs/{quote(run_id)}/stop', method='POST', body={}, timeout=5)
        except Exception:
            return None

    def _sync_completion(self, prompt: str, *, context, target_model: str, session_id: str) -> ProviderResult:
        if self._cancel_requested(context):
            raise RuntimeError('StarNet run cancelled before sync creation')
        deadline = time.monotonic() + self.max_run_seconds
        request_id = f"{(context or {}).get('provider_call_id') or uuid.uuid4().hex}:sync"
        body = {
            'model': target_model,
            'messages': [
                {'role': 'system', 'content': 'You are being called by ULTRON, an external local agent harness. Follow the supplied role contract exactly. Return only the requested structured JSON; do not wrap it in markdown.'},
                {'role': 'user', 'content': prompt},
            ],
            'stream': False,
        }
        self._emit(context, {'event': 'ultron.provider.request_started', 'request_id': request_id,
                             'session_id': session_id, 'transport': 'chat_completions',
                             'model': target_model, 'provider_identity': self.reconciliation_identity()})
        self._emit(context, {'event': 'run.started', 'run_id': None, 'transport': 'chat_completions'})
        payload = self._request_json(
            '/v1/chat/completions', method='POST', body=body,
            headers={'X-StarNet-Session-Id': session_id}, timeout=self.max_run_seconds,
        )
        choices = payload.get('choices') or []
        text = ''
        if choices and isinstance(choices[0], dict):
            text = str(((choices[0].get('message') or {}).get('content')) or '').strip()
        ext = payload.get('starnet') or {}
        usage = payload.get('usage') or {}
        result = ProviderResult(
            text=text,
            input_tokens=int(usage.get('prompt_tokens', 0) or 0),
            output_tokens=int(usage.get('completion_tokens', 0) or 0),
            metadata={
                'provider': self.name, 'model': target_model, 'session_id': session_id,
                'starnet': ext, 'completion_id': payload.get('id'), 'transport': 'chat_completions',
            },
        )
        status = ext.get('status')
        terminal_name = 'run.completed' if status in {None, 'completed'} else f'run.{status}'
        self._emit(context, {'event': terminal_name, 'request_id': request_id,
                             'run_id': payload.get('id'), 'starnet': ext})
        if self._cancel_requested(context) or time.monotonic() >= deadline:
            reason = 'cancelled' if self._cancel_requested(context) else f'timed out after {self.max_run_seconds}s'
            self._emit(context, {'event': 'ultron.provider.result_rejected', 'run_id': payload.get('id'), 'reason': reason})
            raise ProviderResultRejected(f'StarNet sync run {reason}; returned content discarded', result)
        if not text:
            raise ProviderResultRejected('StarNet completion contained no assistant content', result)
        if status not in {None, 'completed'}:
            raise ProviderResultRejected(f"StarNet run ended {status}: {ext.get('error') or ext.get('reason') or 'unknown reason'}", result)
        if self._cancel_requested(context):
            raise ProviderResultRejected('StarNet sync run cancelled before accepting returned content', result)
        return result

    def _async_completion(self, prompt: str, *, context, target_model: str, session_id: str) -> ProviderResult:
        if self._cancel_requested(context):
            raise RuntimeError('StarNet run cancelled before creation')
        deadline = time.monotonic() + self.max_run_seconds
        request_id = f"{(context or {}).get('provider_call_id') or uuid.uuid4().hex}:async"
        body = {
            'model': target_model,
            'instructions': 'You are being called by ULTRON, an external local agent harness. Follow the supplied role contract exactly. Return only the requested structured JSON; do not wrap it in markdown.',
            'input': prompt,
        }
        self._emit(context, {'event': 'ultron.provider.request_started', 'request_id': request_id,
                             'session_id': session_id, 'transport': 'async_runs',
                             'model': target_model, 'provider_identity': self.reconciliation_identity()})
        try:
            started = self._request_json(
                '/v1/runs', method='POST', body=body,
                headers={'X-StarNet-Session-Id': session_id}, timeout=min(15, self.max_run_seconds),
            )
        except RuntimeError as exc:
            # Only the creation endpoint's explicit compatibility refusal proves
            # that no async run was created. An SSE/status 404 does not.
            if getattr(exc, 'http_code', None) in {404, 405}:
                exc.async_unavailable = True
                self._emit(context, {'event': 'ultron.provider.request_refused', 'request_id': request_id,
                                     'http_code': exc.http_code})
            raise
        run_id = str(started.get('run_id') or '')
        if not run_id:
            raise RuntimeError('StarNet /v1/runs returned no run_id')
        self._emit(context, {'event': 'ultron.provider.run_created', 'request_id': request_id,
                             'run_id': run_id, 'status': started.get('status'), 'model': target_model})

        seen = set()
        terminal = None
        stop_sent = False
        event_count = 0
        tool_events = []

        def request_stop(reason):
            nonlocal stop_sent
            if not stop_sent:
                # Persist intent through the event sink before issuing this
                # side effect. An unknown outcome must never cause another stop.
                stop_sent = True
                self._emit(context, {'event': 'ultron.provider.stop_requested', 'run_id': run_id, 'reason': reason})
                try:
                    response = self._stop_run(run_id)
                except Exception:
                    response = None
                self._emit(context, {
                    'event': 'ultron.provider.stop_result', 'run_id': run_id,
                    'outcome': 'response_received' if response is not None else 'uncertain',
                    'remote_terminal_verified': False,
                })

        def checkpoint():
            cancelled = self._cancel_requested(context)
            remaining = deadline - time.monotonic()
            if not cancelled and remaining > 0:
                return remaining
            reason = 'cancelled' if cancelled else f'timed out after {self.max_run_seconds}s'
            request_stop(reason)
            raise RuntimeError(f'StarNet run {reason}: {run_id}; remote terminal state requires reconciliation')

        while terminal is None:
            remaining = checkpoint()

            req = Request(
                self.base_url + f'/v1/runs/{quote(run_id)}/events', method='GET',
                headers=self._headers({'Accept': 'text/event-stream'}),
            )
            try:
                with urlopen(req, timeout=min(self.sse_read_timeout, remaining)) as resp:
                    for raw_line in resp:
                        # Check before every possible continue, including active
                        # heartbeats, malformed/duplicate events and late terminals.
                        checkpoint()
                        line = raw_line.decode('utf-8', 'replace').strip()
                        if not line.startswith('data:'):
                            continue
                        raw = line[5:].strip()
                        if not raw or raw == '[DONE]':
                            continue
                        try:
                            ev = json.loads(raw)
                        except json.JSONDecodeError:
                            continue
                        if not isinstance(ev, dict):
                            continue
                        if ev.get('run_id') and str(ev['run_id']) != run_id:
                            request_stop('event run_id mismatch')
                            raise RuntimeError('StarNet event run_id mismatch; remote run requires reconciliation')
                        key = json.dumps(ev, sort_keys=True, separators=(',', ':'))
                        if key in seen:
                            continue
                        seen.add(key)
                        event_count += 1
                        if str(ev.get('event', '')).startswith('tool.'):
                            tool_events.append({k: ev.get(k) for k in ('event', 'tool', 'call_id', 'duration_ms', 'error', 'timestamp') if k in ev})
                        self._emit(context, ev)
                        checkpoint()
                        if ev.get('event') in self.TERMINAL_EVENTS:
                            terminal = ev
                            break
                    if terminal is not None:
                        break
            except (socket.timeout, TimeoutError):
                pass
            except HTTPError as exc:
                detail = exc.read().decode('utf-8', 'replace')
                request_stop(f'SSE HTTP {exc.code}')
                raise RuntimeError(f'StarNet SSE HTTP {exc.code}: {detail[:800]}') from exc
            except URLError:
                # A transient reconnect is safe: StarNet replays buffered run events on every event subscription.
                pass

            # Reconcile against status after a quiet/disconnected SSE window. This also prevents an infinite
            # reconnect loop if an intermediary closes streams after the terminal event was persisted.
            remaining = checkpoint()
            try:
                status = self._request_json(f'/v1/runs/{quote(run_id)}', timeout=min(5, remaining))
            except Exception:
                status = {}
            # Keep this outside the transient-status exception handler: a stop
            # or timeout must not be swallowed and followed by another request.
            checkpoint()
            if isinstance(status, dict):
                if status.get('run_id') and str(status['run_id']) != run_id:
                    request_stop('status run_id mismatch')
                    raise RuntimeError('StarNet status run_id mismatch; remote run requires reconciliation')
                st = str(status.get('status') or '')
                if st in {'completed', 'failed', 'cancelled', 'interrupted', 'limited', 'awaiting_input', 'refused'}:
                    terminal = {
                        'event': 'run.' + st,
                        'run_id': run_id,
                        'output': status.get('output'),
                        'usage': status.get('usage'),
                        'error': status.get('error'),
                        'starnet': status.get('starnet'),
                    }
                    key = json.dumps(terminal, sort_keys=True, separators=(',', ':'))
                    if key not in seen:
                        seen.add(key); event_count += 1; self._emit(context, terminal)
            if terminal is None:
                time.sleep(min(0.15, checkpoint()))

        checkpoint()
        text = str(terminal.get('output') or '').strip()
        ext = terminal.get('starnet') or {}
        event_name = str(terminal.get('event') or '')
        status = str(ext.get('status') or event_name.removeprefix('run.') or '')
        usage = terminal.get('usage') or {}
        result = ProviderResult(
            text=text,
            input_tokens=int(usage.get('prompt_tokens', 0) or 0),
            output_tokens=int(usage.get('completion_tokens', 0) or 0),
            metadata={
                'provider': self.name, 'model': target_model, 'session_id': session_id,
                'starnet': ext, 'run_id': run_id, 'transport': 'async_runs',
                'provider_event_count': event_count, 'tool_events': tool_events,
            },
        )
        if event_name != 'run.completed' or (status and status != 'completed'):
            reason = terminal.get('error') or ext.get('error') or ext.get('reason') or event_name or 'unknown reason'
            raise ProviderResultRejected(f'StarNet run ended {status or event_name}: {reason}', result)
        if not text:
            raise ProviderResultRejected('StarNet async run completed without output', result)
        return result

    def generate(self, prompt: str, *, context=None) -> ProviderResult:
        context = context or {}
        if self._cancel_requested(context):
            raise RuntimeError('StarNet run cancelled before provider discovery or creation')
        # Normal mission runs provide agent_id; Commander batch planning historically
        # provided only agent='COMMANDER'. Honor both so orchestration never silently
        # falls back to the generic StarNet model route.
        aid = str(context.get('agent_id') or context.get('agent') or '').strip().lower()
        if aid == 'shipping':
            aid = 'shipper'
        target_model = self._target_model(aid)
        mission_id = str(context.get('mission_id') or 'mission')
        session_id = f'ultron-{mission_id[:24]}-{aid or "agent"}'[:120]
        if self.prefer_async:
            try:
                return self._async_completion(prompt, context=context, target_model=target_model, session_id=session_id)
            except RuntimeError as exc:
                msg = str(exc)
                compatibility = getattr(exc, 'async_unavailable', False) is True
                if compatibility:
                    if self._cancel_requested(context):
                        raise RuntimeError('StarNet run cancelled before compatibility fallback') from exc
                    self._emit(context, {'event': 'ultron.provider.async_unavailable', 'detail': msg})
                    return self._sync_completion(prompt, context=context, target_model=target_model, session_id=session_id)

                # A native StarNet run can be interrupted by the local harness even when the
                # underlying model is healthy. One sync retry is safe because model calls do not
                # execute ULTRON host mutations; writes/actions are applied only after the host
                # receives and validates a final JSON envelope. Never retry a user cancellation.
                retry_enabled = os.environ.get('STARNET_RETRY_INTERRUPTED', '1').strip().lower() not in {'0', 'false', 'off', 'no'}
                retryable = (
                    'StarNet run ended interrupted' in msg
                    or 'StarNet async run completed without output' in msg
                )
                if retry_enabled and retryable and not self._cancel_requested(context):
                    observed = getattr(exc, 'observed_result', None)
                    observed_tokens = (int(observed.input_tokens or 0) + int(observed.output_tokens or 0)) if observed else 0
                    for key, label in [('stage_tokens_remaining', 'stage token limit'), ('mission_tokens_remaining', 'mission token budget')]:
                        remaining = context.get(key)
                        if remaining is not None and observed_tokens >= remaining:
                            raise ProviderResultRejected(f'{label} exceeded before StarNet retry ({observed_tokens}/{remaining})', observed) from exc
                    retry_session = (session_id + '-retry')[:120]
                    self._emit(context, {
                        'event': 'ultron.provider.retry',
                        'reason': msg[:800],
                        'from_transport': 'async_runs',
                        'to_transport': 'chat_completions',
                    })
                    try:
                        result = self._sync_completion(
                            prompt,
                            context=context,
                            target_model=target_model,
                            session_id=retry_session,
                        )
                    except Exception as retry_exc:
                        retry_observed = getattr(retry_exc, 'observed_result', None)
                        if observed or retry_observed:
                            usage = ProviderResult(
                                text='',
                                input_tokens=sum(int(item.input_tokens or 0) for item in [observed, retry_observed] if item),
                                output_tokens=sum(int(item.output_tokens or 0) for item in [observed, retry_observed] if item),
                            )
                            raise ProviderResultRejected(f'{msg}; one safe StarNet sync retry also failed: {retry_exc}', usage) from retry_exc
                        raise RuntimeError(f'{msg}; one safe StarNet sync retry also failed: {retry_exc}') from retry_exc
                    if observed:
                        result.input_tokens += int(observed.input_tokens or 0)
                        result.output_tokens += int(observed.output_tokens or 0)
                    result.metadata = {
                        **(result.metadata or {}),
                        'recovered_from_async_failure': True,
                        'async_failure': msg[:1200],
                    }
                    return result
                raise
        return self._sync_completion(prompt, context=context, target_model=target_model, session_id=session_id)


def build_provider(mode: str) -> BaseProvider:
    mode = mode.strip().lower()
    if mode == 'simulation':
        return SimulationProvider()
    if mode == 'openai':
        return OpenAIProvider()
    if mode == 'ollama':
        return OllamaProvider()
    if mode == 'starnet':
        return StarNetProvider()
    raise RuntimeError(f'unsupported ULTRON_MODE: {mode}')
