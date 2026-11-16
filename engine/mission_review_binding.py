"""Current host mission dependencies for proposal calls, never semantic QA."""
from __future__ import annotations

import hashlib
import json
import os
from contextlib import nullcontext
from pathlib import Path

from .review_context import ReviewContext, REVIEW_FILES
from .provider_lifecycle import pending_provider_runs
from .state import utcnow
from .fs_safety import checked_path


def _sync_directory(path):
    descriptor = os.open(path, os.O_RDONLY | getattr(os, 'O_DIRECTORY', 0))
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _sync_state(store):
    # StateStore's ordinary atomic rename is not a power-loss durability fence.
    with store.path.open('rb') as stream:
        os.fsync(stream.fileno())
    _sync_directory(store.path.parent)


def _digest(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(',', ':'),
                                     allow_nan=False).encode()).hexdigest()


def require_declared_review_outputs(files, required_text, prefix):
    """Refuse current text outputs that WATCHDOG must inspect but the packet omits."""
    extra = sorted(row['path'] for row in files
                   if row['path'].startswith(prefix) and row['kind'] != 'binary_metadata'
                   and row['path'] not in required_text)
    if extra:
        raise ValueError('additional current QA output outside the bounded packet: '
                         + extra[0] + (f' (+{len(extra) - 1} more)' if len(extra) > 1 else ''))


class MissionReviewCancelled(RuntimeError):
    pass


