from __future__ import annotations

import json
import os
import re
import sqlite3
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional
from urllib.parse import urlparse

from .artifacts import ArtifactStore
from .permissions import CapabilityRegistry
from .providers import BaseProvider, ProviderResult
from .power import PowerBroker
from .hosttools import HostToolBroker
from .connectors import ExternalActionBroker, ConnectorError
from .recipes import ActionRecipeRegistry, RecipeError
from .quality import QualityGate
from .sales_assets import SalesAssetRenderer
from .digital_product_builder import build_digital_product_workspace
from .passive_income_builder import build_passive_income_workspace
from .passive_phase_quality import evaluate_passive_phase
from .memory import MemoryStore
from .evidence import EvidenceLedger
from .state import StateStore, utcnow
from .workflows import WorkflowRegistry
from .workspace import WorkspaceManager


DEFAULT_TOKEN_BUDGET = max(0, int(os.environ.get('ULTRON_DEFAULT_TOKEN_BUDGET', '80000') or 80000))
DEFAULT_STAGE_TOKEN_LIMIT = max(0, int(os.environ.get('ULTRON_STAGE_TOKEN_LIMIT', '30000') or 30000))


AGENT_PROMPTS = {
    'oracle': (
        'You are ORACLE, the reconnaissance and intelligence agent. Treat the physical local workspace as primary evidence. '
        'If this run is being executed through StarNet and you have READ-ONLY research tools, use them only when the mission actually requires outside/current information. '
        'Never claim to have inspected a source or tool result you did not actually inspect, and never perform external mutations, publishing, purchases, messages, or account changes. '
        'Return ONLY a JSON object with keys summary and writes. Optional research_sources may contain {url,title,claim,evidence,tool} ONLY for sources you actually inspected. '
        'Optional memory_candidates may contain {kind,text,tags,confidence}; these are proposals and the host commits them only after an approved mission ships. '
        'writes must be an array of {path, content}. Write only under intelligence/.'
    ),
    'vector': (
        'You are VECTOR, the strategy and routing agent. Convert evidence into an executable file-level plan. '
        'You may reason over upstream research but must distinguish supplied facts, source-backed findings, prior memory, and assumptions. '
        'Return ONLY JSON with summary and writes; optional memory_candidates may propose durable operating lessons. Write only under plans/. '
        'Include acceptance criteria for FORGE and WATCHDOG. Do not perform external mutations.'
    ),
    'forge': (
        'You are FORGE, the production agent. Build the requested deliverable from the mission and readable workspace. '
        'Return ONLY JSON with summary and writes; optional memory_candidates may propose durable production lessons. Write only under output/. '
        'The canonical deliverable should be output/deliverable.md only when the mission does not name more specific required files. '
        'When a workflow names specific text outputs, write those exact files instead of collapsing the job into deliverable.md. '
        'Binary PDF/PNG/ZIP rendering may be completed by a host-owned deterministic renderer after your text writes; never claim those binaries exist until the host workspace shows them. '
        'Do not publish, send, purchase, deploy, or modify external accounts.'
    ),
    'watchdog': (
        'You are WATCHDOG, the semantic QA agent. Inspect the PHYSICAL workspace files shown below, especially output/. '
        'Return ONLY JSON with decision PASS or REVISE, reasons array, instructions string, inspected_paths array, optional writes array, and optional memory_candidates. '
        'Any writes must be under qa/. Explicitly name the text/source files you semantically inspected. For binary PDF/PNG/ZIP files, do not pretend to visually inspect bytes; the host deterministic gate validates signatures, rendering/openability, structure and archive consistency. '
        'PASS only when the readable deliverable content meets the acceptance criteria and the workspace shows the expected physical files. '
        'Your PASS is necessary but not sufficient: a separate host-owned deterministic quality gate runs after you, followed by explicit human approval before SHIPPING.'
    ),
    'shipper': (
        'You are SHIPPING, the post-approval packaging agent. You run ONLY after the host verifies a fresh Commander approval receipt against the current output hashes. '
        'Return ONLY JSON with summary and writes; optional memory_candidates may propose durable delivery lessons. Write only under shipping/. '
        'Prepare delivery notes/manifests for the verified artifact. Prefer host-defined action_recipes: return action_recipes as [{recipe_id, params}] using only recipe ids and fields listed by the host. Recipes compile to fixed connectors/destinations and proposal never authorizes execution. Raw external_actions are legacy and disabled by default. Do NOT claim external delivery happened until the host returns an execution receipt. '
        'The ULTRON host performs the final verified OUTBOX bundle write.'
    ),
}



