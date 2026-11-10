"""Host evidence of physical file content supplied for a single QA attempt.

Delivery proves what was included in the request, not model comprehension or
provider context retention. Model attestations never create delivery receipts.
"""
from __future__ import annotations

import re
import hashlib
import json
from pathlib import Path

from .workspace import TEXT_EXTENSIONS
from .policy_context import POLICY_INPUT_PREFIX, MAX_POLICY_FILE_BYTES, append_policy_block
from .service_offer_qa_preflight import inspect_service_offer
from .service_offer_file_reviews import FILES as SERVICE_OFFER_FILES, validate_records


REVIEW_FILE_CHARS = 12000
REVIEW_TOTAL_CHARS = 120000
REVIEW_FILES = 24
MAX_SERVICE_OFFER_REVISION_FEEDBACK_BYTES = 2048


def _service_offer_revision_feedback(records):
    """Carry every validated finding to the owning role without truncation."""
    items = [{'target_path': record['path'],
              'evidence_path': finding.get('evidence_path', record['path']),
              'evidence_quote': finding.get('evidence_quote', finding.get('quote')),
              'issue': finding['issue']}
             for record in records for finding in record['findings']]
    feedback = ('WATCHDOG proposed file corrections; check each issue against current evidence. '
                'Edit only target paths allowed for your role; preserve other current files: '
                + json.dumps(items, ensure_ascii=False, separators=(',', ':')))
    if len(feedback.encode('utf-8')) > MAX_SERVICE_OFFER_REVISION_FEEDBACK_BYTES:
        raise ValueError('grounded per-file findings exceed bounded revision feedback')
    return feedback, sorted({item['target_path'] for item in items})


class ReviewContext:
    def __init__(self, workspace, mission_id, stage, *, mission=None):
        workspace.permissions.require('watchdog', 'read_workspace')
        self.workspace = workspace
        self.mission_id = mission_id
        self.stage = stage
        self.require_source_review = stage.get('require_source_review', False)
        self.mission = mission
        if (self.require_source_review or mission is not None) and (
                not isinstance(mission, dict) or mission.get('id') != mission_id):
            raise RuntimeError('review requires the current host mission context')
        self.prefix = {'research_qa': 'intelligence/', 'scope_qa': 'plans/'}.get(stage['id'], 'output/')
        self.required_text = set(stage.get('required_text_outputs', []))
        self.require_provenance = stage.get('require_output_provenance', False)
        self.explicit = sorted(self.required_text | set(
            path.rstrip('.,;:') for path in re.findall(
                r'(?:input|intelligence|plans|output)/[A-Za-z0-9_./-]+', str(stage.get('instructions') or '')
            ) if Path(path.rstrip('.,;:')).suffix.lower() in TEXT_EXTENSIONS
        ))
        files = workspace.list_files(mission_id, agent_id='watchdog', include_preview=True)
        # Full policy inputs have their own host-delivered block/receipt. Generic
        # snapshot previews must not truncate or displace them (or output files).
        files = [row for row in files if not row['path'].startswith(POLICY_INPUT_PREFIX)]
        self.required_sources = set()
        if self.require_source_review:
            self.required_sources = self._source_paths(files)
            self.explicit = sorted(set(self.explicit) | self.required_sources)
        self.offer_preflight = (inspect_service_offer(workspace, mission_id, stage)
                                if stage['id'] == 'qa' and isinstance(mission, dict)
                                and mission.get('workflow_id') == 'service_offer_factory' else None)
        files.sort(key=lambda row: (row['path'] not in self.required_text,
                                    row['path'] not in self.explicit,
                                    not row['path'].startswith(self.prefix), row['path']))
        remaining = REVIEW_TOTAL_CHARS
        parts = []
        if self.offer_preflight is not None:
            parts.append('HOST SERVICE OFFER PREFLIGHT: ' + json.dumps({
                'ok': self.offer_preflight['ok'], 'issues': self.offer_preflight['issues']}, sort_keys=True)
                         + '\nResolve listed physical/status/source gaps before any QA PASS. '
                           'A clean preflight is not a semantic review or client proof.')
            parts.append('HOST PER-FILE QA: Return file_reviews with one record per current plan/output file: '
                         '{version:1,path,sha256,findings:[],unknowns:[]}. Each finding is '
                         '{quote,issue} with an exact quote from its named file, or '
                         '{evidence_path,evidence_quote,issue} for missing output content grounded in '
                         'an exact current delivered source or mission:brief quote. Grounded findings '
                         'require REVISE; unknown, missing or invalid review evidence ends QA incomplete. '
                         'A complete empty set still needs your own semantic judgment.')
        if self.required_text:
            contract = 'HOST REQUIRED TEXT OUTPUTS: ' + json.dumps(sorted(self.required_text))
            if self.require_provenance:
                contract += '\nEach declared file requires first-line PROVENANCE: source details, followed by a nonempty deliverable body.'
            parts.append(contract)
        if self.require_source_review:
            parts.append('HOST REQUIRED SOURCE REVIEW: ' + json.dumps(sorted(self.required_sources)) +
                         '\nInspect complete current source text as well as the outputs. Source metadata, '
                         'truncated previews and upstream summaries cannot establish factual review. '
                         'If a source cannot be fully supplied, name that unknown source context; '
                         'the review remains incomplete until it is supplied.')
        self._initial = {}
        for row in files[:REVIEW_FILES]:
            shown = str(row.get('preview') or '')[:min(REVIEW_FILE_CHARS, remaining)]
            remaining -= len(shown)
            text = row['kind'] == 'text'
            complete = text and bool(row['text_chars']) and len(shown) == row['text_chars']
            self._initial[row['path']] = {
                'path': row['path'], 'sha256': row['sha256'], 'size': row['size'],
                'kind': row['kind'], 'text_chars': row['text_chars'],
                'delivered_chars': len(shown) if text else 0,
                'complete': complete, 'via': 'snapshot',
            }
            marker = 'complete text' if complete else ('TRUNCATED TEXT; not a complete semantic review' if text else 'binary metadata only; not semantic inspection')
            if row['kind'] == 'unreadable_text':
                marker = 'UNREADABLE TEXT; cannot support semantic inspection'
            parts.append(f"--- {row['path']} ({row['size']} bytes; sha256={row['sha256']}; {marker}) ---\n{shown}")
        omitted = len(files) - len(self._initial)
        if omitted:
            parts.append(f'[CONTEXT LIMIT: {omitted} readable files omitted; omitted content cannot support QA PASS]')
        self.snapshot = '\n\n'.join(parts) or '(workspace contains no readable files yet)'
        self.receipt = {'version': 1, 'mission_id': mission_id, 'stage_id': stage['id'], 'files': list(self._initial.values()),
                        'omitted_file_count': omitted, 'max_files': REVIEW_FILES,
                        'required_text_outputs': sorted(self.required_text),
                        'require_output_provenance': self.require_provenance,
                        'max_chars_each': REVIEW_FILE_CHARS, 'max_text_chars': REVIEW_TOTAL_CHARS}
        self.receipt['stage_contract_sha256'] = self._stage_contract_sha()
        if self.require_source_review:
            self.receipt.update(require_source_review=True,
                                required_source_paths=sorted(self.required_sources))
        if self.mission is not None:
            # Every semantic QA request depends on its customer brief, even
            # workflows that do not require full source-file review.
            self.receipt['mission_context_sha256'] = self._mission_context_sha()
        if self.offer_preflight is not None:
            self.receipt['service_offer_preflight'] = self.offer_preflight
        self.last_prompt = None
        self._policy_block = ''

    def _stage_contract_sha(self):
        # Bind the complete host stage definition, including instructions and
        # routes. Equal IDs or unchanged output bytes do not prove equal QA.
        return hashlib.sha256(json.dumps(self.stage, sort_keys=True, separators=(',', ':'),
                                         allow_nan=False).encode('utf-8')).hexdigest()

    def _mission_context_sha(self):
        # Bind the actual request facts and trusted input/ingestion inventory,
        # without exporting private briefs or source content into the receipt.
        context = {key: self.mission.get(key) for key in (
            'id', 'title', 'brief', 'workflow_id', 'revision_count', 'input_files', 'ingestion')}
        return hashlib.sha256(json.dumps(context, sort_keys=True, separators=(',', ':'),
                                         allow_nan=False).encode('utf-8')).hexdigest()

    def _source_paths(self, files):
        paths = {row['path'] for row in files if row['path'].startswith(('input/', 'intelligence/', 'plans/'))
                 and not row['path'].startswith(POLICY_INPUT_PREFIX)
                 and row['path'] != 'input/_manifest.json'}
        # A deleted staged input must remain a required dependency, even when it
        # disappeared before the snapshot was constructed. Extracted sidecars
        # are additional dependencies, never replacements for source evidence.
        paths.update(row['path'] for row in self.mission.get('input_files', [])
                     if not row['path'].startswith(POLICY_INPUT_PREFIX))
        paths.update(row['sidecar_path'] for row in self.mission.get('ingestion', [])
                     if row.get('sidecar_path'))
        return paths

    def bind_policy_context(self, block, receipt):
        self._policy_block = block
        if receipt is None:
            return
        self.receipt['policy_context'] = receipt
        # Inclusion is separate from a model inspection claim. If the model does
        # explicitly name a policy input, its complete/current physical text is
        # available for the ordinary coverage check as well.
        for row in receipt['inputs']:
            self._initial[row['path']] = {
                'path': row['path'], 'sha256': row['sha256'], 'size': row['size'],
                'kind': 'text', 'text_chars': row['text_chars'],
                'delivered_chars': row['delivered_chars'], 'complete': True,
                'via': 'host_policy_context',
            }
        self.receipt['files'] = list(self._initial.values())

    def record_prompt(self, prompt):
        # The engine applies the identical guard before every provider request,
        # including compact syntax/semantic repairs. Hash the actual guarded text.
        prompt = append_policy_block(prompt, self._policy_block)
        self.last_prompt = prompt
        self.receipt['semantic_prompt_sha256'] = hashlib.sha256(prompt.encode('utf-8')).hexdigest()

    def record_json_repair(self, prompt):
        """Host marker for a syntax retry retaining its complete semantic input."""
        self.record_prompt(prompt)
        self.receipt['json_repair_context_version'] = 1

    @classmethod
    def current_proof(cls, workspace, mission, stage, step):
        """Check saved host proof and current dependencies before approval/ship."""
        try:
            receipt = step.get('review_context')
            if not isinstance(receipt, dict) or receipt.get('version') != 1:
                return False
            metadata = step.get('provider_metadata', {})
            if not isinstance(metadata, dict):
                return False
            repairs = metadata.get('json_repair_attempts', 0)
            if type(repairs) is not int or repairs < 0:
                return False
            if repairs or metadata.get('json_repair_retry'):
                # Older compact repairs kept the previous request's receipt.
                # Requiring new host-owned evidence prevents that stale PASS
                # from surviving a source upgrade, approval or ship restart.
                marker = receipt.get('json_repair_context_version')
                if type(marker) is not int or marker != 1:
                    return False
            if (receipt.get('mission_id') != mission['id'] or receipt.get('stage_id') != 'qa'
                    or receipt.get('attempt') != step.get('attempt')
                    or not re.fullmatch('[a-f0-9]{64}', str(receipt.get('semantic_prompt_sha256') or ''))):
                return False
            path = workspace._resolve(mission['id'], f"meta/review_context_qa_{step['attempt']}.json")
            if json.loads(path.read_text(encoding='utf-8')) != receipt:
                return False
            if not any(check.get('id') == 'watchdog_context_evidence' and check.get('ok') is True
                       for check in ((step.get('qa') or {}).get('host_gate') or {}).get('checks', [])):
                return False
            review = cls(workspace, mission['id'], stage, mission=mission)
            if receipt.get('stage_contract_sha256') != review._stage_contract_sha():
                return False
            # Legacy receipts without this binding cannot establish that the
            # current customer requirements were reviewed. Rerun QA instead.
            if receipt.get('mission_context_sha256') != review._mission_context_sha():
                return False
            if (receipt.get('required_text_outputs', []) != sorted(review.required_text)
                    or receipt.get('require_output_provenance', False) is not review.require_provenance):
                return False
            if review.require_source_review and (
                    receipt.get('require_source_review') is not True
                    or receipt.get('required_source_paths') != sorted(review.required_sources)
                    or receipt.get('mission_context_sha256') != review._mission_context_sha()):
                return False
            review.receipt = json.loads(json.dumps(receipt))
            return review.validate((step.get('qa') or {}).get('inspected_paths', []))['ok']
        except (RuntimeError, OSError, ValueError, KeyError, TypeError, PermissionError):
            return False

    def present_tool_results(self, rows):
        # The provider may be stateless. Only content included in this semantic
        # call counts; earlier tool results that fell out of its prompt do not.
        delivered = {path: dict(row) for path, row in self._initial.items()}
        root = self.workspace.root(self.mission_id)
        current = {row['path']: row for row in self.workspace.list_files(self.mission_id, 'watchdog', False)}
        for row in rows:
            if row.get('tool') != 'fs.read' or not row.get('ok') or 'content' not in row:
                continue
            try:
                rel = Path(row['path']).relative_to(root).as_posix()
            except (KeyError, ValueError):
                continue
            physical = current.get(rel)
            if not physical or physical['kind'] != 'text' or physical['sha256'] != row.get('sha256'):
                continue
            content = str(row['content'])
            # Comparing exact text prevents a hash alone from certifying omitted
            # or transformed bytes. Reads never expand WATCHDOG path grants.
            actual = self.workspace.read_text(self.mission_id, 'watchdog', rel, limit=len(content) + 1)
            complete = bool(content) and len(content) == physical['text_chars'] and content == actual
            if complete or not delivered.get(rel, {}).get('complete'):
                delivered[rel] = {'path': rel, 'sha256': row['sha256'], 'size': physical['size'],
                                  'kind': 'text', 'text_chars': physical['text_chars'],
                                  'delivered_chars': len(content), 'complete': complete, 'via': 'host_fs_read'}
        self.receipt['files'] = list(delivered.values())

    def _service_offer_sources(self):
        current = {row['path']: row for row in self.workspace.list_files(
            self.mission_id, 'watchdog', False)}
        sources = {}
        for name in SERVICE_OFFER_FILES:
            row = current.get(name)
            if not row or row['kind'] != 'text' or not 0 < row['text_chars'] <= REVIEW_FILE_CHARS:
                raise ValueError(name + ': missing or unreadable bounded service-offer review file')
            content = self.workspace.read_text(self.mission_id, 'watchdog', name,
                                               limit=row['text_chars'] + 1)
            if (len(content) != row['text_chars']
                    or hashlib.sha256(content.encode('utf-8')).hexdigest() != row['sha256']):
                raise ValueError(name + ': current text changed during file review validation')
            sources[name] = (content, row['sha256'])
        return sources

    def _service_offer_evidence_sources(self, inspected_paths):
        """Only current, fully delivered source text or the bound brief may ground omissions."""
        current = {row['path']: row for row in self.workspace.list_files(
            self.mission_id, 'watchdog', False)}
        delivered = {row['path']: row for row in self.receipt['files']}
        inspected = {path for path in inspected_paths if isinstance(path, str)}
        sources = {}
        for name, shown in delivered.items():
            if (not name.startswith(('input/', 'intelligence/', 'plans/'))
                    or name == 'input/_manifest.json' or name not in inspected):
                continue
            row = current.get(name)
            limit = (MAX_POLICY_FILE_BYTES if name.startswith(POLICY_INPUT_PREFIX)
                     and shown.get('via') == 'host_policy_context' else REVIEW_FILE_CHARS)
            if (not row or row['kind'] != 'text' or not shown.get('complete')
                    or shown.get('sha256') != row['sha256']
                    or not 0 < row['text_chars'] <= limit):
                continue
            content = self.workspace.read_text(self.mission_id, 'watchdog', name,
                                               limit=row['text_chars'] + 1)
            if (len(content) == row['text_chars']
                    and hashlib.sha256(content.encode('utf-8')).hexdigest() == row['sha256']):
                sources[name] = content
        if (self.mission is not None
                and self.receipt.get('mission_context_sha256') == self._mission_context_sha()
                and isinstance(self.mission.get('brief'), str)):
            sources['mission:brief'] = self.mission['brief']
        return sources

    def _finite_service_offer_usage_gap(self):
        """A reported lower bound cannot certify a finite QA/mission budget."""
        if self.offer_preflight is None or self.mission is None:
            return None
        stage_limit = int(self.mission.get('stage_token_limit', 0) or 0)
        mission_limit = int(self.mission.get('token_budget', 0) or 0)
        def missing_observation(step):
            return any(call.get('provider') == 'ollama'
                       and call.get('token_usage_observed') is not True
                       for call in step.get('provider_calls', []))
        if mission_limit > 0 and self.mission.get('token_usage_unreported'):
            return 'finite mission token usage is unreported; QA budget cannot be certified'
        if mission_limit > 0 and any(missing_observation(step)
                                     for step in self.mission.get('steps', [])):
            return 'finite mission token usage lacks observed call receipts; QA budget cannot be certified'
        if stage_limit <= 0:
            return None
        attempt = self.receipt.get('attempt')
        steps = [step for step in self.mission.get('steps', [])
                 if step.get('stage_id') == self.stage['id']
                 and (attempt is None or step.get('attempt') == attempt)]
        if steps and (steps[-1].get('token_usage_unreported') or missing_observation(steps[-1])
                      or (self.mission.get('policy_proposal_usage') or {}).get('token_usage_unreported')):
            return 'finite QA stage token usage is unreported; QA budget cannot be certified'
        return None

    def validate(self, inspected_paths):
        current = {row['path']: row for row in self.workspace.list_files(self.mission_id, 'watchdog', False)}
        delivered = {row['path']: row for row in self.receipt['files']}
        claims = set(inspected_paths)
        required = set(self.explicit) | {path for path, row in current.items()
                                        if row['kind'] != 'binary_metadata' and path.startswith(self.prefix)}
        if self.offer_preflight is not None:
            # Service-offer approval packages every output. Binary bytes cannot
            # receive semantic text review, but their hash-bound metadata must
            # at least be explicitly acknowledged before QA can PASS.
            required.update(path for path, row in current.items()
                            if path.startswith(self.prefix) and row['kind'] == 'binary_metadata')
        failures = []
        if self.offer_preflight is not None:
            usage_gap = self._finite_service_offer_usage_gap()
            if usage_gap:
                failures.append('service offer QA: ' + usage_gap)
            saved_preflight = self.receipt.get('service_offer_preflight')
            if saved_preflight != self.offer_preflight:
                failures.append('service offer preflight changed since context delivery')
            failures.extend('service offer preflight: ' + issue
                            for issue in self.offer_preflight['issues'])
            try:
                _, findings, unknowns = validate_records(
                    self.receipt.get('service_offer_file_reviews'), self._service_offer_sources(),
                    self._service_offer_evidence_sources(inspected_paths))
                if self.receipt.get('service_offer_file_review_error'):
                    failures.append('service offer per-file QA: '
                                    + str(self.receipt['service_offer_file_review_error'])[:300])
                if findings or unknowns:
                    failures.append('service offer per-file QA has %d findings and %d unknowns requiring review'
                                    % (findings, unknowns))
            except (ValueError, RuntimeError, TypeError) as error:
                detail = self.receipt.get('service_offer_file_review_error') or str(error)
                failures.append('service offer per-file QA: ' + str(detail)[:300])
        if self.receipt.get('stage_contract_sha256') != self._stage_contract_sha():
            failures.append('review stage contract changed since context delivery')
        if self.mission is not None and self.receipt.get('mission_context_sha256') != self._mission_context_sha():
            failures.append('mission brief or source inventory changed since context delivery')
        if self.require_source_review:
            required.update(self.required_sources | self._source_paths(list(current.values())))
        verified = []
        binaries = []
        for path in sorted(claims | required):
            row = current.get(path)
            shown = delivered.get(path)
            if not row or not shown or shown['sha256'] != row['sha256']:
                failures.append(path + ': absent, unseen or changed since context delivery')
            elif row['kind'] == 'unreadable_text':
                failures.append(path + ': text file is not valid readable UTF-8')
            elif (path in self.required_text or (self.require_source_review and path in required
                    and path.startswith(('input/', 'intelligence/', 'plans/')))) and row['kind'] != 'text':
                failures.append(path + ': required review content must be readable text, not binary metadata')
            elif row['kind'] == 'text' and (not shown['complete'] or path not in claims):
                failures.append(path + ': complete text delivery and explicit inspection are required')
            elif row['kind'] == 'text':
                if path in self.required_text and self.require_provenance:
                    text = self.workspace.read_text(self.mission_id, 'watchdog', path, limit=row['text_chars'] + 1)
                    first, _, body = text.partition('\n')
                    if not first.startswith('PROVENANCE:') or not first[len('PROVENANCE:'):].strip() or not body.strip():
                        failures.append(path + ': requires first-line PROVENANCE with source details and a nonempty deliverable body')
                        continue
                verified.append(path)
            else:
                if self.offer_preflight is not None and path.startswith(self.prefix) and path not in claims:
                    failures.append(path + ': binary output metadata requires explicit acknowledgment; content is not semantically reviewed')
                else:
                    binaries.append(path)
        if not verified:
            failures.append('no current complete text file has verified review coverage')
        self.receipt.update(verified_text_paths=verified, binary_metadata_paths=binaries,
                            required_text_paths=sorted(required), failures=failures[:64])
        return {'id': 'watchdog_context_evidence', 'ok': not failures, 'severity': 'hard',
                'detail': '; '.join(failures[:12]) if failures else 'claimed/required text matches complete host-delivered context; binary metadata is separate'}

    def enforce(self, decision, host_quality, inspected_paths, attempt, *, file_reviews=None):
        revision_feedback = None
        revision_paths = []
        findings = 0
        if self.offer_preflight is not None:
            incomplete = False
            try:
                records, findings, unknowns = validate_records(
                    file_reviews, self._service_offer_sources(),
                    self._service_offer_evidence_sources(inspected_paths))
                self.receipt['service_offer_file_reviews'] = records
                incomplete = bool(unknowns or (decision.get('semantic_decision') == 'REVISE'
                                               and not findings)
                                  or (decision.get('semantic_decision') == 'PASS' and findings))
                if decision.get('semantic_decision') == 'REVISE' and not findings:
                    self.receipt['service_offer_file_review_error'] = (
                        'WATCHDOG requested REVISE without a grounded per-file finding')
                if decision.get('semantic_decision') == 'PASS' and findings:
                    self.receipt['service_offer_file_review_error'] = (
                        'WATCHDOG claimed PASS with grounded per-file findings; '
                        'independent semantic reconciliation required')
                if findings and decision.get('semantic_decision') == 'REVISE' and not incomplete:
                    revision_feedback, revision_paths = _service_offer_revision_feedback(records)
            except (ValueError, RuntimeError, TypeError) as error:
                self.receipt['service_offer_file_reviews'] = None
                self.receipt['service_offer_file_review_error'] = str(error)[:300]
                incomplete = True
            usage_gap = self._finite_service_offer_usage_gap()
            if usage_gap:
                self.receipt['service_offer_usage_error'] = usage_gap
                incomplete = True
            # Missing/invalid reviewer evidence cannot consume an artifact
            # revision or tell FORGE to edit otherwise valid customer files.
            if self.offer_preflight['ok'] and incomplete:
                decision['incomplete_review'] = True
        check = self.validate(inspected_paths)
        self.receipt['attempt'] = attempt
        report = dict(host_quality or {'version': 1, 'mission_id': self.mission_id,
                                     'decision': decision['decision'], 'checks': [],
                                     'hard_failures': [], 'reasons': [], 'instructions': ''})
        report['checks'] = [*report.get('checks', []), check]
        report['review_context'] = self.receipt
        if not check['ok']:
            report['decision'] = 'REVISE'
            report['hard_failures'] = [*report.get('hard_failures', []), check['id']]
            report['reasons'] = [*report.get('reasons', []), check['detail']]
            if decision.get('incomplete_review'):
                report['instructions'] = ('WATCHDOG review is incomplete; correct the per-file review '
                                          'record or unresolved unknown and rerun bounded QA. Do not '
                                          'revise customer files based on this reviewer error. ' + check['detail'])
            elif (revision_feedback and self.receipt.get('failures') == [
                    'service offer per-file QA has %d findings and 0 unknowns requiring review' % findings]):
                report['instructions'] = revision_feedback
                decision['revision_paths'] = revision_paths
            else:
                report['instructions'] = ('Supply complete current text through the bounded context or a permitted fs.read; '
                                          'split/shorten oversized deliverables and rerun QA. ' + check['detail'])
            decision.update(decision='REVISE', reasons=report['reasons'], instructions=report['instructions'])
        decision['host_gate'] = report
        relative = f"meta/review_context_{self.stage['id']}_{attempt}.json"
        self.workspace.runtime_write_json(self.mission_id, relative, self.receipt)
        if self.stage['id'] == 'qa':
            # QualityGate wrote an earlier report. Persist the final merged truth
            # before approval snapshots can bind those host-owned files.
            self.workspace.runtime_write_json(self.mission_id, 'meta/quality_report.json', report)
            path = self.workspace._resolve(self.mission_id, 'meta/lineage.json')
            lineage = json.loads(path.read_text(encoding='utf-8'))
            lineage['watchdog_verified_text_paths'] = self.receipt['verified_text_paths']
            lineage['watchdog_binary_metadata_paths'] = self.receipt['binary_metadata_paths']
            lineage['watchdog_context_artifact'] = relative
            self.workspace.runtime_write_json(self.mission_id, 'meta/lineage.json', lineage)
        else:
            self.workspace.runtime_write_json(self.mission_id, f"meta/quality_{self.stage['id']}_{attempt}.json", report)
        return decision, report