class MissionReviewBinding:
    """Read current engine-owned facts; no imported receipt can authorize a pass.

    Each explicitly requested pass reserves the idle engine/registered queue.
    This adds no dispatch endpoint, full-context receipt or semantic QA authority.
    """
    def __init__(self, engine, mission_id):
        self.engine, self.mission_id = engine, mission_id
        self.project_root = engine.policy_context.root
        self._call_id = None

    def remaining_packet_budget(self, manifest):
        """Read finite allowances without reserving a call or changing the mission."""
        with self.engine.store.lock:
            self.snapshot(manifest)
            if self.engine._proposal_execution_blocked_locked():
                raise RuntimeError('proposal execution requires reconciliation before another call')
            mission = self.engine._mission(self.mission_id)
            usage = mission.get('policy_proposal_usage') or {}
            self.engine._budget_preflight_locked(mission)
            error = self.engine._stage_budget_error(mission, usage, before_call=True)
            if error:
                raise RuntimeError(error)
            if (mission.get('token_usage_unreported') or usage.get('token_usage_unreported')
                    or self.engine._service_offer_qa_budget_unknown(mission, {})):
                raise RuntimeError('unknown proposal/mission usage requires budget reconciliation')
            stage_limit = int(mission.get('stage_token_limit', 0) or 0)
            mission_limit = int(mission.get('token_budget', 0) or 0)
            stage_used = int(usage.get('input_tokens', 0)) + int(usage.get('output_tokens', 0))
            return {
                'stage_tokens_remaining': stage_limit - stage_used if stage_limit > 0 else None,
                'mission_tokens_remaining': (mission_limit - int(mission.get('tokens_used', 0) or 0)
                                             if mission_limit > 0 else None),
            }

    def begin(self, manifest, call_id):
        """Reserve the idle host under the same queue/store locks as dispatch.

        The durable mission marker, rather than this Python object, survives
        interruption. There is deliberately no automatic hold-reset operation.
        """
        queues = getattr(self.engine, '_automation_queues', [])
        if len(queues) > 1:
            raise RuntimeError('multiple queue controllers require explicit admission reconciliation')
        queue = queues[0] if queues else None
        with queue.lock if queue else nullcontext():
            with self.engine.store.lock:
                self.snapshot(manifest)
                if self.engine._proposal_execution_blocked_locked():
                    raise RuntimeError('proposal execution requires reconciliation before another call')
                if self.engine._provider_reconciliation_inflight or any(
                        worker.is_alive() for worker in self.engine._workers.values()):
                    raise RuntimeError('active engine worker or reconciliation blocks proposal admission')
                if queue:
                    with queue._connect() as con:
                        if con.execute("SELECT COUNT(*) FROM jobs WHERE state IN ('STARTING','RUNNING')").fetchone()[0]:
                            raise RuntimeError('active queue job blocks proposal admission')
                mission = self.engine._mission(self.mission_id)
                usage = mission.get('policy_proposal_usage') or {'input_tokens': 0, 'output_tokens': 0}
                self.engine._budget_preflight_locked(mission)
                error = self.engine._stage_budget_error(mission, usage, before_call=True)
                if error:
                    raise RuntimeError(error)
                if mission.get('token_usage_unreported') or usage.get('token_usage_unreported'):
                    raise RuntimeError('unknown proposal/mission usage requires budget reconciliation')
                mission['policy_proposal_execution'] = {'call_id': call_id, 'status': 'RUNNING',
                    'started_at': utcnow(), 'usage_accounted': False}
                self.engine.store.save()
                _sync_state(self.engine.store)
                marker = checked_path(self.engine.store.path.parent, 'proposal_execution.lock')
                with marker.open('x') as stream:
                    stream.write(call_id)
                    stream.flush()
                    os.fsync(stream.fileno())
                _sync_directory(marker.parent)
                self._call_id = call_id
                stage_limit = int(mission.get('stage_token_limit', 0) or 0)
                mission_limit = int(mission.get('token_budget', 0) or 0)
                stage_used = int(usage.get('input_tokens', 0)) + int(usage.get('output_tokens', 0))
                # Ollama's admission check uses these host-owned remaining
                # counts to reserve the complete prompt and minimum output
                # before HTTP. Returned usage is still charged by account().
                return {
                    'stage_token_limit_finite': stage_limit > 0,
                    'stage_tokens_remaining': stage_limit - stage_used if stage_limit > 0 else None,
                    'mission_token_budget_finite': mission_limit > 0,
                    'mission_tokens_remaining': (mission_limit - int(mission.get('tokens_used', 0) or 0)
                                                 if mission_limit > 0 else None),
                }

    def account(self, result, elapsed_ns, *, returned_normally):
        """Charge an observed result once before proposal validation or stop checks."""
        with self.engine.store.lock:
            mission = self.engine._mission(self.mission_id)
            execution = mission['policy_proposal_execution']
            if execution['call_id'] != self._call_id or execution['status'] != 'RUNNING':
                raise RuntimeError('proposal execution owner changed')
            if execution['usage_accounted']:
                raise RuntimeError('proposal usage was already accounted; no duplicate charge')
            usage = mission.setdefault('policy_proposal_usage', {
                'input_tokens': 0, 'output_tokens': 0, 'provider_calls': []})
            # The aggregate is usage evidence only, never a QA workflow step.
            execution['usage_accounted'] = True
            self.engine._record_stage_result(mission, usage, result,
                purpose='policy_proposal', accepted=returned_normally, host_elapsed_ns=elapsed_ns)
            usage.pop('raw_output', None)  # Raw content stays in the bounded proposal journal.
            usage['provider_calls'][-1]['provider_call_id'] = self._call_id
            self.engine.store.save()
            _sync_state(self.engine.store)

    def budget_error(self):
        with self.engine.store.lock:
            mission = self.engine._mission(self.mission_id)
            return self.engine._stage_budget_error(mission, mission.get('policy_proposal_usage') or {})

    def finish(self, status, *, uncertain=False):
        with self.engine.store.lock:
            mission = self.engine._mission(self.mission_id)
            execution = mission['policy_proposal_execution']
            if execution['call_id'] != self._call_id:
                raise RuntimeError('proposal execution owner changed')
            execution.update(status='UNCERTAIN' if uncertain else status, completed_at=utcnow())
            if uncertain:
                mission['recovery_required'] = True
                mission['recovery_note'] = 'Proposal execution interrupted; reconcile its journal and usage before further execution.'
                if not execution['usage_accounted']:
                    mission['token_usage_unreported'] = True
                    mission['budget_remaining'] = None
            self.engine.store.save()
            _sync_state(self.engine.store)
            if not uncertain:
                marker = checked_path(self.engine.store.path.parent, 'proposal_execution.lock')
                if marker.read_text() != self._call_id:
                    raise RuntimeError('proposal durability fence owner changed; explicit reconciliation required')
                marker.unlink()
                _sync_directory(marker.parent)

    def snapshot(self, manifest):
        with self.engine.store.lock:
            mission = self.engine._mission(self.mission_id)
            if not mission:
                raise ValueError('current mission was not found')
            if mission.get('cancel_requested') or mission.get('status') == 'CANCELLED':
                raise MissionReviewCancelled('mission cancellation blocks proposal execution')
            if (mission.get('workflow_id') != 'service_offer_factory'
                    or mission.get('status') != 'PAUSED' or mission.get('run_mode') != 'manual'
                    or mission.get('next_stage_id') != 'qa' or mission.get('step_in_progress')
                    or mission.get('recovery_required') or mission.get('provider_recovery_review_required')
                    or (mission.get('external_execution') or {}).get('status') == 'RUNNING'
                    or pending_provider_runs(mission)):
                raise RuntimeError('mission must be idle at manual service-offer QA without recovery holds')
            if any(row.get('step_in_progress') or row.get('status') == 'RUNNING'
                   or (row.get('run_mode') == 'auto' and row.get('status') == 'QUEUED')
                   or pending_provider_runs(row)
                   or (row.get('external_execution') or {}).get('status') in {'RUNNING', 'UNCERTAIN'}
                   for row in self.engine.store.state['missions']):
                raise RuntimeError('active engine work blocks a proposal dependency snapshot')
            if any((row.get('policy_proposal_execution') or {}).get('status') in {'RUNNING', 'UNCERTAIN'}
                   and ((row.get('policy_proposal_execution') or {}).get('call_id') != self._call_id
                        or row['id'] != self.mission_id)
                   for row in self.engine.store.state['missions']):
                raise RuntimeError('active or uncertain proposal execution blocks another call')
            authority = self.engine.permissions
            workspace_authority = self.engine.workspace.permissions
            if (not authority.source_is_current() or not workspace_authority.source_is_current()
                    or authority.source_sha256 != workspace_authority.source_sha256):
                raise RuntimeError('changed or unsynchronized authority source blocks proposal execution')
            workflow = self.engine.workflows.validate_for_execution(mission['workflow_id'],self.engine.permissions)
            stage = next(row for row in workflow['stages'] if row['id'] == 'qa')
            if stage.get('agent_id') != 'watchdog' or stage.get('require_source_review') is not True:
                raise RuntimeError('current stage does not require the expected source review')
            prepared = self.engine.policy_context.verify(self.engine.workspace,mission,workflow)
            if (prepared is None or manifest['binding']['policy_manifest'] != prepared.manifest
                    or manifest['binding']['workflow_id'] != mission['workflow_id']
                    or manifest['binding']['stage_id'] != 'qa'):
                raise ValueError('proposal packet differs from current pinned mission policies')
            review = ReviewContext(self.engine.workspace,self.mission_id,stage,mission=mission)
            # Proposal calls cannot repair a missing or contradictory physical
            # package. Refuse before preparing a packet or reserving provider
            # intent; semantic QA still remains a separate later gate.
            preflight = review.offer_preflight
            if preflight is None or not preflight['ok']:
                issues = (preflight or {}).get('issues') or ['service offer preflight unavailable']
                raise ValueError('service offer preflight blocks proposal execution: '
                                 + '; '.join(issues[:3]))
            current_files = self.engine.workspace.list_files(
                self.mission_id, agent_id='watchdog', include_preview=False)
            require_declared_review_outputs(current_files, review.required_text, review.prefix)
            required = set(review.explicit) | review.required_sources | review.required_text
            if len(required) > REVIEW_FILES:
                raise ValueError('mission dependencies exceed bounded review inventory')
            physical = {row['path']:row for row in review.receipt['files']}
            if not required.issubset(physical):
                raise ValueError('required mission input,plan or output is missing or omitted')
            files = {path:{key:physical[path][key] for key in ('sha256','size','kind')}
                     for path in sorted(required)}
            materials = manifest['binding'].get('mission_materials')
            if materials is not None and (
                    materials.get('mission_id') != self.mission_id
                    or materials.get('files') != files
                    or materials.get('brief_sha256') != hashlib.sha256(
                        mission['brief'].encode('utf-8')).hexdigest()
                    or materials.get('complete_dependency_bytes_in_packet') is not True
                    or materials.get('source_content_delivered_to_model') is not False):
                raise ValueError('mission packet differs from current complete dependency bytes')
            outputs = {}
            for row in manifest['requests']:
                old = outputs.setdefault(row['output_path'],row['output_sha256'])
                if old != row['output_sha256']:
                    raise ValueError('proposal output hashes disagree')
            if set(outputs) != review.required_text:
                raise ValueError('proposal packet does not cover the current output contract')
            for path, digest in outputs.items():
                if files[path]['kind'] != 'text' or files[path]['sha256'] != digest:
                    raise ValueError('proposal packet does not contain the exact current mission output')
            facts = {key:mission.get(key) for key in (
                'id','title','brief','workflow_id','revision_count','input_files','ingestion',
                'qa_feedback','stage_revision_counts','token_budget','stage_token_limit',
                'status','run_mode','next_stage_id','approval')}
            return {'version':1,'mission_id':self.mission_id,'stage_id':'qa',
                    'mission_facts_sha256':_digest(facts),
                    'stage_contract_sha256':review.receipt['stage_contract_sha256'],
                    'policy_manifest_sha256':_digest(prepared.manifest),
                    'watchdog_permissions_sha256':_digest(self.engine.permissions.agent('watchdog')),
                    'authority_source_sha256':authority.source_sha256,
                    'guard_source_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
                    'files':files,'source_content_delivered':False,'semantic_qa_passed':False}