class WorkflowEngine:
    def __init__(
        self,
        store: StateStore,
        workflows: WorkflowRegistry,
        permissions: CapabilityRegistry,
        artifacts: ArtifactStore,
        workspace: WorkspaceManager,
        provider: BaseProvider,
        runtime_mode: str,
        memory: MemoryStore | None = None,
        evidence: EvidenceLedger | None = None,
        power: PowerBroker | None = None,
        host_tools: HostToolBroker | None = None,
        external_actions: ExternalActionBroker | None = None,
        action_recipes: ActionRecipeRegistry | None = None,
        swarm=None,
    ):
        self.store = store
        self.workflows = workflows
        self.permissions = permissions
        self.artifacts = artifacts
        self.workspace = workspace
        self.provider = provider
        self.runtime_mode = runtime_mode
        self.quality = QualityGate(workspace)
        self.memory = memory or MemoryStore(self.store.path.parent / 'memory.sqlite3')
        self.evidence = evidence or EvidenceLedger(workspace)
        self.power = power or PowerBroker(self.store.path.parent / 'power_grants.json')
        self.host_tools = host_tools or HostToolBroker(self.store.path.parent.parent, self.workspace.runs_dir, self.power)
        self.external_actions = external_actions
        self.action_recipes = action_recipes
        self.swarm = swarm
        self.sales_renderer = SalesAssetRenderer(self.store.path.parent.parent / 'config' / 'price_marketing.json')
        self.allow_raw_external_actions = os.environ.get('ULTRON_ALLOW_RAW_EXTERNAL_ACTIONS', '').strip() == '1'
        self._workers: Dict[str, threading.Thread] = {}
        self._migrate_state()

    def _migrate_state(self):
        recovered = []
        with self.store.lock:
            st = self.store.state
            st['version'] = '0.17'
            st.setdefault('metrics', {})
            for key, value in {
                'runs': 0, 'completed': 0, 'failed': 0, 'cancelled': 0, 'revisions': 0,
                'input_tokens': 0, 'output_tokens': 0, 'spend': 0.0, 'tool_writes': 0, 'triggered': 0,
                'ingested_files': 0, 'extracted_chars': 0, 'provider_events': 0, 'provider_tool_events': 0,
                'quality_downgrades': 0, 'budget_failures': 0, 'recovered_missions': 0,
                'approval_requests': 0, 'approvals': 0, 'approval_rejections': 0, 'approval_stale': 0,
                'memories_committed': 0, 'memory_candidates': 0, 'evidence_sources': 0, 'tool_backed_sources': 0,
                'power_grants': 0, 'power_revokes': 0, 'host_tool_requests': 0, 'host_tool_execs': 0, 'host_tool_denials': 0,
                'external_action_plans': 0, 'external_action_approvals': 0, 'external_action_rejections': 0, 'external_action_execs': 0, 'external_action_failures': 0, 'external_action_uncertain': 0, 'action_recipe_plans': 0, 'raw_external_action_blocks': 0,
            }.items():
                st['metrics'].setdefault(key, value)
            st.setdefault('runtime', {})
            st['runtime'].update({
                'mode': self.runtime_mode, 'model': self.provider.model, 'event_stream': True,
                'workspace_tools': True, 'verified_bundle_outbox': True, 'semantic_ingestion': True,
                'provider_bridge': self.provider.name, 'native_provider_projection': self.provider.name == 'starnet',
                'deterministic_quality_gate': True, 'evidence_lineage': True, 'token_budgets': True,
                'crash_recovery': True, 'delivery_policy': 'human_approved_shipping',
                'persistent_memory': True, 'research_evidence_ledger': True, 'human_approval_gate': True,
                'shipping_agent': True, 'floor_roles': 5, 'commander_power_console': True,
                'host_tool_broker': True, 'power_tiers': ['NORMAL','ELEVATED','FULL_POWER'], 'controlled_external_actions': bool(self.external_actions), 'external_action_double_approval': True, 'action_recipe_bay': bool(self.action_recipes), 'raw_external_actions_enabled': self.allow_raw_external_actions, 'generic_external_actions_disabled': not self.allow_raw_external_actions, 'host_shell_is_not_a_sandbox': True,
                'price_marketing_revenue_os': True, 'sales_crm': True, 'revenue_review_inbox': True, 'live_prospect_scout': True, 'prospect_false_positive_second_pass': True, 'auto_sales_pack_from_scout': True,
                'logical_swarm': bool(self.swarm and getattr(self.swarm, 'enabled', False)),
                'swarm': self.swarm.summary() if self.swarm else {'enabled': False, 'logical_slots': 0, 'physical_concurrency': 1},
            })
            existing = {a.get('id'): a for a in st.setdefault('agents', [])}
            agents = []
            for aid, spec in self.permissions.agents.items():
                old = existing.get(aid, {})
                agents.append({
                    'id': aid, 'name': spec['name'], 'role': spec['role'],
                    'capabilities': spec.get('capabilities', []),
                    'read_paths': spec.get('read_paths', []), 'write_paths': spec.get('write_paths', []),
                    'status': 'IDLE', 'mission_id': None, 'step': None,
                    'runs': int(old.get('runs', 0)), 'model': self.provider.model,
                    'provider_run_id': None, 'provider_phase': None, 'last_tool': None, 'last_provider_event_at': None,
                })
            st['agents'] = agents
            for mission in st.get('missions', []):
                mission.setdefault('input_files', [])
                mission.setdefault('workspace_files', [])
                mission.setdefault('tool_audit', [])
                mission.setdefault('host_audit', [])
                mission.setdefault('trigger', {'type': 'manual'})
                mission.setdefault('ingestion', [])
                mission.setdefault('provider_events', [])
                mission.setdefault('host_quality', None)
                mission.setdefault('evidence_ledger', None)
                mission.setdefault('memory_candidates', [])
                mission.setdefault('memories_committed', [])
                mission.setdefault('approval', {'status': 'NOT_REQUESTED'})
                mission.setdefault('approval_history', [])
                mission.setdefault('human_revision_count', 0)
                mission.setdefault('stage_revision_counts', {})
                mission.setdefault('host_tool_audit', [])
                mission.setdefault('power_history', [])
                mission.setdefault('delivery_recipe_id', None)
                mission.setdefault('external_recipe_plan', None)
                mission.setdefault('external_action_plan', None)
                mission.setdefault('external_action_approval', {'status': 'NOT_REQUESTED'})
                mission.setdefault('external_action_receipts', [])
                mission.setdefault('token_budget', DEFAULT_TOKEN_BUDGET)
                mission.setdefault('stage_token_limit', DEFAULT_STAGE_TOKEN_LIMIT)
                mission.setdefault('tokens_used', sum(int(s.get('input_tokens', 0) or 0) + int(s.get('output_tokens', 0) or 0) for s in mission.get('steps', [])))
                mission.setdefault('budget_remaining', max(0, int(mission.get('token_budget', 0)) - int(mission.get('tokens_used', 0))) if int(mission.get('token_budget', 0)) > 0 else None)
                mission.setdefault('delivery_policy', 'human_approved_shipping')
                mission.setdefault('recovery_required', False)
                # A process restart while a model/tool step was in flight must never silently replay it.
                if mission.get('status') in {'RUNNING', 'QUEUED'} and (mission.get('step_in_progress') or mission.get('active_agent')):
                    for step in reversed(mission.get('steps', [])):
                        if step.get('status') == 'RUNNING':
                            step['status'] = 'INTERRUPTED'
                            step['completed_at'] = utcnow()
                            step['output'] = (step.get('output') or '') + '\n[Host restart interrupted this stage before completion.]'
                            break
                    mission['step_in_progress'] = False
                    mission['active_agent'] = None
                    mission['active_worker'] = None
                    mission['status'] = 'PAUSED'
                    mission['run_mode'] = 'manual'
                    mission['recovery_required'] = True
                    mission['recovery_note'] = 'Runtime restarted during an active stage. Review the workspace before RESUME/STEP to avoid duplicate side effects.'
                    recovered.append(mission['id'])
            if recovered:
                st['metrics']['recovered_missions'] += len(recovered)
            self.store.save()
        for mid in recovered:
            self.store.event('RECOVERY', 'mission paused after host restart; explicit resume required', mid)

    def _agent(self, agent_id: str) -> Dict[str, Any]:
        for agent in self.store.state.get('agents', []):
            if agent['id'] == agent_id:
                return agent
        raise KeyError(agent_id)

    def _mission(self, mission_id: str) -> Optional[Dict[str, Any]]:
        for mission in self.store.state.get('missions', []):
            if mission['id'] == mission_id:
                return mission
        return None

    @staticmethod
    def _coerce_budget(value, default):
        if value is None or value == '':
            return int(default)
        try:
            return max(0, int(value))
        except Exception:
            return int(default)

    def create_mission(
        self, title: str, brief: str, workflow_id: str = 'core_handoff', run_mode: str = 'auto',
        inputs=None, trigger=None, token_budget=None, stage_token_limit=None, delivery_recipe_id=None,
        workflow_pack=None, queue_job_id=None,
    ) -> Dict[str, Any]:
        workflow = self.workflows.get(workflow_id)
        run_mode = run_mode if run_mode in {'auto', 'manual'} else 'auto'
        token_budget = self._coerce_budget(token_budget, DEFAULT_TOKEN_BUDGET)
        stage_token_limit = self._coerce_budget(stage_token_limit, DEFAULT_STAGE_TOKEN_LIMIT)
        delivery_recipe_id = str(delivery_recipe_id or '').strip() or None
        if delivery_recipe_id:
            if not self.action_recipes:
                raise RuntimeError('delivery recipes are unavailable')
            self.action_recipes.enabled(delivery_recipe_id)
        mission = {
            'id': str(uuid.uuid4()), 'title': title.strip()[:120] or 'Untitled mission', 'brief': brief.strip(),
            'workflow_id': workflow_id, 'workflow_name': workflow.get('name', workflow_id), 'run_mode': run_mode,
            'status': 'QUEUED' if run_mode == 'auto' else 'PAUSED', 'created_at': utcnow(), 'started_at': None,
            'completed_at': None, 'active_agent': None, 'next_stage_id': workflow['stages'][0]['id'],
            'revision_count': 0, 'stage_revision_counts': {}, 'max_revisions': int(workflow.get('max_revisions', 2)), 'qa_feedback': '',
            'cancel_requested': False, 'steps': [], 'artifacts': [], 'outbox_file': None,
            'input_files': [], 'workspace_files': [], 'tool_audit': [], 'host_audit': [], 'ingestion': [],
            'provider_events': [], 'host_quality': None, 'evidence_ledger': None, 'memory_candidates': [], 'memories_committed': [],
            'approval': {'status': 'NOT_REQUESTED'}, 'approval_history': [], 'human_revision_count': 0,
            'trigger': trigger or {'type': 'manual'},
            'token_budget': token_budget, 'stage_token_limit': stage_token_limit, 'tokens_used': 0,
            'budget_remaining': token_budget if token_budget > 0 else None, 'delivery_policy': 'human_approved_shipping',
            'recovery_required': False, 'host_tool_audit': [], 'power_history': [],
            'delivery_recipe_id': delivery_recipe_id, 'external_recipe_plan': None,
            'workflow_pack': dict(workflow_pack or {}), 'queue_job_id': queue_job_id,
            'external_action_plan': None, 'external_action_approval': {'status': 'NOT_REQUESTED'}, 'external_action_receipts': [],
        }
        self.workspace.root(mission['id'])
        staged = self.workspace.stage_inputs(mission['id'], inputs or [])
        ingestion = self.workspace.ingest_inputs(mission['id'], staged)
        mission['input_files'] = staged
        mission['ingestion'] = ingestion
        baseline = {
            'version': 1, 'mission_id': mission['id'], 'created_at': mission['created_at'],
            'inputs': staged, 'ingestion': ingestion,
            'policy': {'delivery': 'human_approved_shipping', 'external_mutations': 'host-defined action recipes preferred; separately planned + separately Commander-approved through allowlisted connectors only', 'approval_required': bool(workflow.get('require_approval', True)), 'delivery_recipe_id': delivery_recipe_id},
        }
        mission['host_audit'].append(self.workspace.runtime_write_json(mission['id'], 'meta/evidence_baseline.json', baseline))
        mission['evidence_ledger'] = self.evidence.initialize(mission)
        mission['workspace_files'] = self.workspace.list_files(mission['id'], include_preview=False)
        with self.store.lock:
            self.store.state.setdefault('missions', []).insert(0, mission)
            self.store.state['missions'] = self.store.state['missions'][:150]
            self.store.state['metrics']['runs'] += 1
            self.store.state['metrics']['ingested_files'] += len(ingestion)
            self.store.state['metrics']['extracted_chars'] += sum(int(x.get('extracted_chars', 0) or 0) for x in ingestion)
            if (trigger or {}).get('type') not in {None, 'manual'}:
                self.store.state['metrics']['triggered'] += 1
            self.store.save()
        self.artifacts.write_manifest(mission)
        self.store.event('QUEUE', f"mission queued: {mission['title']}", mission['id'], workflow_id=workflow_id, run_mode=run_mode, inputs=len(staged), token_budget=token_budget, delivery_recipe_id=delivery_recipe_id)
        if staged:
            self.store.event('WORKSPACE', f'{len(staged)} input file(s) staged with immutable hashes', mission['id'])
        rich = [x for x in ingestion if x.get('sidecar_path')]
        if ingestion:
            self.store.event('INGEST', f'{len(ingestion)} source file(s) indexed / {len(rich)} semantic sidecar(s)', mission['id'], extracted_chars=sum(int(x.get('extracted_chars', 0) or 0) for x in ingestion))
        if run_mode == 'auto':
            self.start_auto(mission['id'])
        return mission

    def start_auto(self, mission_id: str):
        with self.store.lock:
            existing = self._workers.get(mission_id)
            if existing and existing.is_alive():
                return
            mission = self._mission(mission_id)
            if not mission or mission.get('status') in {'COMPLETE', 'FAILED', 'CANCELLED'}:
                return
            if mission.get('recovery_required'):
                return
            mission['run_mode'] = 'auto'
            if mission['status'] == 'PAUSED':
                mission['status'] = 'RUNNING'
            self.store.save()
        t = threading.Thread(target=self._auto_loop, args=(mission_id,), daemon=True)
        self._workers[mission_id] = t
        t.start()

    def _auto_loop(self, mission_id: str):
        try:
            while True:
                with self.store.lock:
                    mission = self._mission(mission_id)
                    if not mission or mission.get('status') in {'COMPLETE', 'FAILED', 'CANCELLED', 'AWAITING_APPROVAL', 'AWAITING_ACTION_APPROVAL', 'ACTION_REVIEW'}:
                        return
                    if mission.get('cancel_requested'):
                        self._cancel_locked(mission)
                        return
                    if mission.get('run_mode') != 'auto' or mission.get('recovery_required'):
                        return
                result = self.step(mission_id)
                if result.get('terminal'):
                    # A gate can be approved from another thread in the tiny window after
                    # step() returns terminal but before this worker exits. Re-read durable
                    # mission state before stopping so an approved QA -> SHIPPING handoff
                    # cannot be stranded merely because the prior worker is still alive.
                    with self.store.lock:
                        current = self._mission(mission_id)
                        continue_after_gate = bool(
                            current
                            and current.get('status') not in {
                                'COMPLETE', 'FAILED', 'CANCELLED',
                                'AWAITING_APPROVAL', 'AWAITING_ACTION_APPROVAL', 'ACTION_REVIEW',
                            }
                            and current.get('run_mode') == 'auto'
                            and not current.get('recovery_required')
                            and not current.get('cancel_requested')
                        )
                    if not continue_after_gate:
                        return
                time.sleep(0.25)
        except Exception as exc:
            self._fail(mission_id, exc)

    def cancel(self, mission_id: str) -> Dict[str, Any]:
        with self.store.lock:
            mission = self._mission(mission_id)
            if not mission:
                raise KeyError(mission_id)
            if mission['status'] in {'COMPLETE', 'FAILED', 'CANCELLED'}:
                return mission
            mission['cancel_requested'] = True
            self.store.save()
        self.store.event('CONTROL', 'cancel requested; active StarNet run will receive stop on its next lifecycle tick', mission_id)
        return mission

    def pause(self, mission_id: str) -> Dict[str, Any]:
        with self.store.lock:
            mission = self._mission(mission_id)
            if not mission:
                raise KeyError(mission_id)
            if mission.get('status') == 'AWAITING_APPROVAL':
                return mission
            mission['run_mode'] = 'manual'
            if mission['status'] not in {'COMPLETE', 'FAILED', 'CANCELLED'}:
                mission['status'] = 'PAUSED'
            self.store.save()
        self.store.event('CONTROL', 'mission paused for step mode', mission_id)
        return mission

    def resume(self, mission_id: str) -> Dict[str, Any]:
        with self.store.lock:
            mission = self._mission(mission_id)
            if not mission:
                raise KeyError(mission_id)
            if mission.get('status') in {'AWAITING_APPROVAL','AWAITING_ACTION_APPROVAL','ACTION_REVIEW'}:
                raise RuntimeError('Commander approval is required at the active gate; RESUME cannot bypass it')
            mission['run_mode'] = 'auto'
            mission['recovery_required'] = False
            mission.pop('recovery_note', None)
            if mission['status'] not in {'COMPLETE', 'FAILED', 'CANCELLED'}:
                mission['status'] = 'RUNNING'
            self.store.save()
        self.store.event('CONTROL', 'mission resumed in auto mode', mission_id)
        self.start_auto(mission_id)
        return mission

    def _approval_snapshot(self, mission: Dict[str, Any]) -> Dict[str, Any]:
        files = self.workspace.list_files(mission['id'], include_preview=False)
        outputs = [
            {'path': x['path'], 'size': x['size'], 'sha256': x['sha256']}
            for x in files if str(x.get('path') or '').startswith('output/')
        ]
        outputs.sort(key=lambda x: x['path'])
        return {
            'outputs': outputs,
            'quality_report_sha256': self.workspace.current_hash(mission['id'], 'meta/quality_report.json'),
            'lineage_sha256': self.workspace.current_hash(mission['id'], 'meta/lineage.json'),
        }

    @staticmethod
    def _approval_snapshot_equal(a: Dict[str, Any] | None, b: Dict[str, Any] | None) -> bool:
        if not a or not b:
            return False
        return a.get('outputs') == b.get('outputs') and a.get('quality_report_sha256') == b.get('quality_report_sha256') and a.get('lineage_sha256') == b.get('lineage_sha256')

    def approve(self, mission_id: str, note: str = '', scope: str = 'verified_outbox_bundle') -> Dict[str, Any]:
        should_start = False
        with self.store.lock:
            mission = self._mission(mission_id)
            if not mission:
                raise KeyError(mission_id)
            if mission.get('status') != 'AWAITING_APPROVAL':
                raise RuntimeError('mission is not awaiting Commander approval')
            if (mission.get('host_quality') or {}).get('decision') != 'PASS':
                raise RuntimeError('host quality gate must PASS before approval')
            snapshot = self._approval_snapshot(mission)
            if not snapshot.get('outputs'):
                raise RuntimeError('cannot approve a mission with no physical output files')
            receipt = {
                'version': 1, 'mission_id': mission_id, 'status': 'APPROVED', 'approved_at': utcnow(),
                'approved_by': 'Commander/local-user', 'scope': str(scope or 'verified_outbox_bundle')[:120],
                'note': str(note or '')[:1200], 'snapshot': snapshot,
                'policy': 'approval authorizes SHIPPING to prepare the verified local OUTBOX bundle only; no external publish/send/mutation is granted',
            }
            action = self.workspace.runtime_write_json(mission_id, 'meta/approval_receipt.json', receipt)
            receipt['receipt_sha256'] = action.get('sha256')
            mission['host_audit'].append(action)
            mission['approval'] = receipt
            mission.setdefault('approval_history', []).append(dict(receipt))
            mission['status'] = 'RUNNING' if mission.get('run_mode') == 'auto' else 'PAUSED'
            mission['next_stage_id'] = 'ship'
            self.store.state['metrics']['approvals'] += 1
            self.store.save()
            should_start = mission.get('run_mode') == 'auto'
        self.store.event('APPROVAL', 'Commander approved the verified output snapshot for SHIPPING', mission_id, scope=scope)
        if should_start:
            self.start_auto(mission_id)
        return mission

    def approve_external_actions(self, mission_id: str, note: str = '', confirm: str = '') -> Dict[str, Any]:
        if confirm != 'EXECUTE EXTERNAL ACTIONS':
            raise RuntimeError('external action execution requires confirm="EXECUTE EXTERNAL ACTIONS"')
        if not self.external_actions:
            raise RuntimeError('external action broker is unavailable')
        with self.store.lock:
            mission = self._mission(mission_id)
            if not mission:
                raise KeyError(mission_id)
            if mission.get('status') != 'AWAITING_ACTION_APPROVAL':
                raise RuntimeError('mission is not awaiting external-action approval')
            plan = mission.get('external_action_plan') or {}
            if not plan.get('actions'):
                raise RuntimeError('no external actions are planned')
            artifact_approval = mission.get('approval') or {}
            if artifact_approval.get('status') != 'APPROVED' or not self._approval_snapshot_equal(artifact_approval.get('snapshot'), self._approval_snapshot(mission)):
                artifact_approval['status'] = 'STALE'
                artifact_approval['stale_at'] = utcnow()
                mission['approval'] = artifact_approval
                mission['status'] = 'AWAITING_APPROVAL'
                mission['external_action_approval'] = {'status': 'INVALIDATED', 'invalidated_at': utcnow(), 'reason': 'artifact snapshot changed before external action approval'}
                self.store.state['metrics']['approval_stale'] += 1
                self.store.save()
                raise RuntimeError('artifact approval became stale before external action execution; re-run review and approval')
            receipt = {
                'version': 1, 'mission_id': mission_id, 'status': 'APPROVED', 'approved_at': utcnow(),
                'approved_by': 'Commander/local-user', 'note': str(note or '')[:1200],
                'plan_hash': plan.get('plan_hash'), 'action_ids': [a.get('action_id') for a in plan.get('actions', [])],
                'policy': 'authorizes one idempotent execution attempt of exactly this hash-bound action plan',
            }
            mission['external_action_approval'] = receipt
            self.workspace.runtime_write_json(mission_id, 'meta/external_action_approval.json', receipt)
            self.store.state['metrics']['external_action_approvals'] += 1
            self.store.save()
        self.store.event('ACTION_APPROVAL', f"Commander approved {len(plan.get('actions', []))} external action(s)", mission_id, plan_hash=plan.get('plan_hash'))
        results = self.external_actions.execute_plan(mission_id, plan)
        with self.store.lock:
            mission = self._mission(mission_id)
            mission['external_action_receipts'] = results
            self.workspace.runtime_write_json(mission_id, 'meta/external_action_receipts.json', {'version': 1, 'mission_id': mission_id, 'receipts': results})
            for row in results:
                st = row.get('status')
                if st == 'SUCCEEDED': self.store.state['metrics']['external_action_execs'] += 1
                elif st == 'UNCERTAIN': self.store.state['metrics']['external_action_uncertain'] += 1
                else: self.store.state['metrics']['external_action_failures'] += 1
            if results and all(r.get('status') == 'SUCCEEDED' for r in results):
                self._complete_locked(mission)
            else:
                mission['status'] = 'ACTION_REVIEW'
                mission['next_stage_id'] = None
                mission['external_action_approval']['status'] = 'EXECUTION_REVIEW'
            self.artifacts.write_manifest(mission)
            self.store.save()
        if mission.get('status') == 'COMPLETE':
            self.store.event('OUTBOX', f"external action(s) succeeded; verified workspace bundle written: {mission.get('outbox_file')}", mission_id)
        else:
            self.store.event('ACTION_REVIEW', 'one or more external actions failed or are uncertain; automatic replay is disabled', mission_id)
        return mission

    def reject_external_actions(self, mission_id: str, note: str = '') -> Dict[str, Any]:
        with self.store.lock:
            mission = self._mission(mission_id)
            if not mission:
                raise KeyError(mission_id)
            if mission.get('status') not in {'AWAITING_ACTION_APPROVAL','ACTION_REVIEW'}:
                raise RuntimeError('mission is not awaiting external-action approval/review')
            prior_status = mission.get('status')
            mission['external_action_approval'] = {'status': 'REJECTED' if prior_status == 'AWAITING_ACTION_APPROVAL' else 'REVIEW_ACKNOWLEDGED_NO_RETRY', 'rejected_at': utcnow(), 'rejected_by': 'Commander/local-user', 'note': str(note or '')[:1200], 'plan_hash': (mission.get('external_action_plan') or {}).get('plan_hash')}
            self.workspace.runtime_write_json(mission_id, 'meta/external_action_approval.json', mission['external_action_approval'])
            self.store.state['metrics']['external_action_rejections'] += 1
            self._complete_locked(mission)
            self.artifacts.write_manifest(mission)
            self.store.save()
        self.store.event('ACTION_REJECTED', 'Commander declined/finalized external delivery with no further retry; local verified OUTBOX bundle created', mission_id)
        return mission

    def reject_approval(self, mission_id: str, note: str = '') -> Dict[str, Any]:
        with self.store.lock:
            mission = self._mission(mission_id)
            if not mission:
                raise KeyError(mission_id)
            if mission.get('status') != 'AWAITING_APPROVAL':
                raise RuntimeError('mission is not awaiting Commander approval')
            rejection = {
                'version': 1, 'mission_id': mission_id, 'status': 'REJECTED', 'rejected_at': utcnow(),
                'rejected_by': 'Commander/local-user', 'note': str(note or 'Commander requested changes')[:1200],
                'snapshot': self._approval_snapshot(mission),
            }
            mission.setdefault('approval_history', []).append(rejection)
            mission['approval'] = rejection
            mission['human_revision_count'] = int(mission.get('human_revision_count', 0)) + 1
            mission['qa_feedback'] = ('COMMANDER REVISION: ' + rejection['note']).strip()
            mission['next_stage_id'] = 'build'
            mission['status'] = 'PAUSED'
            mission['run_mode'] = 'manual'
            mission['host_quality'] = None
            self.workspace.runtime_write_json(mission_id, 'meta/approval_history.json', {'version': 1, 'history': mission['approval_history']})
            self.store.state['metrics']['approval_rejections'] += 1
            self.store.save()
        self.store.event('APPROVAL', 'Commander rejected the candidate output and returned it to FORGE', mission_id, note=rejection['note'])
        return mission

    def _budget_preflight_locked(self, mission: Dict[str, Any]):
        budget = int(mission.get('token_budget', 0) or 0)
        used = int(mission.get('tokens_used', 0) or 0)
        if budget > 0 and used >= budget:
            raise RuntimeError(f'token budget exhausted before next stage ({used}/{budget})')

    def _provider_event_sink(self, mission_id: str, step_rec: Dict[str, Any], agent_id: str):
        def sink(event):
            if not isinstance(event, dict):
                return
            name = str(event.get('event') or 'provider.event')
            # Never persist raw token deltas in the global event/state ledger; that would duplicate potentially
            # sensitive model output and explode state size. Store only a bounded telemetry marker.
            if name == 'message.delta':
                compact = {'event': name, 'chars': len(str(event.get('delta') or '')), 'timestamp': event.get('timestamp')}
            else:
                compact = {k: v for k, v in event.items() if k != 'delta'}
            with self.store.lock:
                step_rec.setdefault('provider_events', []).append(compact)
                step_rec['provider_events'] = step_rec['provider_events'][-80:]
                mission = self._mission(mission_id)
                if mission:
                    mission.setdefault('provider_events', []).append(dict(compact, agent_id=agent_id, stage_id=step_rec.get('stage_id')))
                    mission['provider_events'] = mission['provider_events'][-250:]
                self.store.state['metrics']['provider_events'] += 1
                if name.startswith('tool.'):
                    self.store.state['metrics']['provider_tool_events'] += 1
                try:
                    agent = self._agent(agent_id)
                    if event.get('run_id'):
                        agent['provider_run_id'] = event.get('run_id')
                    agent['provider_phase'] = name
                    agent['last_provider_event_at'] = utcnow()
                    if name == 'tool.started':
                        agent['last_tool'] = event.get('tool')
                    elif name in {'run.completed', 'run.failed', 'run.cancelled', 'run.interrupted', 'run.limited', 'run.awaiting_input', 'run.refused'}:
                        agent['last_tool'] = None
                except Exception:
                    pass
                # Avoid a disk fsync per token chunk; only lifecycle/tool events force persistence here.
                if name != 'message.delta':
                    self.store.save()
            if name == 'run.started':
                self.store.event('STARNET', f'{agent_id} native run started', mission_id, provider_run_id=event.get('run_id'))
            elif name == 'tool.started':
                self.store.event('STARNET_TOOL', f"{agent_id} started {event.get('tool', 'tool')}", mission_id, provider_run_id=event.get('run_id'), tool=event.get('tool'), call_id=event.get('call_id'))
            elif name == 'tool.completed':
                self.store.event('STARNET_TOOL', f"{agent_id} completed {event.get('tool', 'tool')}", mission_id, provider_run_id=event.get('run_id'), tool=event.get('tool'), error=bool(event.get('error')), duration_ms=event.get('duration_ms'))
            elif name in {'run.completed', 'run.failed', 'run.cancelled', 'run.interrupted', 'run.limited', 'run.awaiting_input', 'run.refused'}:
                self.store.event('STARNET', f'{agent_id} native run terminal: {name}', mission_id, provider_run_id=event.get('run_id'))
        return sink

    def _cancel_check(self, mission_id: str):
        def check():
            with self.store.lock:
                mission = self._mission(mission_id)
                return bool(mission and mission.get('cancel_requested'))
        return check

    def _live_research_capable(self) -> bool:
        """Whether current provider path can produce host-observed public-web evidence."""
        if self.provider.name == 'starnet':
            return True
        if self.provider.name == 'ollama' and bool(getattr(self.host_tools, 'web_enabled', False)):
            return True
        return False

    def _requires_ollama_host_web_evidence(self, mission: Dict[str, Any], agent_id: str, stage: Dict[str, Any] | None = None) -> bool:
        """Require deterministic host-web evidence only where a stage truly needs first-pass research."""
        if agent_id != 'oracle' or self.provider.name != 'ollama':
            return False
        if not bool(getattr(self.host_tools, 'web_enabled', False)):
            return False
        workflow_id = str(mission.get('workflow_id') or '')
        pack_id = str((mission.get('workflow_pack') or {}).get('pack_id') or '')
        stage_id = str((stage or {}).get('id') or '')
        # The buyer-scout VERIFY stage already has discovery evidence in the physical workspace
        # and may request narrow fresh host_actions itself. Forcing the generic discovery
        # fallback again here duplicated the same three searches every run.
        if workflow_id == 'active_cash_buyer_scout':
            return stage_id == 'discover'
        return workflow_id in {'price_marketing_scout', 'passive_income_factory', 'passive_distribution_prep'} or pack_id == 'money_opportunity_scout'

    @staticmethod
    def _has_successful_host_web_result(results) -> bool:
        for row in results or []:
            if not isinstance(row, dict) or not row.get('ok'):
                continue
            tool = str(row.get('tool') or '').strip().lower()
            if tool == 'web.search':
                if any(isinstance(x, dict) and str(x.get('url') or '').strip() for x in (row.get('results') or [])):
                    return True
            elif tool == 'web.fetch':
                if str(row.get('url') or '').strip() and str(row.get('content') or '').strip():
                    return True
        return False


    @staticmethod
    def _normalize_passive_output_aliases(mission: Dict[str, Any], stage_id: str, payload: Dict[str, Any]) -> tuple[Dict[str, Any], int]:
        """Compatibility bridge for small local models that emit file maps under summary/output."""
        workflow_id = str(mission.get('workflow_id') or '')
        if workflow_id not in {'passive_income_factory', 'content_affiliate_pilot'}:
            return payload, 0
        if not isinstance(payload, dict) or payload.get('writes'):
            return payload, 0
        candidates = []
        direct = payload.get('output')
        if isinstance(direct, dict):
            candidates.append(direct)
        summary = payload.get('summary')
        if isinstance(summary, dict):
            nested = summary.get('output')
            if isinstance(nested, dict):
                candidates.append(nested)
            candidates.append(summary)
        if workflow_id == 'content_affiliate_pilot':
            allowed = {
                'output/guide.md', 'output/social_post_1.md', 'output/social_post_2.md',
                'output/tracking_plan.md', 'output/publishing_checklist.md',
            } if str(stage_id or '') == 'drafts' else set()
        else:
            allowed = {
                'research': {'intelligence/passive_niche_research.md'},
                'strategy': {'plans/passive_catalog_strategy.md'},
                'production': {
                    'output/product_1.md', 'output/product_1_quick_start.md', 'output/product_1_sales_page.md',
                    'output/product_2.md', 'output/product_2_quick_start.md', 'output/product_2_sales_page.md',
                    'output/lead_magnet.md', 'output/content_cluster.md',
                    'output/fulfillment_plan.md', 'output/storefront_bundle.md',
                },
            }.get(str(stage_id or ''), set())
        if not allowed:
            return payload, 0
        normalized=[]
        seen=set()
        for mapping in candidates:
            for raw_path, content in mapping.items():
                if not isinstance(content,str) or not content.strip():
                    continue
                path=str(raw_path or '').replace('\\','/').lstrip('./')
                if '/' not in path:
                    if workflow_id == 'content_affiliate_pilot' or stage_id == 'production':
                        path=f'output/{path}'
                    elif stage_id == 'research':
                        path=f'intelligence/{path}'
                    elif stage_id == 'strategy':
                        path=f'plans/{path}'
                if path not in allowed or path in seen:
                    continue
                seen.add(path)
                normalized.append({'path':path,'content':content})
        if normalized:
            payload=dict(payload)
            payload['writes']=normalized
        return payload, len(normalized)


    def _recent_buyer_exclusions(self, *, hours: int = 72, limit: int = 24) -> list[str]:
        """Return recently seen buyer organizations so hourly discovery avoids repeat research."""
        db = self.store.path.parent / 'buyer_scout.sqlite3'
        if not db.is_file():
            return []
        cutoff = (datetime.now(timezone.utc) - timedelta(hours=max(1, int(hours)))).isoformat()
        try:
            con = sqlite3.connect(str(db), timeout=0.5)
            try:
                rows = con.execute(
                    'SELECT buyer_name FROM buyer_scout_candidates WHERE updated_at >= ? ORDER BY updated_at DESC LIMIT ?',
                    (cutoff, max(1, min(100, int(limit)))),
                ).fetchall()
            finally:
                con.close()
        except Exception:
            return []
        out = []
        seen = set()
        for row in rows:
            name = ' '.join(str(row[0] or '').split()).strip()
            key = re.sub(r'[^a-z0-9]+', ' ', name.lower()).strip()
            if not name or not key or key in seen:
                continue
            seen.add(key)
            out.append(name[:120])
        return out

    @staticmethod
    def _fallback_web_search_actions(mission: Dict[str, Any]) -> list[Dict[str, Any]]:
        """Host-owned bounded research fallback for small local models.

        Direct Ollama models can fail to emit a host_actions envelope even after being
        explicitly asked. When live local research is already enabled by the operator,
        ULTRON may issue a few read-only public search queries derived from the workflow
        itself. This never performs mutation, login, messaging, purchasing, or publishing.
        """
        workflow_id = str(mission.get('workflow_id') or '')
        pack_id = str((mission.get('workflow_pack') or {}).get('pack_id') or '')
        title = ' '.join(str(mission.get('title') or '').split())[:160]
        brief = ' '.join(str(mission.get('brief') or '').split())[:260]
        kind = workflow_id or pack_id

        if kind == 'active_cash_buyer_scout':
            params = (mission.get('workflow_pack') or {}).get('params') or {}
            mission_query = ' '.join(str(params.get('query') or '').split())[:500]
            buyer_types = ' '.join(str(params.get('buyer_types') or '').split())[:240]
            combined_lower = (mission_query + ' ' + buyer_types).lower()
            broad_cash = any(marker in combined_lower for marker in (
                'first cash bridge', 'zero-upfront', 'free application', 'free-to-apply',
                'freelance', 'agency overflow', 'small-business requests',
            ))
            life_terms = sum(term in combined_lower for term in (
                'life-science', 'life science', 'biotech', 'pharma', 'cro', 'cdmo',
                'payer', 'pbm', 'specialty pharmacy', 'market access',
            ))
            # Specialized mode is explicit, or strongly life-science-dominant without broad
            # first-cash language. Merely preferring biotech/pharma inside a broad cash prompt
            # must not collapse the whole search into pharma news.
            life_science = any(marker in combined_lower for marker in (
                'life-science hourly prospecting', 'life science hourly prospecting',
                'life-science only', 'life science only', 'life-science b2b scout',
            )) or (life_terms >= 3 and not broad_cash)
            if life_science:
                # Rotate trigger families by UTC hour so an hourly scout does not repeat the
                # identical search forever. Avoid a bare year token because HTML search engines
                # can over-weight it and return generic calendar/year pages.
                try:
                    rotation = int(str(utcnow())[11:13]) % 6
                except Exception:
                    rotation = 0
                query_sets = [
                    [
                        'biotech FDA approval',
                        'pharma commercial launch',
                        'biotech phase 3 results',
                    ],
                    [
                        'pharma licensing partnership',
                        'biotech acquisition funding',
                        'pharma business development licensing',
                    ],
                    [
                        'CRO CDMO expansion',
                        'biotech CRO partnership clinical trial',
                        'CDMO manufacturing expansion',
                    ],
                    [
                        'specialty pharmacy partnership contract',
                        'PBM formulary contract',
                        'payer pharmaceutical reimbursement partnership',
                    ],
                    [
                        'pharma market access pricing contracting',
                        'pharma rebate gross to net',
                        'pharma commercialization market access',
                    ],
                    [
                        'pharma executive appointment market access',
                        'life science procurement outsourcing partnership',
                        'life science services client partnership',
                    ],
                ]
                queries = query_sets[rotation]
            else:
                # Zero-upfront mode searches explicit current buyer/hiring intent rather than generic company triggers.
                # Broad first-cash mode must search for explicit buyer/hiring intent, not
                # Commander labels such as "FIRST CASH BRIDGE" (which search engines can
                # misread as dictionary vocabulary). Keep queries concrete and action-oriented.
                try:
                    rotation = int(str(utcnow())[11:13]) % 6
                except Exception:
                    rotation = 0
                query_sets = [
                    [
                        'site:jobs.lever.co remote research contract',
                        'site:job-boards.greenhouse.io remote research contract',
                        '"remote contract research analyst" apply hiring',
                    ],
                    [
                        'site:jobs.ashbyhq.com remote content contract',
                        'site:jobs.lever.co remote content editor contract',
                        '"remote freelance content editor" apply hiring',
                    ],
                    [
                        'site:job-boards.greenhouse.io remote sales operations contract',
                        'site:jobs.ashbyhq.com remote operations contract',
                        '"remote contract spreadsheet data cleanup" apply hiring',
                    ],
                    [
                        'site:jobs.smartrecruiters.com remote lead generation contract',
                        'site:apply.workable.com remote market research contract',
                        'site:jobs.jobvite.com remote research marketing contract',
                    ],
                    [
                        'site:jobs.lever.co remote presentation document contract',
                        'site:job-boards.greenhouse.io remote copywriter content contract',
                        'site:jobs.ashbyhq.com remote research operations contract',
                    ],
                    [
                        'site:apply.workable.com remote data analyst contract',
                        'site:jobs.smartrecruiters.com remote content operations contract',
                        'site:jobs.lever.co remote AI research contract',
                    ],
                ]
                queries = query_sets[rotation]
        elif kind == 'passive_income_factory':
            # Use concrete commercial-intent probes rather than Commander instructions.
            # Instruction verbs such as "Choose" can dominate HTML search ranking and
            # produce dictionary pages instead of buyer-demand evidence.
            queries = [
                'B2B sales prospecting lead qualification spreadsheet template digital download pricing',
                'consultant client discovery interview research toolkit template digital product pricing',
                'procurement vendor evaluation scorecard template digital download pricing',
                'competitive intelligence market research brief template B2B digital product pricing',
            ]
        elif kind == 'passive_distribution_prep':
            queries = [
                'Stripe Payment Links pricing Wix digital products delivery official',
                'Payhip pricing digital downloads Ko-fi shop fees official',
                'Gumroad pricing digital products Lemon Squeezy pricing official',
            ]
        elif kind == 'price_marketing_scout':
            params = (mission.get('workflow_pack') or {}).get('params') or {}
            area = ' '.join(str(params.get('area') or 'St. Petersburg, FL').split())[:140]
            categories = ' '.join(str(params.get('categories') or 'restaurants, salons/barbers, specialty retail, repair/service shops, contractors').split())[:260]
            # Never seed local prospect discovery from the mission title (for example
            # "Price Marketing Live Scout") because generic search engines can over-weight
            # the word "Price" and return unrelated price-comparison sites. Ground every
            # fallback query in the actual market + requested business categories.
            queries = [
                f'{area} independent restaurants local business official website contact',
                f'{area} independent salons barbers specialty retail local business official website contact',
                f'{area} independent repair service shops contractors local business official website contact',
            ]
            if categories and categories.lower() not in ' '.join(queries).lower():
                queries[-1] = f'{area} {categories} independent local business official website contact'[:500]
        elif pack_id == 'money_opportunity_scout':
            queries = [
                'remote freelance immediate hire research presentation content editing',
                'small business freelance contractor lead research sales collateral hiring',
                'digital product template demand small business operations',
            ]
        else:
            queries = [f'{title} {brief}'.strip()[:420]]

        out = []
        seen = set()
        max_queries = 4 if kind == 'passive_income_factory' else 3
        for query in queries:
            query = ' '.join(str(query or '').split()).strip()
            if not query or query.lower() in seen:
                continue
            seen.add(query.lower())
            out.append({'tool': 'web.search', 'query': query[:500], 'limit': 8})
            if len(out) >= max_queries:
                break
        return out

    @staticmethod
    def _fallback_web_fetch_actions(search_results: list[Dict[str, Any]], *, max_actions: int = 6) -> list[Dict[str, Any]]:
        """Open a small, diverse set of real result pages after host-owned fallback search.

        Search-result titles are discovery hints, not sufficient evidence. Fetch at most one
        top result per query (three total) and cap returned text so the local 8k context window
        is not flooded by article chrome/navigation.
        """
        actions = []
        seen = set()
        receipts = [x for x in (search_results or []) if isinstance(x, dict) and x.get('ok') and x.get('tool') == 'web.search']
        for rank in range(8):
            for receipt in receipts:
                rows = receipt.get('results') or []
                if rank >= len(rows) or not isinstance(rows[rank], dict):
                    continue
                url = str(rows[rank].get('url') or '').strip()
                low = url.lower()
                if not url or url in seen:
                    continue
                if any(host in low for host in ('bing.com/search', 'bing.com/ck/', 'duckduckgo.com/', 'search.brave.com/')):
                    continue
                parsed = urlparse(url)
                host = (parsed.hostname or '').lower().strip('.')
                path = (parsed.path or '/').strip('/')
                blocked_hosts = (
                    'wikipedia.org', 'britannica.com', 'merriam-webster.com',
                    'dictionary.cambridge.org', 'dictionary.com', 'upwork.com',
                    'fiverr.com', 'etsy.com', 'freelancer.com', 'freelancer.in',
                    'indeed.com', 'linkedin.com',
                )
                if any(host == blocked or host.endswith('.' + blocked) for blocked in blocked_hosts):
                    continue
                # Auto deep-read only pages whose title/path carries useful buyer, hiring,
                # application, or trigger intent. This rejects dictionary pages, generic
                # product/company pages, and staffing-location SEO pages even when Bing ranks
                # them above an actual job/article. The model may still explicitly fetch a
                # different public page later when it has a concrete reason.
                if not path:
                    continue
                title = ' '.join(str(rows[rank].get('title') or '').lower().split())
                haystack = title + ' ' + path.lower()
                intent_pattern = re.compile(
                    r'\b(?:jobs?|careers?|hiring|apply|application|contracts?|freelance|opening|vacancy|role|request|rfp|projects?|gig|news|press|release|announcement|partnership|funding|launch|trial|approval|acquisition|expansion|licensing|reimbursement)\b',
                    re.I,
                )
                if not intent_pattern.search(haystack):
                    continue
                segments = [seg for seg in path.lower().split('/') if seg]
                if len(segments) <= 1 and any(token in path.lower() for token in ('jobs', 'careers', 'remote-jobs', 'search')):
                    continue
                if any(seg in ('locations', 'our-locations', 'offices', 'office') for seg in segments) and not any(seg in path.lower() for seg in ('job', 'career', 'apply')):
                    continue
                seen.add(url)
                actions.append({'tool': 'web.fetch', 'url': url, 'max_chars': 4000})
                if len(actions) >= max(1, min(8, int(max_actions))):
                    return actions
        return actions

    @staticmethod
    def _compact_host_results_for_prompt(results: list[Dict[str, Any]]) -> list[Dict[str, Any]]:
        """Keep host evidence useful while staying inside small local-model context windows."""
        compact = []
        for row in results or []:
            if not isinstance(row, dict):
                continue
            tool = str(row.get('tool') or '')
            item = {'tool': tool, 'ok': bool(row.get('ok'))}
            if tool == 'web.search':
                item['query'] = str(row.get('query') or '')[:500]
                item['source'] = str(row.get('source') or '')[:80]
                slim = []
                for hit in (row.get('results') or [])[:4]:
                    if not isinstance(hit, dict):
                        continue
                    h = {
                        'title': str(hit.get('title') or '')[:220],
                        'url': str(hit.get('url') or '')[:700],
                    }
                    if hit.get('published_at'):
                        h['published_at'] = str(hit.get('published_at'))[:120]
                    slim.append(h)
                item['results'] = slim
            elif tool == 'web.fetch':
                item['url'] = str(row.get('url') or '')[:900]
                if row.get('ok'):
                    item['content'] = str(row.get('content') or '')[:1800]
                elif row.get('error'):
                    item['error'] = str(row.get('error'))[:300]
            else:
                for key in ('path','error','stdout','stderr'):
                    if row.get(key):
                        item[key] = str(row.get(key))[:800]
            compact.append(item)
            if len(compact) >= 12:
                break
        return compact

    def _canonicalize_empty_cash_json_payload(self, mission: Dict[str, Any], stage_id: str, payload: Dict[str, Any]):
        """Repair only clearly-empty malformed cash-scout JSON writes.

        Small local models sometimes emit literal \\n escapes or unescaped prose quotes inside an
        otherwise empty JSON structure. For empty runs there are no buyer facts to reconstruct,
        so canonicalizing the known empty contract is safe and prevents pointless QA loops.
        Non-empty malformed evidence is never guessed or repaired here.
        """
        if str(mission.get('workflow_id') or '') != 'active_cash_buyer_scout':
            return payload, 0
        contracts = {
            'discover': ('intelligence/buyer_discovery.json', ('candidates',)),
            'qualify': ('plans/buyer_qualification.json', ('qualified', 'watchlist')),
            'verify': ('intelligence/buyer_verification.json', ('verifications',)),
            'shortlist': ('output/buyer_shortlist.json', ('qualified', 'watchlist')),
        }
        spec = contracts.get(str(stage_id or ''))
        if not spec:
            return payload, 0
        expected_path, empty_keys = spec
        writes = payload.get('writes') or []
        if not isinstance(writes, list):
            return payload, 0
        changed = 0
        out_writes = []
        for write in writes:
            if not isinstance(write, dict) or str(write.get('path') or '').replace('\\','/') != expected_path:
                out_writes.append(write)
                continue
            content = str(write.get('content') or '')
            try:
                parsed = json.loads(content)
                if isinstance(parsed, dict):
                    normalized = dict(write)
                    normalized['content'] = json.dumps(parsed, ensure_ascii=False, indent=2)
                    out_writes.append(normalized)
                    continue
            except Exception:
                pass
            clearly_empty = all(
                re.search(r'"' + re.escape(key) + r'"\s*:\s*\[\s*\]', content, re.I | re.S)
                for key in empty_keys
            )
            if not clearly_empty:
                out_writes.append(write)
                continue
            if stage_id == 'discover':
                body = {
                    'candidates': [],
                    'search_summary': 'No qualified opportunities retained. The model emitted malformed empty discovery JSON; authoritative search details remain in the host-tool audit and stage artifact.',
                }
            elif stage_id == 'qualify':
                body = {'qualified': [], 'watchlist': [], 'skips': []}
            elif stage_id == 'verify':
                body = {'verifications': []}
            else:
                body = {'qualified': [], 'watchlist': [], 'skips': []}
            normalized = dict(write)
            normalized['content'] = json.dumps(body, ensure_ascii=False, indent=2)
            out_writes.append(normalized)
            changed += 1
        if not changed:
            return payload, 0
        out = dict(payload)
        out['writes'] = out_writes
        return out, changed

    def _sanitize_cash_shortlist_payload(self, mission: Dict[str, Any], stage_id: str, payload: Dict[str, Any]):
        """Deterministically demote unsupported cash-scout rows before they reach QA.

        The model may occasionally retain a weak row in qualified/watchlist even after
        verification disproves the opening or application path. Fixing that at the payload
        boundary prevents pointless QA revision loops while preserving the rejected row in
        skips for auditability. The sanitization happens before agent writes are executed, so
        tracked-write hashes remain internally consistent.
        """
        if str(mission.get('workflow_id') or '') != 'active_cash_buyer_scout' or str(stage_id or '') != 'shortlist':
            return payload, 0
        writes = payload.get('writes') or []
        if not isinstance(writes, list):
            return payload, 0
        changed = 0
        new_writes = []
        empty_upstream = False
        upstream_skips = []
        allowed_names = set()
        discovery_names = set()
        verification_names = set()
        def _buyer_key(value):
            return re.sub(r'[^a-z0-9]+', ' ', str(value or '').lower()).strip()
        try:
            root = self.workspace.root(mission['id'])
            dpath = root / 'intelligence' / 'buyer_discovery.json'
            if dpath.is_file() and dpath.stat().st_size <= 2_000_000:
                ddata = json.loads(dpath.read_text(encoding='utf-8'))
                for row in (ddata.get('candidates') if isinstance(ddata, dict) and isinstance(ddata.get('candidates'), list) else []):
                    if isinstance(row, dict) and _buyer_key(row.get('buyer_name')):
                        discovery_names.add(_buyer_key(row.get('buyer_name')))
            qpath = root / 'plans' / 'buyer_qualification.json'
            if qpath.is_file() and qpath.stat().st_size <= 2_000_000:
                qdata = json.loads(qpath.read_text(encoding='utf-8'))
                if isinstance(qdata, dict):
                    qqualified = qdata.get('qualified') if isinstance(qdata.get('qualified'), list) else []
                    qwatchlist = qdata.get('watchlist') if isinstance(qdata.get('watchlist'), list) else []
                    upstream_skips = qdata.get('skips') if isinstance(qdata.get('skips'), list) else []
                    empty_upstream = not qqualified and not qwatchlist
                    for row in qqualified + qwatchlist:
                        if isinstance(row, dict) and _buyer_key(row.get('buyer_name')):
                            allowed_names.add(_buyer_key(row.get('buyer_name')))
            vpath = root / 'intelligence' / 'buyer_verification.json'
            if vpath.is_file() and vpath.stat().st_size <= 2_000_000:
                vdata = json.loads(vpath.read_text(encoding='utf-8'))
                for row in (vdata.get('verifications') if isinstance(vdata, dict) and isinstance(vdata.get('verifications'), list) else []):
                    if isinstance(row, dict) and _buyer_key(row.get('buyer_name')):
                        verification_names.add(_buyer_key(row.get('buyer_name')))
        except Exception:
            empty_upstream = False
            upstream_skips = []
            allowed_names = set()
            discovery_names = set()
            verification_names = set()
        for write in writes:
            if not isinstance(write, dict) or str(write.get('path') or '').replace('\\','/') != 'output/buyer_shortlist.json':
                new_writes.append(write)
                continue
            try:
                body = json.loads(str(write.get('content') or ''))
            except Exception:
                if empty_upstream:
                    updated = dict(write)
                    updated['content'] = json.dumps({'qualified': [], 'watchlist': [], 'skips': upstream_skips}, ensure_ascii=False, indent=2)
                    new_writes.append(updated)
                    changed += 1
                else:
                    new_writes.append(write)
                continue
            if not isinstance(body, dict):
                new_writes.append(write)
                continue
            skips = list(body.get('skips') or []) if isinstance(body.get('skips'), list) else []
            kept_qualified = []
            kept_watchlist = []
            for bucket, dest in (('qualified', kept_qualified), ('watchlist', kept_watchlist)):
                rows = body.get(bucket) if isinstance(body.get(bucket), list) else []
                for raw in rows:
                    if not isinstance(raw, dict):
                        continue
                    verification = raw.get('verification') if isinstance(raw.get('verification'), dict) else {}
                    contact = raw.get('public_contact') if isinstance(raw.get('public_contact'), dict) else {}
                    sources = raw.get('sources') if isinstance(raw.get('sources'), list) else []
                    contact_ok = bool(str(contact.get('url') or '').strip() or str(contact.get('reference') or '').strip())
                    source_ok = bool(sources)
                    current = verification.get('current_open_verification')
                    zero = verification.get('zero_upfront_verification')
                    app = verification.get('application_path_verification')
                    name_key = _buyer_key(raw.get('buyer_name'))
                    lineage_ok = bool(
                        name_key
                        and name_key in discovery_names
                        and name_key in allowed_names
                        and name_key in verification_names
                    )
                    if bucket == 'qualified':
                        supported = lineage_ok and source_ok and contact_ok and current is True and zero is True and app is True
                    else:
                        supported = lineage_ok and source_ok and contact_ok and current is not False and zero is not False and app is not False
                    if supported:
                        dest.append(raw)
                        continue
                    demoted = dict(raw)
                    demoted['classification'] = 'Skip'
                    notes = demoted.get('host_notes') if isinstance(demoted.get('host_notes'), list) else []
                    notes = list(notes)
                    notes.append('host sanitizer demoted row: missing/failed current-open, zero-upfront, source, or public application-path evidence')
                    demoted['host_notes'] = notes
                    skips.append(demoted)
                    changed += 1
            body['qualified'] = kept_qualified
            body['watchlist'] = kept_watchlist
            body['skips'] = skips
            updated = dict(write)
            updated['content'] = json.dumps(body, ensure_ascii=False, indent=2)
            new_writes.append(updated)
        if not changed:
            return payload, 0
        out = dict(payload)
        out['writes'] = new_writes
        return out, changed

    def step(self, mission_id: str) -> Dict[str, Any]:
        with self.store.lock:
            mission = self._mission(mission_id)
            if not mission:
                raise KeyError(mission_id)
            if mission.get('cancel_requested'):
                self._cancel_locked(mission)
                return {'terminal': True, 'mission': mission}
            if mission['status'] in {'COMPLETE', 'FAILED', 'CANCELLED'}: