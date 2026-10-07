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
from .passive_phase_quality import evaluate_passive_phase, passive_research_source_candidates, materialize_passive_research, sanitize_passive_strategy_text, semantic_revise_is_wrong_phase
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

    @staticmethod
    def _bounded_state_text(value, limit: int) -> str:
        text = str(value or '')
        if len(text) <= limit:
            return text
        return text[:limit] + '\n...[terminal mission history truncated; full artifacts/evidence remain in workspace]'

    def _compact_terminal_mission_state(self, mission: Dict[str, Any]) -> None:
        """Shrink redundant terminal history without touching active/recoverable missions.

        Workspace artifacts, manifests, tool-write hashes, evidence references, approvals,
        worker identity, token counts, timestamps, and short summaries remain available.
        Large provider/tool payloads duplicated in state.json are reduced after terminal state.
        """
        if str(mission.get('status') or '') not in {'COMPLETE', 'FAILED', 'CANCELLED'}:
            return
        for step in mission.get('steps') or []:
            if step.get('raw_output'):
                step['raw_output'] = self._bounded_state_text(step.get('raw_output'), 4000)
            if step.get('output'):
                step['output'] = self._bounded_state_text(step.get('output'), 6000)
            step.pop('host_tool_results', None)
            step.pop('provider_metadata', None)
            if isinstance(step.get('provider_events'), list):
                step['provider_events'] = step['provider_events'][-10:]
            qa = step.get('qa')
            if isinstance(qa, dict):
                compact_qa = {
                    k: qa.get(k) for k in ('decision', 'semantic_decision', 'wrong_phase_semantic_override') if k in qa
                }
                compact_qa['reasons'] = [self._bounded_state_text(x, 500) for x in (qa.get('reasons') or [])[:8]]
                compact_qa['instructions'] = self._bounded_state_text(qa.get('instructions'), 2000)
                compact_qa['inspected_paths'] = list(qa.get('inspected_paths') or [])[:30]
                step['qa'] = compact_qa

        compact_audit = []
        for row in (mission.get('host_tool_audit') or [])[-60:]:
            if not isinstance(row, dict):
                continue
            keep = {
                k: row.get(k) for k in (
                    'ts', 'agent_id', 'mission_id', 'tier', 'tool', 'grant_id', 'ok',
                    'query', 'url', 'source', 'sha256', 'content_type', 'truncated',
                    'max_chars', 'host_fallback', 'host_deep_read', 'error'
                ) if k in row
            }
            if 'query' in keep:
                keep['query'] = self._bounded_state_text(keep['query'], 500)
            if 'error' in keep:
                keep['error'] = self._bounded_state_text(keep['error'], 800)
            if isinstance(row.get('results'), list):
                keep['results'] = [
                    {k: item.get(k) for k in ('title', 'url') if k in item}
                    for item in row['results'][:8] if isinstance(item, dict)
                ]
            if isinstance(row.get('content'), str):
                keep['content_preview'] = self._bounded_state_text(row.get('content'), 800)
            compact_audit.append(keep)
        mission['host_tool_audit'] = compact_audit
        if isinstance(mission.get('provider_events'), list):
            mission['provider_events'] = mission['provider_events'][-40:]
        if isinstance(mission.get('power_history'), list):
            mission['power_history'] = mission['power_history'][-30:]
        if isinstance(mission.get('memory_candidates'), list):
            mission['memory_candidates'] = mission['memory_candidates'][-10:]
        mission['state_history_compacted'] = True

    @staticmethod
    def _revision_route(mission: Dict[str, Any], workflow: Dict[str, Any], stage: Dict[str, Any], decision: Dict[str, Any]) -> str | None:
        """Route QA revisions to the stage that can actually repair the defect."""
        default_route = stage.get('on_revise') or WorkflowEngine._next_stage_id(workflow, str(stage.get('id') or ''))
        if str(mission.get('workflow_id') or '') != 'content_affiliate_pilot' or str(stage.get('id') or '') != 'qa':
            return default_route
        reasons = ' '.join(str(x) for x in (decision.get('reasons') or []))
        issue_text = (str(decision.get('instructions') or '') + ' ' + reasons).lower()
        evidence_terms = (
            'citation', 'citations', 'source', 'sources', 'evidence', 'unsupported claim',
            'validate statistics', 'indexed', 'verification', 'verify claim', 'substantiat'
        )
        strategy_terms = ('primary cta', 'multiple competing primary cta', 'search intent', 'audience problem')
        if any(term in issue_text for term in evidence_terms):
            return 'research'
        if any(term in issue_text for term in strategy_terms):
            return 'strategy'
        return default_route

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
                self._compact_terminal_mission_state(mission)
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
        if workflow_id == 'direct_employer_application':
            return stage_id == 'verify_role'
        if workflow_id == 'content_affiliate_pilot':
            return stage_id == 'research'
        return workflow_id in {'price_marketing_scout', 'passive_income_factory', 'passive_distribution_prep'} or pack_id == 'money_opportunity_scout'

    @staticmethod
    def _should_auto_deep_read(mission: Dict[str, Any], stage: Dict[str, Any] | None = None) -> bool:
        workflow_id = str(mission.get('workflow_id') or '')
        stage_id = str((stage or {}).get('id') or '')
        if workflow_id == 'active_cash_buyer_scout':
            return stage_id == 'discover'
        if workflow_id == 'content_affiliate_pilot':
            return stage_id == 'research'
        if workflow_id in {'passive_income_factory', 'passive_distribution_prep'}:
            return stage_id == 'research'
        return False

    @staticmethod
    def _has_successful_host_web_result(results) -> bool:
        for row in results or []:
            if not isinstance(row, dict) or not row.get('ok'):
                continue
            tool = str(row.get('tool') or '').strip().lower()
            if tool == 'web.search':
                if any(isinstance(x, dict) and str(x.get('url') or '').strip() for x in (row.get('results') or [])):
                    return True
            elif tool in {'jobfeed.search', 'ats.search'}:
                if any(isinstance(x, dict) and str(x.get('url') or '').strip() for x in (row.get('jobs') or [])):
                    return True
            elif tool == 'web.fetch':
                if str(row.get('url') or '').strip() and str(row.get('content') or '').strip():
                    return True
        return False


    @staticmethod
    def _coerce_alias_file_content(raw_path: str, content: Any) -> str | None:
        """Recover the actual file body from common small-model wrapper shapes."""
        if isinstance(content, str):
            return content if content.strip() else None
        if not isinstance(content, (dict, list)):
            return None
        if isinstance(content, dict):
            for key in ('content', 'body', 'markdown', 'text'):
                value = content.get(key)
                if isinstance(value, str) and value.strip():
                    return value
            nested = content.get('writes')
            if isinstance(nested, dict):
                normalized = str(raw_path or '').replace('\\', '/').lstrip('./')
                basename = normalized.rsplit('/', 1)[-1]
                for key in (normalized, basename):
                    value = nested.get(key)
                    if isinstance(value, str) and value.strip():
                        return value
                if len(nested) == 1:
                    only = next(iter(nested.values()))
                    if isinstance(only, str) and only.strip():
                        return only
            if isinstance(nested, list):
                normalized = str(raw_path or '').replace('\\', '/').lstrip('./')
                basename = normalized.rsplit('/', 1)[-1]
                for row in nested:
                    if not isinstance(row, dict):
                        continue
                    value = row.get('content')
                    path = str(row.get('path') or '').replace('\\', '/').lstrip('./')
                    if (
                        isinstance(value, str)
                        and value.strip()
                        and (path == normalized or path.rsplit('/', 1)[-1] == basename)
                    ):
                        return value
                if len(nested) == 1 and isinstance(nested[0], dict):
                    only = nested[0].get('content')
                    if isinstance(only, str) and only.strip():
                        return only
        return json.dumps(content, ensure_ascii=False, indent=2)

    @staticmethod
    def _normalize_passive_output_aliases(mission: Dict[str, Any], stage_id: str, payload: Dict[str, Any]) -> tuple[Dict[str, Any], int]:
        """Compatibility bridge for small local models that emit noncanonical file maps/wrappers."""
        workflow_id = str(mission.get('workflow_id') or '')
        if workflow_id not in {'passive_income_factory', 'content_affiliate_pilot'}:
            return payload, 0
        if not isinstance(payload, dict):
            return payload, 0
        writes_value = payload.get('writes')
        if isinstance(writes_value, list) and writes_value:
            # A non-empty canonical writes list takes precedence. An empty list is
            # often injected by payload normalization, so keep looking for safe
            # allowlisted alias outputs before deciding there is nothing to write.
            return payload, 0
        candidates = []
        # Small local models sometimes emit {"writes": {"file.md": "content"}}
        # or even {"plans/file.md": {...structured body...}} at the top level instead
        # of the canonical writes array. Treat those shapes as candidate file maps;
        # the exact stage allowlist below still prevents arbitrary writes.
        if isinstance(writes_value, dict) and not ({'path', 'content'} <= set(writes_value)):
            candidates.append(writes_value)
        candidates.append(payload)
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
                content = WorkflowEngine._coerce_alias_file_content(str(raw_path or ''), content)
                if not content:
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
        special_actions = []

        if kind == 'direct_employer_application':
            params = (mission.get('workflow_pack') or {}).get('params') or {}
            source_url = str(params.get('source_url') or '').strip()
            application_url = str(params.get('application_url') or '').strip()
            seen_urls = set()
            for url in (source_url, application_url):
                if not url.startswith(('http://', 'https://')) or url in seen_urls:
                    continue
                seen_urls.add(url)
                special_actions.append({'tool': 'web.fetch', 'url': url[:1000], 'max_chars': 6000})
            queries = []
        elif kind == 'active_cash_buyer_scout':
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
            direct_employer_only = any(marker in combined_lower for marker in (
                'direct employer only', 'direct-employer only', 'ats/career applications',
                'direct free application', 'free-to-apply roles on lever',
            ))
            # Keep life-science first-cash missions inside the sector only when they are
            # not explicitly in direct-employer-only mode. Direct employer mode should
            # search actual ATS role pages across plausible fit categories instead of
            # drifting back into generic biotech/CRO research.
            life_science_cash = broad_cash and life_terms >= 3 and not direct_employer_only
            life_science = any(marker in combined_lower for marker in (
                'life-science hourly prospecting', 'life science hourly prospecting',
                'life-science only', 'life science only', 'life-science b2b scout',
            )) or (life_terms >= 3 and not broad_cash)
            if direct_employer_only:
                try:
                    rotation = int(str(utcnow())[11:13]) % 6
                except Exception:
                    rotation = 0
                feed_query = 'remote AI automation marketing research data operations QA documentation Python JavaScript contract internship'
                query_sets = [
                    [
                        'site:jobs.lever.co remote AI automation contract',
                        'site:job-boards.greenhouse.io remote research data contract',
                    ],
                    [
                        'site:jobs.ashbyhq.com remote AI operations contract',
                        'site:jobs.lever.co remote marketing AI contract',
                    ],
                    [
                        'site:job-boards.greenhouse.io remote QA documentation contract',
                        'site:jobs.lever.co remote Python API contract',
                    ],
                    [
                        'site:apply.workable.com remote research operations contract',
                        'site:jobs.smartrecruiters.com remote data operations contract',
                    ],
                    [
                        'site:jobs.lever.co remote life science research contract',
                        'site:job-boards.greenhouse.io remote biotech operations contract',
                    ],
                    [
                        'site:jobs.ashbyhq.com remote automation internship',
                        'site:jobs.lever.co remote research internship',
                    ],
                ]
                special_actions = [
                    {'tool': 'ats.search', 'query': feed_query, 'limit': 12},
                    {'tool': 'jobfeed.search', 'query': feed_query, 'limit': 8},
                ]
                queries = query_sets[rotation]
            elif life_science_cash:
                try:
                    rotation = int(str(utcnow())[11:13]) % 6
                except Exception:
                    rotation = 0
                feed_query = 'biotech pharma life science clinical CRO specialty pharmacy market access commercial insights research analyst intelligence data operations'
                query_sets = [
                    [
                        'site:jobs.lever.co biotech remote contract research analyst',
                        'site:job-boards.greenhouse.io pharma remote contract market research',
                        '"life sciences" "contract" "competitive intelligence" remote',
                    ],
                    [
                        'site:jobs.ashbyhq.com biotech remote contract operations research',
                        'site:jobs.lever.co pharma remote market access contract analyst',
                        '"biotech" "freelance" "market research" hiring',
                    ],
                    [
                        'site:job-boards.greenhouse.io CRO remote contract research analyst',
                        'site:jobs.lever.co life sciences remote commercial insights contract',
                        '"pharma" "contract" "competitive intelligence analyst" remote',
                    ],
                    [
                        'site:apply.workable.com biotech remote research contract',
                        'site:jobs.smartrecruiters.com pharma remote research contract',
                        '"specialty pharmacy" remote contract analyst research',
                    ],
                    [
                        'site:jobs.lever.co biotech remote content research contract',
                        'site:job-boards.greenhouse.io life science remote data analyst contract',
                        '"life sciences" "consultant" "market intelligence" remote hiring',
                    ],
                    [
                        'site:jobs.ashbyhq.com pharma remote AI workflow contract',
                        'site:jobs.lever.co biotech remote sales operations contract',
                        '"CRO" "contract" "market intelligence" remote',
                    ],
                ]
                special_actions = [
                    {'tool': 'ats.search', 'query': feed_query, 'limit': 12},
                    {'tool': 'jobfeed.search', 'query': feed_query, 'limit': 8},
                ]
                queries = query_sets[rotation][:2]
            elif life_science:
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

        out = list(special_actions)
        seen = {str(x.get('query') or '').strip().lower() for x in special_actions if isinstance(x, dict)}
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

        # Direct ATS results are stronger than search-engine snippets. Open the top
        # employer-controlled role pages first so ORACLE sees real job content and
        # application URLs before deciding whether a role qualifies.
        ats_receipts = [
            x for x in (search_results or [])
            if isinstance(x, dict) and x.get('ok') and x.get('tool') == 'ats.search'
        ]
        for rank in range(8):
            for receipt in ats_receipts:
                rows = receipt.get('jobs') or []
                if rank >= len(rows) or not isinstance(rows[rank], dict):
                    continue
                url = str(rows[rank].get('url') or rows[rank].get('application_url') or '').strip()
                if not url or url in seen:
                    continue
                try:
                    parsed = urlparse(url)
                    host = (parsed.hostname or '').lower().strip('.')
                except Exception:
                    continue
                if not host or not any(
                    host == allowed or host.endswith('.' + allowed)
                    for allowed in ('jobs.lever.co', 'job-boards.greenhouse.io', 'boards.greenhouse.io')
                ):
                    continue
                seen.add(url)
                actions.append({'tool': 'web.fetch', 'url': url, 'max_chars': 5000})
                if len(actions) >= max(1, min(8, int(max_actions))):
                    return actions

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
            if tool in {'jobfeed.search', 'ats.search'}:
                item['query'] = str(row.get('query') or '')[:500]
                item['source'] = str(row.get('source') or '')[:80]
                if tool == 'ats.search':
                    item['boards_scanned'] = int(row.get('boards_scanned') or 0)
                slim = []
                for hit in (row.get('jobs') or [])[:8]:
                    if not isinstance(hit, dict):
                        continue
                    slim.append({
                        'provider': str(hit.get('provider') or '')[:40],
                        'company': str(hit.get('company') or '')[:180],
                        'title': str(hit.get('title') or '')[:220],
                        'url': str(hit.get('url') or '')[:700],
                        'application_url': str(hit.get('application_url') or '')[:700],
                        'sector': str(hit.get('sector') or '')[:120],
                        'direct_ats': bool(hit.get('direct_ats')),
                        'published_at': str(hit.get('published_at') or '')[:100],
                        'job_type': str(hit.get('job_type') or '')[:140],
                        'location': str(hit.get('location') or '')[:180],
                        'excerpt': str(hit.get('excerpt') or '')[:500],
                    })
                item['jobs'] = slim
            elif tool == 'web.search':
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

    def _sanitize_cash_discovery_payload(self, mission: Dict[str, Any], stage_id: str, payload: Dict[str, Any]):
        """Require host-opened source and application URLs for every discovered buyer."""
        if str(mission.get('workflow_id') or '') != 'active_cash_buyer_scout' or str(stage_id or '') != 'discover':
            return payload, 0
        writes = payload.get('writes') or []
        if not isinstance(writes, list):
            return payload, 0
        def norm_url(value):
            raw = str(value or '').strip()
            try:
                parsed = urlparse(raw)
            except Exception:
                return ''
            if parsed.scheme not in {'http','https'} or not parsed.netloc:
                return ''
            path = (parsed.path or '').rstrip('/')
            query = ('?' + parsed.query) if parsed.query else ''
            return f'{parsed.scheme.lower()}://{parsed.netloc.lower()}{path}{query}'
        fetched = set()
        for row in mission.get('host_tool_audit') or []:
            if not isinstance(row, dict) or str(row.get('tool') or '') != 'web.fetch' or not row.get('ok'):
                continue
            url = norm_url(row.get('url'))
            if url:
                fetched.add(url)
        changed = 0
        new_writes = []
        for write in writes:
            if not isinstance(write, dict) or str(write.get('path') or '').replace('\\','/') != 'intelligence/buyer_discovery.json':
                new_writes.append(write)
                continue
            try:
                body = json.loads(str(write.get('content') or ''))
            except Exception:
                new_writes.append(write)
                continue
            if not isinstance(body, dict) or not isinstance(body.get('candidates'), list):
                new_writes.append(write)
                continue
            kept = []
            rejected = list(body.get('host_rejections') or []) if isinstance(body.get('host_rejections'), list) else []
            for candidate in body.get('candidates') or []:
                if not isinstance(candidate, dict):
                    changed += 1
                    continue
                sources = [norm_url(x) for x in (candidate.get('sources') if isinstance(candidate.get('sources'), list) else [])]
                sources = [x for x in sources if x]
                contact = candidate.get('public_contact') if isinstance(candidate.get('public_contact'), dict) else {}
                contact_url = norm_url(contact.get('url'))
                source_ok = bool(sources and any(x in fetched for x in sources))
                contact_ok = bool(contact_url and contact_url in fetched)
                if source_ok and contact_ok:
                    kept.append(candidate)
                    continue
                rejected.append({
                    'buyer_name': str(candidate.get('buyer_name') or 'UNKNOWN')[:200],
                    'reason': 'host rejected discovery row: claimed source and application/contact URL were not both successfully opened',
                    'source_opened': source_ok,
                    'application_opened': contact_ok,
                })
                changed += 1
            body['candidates'] = kept
            body['host_rejections'] = rejected
            updated = dict(write); updated['content'] = json.dumps(body, ensure_ascii=False, indent=2); new_writes.append(updated)
        if not changed:
            return payload, 0
        out = dict(payload); out['writes'] = new_writes
        return out, changed

    def _sanitize_cash_lineage_payload(self, mission: Dict[str, Any], stage_id: str, payload: Dict[str, Any]):
        """Enforce buyer identity lineage for QUALIFY and VERIFY before any write executes.

        A local model may not introduce a buyer that was absent from the immediately
        preceding evidence-bearing stages. If upstream is empty, downstream must also be
        empty. This is a deterministic host rule, not a prompt-level instruction.
        """
        if str(mission.get('workflow_id') or '') != 'active_cash_buyer_scout' or str(stage_id or '') not in {'qualify', 'verify'}:
            return payload, 0
        writes = payload.get('writes') or []
        if not isinstance(writes, list):
            return payload, 0
        def key(value):
            return re.sub(r'[^a-z0-9]+', ' ', str(value or '').lower()).strip()
        root = self.workspace.root(mission['id'])
        allowed = set()
        target_path = ''
        buckets = ()
        if stage_id == 'qualify':
            src = root / 'intelligence' / 'buyer_discovery.json'
            target_path = 'plans/buyer_qualification.json'
            buckets = ('qualified', 'watchlist')
            try:
                data = json.loads(src.read_text(encoding='utf-8')) if src.is_file() and src.stat().st_size <= 2_000_000 else {}
                for row in data.get('candidates', []) if isinstance(data, dict) and isinstance(data.get('candidates'), list) else []:
                    if isinstance(row, dict) and key(row.get('buyer_name')):
                        allowed.add(key(row.get('buyer_name')))
            except Exception:
                return payload, 0
        else:
            dsrc = root / 'intelligence' / 'buyer_discovery.json'
            qsrc = root / 'plans' / 'buyer_qualification.json'
            target_path = 'intelligence/buyer_verification.json'
            buckets = ('verifications',)
            discovered = set()
            qualified = set()
            try:
                ddata = json.loads(dsrc.read_text(encoding='utf-8')) if dsrc.is_file() and dsrc.stat().st_size <= 2_000_000 else {}
                qdata = json.loads(qsrc.read_text(encoding='utf-8')) if qsrc.is_file() and qsrc.stat().st_size <= 2_000_000 else {}
                for row in ddata.get('candidates', []) if isinstance(ddata, dict) and isinstance(ddata.get('candidates'), list) else []:
                    if isinstance(row, dict) and key(row.get('buyer_name')):
                        discovered.add(key(row.get('buyer_name')))
                for bucket in ('qualified', 'watchlist'):
                    for row in qdata.get(bucket, []) if isinstance(qdata, dict) and isinstance(qdata.get(bucket), list) else []:
                        if isinstance(row, dict) and key(row.get('buyer_name')):
                            qualified.add(key(row.get('buyer_name')))
                allowed = discovered & qualified
            except Exception:
                return payload, 0
        changed = 0
        new_writes = []
        for write in writes:
            if not isinstance(write, dict) or str(write.get('path') or '').replace('\\','/') != target_path:
                new_writes.append(write)
                continue
            try:
                body = json.loads(str(write.get('content') or ''))
            except Exception:
                if not allowed:
                    body = {'qualified': [], 'watchlist': [], 'skips': []} if stage_id == 'qualify' else {'verifications': []}
                    updated = dict(write); updated['content'] = json.dumps(body, ensure_ascii=False, indent=2)
                    new_writes.append(updated); changed += 1
                    continue
                new_writes.append(write); continue
            if not isinstance(body, dict):
                new_writes.append(write); continue
            if stage_id == 'qualify':
                skips = list(body.get('skips') or []) if isinstance(body.get('skips'), list) else []
                for bucket in ('qualified', 'watchlist'):
                    kept = []
                    for row in body.get(bucket, []) if isinstance(body.get(bucket), list) else []:
                        if isinstance(row, dict) and key(row.get('buyer_name')) in allowed:
                            kept.append(row)
                        else:
                            if isinstance(row, dict):
                                bad = dict(row); bad['classification'] = 'Skip'; bad['host_lineage_reason'] = 'buyer absent from discovery'; skips.append(bad)
                            changed += 1
                    body[bucket] = kept
                body['skips'] = skips
            else:
                kept = []
                for row in body.get('verifications', []) if isinstance(body.get('verifications'), list) else []:
                    if isinstance(row, dict) and key(row.get('buyer_name')) in allowed:
                        kept.append(row)
                    else:
                        changed += 1
                body['verifications'] = kept
            updated = dict(write); updated['content'] = json.dumps(body, ensure_ascii=False, indent=2); new_writes.append(updated)
        if not changed:
            return payload, 0
        out = dict(payload); out['writes'] = new_writes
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
                return {'terminal': True, 'mission': mission}
            if mission.get('status') == 'AWAITING_APPROVAL':
                return {'terminal': True, 'awaiting_approval': True, 'mission': mission}
            if mission.get('status') in {'AWAITING_ACTION_APPROVAL','ACTION_REVIEW'}:
                return {'terminal': True, 'awaiting_action_approval': True, 'mission': mission}
            if mission.get('step_in_progress'):
                raise RuntimeError('a stage is already running for this mission')
            self._budget_preflight_locked(mission)
            mission['step_in_progress'] = True
            mission['recovery_required'] = False
            if not mission.get('started_at'):
                mission['started_at'] = utcnow()
                self.store.event('MISSION', f"{mission['title']} started", mission_id)
            mission['status'] = 'RUNNING' if mission.get('run_mode') == 'auto' else 'PAUSED'
            stage_id = mission.get('next_stage_id')
            workflow = self.workflows.get(mission['workflow_id'])
            stage = next((s for s in workflow['stages'] if s['id'] == stage_id), None)
            if not stage:
                raise RuntimeError(f'stage not found: {stage_id}')
            agent_id = stage['agent_id']
            if agent_id == 'shipper':
                approval = mission.get('approval') or {}
                fresh = self._approval_snapshot(mission)
                if approval.get('status') != 'APPROVED' or not self._approval_snapshot_equal(approval.get('snapshot'), fresh):
                    if approval.get('status') == 'APPROVED':
                        approval['status'] = 'STALE'
                        approval['stale_at'] = utcnow()
                        mission['approval'] = approval
                        self.store.state['metrics']['approval_stale'] += 1
                    mission['status'] = 'AWAITING_APPROVAL'
                    mission['step_in_progress'] = False
                    mission['active_agent'] = None
                    self.store.save()
                    self.store.event('APPROVAL', 'approval snapshot is missing or stale; SHIPPING is blocked until re-approved', mission_id)
                    return {'terminal': True, 'awaiting_approval': True, 'mission': mission}
            spec = self.permissions.agent(agent_id)
            self.permissions.require(agent_id, 'model')
            self.permissions.require(agent_id, 'write_run')
            pack_id = str(((mission.get('workflow_pack') or {}).get('pack_id')) or '')
            worker = self.swarm.select(
                mission_id=mission_id, workflow_id=str(mission.get('workflow_id') or ''),
                stage_id=str(stage_id or ''), agent_id=agent_id, pack_id=pack_id,
            ) if self.swarm else {'worker_id': f'{agent_id}_{mission_id[:8]}', 'pool_id': 'role_default', 'model': self.provider.model, 'specialty': '', 'logical_slots': 1, 'slot': 1}
            agent = self._agent(agent_id)
            agent.update(status='WORKING', mission_id=mission_id, step=stage['label'], provider_run_id=None)
            mission['active_agent'] = agent_id
            mission['active_worker'] = worker.get('worker_id')
            attempt = 1 + sum(1 for s in mission['steps'] if s.get('stage_id') == stage_id)
            step_rec = {
                'stage_id': stage_id, 'agent_id': agent_id, 'agent': spec['name'], 'label': stage['label'],
                'worker_id': worker.get('worker_id'), 'worker_pool': worker.get('pool_id'), 'worker_slot': worker.get('slot'), 'worker_model': worker.get('model'),
                'attempt': attempt, 'revision': mission.get('revision_count', 0), 'status': 'RUNNING',
                'started_at': utcnow(), 'completed_at': None, 'output': '', 'raw_output': '', 'artifact': None,
                'tool_actions': [], 'provider_events': [], 'input_tokens': 0, 'output_tokens': 0,
            }
            mission['steps'].append(step_rec)
            self.store.save()
        self.store.event(spec['name'], f"{stage['label'].lower()} started", mission_id, stage_id=stage_id, attempt=attempt)

        try:
            snapshot = self.workspace.snapshot(mission_id, agent_id)
            input_names = [x['path'].split('/', 1)[-1] for x in mission.get('input_files', [])]
            prompt = self._build_prompt(agent_id, mission, stage, snapshot, worker=worker)
            if mission.get('workflow_id') in {'price_marketing_scout', 'active_cash_buyer_scout', 'passive_income_factory', 'passive_distribution_prep'} and not self._live_research_capable():
                label = ('LIVE BUYER SCOUT' if mission.get('workflow_id') == 'active_cash_buyer_scout' else ('PASSIVE INCOME FACTORY' if mission.get('workflow_id') == 'passive_income_factory' else ('PASSIVE DISTRIBUTION PREP' if mission.get('workflow_id') == 'passive_distribution_prep' else 'LIVE SCOUT')))
                raise RuntimeError(
                    f'{label} requires an evidence-capable research path: StarNet with web tools, '
                    'or direct Ollama with ULTRON_LOCAL_WEB_RESEARCH=1. Non-web provider paths are '
                    'blocked to prevent fake prospect/buyer research.'
                )
            provider_context = {
                'agent': spec['name'], 'agent_id': agent_id, 'title': mission['title'], 'brief': mission['brief'],
                'revision': mission.get('revision_count', 0), 'qa_feedback': mission.get('qa_feedback', ''),
                'workspace_snapshot': snapshot, 'input_names': input_names, 'ingestion': mission.get('ingestion', []),
                'mission_id': mission_id, 'workflow_id': mission.get('workflow_id'), 'stage_id': stage_id,
                'worker_id': worker.get('worker_id'), 'worker_pool': worker.get('pool_id'),
                'worker_specialty': worker.get('specialty'), 'model': worker.get('model') or self.provider.model,
                'delivery_recipe_id': mission.get('delivery_recipe_id'),
                'event_sink': self._provider_event_sink(mission_id, step_rec, agent_id),
                'cancel_check': self._cancel_check(mission_id),
            }
            active_power = self.power.effective(agent_id, mission_id)
            step_rec['power_tier'] = active_power.get('tier', 'NORMAL')
            step_rec['power_grant_id'] = active_power.get('id')
            result, payload, host_tool_results = self._generate_with_host_tools(prompt, provider_context, mission, stage, agent_id)
            step_rec['host_tool_results'] = host_tool_results
            if str(mission.get('workflow_id') or '') == 'active_cash_buyer_scout' and stage_id == 'discover':
                searches = []
                opened = []
                failures = []
                for receipt in host_tool_results or []:
                    if not isinstance(receipt, dict):
                        continue
                    tool = str(receipt.get('tool') or '')
                    if tool == 'web.search':
                        searches.append({
                            'query': str(receipt.get('query') or '')[:500],
                            'source': str(receipt.get('source') or '')[:80],
                            'ok': bool(receipt.get('ok')),
                        })
                    elif tool == 'web.fetch':
                        row = {'url': str(receipt.get('url') or '')[:1000], 'ok': bool(receipt.get('ok'))}
                        if receipt.get('ok'):
                            opened.append(row['url'])
                        else:
                            row['error'] = str(receipt.get('error') or '')[:300]
                            failures.append(row)
                existing_summary = payload.get('search_summary')
                payload['search_summary'] = {
                    'model_summary': existing_summary if isinstance(existing_summary, (str, dict)) else '',
                    'searches': searches,
                    'source_urls_opened_successfully': list(dict.fromkeys(x for x in opened if x)),
                    'source_failures': failures,
                }
            payload, host_tool_results, passive_research_materialized = self._prepare_passive_research_materialization(
                mission, stage_id, agent_id, payload, host_tool_results
            )
            step_rec['host_tool_results'] = host_tool_results
            step_rec['passive_research_host_materialized'] = passive_research_materialized
            payload, passive_alias_writes = self._normalize_passive_output_aliases(mission, stage_id, payload)
            step_rec['passive_output_alias_writes'] = passive_alias_writes
            if str(mission.get('workflow_id') or '') in {'active_cash_buyer_scout', 'content_affiliate_pilot'}:
                # Repeating autonomous scouting/content lanes should not create durable
                # cross-mission memory from incidental local-model suggestions. Small models
                # have injected unrelated Stripe/Wix lessons into otherwise unrelated runs.
                payload.pop('memory_candidates', None)
            result, payload, scope_repairs = self._repair_role_scoped_writes(
                prompt, provider_context, mission, stage, agent_id, result, payload
            )
            step_rec['role_scope_write_repair_attempts'] = scope_repairs
            result, payload, required_write_repairs = self._repair_required_stage_write(
                prompt, provider_context, mission, stage, agent_id, result, payload
            )
            step_rec['required_write_repair_attempts'] = required_write_repairs
            payload, discovery_demotions = self._sanitize_cash_discovery_payload(mission, stage_id, payload)
            step_rec['cash_discovery_host_demotions'] = discovery_demotions
            payload, lineage_demotions = self._sanitize_cash_lineage_payload(mission, stage_id, payload)
            step_rec['cash_lineage_host_demotions'] = lineage_demotions
            payload, shortlist_demotions = self._sanitize_cash_shortlist_payload(mission, stage_id, payload)
            step_rec['cash_shortlist_host_demotions'] = shortlist_demotions

            stage_tokens = int(result.input_tokens or 0) + int(result.output_tokens or 0)
            with self.store.lock:
                step_rec['input_tokens'] = int(result.input_tokens or 0)
                step_rec['output_tokens'] = int(result.output_tokens or 0)
                step_rec['provider'] = self.provider.name
                step_rec['provider_model'] = result.metadata.get('model', self.provider.model) if result.metadata else self.provider.model
                step_rec['provider_metadata'] = result.metadata or {}
                mission['tokens_used'] = int(mission.get('tokens_used', 0) or 0) + stage_tokens
                budget = int(mission.get('token_budget', 0) or 0)
                mission['budget_remaining'] = max(0, budget - mission['tokens_used']) if budget > 0 else None
                self.store.state['metrics']['input_tokens'] += int(result.input_tokens or 0)
                self.store.state['metrics']['output_tokens'] += int(result.output_tokens or 0)
                stage_limit = int(mission.get('stage_token_limit', 0) or 0)
                breach = None
                if stage_limit > 0 and stage_tokens > stage_limit:
                    breach = f'stage token limit exceeded ({stage_tokens}/{stage_limit})'
                elif budget > 0 and mission['tokens_used'] > budget:
                    breach = f'mission token budget exceeded ({mission["tokens_used"]}/{budget})'
                if breach:
                    step_rec['raw_output'] = result.text
                    step_rec['status'] = 'FAILED'
                    step_rec['completed_at'] = utcnow()
                    mission['status'] = 'FAILED'
                    mission['error'] = breach
                    mission['completed_at'] = utcnow()
                    mission['active_agent'] = None
                    mission['active_worker'] = None
                    mission['step_in_progress'] = False
                    self._agent(agent_id).update(status='ERROR', mission_id=None, step=None, provider_run_id=None)
                    self.store.state['metrics']['failed'] += 1
                    self.store.state['metrics']['budget_failures'] += 1
                    self.artifacts.write_manifest(mission)
                    self._compact_terminal_mission_state(mission)
                    self.store.save()
                    terminal_mission = mission
                else:
                    terminal_mission = None
            if terminal_mission is not None:
                self.store.event('BUDGET', terminal_mission['error'], mission_id, tokens_used=terminal_mission.get('tokens_used'), token_budget=terminal_mission.get('token_budget'))
                return {'terminal': True, 'mission': terminal_mission, 'error': terminal_mission['error']}

            if agent_id == 'oracle':
                before_sources = len((mission.get('evidence_ledger') or {}).get('sources', []))
                mission['evidence_ledger'] = self.evidence.capture_research(mission, payload, step_rec)
                after_sources = len((mission.get('evidence_ledger') or {}).get('sources', []))
                added_sources = max(0, after_sources - before_sources)
                new_sources = (mission.get('evidence_ledger') or {}).get('sources', [])[before_sources:after_sources]
                added_tool_backed = sum(1 for x in new_sources if x.get('verification') in {'starnet_web_tool_backed_attestation', 'ultron_host_web_tool_backed_attestation'})
                with self.store.lock:
                    self.store.state['metrics']['evidence_sources'] += added_sources
                    self.store.state['metrics']['tool_backed_sources'] += added_tool_backed
                    self.store.save()
            queued_memories = self._queue_memory_candidates(mission, agent_id, stage_id, payload.get('memory_candidates', []))
            requested_external = payload.get('external_actions') or []
            requested_recipes = payload.get('action_recipes') or []
            blocked_external = []
            planned_external = None
            recipe_plan = None
            if requested_recipes:
                if agent_id == 'shipper' and self.external_actions and self.action_recipes:
                    recipe_plan = self.action_recipes.compile(mission, requested_recipes)
                    recipe_actions = self.action_recipes.to_actions(recipe_plan)
                    planned_external = self.external_actions.plan(mission_id, recipe_actions, source='action_recipe')
                    if planned_external.get('actions'):
                        self.workspace.runtime_write_json(mission_id, 'meta/external_recipe_plan.json', recipe_plan)
                        self.workspace.runtime_write_json(mission_id, 'meta/external_action_plan.json', planned_external)
                        with self.store.lock:
                            self.store.state['metrics']['action_recipe_plans'] += 1
                            self.store.save()
                else:
                    blocked_external = requested_recipes if isinstance(requested_recipes, list) else [requested_recipes]
                    self.store.event('POLICY', f'{agent_id} requested action recipe(s); only SHIPPING may compile host-defined recipes after artifact approval', mission_id)
            if requested_external:
                if agent_id == 'shipper' and self.external_actions and self.allow_raw_external_actions and not planned_external:
                    planned_external = self.external_actions.plan(mission_id, requested_external, source='legacy_raw')
                    if planned_external.get('actions'):
                        self.workspace.runtime_write_json(mission_id, 'meta/external_action_plan.json', planned_external)
                else:
                    blocked_external.extend(requested_external if isinstance(requested_external, list) else [requested_external])
                    with self.store.lock:
                        self.store.state['metrics']['raw_external_action_blocks'] += 1
                        self.store.save()
                    self.store.event('POLICY', f'{agent_id} raw external action request blocked; use host-defined action_recipes unless legacy raw actions are explicitly enabled', mission_id)
            if agent_id == 'shipper' and mission.get('delivery_recipe_id') and not requested_recipes:
                raise RuntimeError(f"SHIPPING did not propose the Commander-selected delivery recipe {mission.get('delivery_recipe_id')}")
            writes_for_host = payload.get('writes', [])
            if (
                (mission.get('workflow_pack') or {}).get('pack_id') == 'passive_income_factory'
                and agent_id == 'vector'
                and stage_id == 'strategy'
                and isinstance(writes_for_host, list)
            ):
                normalized_writes = []
                for row in writes_for_host:
                    if isinstance(row, dict) and str(row.get('path') or '').replace('\\', '/') == 'plans/passive_catalog_strategy.md':
                        row = dict(row)
                        row['content'] = sanitize_passive_strategy_text(str(row.get('content') or ''))
                    normalized_writes.append(row)
                writes_for_host = normalized_writes
            tool_actions = self._execute_writes(mission, stage, agent_id, writes_for_host)
            if mission.get('workflow_id') == 'price_marketing_revenue' and agent_id == 'forge':
                rendered = self.sales_renderer.render(self.workspace.root(mission_id))
                if rendered:
                    render_rec = {'version': 1, 'mission_id': mission_id, 'stage_id': stage_id, 'attempt': attempt, 'rendered': rendered, 'ts': utcnow()}
                    self.workspace.runtime_write_json(mission_id, 'meta/sales_asset_render.json', render_rec)
                    with self.store.lock:
                        mission.setdefault('host_audit', []).append({'ts': utcnow(), 'kind': 'PRICE_MARKETING_PDF_RENDER', 'stage_id': stage_id, 'files': rendered})
                        self.store.save()
                    self.store.event('RENDER', f'Price Marketing host rendered {len(rendered)} sales PDF(s)', mission_id)
            if (mission.get('workflow_pack') or {}).get('pack_id') == 'digital_product_pilot' and agent_id == 'forge':
                built = build_digital_product_workspace(
                    self.store.path.parent.parent,
                    self.workspace.root(mission_id),
                    mission,
                )
                build_rec = {'version': 1, 'mission_id': mission_id, 'stage_id': stage_id, 'attempt': attempt, 'files': built, 'ts': utcnow()}
                self.workspace.runtime_write_json(mission_id, 'meta/digital_product_build.json', build_rec)
                with self.store.lock:
                    mission.setdefault('host_audit', []).append({'ts': utcnow(), 'kind': 'DIGITAL_PRODUCT_HOST_BUILD', 'stage_id': stage_id, 'files': built})
                    self.store.save()
                self.store.event('BUILD', f'Digital product host materialized {len(built)} required file record(s)', mission_id)
            if (mission.get('workflow_pack') or {}).get('pack_id') == 'passive_income_factory' and agent_id == 'forge':
                built = build_passive_income_workspace(self.workspace.root(mission_id), mission)
                build_rec = {'version': 1, 'mission_id': mission_id, 'stage_id': stage_id, 'attempt': attempt, 'files': built, 'ts': utcnow()}
                self.workspace.runtime_write_json(mission_id, 'meta/passive_income_build.json', build_rec)
                with self.store.lock:
                    mission.setdefault('host_audit', []).append({'ts': utcnow(), 'kind': 'PASSIVE_INCOME_HOST_BUILD', 'stage_id': stage_id, 'files': built})
                    self.store.save()
                self.store.event('BUILD', f'Passive income host materialized {len(built)} customer/seller package record(s)', mission_id)
            summary = str(payload.get('summary') or payload.get('instructions') or result.text)[:10000]

            semantic_decision = None
            host_quality = None
            qa_gate = agent_id == 'watchdog' and (
                stage_id == 'qa' or stage.get('on_pass') is not None or stage.get('on_revise') is not None
            )
            if qa_gate:
                if stage_id == 'qa' and mission.get('workflow_id') == 'active_cash_buyer_scout':
                    required_scout_paths = [
                        'intelligence/buyer_discovery.json',
                        'plans/buyer_qualification.json',
                        'intelligence/buyer_verification.json',
                        'output/buyer_shortlist.json',
                    ]
                    existing_inspected = [
                        str(x) for x in (payload.get('inspected_paths') or [])
                        if str(x).strip()
                    ]
                    for rel in required_scout_paths:
                        if (self.workspace.root(mission_id) / rel).is_file() and rel not in existing_inspected:
                            existing_inspected.append(rel)
                    payload['inspected_paths'] = existing_inspected
                    try:
                        shortlist_path = self.workspace.root(mission_id) / 'output' / 'buyer_shortlist.json'
                        if shortlist_path.is_file():
                            shortlist_data = json.loads(shortlist_path.read_text(encoding='utf-8'))
                            qualified = shortlist_data.get('qualified') if isinstance(shortlist_data, dict) else None
                            watchlist = shortlist_data.get('watchlist') if isinstance(shortlist_data, dict) else None
                            skips = shortlist_data.get('skips') if isinstance(shortlist_data, dict) else None
                            honest_zero_result = (
                                isinstance(qualified, list) and not qualified
                                and isinstance(watchlist, list) and not watchlist
                                and isinstance(skips, list)
                            )
                            if honest_zero_result:
                                payload['decision'] = 'PASS'
                                reasons = payload.get('reasons')
                                if not isinstance(reasons, list):
                                    reasons = [str(reasons)] if reasons else []
                                reasons.append(
                                    'Host normalized honest zero-result Buyer Scout outcome: '
                                    'no qualified/watchlist opportunities survived evidence checks.'
                                )
                                payload['reasons'] = reasons
                                payload['instructions'] = ''
                    except Exception:
                        pass
                if stage_id == 'qa' and mission.get('workflow_id') == 'direct_employer_application':
                    required_application_paths = [
                        'intelligence/role_evidence.json',
                        'plans/application_fit.md',
                        'plans/human_inputs.json',
                        'output/application_brief.md',
                        'output/resume_tailoring.md',
                        'output/cover_letter_draft.md',
                        'output/proof_project.md',
                        'output/application_checklist.md',
                    ]
                    existing_inspected = [
                        str(x) for x in (payload.get('inspected_paths') or [])
                        if str(x).strip()
                    ]
                    for rel in required_application_paths:
                        if (self.workspace.root(mission_id) / rel).is_file() and rel not in existing_inspected:
                            existing_inspected.append(rel)
                    payload['inspected_paths'] = existing_inspected
                semantic_decision = self._parse_qa_payload(payload)
                if stage_id == 'qa':
                    host_quality = self.quality.evaluate(mission, semantic_decision)
                    if semantic_decision['decision'] == 'PASS' and host_quality['decision'] != 'PASS':
                        with self.store.lock:
                            self.store.state['metrics']['quality_downgrades'] += 1
                    decision = dict(semantic_decision)
                    decision['semantic_decision'] = semantic_decision['decision']
                    decision['decision'] = host_quality['decision']
                    decision['reasons'] = host_quality['reasons']
                    decision['instructions'] = host_quality['instructions']
                    decision['host_gate'] = host_quality
                else:
                    phase_quality = (
                        evaluate_passive_phase(self.workspace, mission_id, stage_id)
                        if str(mission.get('workflow_id') or '') == 'passive_income_factory'
                        else None
                    )
                    decision = dict(semantic_decision)
                    decision['semantic_decision'] = semantic_decision['decision']
                    if phase_quality is not None:
                        host_quality = phase_quality
                        wrong_phase_semantic = semantic_revise_is_wrong_phase(stage_id, semantic_decision)
                        if phase_quality['decision'] != 'PASS':
                            decision['decision'] = phase_quality['decision']
                            decision['reasons'] = phase_quality['reasons']
                            decision['instructions'] = phase_quality['instructions']
                        elif semantic_decision['decision'] == 'REVISE' and not wrong_phase_semantic:
                            decision['decision'] = 'REVISE'
                            decision['reasons'] = semantic_decision.get('reasons', [])
                            decision['instructions'] = semantic_decision.get('instructions', '')
                        else:
                            decision['decision'] = 'PASS'
                            decision['reasons'] = phase_quality['reasons']
                            decision['instructions'] = phase_quality['instructions']
                        decision['wrong_phase_semantic_override'] = bool(wrong_phase_semantic and phase_quality['decision'] == 'PASS')
                        decision['host_gate'] = phase_quality
                    else:
                        decision['host_gate'] = None
            else:
                decision = None

            with self.store.lock:
                step_rec['raw_output'] = result.text
                step_rec['output'] = summary
                step_rec['tool_actions'] = tool_actions
                step_rec['memory_candidates'] = queued_memories
                step_rec['blocked_external_actions'] = blocked_external[:20] if isinstance(blocked_external, list) else []
                step_rec['external_recipe_plan'] = recipe_plan
                step_rec['external_action_plan'] = planned_external
                step_rec['status'] = 'COMPLETE'
                step_rec['completed_at'] = utcnow()
                if agent_id == 'watchdog':
                    step_rec['inspected_paths'] = payload.get('inspected_paths', [])
                    step_rec['qa'] = decision
                    mission['host_quality'] = host_quality
                filename = self.artifacts.write_step(mission, step_rec)
                step_rec['artifact'] = filename
                mission['artifacts'].append(filename)
                mission['workspace_files'] = self.workspace.list_files(mission_id, include_preview=False)
                agent = self._agent(agent_id)
                agent.update(status='IDLE', mission_id=None, step=None, provider_run_id=None, provider_phase=None, last_tool=None, runs=int(agent.get('runs', 0)) + 1)
                mission.setdefault('power_history', []).append({'ts': utcnow(), 'agent_id': agent_id, 'stage_id': stage_id, 'tier': step_rec.get('power_tier','NORMAL'), 'grant_id': step_rec.get('power_grant_id')})
                self.power.consume_stage(agent_id, mission_id)

                terminal = False
                if qa_gate:
                    if decision['decision'] == 'PASS':
                        if stage_id == 'qa':
                            if workflow.get('require_approval', True):
                                mission['status'] = 'AWAITING_APPROVAL'
                                mission['next_stage_id'] = stage.get('on_pass') if stage.get('on_pass') not in {None, 'approval'} else 'ship'
                                mission['approval'] = {'status': 'PENDING', 'requested_at': utcnow(), 'snapshot': self._approval_snapshot(mission)}
                                self.store.state['metrics']['approval_requests'] += 1
                                terminal = True
                            else:
                                self._complete_locked(mission)
                                terminal = True
                        else:
                            mission['next_stage_id'] = stage.get('on_pass') or self._next_stage_id(workflow, stage_id)
                    else:
                        mission['revision_count'] += 1
                        stage_counts = mission.setdefault('stage_revision_counts', {})
                        stage_counts[stage_id] = int(stage_counts.get(stage_id, 0) or 0) + 1
                        self.store.state['metrics']['revisions'] += 1
                        mission['qa_feedback'] = decision.get('instructions', '') or '; '.join(decision.get('reasons', []))
                        revision_scope = str(workflow.get('revision_scope') or 'global').lower()
                        limit_count = stage_counts[stage_id] if revision_scope == 'per_stage' else mission['revision_count']
                        if limit_count > mission['max_revisions']:
                            mission['status'] = 'FAILED'
                            mission['error'] = 'QA revision limit exceeded'
                            mission['completed_at'] = utcnow()
                            self.store.state['metrics']['failed'] += 1
                            terminal = True
                        else:
                            mission['next_stage_id'] = self._revision_route(mission, workflow, stage, decision)
                else:
                    next_id = self._next_stage_id(workflow, stage_id)
                    if agent_id == 'shipper' and next_id == 'complete':
                        if planned_external and planned_external.get('actions'):
                            mission['external_recipe_plan'] = recipe_plan
                            mission['external_action_plan'] = planned_external
                            mission['external_action_approval'] = {'status': 'PENDING', 'requested_at': utcnow(), 'plan_hash': planned_external.get('plan_hash')}
                            mission['status'] = 'AWAITING_ACTION_APPROVAL'
                            mission['next_stage_id'] = None
                            self.store.state['metrics']['external_action_plans'] += 1
                            self.store.event('ACTION_GATE', f"SHIPPING proposed {len(planned_external.get('actions', []))} external action(s); separate Commander approval required", mission_id, plan_hash=planned_external.get('plan_hash'))
                            terminal = True
                        else:
                            self._complete_locked(mission)
                            terminal = True
                    else:
                        mission['next_stage_id'] = next_id

                mission['active_agent'] = None
                mission['active_worker'] = None
                mission['step_in_progress'] = False
                self.artifacts.write_manifest(mission)
                if terminal and mission.get('status') in {'COMPLETE', 'FAILED', 'CANCELLED'}:
                    self._compact_terminal_mission_state(mission)
                self.store.save()

            if qa_gate:
                qa = step_rec.get('qa', {})
                self.store.event('WATCHDOG', f"QA decision: {qa.get('decision', 'UNKNOWN')} (semantic={qa.get('semantic_decision', 'UNKNOWN')})", mission_id, stage_id=stage_id, reasons=qa.get('reasons', []), host_checks=(qa.get('host_gate') or {}).get('checks', []))
                if qa.get('decision') == 'REVISE' and not terminal:
                    self.store.event('LOOP', f"QA revision {mission['revision_count']} routes back to {mission.get('next_stage_id')}", mission_id, stage_id=stage_id)
                elif stage_id == 'qa' and qa.get('decision') == 'PASS' and mission.get('status') == 'AWAITING_APPROVAL':
                    self.store.event('APPROVAL', 'WATCHDOG + host QA passed; Commander approval is now required before SHIPPING', mission_id)
            else:
                self.store.event(spec['name'], f"{stage['label'].lower()} complete / {len(tool_actions)} workspace write(s)", mission_id)
            if terminal and mission.get('status') == 'COMPLETE':
                self.store.event('OUTBOX', f"verified workspace bundle written: {mission.get('outbox_file')}", mission_id)
            elif terminal and mission.get('status') == 'FAILED':
                self.store.event('ERROR', mission.get('error', 'mission failed'), mission_id)
            return {'terminal': terminal, 'mission': mission}
        except Exception as exc:
            self._fail(mission_id, exc)
            return {'terminal': True, 'mission': self._mission(mission_id), 'error': str(exc)}

    def _queue_memory_candidates(self, mission: Dict[str, Any], agent_id: str, stage_id: str, candidates) -> list:
        if not self.permissions.allows(agent_id, 'propose_memory'):
            return []
        if not isinstance(candidates, list):
            candidates = [candidates] if candidates else []
        queued = []
        for raw in candidates[:8]:
            norm = self.memory.normalize_candidate(raw)
            if not norm:
                continue
            row = {'agent_id': agent_id, 'stage_id': stage_id, 'candidate': {k: norm[k] for k in ('kind', 'text', 'tags', 'confidence')}}
            fingerprint = norm['fingerprint']
            if any((x.get('candidate') or {}).get('text') == norm['text'] and x.get('agent_id') == agent_id for x in mission.get('memory_candidates', [])):
                continue
            row['fingerprint'] = fingerprint
            mission.setdefault('memory_candidates', []).append(row)
            queued.append(row)
        if queued:
            with self.store.lock:
                self.store.state['metrics']['memory_candidates'] += len(queued)
                self.store.save()
            self.store.event('MEMORY', f'{agent_id} proposed {len(queued)} durable memory candidate(s); held until approved shipment', mission['id'])
        return queued

    def _generate_with_host_tools(self, prompt: str, context: Dict[str, Any], mission: Dict[str, Any], stage: Dict[str, Any], agent_id: str):
        """Bounded provider/tool loop with compact structured-output recovery.

        No host action runs until ULTRON has a valid JSON action envelope and the token guards
        pass. Malformed local-model output gets at most two compact repair attempts; the repair
        prompt intentionally does not resend the full mission/workspace context, which can itself
        overflow small local-model context windows.
        """
        current_prompt = prompt
        total_in = total_out = 0
        all_results = []
        metadata = {}
        final_result = None
        final_payload = None
        json_repairs = 0

        def check_budget():
            stage_total = total_in + total_out
            stage_limit = int(mission.get('stage_token_limit', 0) or 0)
            budget = int(mission.get('token_budget', 0) or 0)
            projected_mission = int(mission.get('tokens_used', 0) or 0) + stage_total
            if stage_limit > 0 and stage_total > stage_limit:
                raise RuntimeError(f'stage token limit exceeded before host tool execution ({stage_total}/{stage_limit})')
            if budget > 0 and projected_mission > budget:
                raise RuntimeError(f'mission token budget exceeded before host tool execution ({projected_mission}/{budget})')

        try:
            max_host_rounds = int(os.environ.get('ULTRON_HOST_TOOL_ROUNDS', '6') or 6)
        except Exception:
            max_host_rounds = 6
        max_host_rounds = max(4, min(8, max_host_rounds))

        for round_no in range(max_host_rounds):
            ctx = dict(context)
            grant = self.power.effective(agent_id, mission['id'])
            ctx.update({'power_tier': grant.get('tier','NORMAL'), 'power_grant': grant, 'host_tool_round': round_no, 'host_tool_results': all_results[-8:]})
            result = self.provider.generate(current_prompt, context=ctx)
            total_in += int(result.input_tokens or 0); total_out += int(result.output_tokens or 0)
            metadata = dict(result.metadata or {})
            check_budget()

            try:
                payload = self._parse_agent_payload(result.text, agent_id)
            except RuntimeError as parse_error:
                repair_enabled = os.environ.get('ULTRON_JSON_REPAIR_RETRY', '1').strip().lower() not in {'0', 'false', 'off', 'no'}
                try:
                    max_repairs = int(os.environ.get('ULTRON_JSON_REPAIR_ATTEMPTS', '2') or 2)
                except Exception:
                    max_repairs = 2
                max_repairs = max(1, min(2, max_repairs))
                if not repair_enabled or self._cancel_check(mission['id'])():
                    raise

                last_parse_error = parse_error
                invalid_text = str(result.text or '')
                repaired_ok = False
                for repair_no in range(1, max_repairs + 1):
                    if self._cancel_check(mission['id'])():
                        raise last_parse_error
                    json_repairs += 1
                    with self.store.lock:
                        metrics = self.store.state.setdefault('metrics', {})
                        metrics['structured_json_repairs'] = int(metrics.get('structured_json_repairs', 0)) + 1
                        self.store.save()
                    self.store.event(
                        'RECOVERY',
                        f'{agent_id} returned malformed JSON; requesting compact syntax repair {repair_no}/{max_repairs}',
                        mission['id'],
                        stage_id=stage.get('id'),
                        output_chars=len(invalid_text),
                    )

                    # Do NOT append the full mission prompt here. On small local models the
                    # original prompt + workspace + broken output can exceed context and make
                    # the repair itself truncate. Repair only the already-produced envelope.
                    # Missing/truncated facts must be shortened or omitted, never invented.
                    keep_chars = 12000 if repair_no == 1 else 7000
                    allowed_writes = list(self.permissions.agent(agent_id).get('write_paths') or [])
                    schema_hint = (
                        'For WATCHDOG use decision, reasons, instructions, inspected_paths, writes. '
                        if agent_id == 'watchdog'
                        else 'Use summary, writes, and only already-present optional fields such as research_sources or host_actions. '
                    )
                    repair_prompt = (
                        'STRUCTURED OUTPUT REPAIR REQUIRED. Return exactly ONE compact valid JSON object and nothing else.\n'
                        f'ROLE: {agent_id.upper()}\n'
                        f'STAGE: {stage.get("id")} / {stage.get("label")}\n'
                        f'ALLOWED WRITE PREFIXES: {json.dumps(allowed_writes)}\n'
                        + schema_hint
                        + 'Recover ONLY facts, paths, claims, URLs, tool requests, and content already present in the invalid response below. '
                        + 'Do not invent text that was cut off. If a string or write was truncated, shorten it to the complete recoverable portion or omit that incomplete item. '
                        + 'Preserve valid intended items when possible. Keep writes concise. Do not add external actions, approvals, sends, publications, payments, or accomplishments. '
                        + 'No markdown fences. No commentary. Target under 7000 characters total.\n\n'
                        + 'INVALID RESPONSE TO REPAIR:\n'
                        + invalid_text[:keep_chars]
                    )
                    repair_ctx = dict(ctx)
                    repair_ctx['json_repair_attempt'] = repair_no
                    repair_ctx['compact_json_repair'] = True
                    repaired = self.provider.generate(repair_prompt, context=repair_ctx)
                    total_in += int(repaired.input_tokens or 0); total_out += int(repaired.output_tokens or 0)
                    check_budget()
                    try:
                        payload = self._parse_agent_payload(repaired.text, agent_id)
                    except RuntimeError as exc:
                        last_parse_error = exc
                        invalid_text = str(repaired.text or '')
                        if repair_no >= max_repairs:
                            raise
                        continue

                    metadata = {
                        **metadata,
                        **(repaired.metadata or {}),
                        'json_repair_retry': True,
                        'json_repair_reason': str(parse_error)[:800],
                        'json_repair_compact': True,
                    }
                    result = repaired
                    repaired_ok = True
                    break

                if not repaired_ok:
                    raise last_parse_error

            actions = payload.get('host_actions') or []
            if not actions and self._requires_ollama_host_web_evidence(mission, agent_id, stage) and not self._has_successful_host_web_result(all_results):
                # Small local models sometimes ignore the requested host_actions shape even
                # after a correction prompt. Because the operator already enabled bounded
                # read-only local web research, execute a deterministic host-owned search
                # fallback once instead of burning every model round asking for the same tool call.
                fallback_already_attempted = any(
                    isinstance(row, dict) and row.get('host_fallback')
                    for row in all_results
                )
                if not fallback_already_attempted:
                    fallback_actions = self._fallback_web_search_actions(mission)
                    fallback_results = self.host_tools.execute_many(agent_id, mission['id'], fallback_actions)
                    for row in fallback_results:
                        if isinstance(row, dict):
                            row['host_fallback'] = True
                    all_results.extend(fallback_results)

                    # Search titles are discovery hints, not enough evidence for a prospect dossier.
                    # Open a small diverse set of the real result pages automatically so ORACLE gets
                    # bounded article text even when the local model forgets to request web.fetch.
                    fetch_actions = self._fallback_web_fetch_actions(fallback_results, max_actions=6)
                    fetch_results = []
                    successful_deep_reads = 0
                    for fetch_action in fetch_actions:
                        one = self.host_tools.execute_many(agent_id, mission['id'], [fetch_action])
                        if not one:
                            continue
                        row = one[0]
                        if isinstance(row, dict):
                            row['host_fallback'] = True
                            row['host_deep_read'] = True
                        fetch_results.append(row)
                        if isinstance(row, dict) and row.get('ok'):
                            successful_deep_reads += 1
                            if successful_deep_reads >= 3:
                                break
                    all_results.extend(fetch_results)
                    research_bundle = fallback_results + fetch_results

                    with self.store.lock:
                        self.store.state['metrics']['host_tool_requests'] += len(fallback_actions) + len(fetch_results)
                        for row in research_bundle:
                            mission.setdefault('host_tool_audit', []).append(row)
                            if row.get('ok'):
                                self.store.state['metrics']['host_tool_execs'] += 1
                            else:
                                self.store.state['metrics']['host_tool_denials'] += 1
                        self.store.save()
                    for row in research_bundle:
                        self.store.event(
                            'HOSTTOOL',
                            f"{agent_id} host-owned fallback {row.get('tool')} -> {'OK' if row.get('ok') else 'DENIED'}",
                            mission['id'],
                            tier=row.get('tier'),
                            error=row.get('error'),
                        )
                    if self._has_successful_host_web_result(all_results):
                        deep_reads = sum(1 for row in fetch_results if isinstance(row, dict) and row.get('ok'))
                        self.store.event(
                            'RECOVERY',
                            f'{agent_id} obtained host-observed web evidence through bounded deterministic fallback ({deep_reads} source page read(s))',
                            mission['id'],
                            stage_id=stage.get('id'),
                        )
                        current_prompt = (
                            prompt
                            + '\n\nHOST TOOL RESULTS (host-executed; authoritative):\n'
                            + json.dumps(self._compact_host_results_for_prompt(research_bundle), ensure_ascii=False)
                            + '\n\nUse search titles only to discover sources. Prefer facts from successful web.fetch page reads. '
                            + 'Identify promising trigger-backed organizations from these opened sources. If role/contact evidence is still missing, return them as PROVISIONAL candidates with decision_maker name/title set to UNKNOWN rather than inventing a person; the host will run a bounded phase-B role/contact check before discovery is finalized. '
                            + 'Do not discard a strong trigger merely because phase-B evidence has not run yet. If the trigger itself is unsupported, omit it. '
                            + 'Return the provisional discovery JSON now; do not request another broad trigger search.'
                        )
                        continue
                if round_no >= max_host_rounds - 1:
                    raise RuntimeError('live scout ORACLE did not produce any successful host-observed web research evidence')
                self.store.event(
                    'RECOVERY',
                    f'{agent_id} live scout attempted to finish without host web evidence; forcing bounded research tool round',
                    mission['id'],
                    stage_id=stage.get('id'),
                )
                current_prompt = (
                    prompt
                    + '\n\nLIVE RESEARCH TOOL ROUND REQUIRED. You have not yet supplied host-observed public web evidence. '
                    + 'Do not finalize conclusions or writes yet. Return one valid JSON object with writes=[] and host_actions '
                    + 'containing one or more bounded web.search requests needed to research this mission. Use concise targeted queries. '
                    + 'After the host returns results, you will receive them and must ground research_sources and conclusions in those receipts.'
                )
                continue
            if not actions and str(mission.get('workflow_id') or '') == 'active_cash_buyer_scout' and str(stage.get('id') or '') == 'discover':
                candidates = payload.get('candidates') if isinstance(payload.get('candidates'), list) else []
                if not candidates:
                    for write in (payload.get('writes') or []):
                        if not isinstance(write, dict) or str(write.get('path') or '').replace('\\','/') != 'intelligence/buyer_discovery.json':
                            continue
                        try:
                            discovery_body = json.loads(str(write.get('content') or ''))
                        except Exception:
                            continue
                        if isinstance(discovery_body, dict) and isinstance(discovery_body.get('candidates'), list):
                            candidates = discovery_body.get('candidates') or []
                            break
                phase_b_done = any(isinstance(row, dict) and row.get('host_phase_b') for row in all_results)
                if candidates and not phase_b_done:
                    phase_b_actions = []
                    phase_b_direct_fetch_actions = []
                    seen_direct_urls = set()
                    for candidate in candidates[:3]:
                        if not isinstance(candidate, dict):
                            continue
                        buyer = ' '.join(str(candidate.get('buyer_name') or '').split()).strip()
                        direct_urls = []
                        for raw_url in (candidate.get('sources') if isinstance(candidate.get('sources'), list) else []):
                            url = str(raw_url or '').strip()
                            if url.startswith(('http://','https://')):
                                direct_urls.append(url)
                        contact = candidate.get('public_contact') if isinstance(candidate.get('public_contact'), dict) else {}
                        contact_url = str(contact.get('url') or '').strip()
                        if contact_url.startswith(('http://','https://')):
                            direct_urls.append(contact_url)
                        for url in direct_urls:
                            if url in seen_direct_urls:
                                continue
                            seen_direct_urls.add(url)
                            phase_b_direct_fetch_actions.append({'tool':'web.fetch','url':url[:1500]})
                        dm = candidate.get('decision_maker') if isinstance(candidate.get('decision_maker'), dict) else {}
                        person = ' '.join(str(dm.get('name') or '').split()).strip()
                        title = ' '.join(str(dm.get('title') or '').split()).strip()
                        if not buyer:
                            continue
                        if person and person.lower() not in {'unknown','unspecified','n/a','none'}:
                            query = f'"{buyer}" "{person}" {title} leadership contact'.strip()
                        else:
                            query = f'"{buyer}" leadership commercial market access contact'.strip()
                        phase_b_actions.append({'tool':'web.search','query':query[:500],'limit':6})
                    if phase_b_actions or phase_b_direct_fetch_actions:
                        phase_b_direct_fetches = []
                        for fetch_action in phase_b_direct_fetch_actions[:6]:
                            one = self.host_tools.execute_many(agent_id, mission['id'], [fetch_action])
                            if not one:
                                continue
                            row = one[0]
                            if isinstance(row, dict):
                                row['host_phase_b'] = True
                                row['host_deep_read'] = True
                                row['host_claimed_url_check'] = True
                            phase_b_direct_fetches.append(row)
                        phase_b_results = self.host_tools.execute_many(agent_id, mission['id'], phase_b_actions) if phase_b_actions else []
                        for row in phase_b_results:
                            if isinstance(row, dict):
                                row['host_phase_b'] = True
                        phase_b_fetches = []
                        for fetch_action in self._fallback_web_fetch_actions(phase_b_results, max_actions=4):
                            one = self.host_tools.execute_many(agent_id, mission['id'], [fetch_action])
                            if not one:
                                continue
                            row = one[0]
                            if isinstance(row, dict):
                                row['host_phase_b'] = True
                                row['host_deep_read'] = True
                            phase_b_fetches.append(row)
                            if sum(1 for x in phase_b_fetches if isinstance(x, dict) and x.get('ok')) >= 2:
                                break
                        phase_b_bundle = phase_b_direct_fetches + phase_b_results + phase_b_fetches
                        all_results.extend(phase_b_bundle)
                        with self.store.lock:
                            self.store.state['metrics']['host_tool_requests'] += len(phase_b_direct_fetches) + len(phase_b_actions) + len(phase_b_fetches)
                            for row in phase_b_bundle:
                                mission.setdefault('host_tool_audit', []).append(row)
                                if row.get('ok'):
                                    self.store.state['metrics']['host_tool_execs'] += 1
                                else:
                                    self.store.state['metrics']['host_tool_denials'] += 1
                            self.store.save()
                        for row in phase_b_bundle:
                            self.store.event('HOSTTOOL', f"{agent_id} phase-B {row.get('tool')} -> {'OK' if row.get('ok') else 'DENIED'}", mission['id'], tier=row.get('tier'), error=row.get('error'))
                        current_prompt = (
                            prompt
                            + '\n\nPHASE-B SOURCE/APPLICATION/ROLE RESULTS (host-executed; authoritative):\n'
                            + json.dumps(self._compact_host_results_for_prompt(phase_b_bundle), ensure_ascii=False)
                            + '\n\nRevise the FINAL discovery action using these receipts. Keep a candidate only when its claimed source and public application/contact URL were successfully opened and support a current legitimate opportunity. Omit candidates whose claimed URLs failed or were never opened. Never invent a replacement URL, role, date, or organization. Return final JSON now; do not repeat broad searches.'
                        )
                        continue
            if not actions:
                final_result, final_payload = result, payload
                break
            if not isinstance(actions, list):
                actions = [actions]
            if str(mission.get('workflow_id') or '') == 'active_cash_buyer_scout':
                # Hourly life-science research must stay current even when a small local model
                # hallucinates an old/future year. Normalize explicit year tokens to the host's
                # current UTC year and cap one model turn to five read-only actions so a bad
                # search burst cannot burn every host-tool round.
                current_year = str(utcnow())[:4]
                normalized_actions = []
                prohibited_hosts = ('upwork.com', 'fiverr.com', 'etsy.com', 'freelancer.com', 'freelancer.in')
                for action in actions[:8]:
                    if not isinstance(action, dict):
                        continue
                    action = dict(action)
                    tool_name = str(action.get('tool') or '').lower()
                    if tool_name == 'web.search':
                        query = ' '.join(str(action.get('query') or '').split())
                        query = re.sub(r'\b20\d{2}\b', current_year, query)
                        query = re.sub(r'(?i)\bpam\b', 'PBM', query)
                        if re.search(r'(?i)\b(?:upwork|fiverr|etsy|freelancer(?:\.com|\.in)?)\b', query):
                            continue
                        action['query'] = query[:500]
                    elif tool_name == 'web.fetch':
                        raw_url = str(action.get('url') or '').strip()
                        fetch_host = (urlparse(raw_url).hostname or '').lower().strip('.')
                        if any(fetch_host == h or fetch_host.endswith('.' + h) for h in prohibited_hosts):
                            continue
                    normalized_actions.append(action)
                    if len(normalized_actions) >= 5:
                        break
                actions = normalized_actions
            with self.store.lock:
                self.store.state['metrics']['host_tool_requests'] += len(actions[:8])
                self.store.save()
            results = self.host_tools.execute_many(agent_id, mission['id'], actions)
            if self._should_auto_deep_read(mission, stage):
                # Search-result titles are discovery hints only. If ORACLE asked for searches
                # but forgot to open any returned pages, automatically deep-read a small,
                # diverse set of public results so research has inspectable source text.
                requested_fetch = any(
                    isinstance(action, dict) and str(action.get('tool') or '').lower() == 'web.fetch'
                    for action in actions
                )
                if not requested_fetch:
                    deep_actions = self._fallback_web_fetch_actions(results, max_actions=6)
                    if deep_actions:
                        deep_results = []
                        successful_deep_reads = 0
                        for deep_action in deep_actions:
                            one = self.host_tools.execute_many(agent_id, mission['id'], [deep_action])
                            if not one:
                                continue
                            row = one[0]
                            if isinstance(row, dict):
                                row['host_deep_read'] = True
                            deep_results.append(row)
                            if isinstance(row, dict) and row.get('ok'):
                                successful_deep_reads += 1
                                if successful_deep_reads >= 3:
                                    break
                        results.extend(deep_results)
                        with self.store.lock:
                            self.store.state['metrics']['host_tool_requests'] += len(deep_results)
                            self.store.save()
            all_results.extend(results)
            with self.store.lock:
                for row in results:
                    mission.setdefault('host_tool_audit', []).append(row)
                    if row.get('ok'):
                        self.store.state['metrics']['host_tool_execs'] += 1
                    else:
                        self.store.state['metrics']['host_tool_denials'] += 1
                self.store.save()
            for row in results:
                self.store.event('HOSTTOOL', f"{agent_id} {row.get('tool')} -> {'OK' if row.get('ok') else 'DENIED'}", mission['id'], tier=row.get('tier'), error=row.get('error'))
            current_prompt = prompt + '\n\nHOST TOOL RESULTS (host-executed; authoritative):\n' + json.dumps(self._compact_host_results_for_prompt(results), ensure_ascii=False) + '\n\nReturn the FINAL action JSON now. You may request another host_action only if genuinely necessary.'
        else:
            raise RuntimeError('host tool round limit exceeded')
        if final_result is None:
            raise RuntimeError('provider did not return a final action envelope')
        combined = ProviderResult(
            text=final_result.text,
            input_tokens=total_in,
            output_tokens=total_out,
            metadata={
                **metadata,
                'host_tool_rounds': len(all_results) and min(max_host_rounds, round_no + 1) or 0,
                'host_tool_results': all_results,
                'json_repair_attempts': json_repairs,
            },
        )
        return combined, final_payload, all_results

    def _prepare_passive_research_materialization(
        self, mission: Dict[str, Any], stage_id: str, agent_id: str,
        payload: Dict[str, Any], host_tool_results: list[Dict[str, Any]],
    ) -> tuple[Dict[str, Any], list[Dict[str, Any]], bool]:
        if (
            str(mission.get('workflow_id') or '') != 'passive_income_factory'
            or stage_id != 'research'
            or agent_id != 'oracle'
        ):
            return payload, host_tool_results, False

        candidates = passive_research_source_candidates(payload, host_tool_results)
        fetched_urls = {
            str(x.get('url') or '')
            for x in host_tool_results or []
            if isinstance(x, dict) and x.get('tool') == 'web.fetch' and x.get('ok')
        }
        added = []
        for item in candidates:
            if len(fetched_urls) >= 4:
                break
            url = str(item.get('url') or '').strip()
            if not url or url in fetched_urls:
                continue
            try:
                receipt = self.host_tools.execute(agent_id, mission['id'], {'tool':'web.fetch','url':url})
            except Exception as exc:
                receipt = {
                    'ts': utcnow(), 'agent_id': agent_id, 'mission_id': mission['id'],
                    'tier': self.power.effective(agent_id, mission['id']).get('tier','NORMAL'),
                    'tool': 'web.fetch', 'ok': False, 'url': url, 'error': str(exc)[:500],
                }
            receipt['_passive_query'] = item.get('query') or ''
            receipt['_passive_title'] = item.get('title') or ''
            receipt['_passive_buyer'] = item.get('buyer') or ''
            added.append(receipt)
            if receipt.get('ok') and receipt.get('url'):
                fetched_urls.add(str(receipt.get('url')))

        if added:
            host_tool_results = list(host_tool_results or []) + added
            with self.store.lock:
                self.store.state['metrics']['host_tool_requests'] += len(added)
                for row in added:
                    mission.setdefault('host_tool_audit', []).append(row)
                    if row.get('ok'):
                        self.store.state['metrics']['host_tool_execs'] += 1
                    else:
                        self.store.state['metrics']['host_tool_denials'] += 1
                self.store.save()
            for row in added:
                self.store.event(
                    'HOSTTOOL',
                    f"{agent_id} passive research auto-fetch -> {'OK' if row.get('ok') else 'DENIED'}",
                    mission['id'],
                    tier=row.get('tier'),
                    error=row.get('error'),
                )

        materialized = materialize_passive_research(
            payload, host_tool_results, datetime.now(timezone.utc).date().isoformat()
        )
        if not materialized:
            return payload, host_tool_results, False

        writes = payload.get('writes')
        if not isinstance(writes, list):
            writes = []
        writes = [
            x for x in writes
            if not (isinstance(x, dict) and str(x.get('path') or '').replace('\\','/') == 'intelligence/passive_niche_research.md')
        ]
        writes.append({'path':'intelligence/passive_niche_research.md','content':materialized})
        payload['writes'] = writes
        payload['passive_research_host_materialized'] = True
        return payload, host_tool_results, True

    def _invalid_write_paths(self, agent_id: str, writes) -> list[str]:
        if not isinstance(writes, list):
            return ['<writes must be an array>']
        bad = []
        for item in writes[:12]:
            if not isinstance(item, dict):
                continue
            rel = str(item.get('path') or '').strip().replace('\\', '/')
            if rel and not self.permissions.path_allowed(agent_id, rel, mode='write'):
                bad.append(rel)
        return bad

    def _repair_role_scoped_writes(
        self, prompt: str, provider_context: Dict[str, Any], mission: Dict[str, Any],
        stage: Dict[str, Any], agent_id: str, result: ProviderResult, payload: Dict[str, Any],
    ):
        """One bounded correction pass for a model that chose another role's workspace path.

        The host never rewrites or relocates the model's files itself. That would blur the
        capability boundary. Instead, the model gets one explicit correction request and the
        corrected envelope is validated again before any workspace mutation occurs.
        """
        bad = self._invalid_write_paths(agent_id, payload.get('writes', []))
        if not bad:
            return result, payload, 0
        allowed = list(self.permissions.agent(agent_id).get('write_paths') or [])
        correction = (
            prompt
            + "\n\nROLE-SCOPE WRITE REPAIR REQUIRED. The host rejected your previous action envelope BEFORE any file was written."
            + "\nINVALID WRITE PATHS: " + json.dumps(bad)
            + "\nALLOWED WRITE PREFIXES FOR THIS AGENT: " + json.dumps(allowed)
            + "\nCURRENT STAGE INSTRUCTIONS: " + str(stage.get('instructions') or '')
            + "\nPREVIOUS ACTION JSON: " + str(result.text)
            + "\nReturn exactly one corrected JSON object now. Preserve the same evidence-backed work and research_sources, "
              "but make every writes[].path comply with this agent's allowed prefixes and the current stage. "
              "Do not request host_actions or external actions during this repair. No markdown or prose outside JSON."
        )
        repaired = self.provider.generate(correction, context=provider_context)
        repaired_payload = self._parse_agent_payload(repaired.text, agent_id)
        if repaired_payload.get('host_actions'):
            raise RuntimeError(f'{agent_id} role-scope repair attempted new host actions')
        if repaired_payload.get('external_actions') or repaired_payload.get('action_recipes'):
            raise RuntimeError(f'{agent_id} role-scope repair attempted external actions')
        bad_after = self._invalid_write_paths(agent_id, repaired_payload.get('writes', []))
        if bad_after:
            raise RuntimeError(
                f"{agent_id} returned out-of-scope workspace path(s) after one repair attempt: "
                + ', '.join(bad_after[:8])
            )
        # If the correction accidentally omitted already-grounded research attestations, retain
        # the prior envelope's claims; EvidenceLedger still independently binds them to host receipts.
        if not repaired_payload.get('research_sources') and payload.get('research_sources'):
            repaired_payload['research_sources'] = payload.get('research_sources')
        combined = ProviderResult(
            text=repaired.text,
            input_tokens=int(result.input_tokens or 0) + int(repaired.input_tokens or 0),
            output_tokens=int(result.output_tokens or 0) + int(repaired.output_tokens or 0),
            metadata={
                **dict(result.metadata or {}),
                **dict(repaired.metadata or {}),
                'role_scope_write_repair_attempts': 1,
                'role_scope_rejected_paths': bad[:8],
            },
        )
        self.store.event(
            'SCOPE_REPAIR',
            f'{agent_id} corrected {len(bad)} out-of-scope write path(s) before workspace mutation',
            mission.get('id'),
            stage_id=stage.get('id'),
            rejected_paths=bad[:8],
        )
        return combined, repaired_payload, 1

    @staticmethod
    def _required_stage_write_path(mission: Dict[str, Any], stage: Dict[str, Any]) -> str:
        if str(mission.get('workflow_id') or '') != 'active_cash_buyer_scout':
            return ''
        return {
            'discover': 'intelligence/buyer_discovery.json',
            'qualify': 'plans/buyer_qualification.json',
            'verify': 'intelligence/buyer_verification.json',
            'shortlist': 'output/buyer_shortlist.json',
            'qa': 'qa/buyer_scout_report.md',
        }.get(str(stage.get('id') or ''), '')

    @staticmethod
    def _required_stage_write_paths(mission: Dict[str, Any], stage: Dict[str, Any]) -> list[str]:
        single = WorkflowEngine._required_stage_write_path(mission, stage)
        if single:
            return [single]
        if (
            str(mission.get('workflow_id') or '') == 'content_affiliate_pilot'
            and str(stage.get('id') or '') == 'drafts'
        ):
            return [
                'output/guide.md',
                'output/social_post_1.md',
                'output/social_post_2.md',
                'output/tracking_plan.md',
                'output/publishing_checklist.md',
            ]
        if str(mission.get('workflow_id') or '') == 'direct_employer_application':
            return {
                'verify_role': ['intelligence/role_evidence.json'],
                'fit_plan': ['plans/application_fit.md', 'plans/human_inputs.json'],
                'build': [
                    'output/application_brief.md',
                    'output/resume_tailoring.md',
                    'output/cover_letter_draft.md',
                    'output/proof_project.md',
                    'output/application_checklist.md',
                ],
                'qa': ['qa/application_report.md'],
            }.get(str(stage.get('id') or ''), [])
        return []

    def _repair_required_stage_write(
        self, prompt: str, provider_context: Dict[str, Any], mission: Dict[str, Any],
        stage: Dict[str, Any], agent_id: str, result: ProviderResult, payload: Dict[str, Any],
    ):
        required_paths = self._required_stage_write_paths(mission, stage)
        if not required_paths:
            return result, payload, 0
        required = required_paths[0]
        writes = payload.get('writes') if isinstance(payload.get('writes'), list) else []
        present_paths = {
            str(x.get('path') or '').replace('\\\\', '/').strip()
            for x in writes if isinstance(x, dict)
        }
        has_required = all(path in present_paths for path in required_paths)
        if has_required and not (str(mission.get('workflow_id') or '') == 'active_cash_buyer_scout' and required.endswith('.json')):
            return result, payload, 0

        # Buyer-scout stages often return the correct structured object but omit only the
        # writes[] wrapper. Materialize that already-present data on the host before asking
        # the local model to repeat the same JSON one or two more times.
        if str(mission.get('workflow_id') or '') == 'active_cash_buyer_scout' and required.endswith('.json'):
            stage_id = str(stage.get('id') or '')
            body = None
            if stage_id == 'discover' and isinstance(payload.get('candidates'), list):
                body = {'candidates': payload.get('candidates')}
                if payload.get('search_summary') is not None:
                    body['search_summary'] = payload.get('search_summary')
            elif stage_id in {'qualify', 'shortlist'} and all(isinstance(payload.get(k), list) for k in ('qualified','watchlist','skips')):
                body = {k: payload.get(k) for k in ('qualified','watchlist','skips')}
            elif stage_id == 'verify':
                values = payload.get('verifications')
                if not isinstance(values, list):
                    values = payload.get('verification') if isinstance(payload.get('verification'), list) else None
                if isinstance(values, list):
                    body = {'verifications': values}
            if body is not None:
                materialized = dict(payload)
                other_writes = [
                    x for x in writes
                    if not (isinstance(x, dict) and str(x.get('path') or '').replace('\\\\', '/').strip() == required)
                ]
                materialized['writes'] = [
                    *other_writes,
                    {'path': required, 'content': json.dumps(body, ensure_ascii=False, indent=2)},
                ]
                combined = ProviderResult(
                    text=result.text,
                    input_tokens=int(result.input_tokens or 0),
                    output_tokens=int(result.output_tokens or 0),
                    metadata={
                        **dict(result.metadata or {}),
                        'required_write_repair_attempts': 0,
                        'required_write_host_materialized': True,
                        'required_write_path': required,
                    },
                )
                self.store.event(
                    'WRITE_REPAIR',
                    f'{agent_id} host-materialized required stage file {required} from existing structured output',
                    mission.get('id'),
                    stage_id=stage_id,
                    required_path=required,
                )
                return combined, materialized, 0

        receipts = []
        if isinstance(result.metadata, dict):
            receipts = result.metadata.get('host_tool_results') or []
        previous_text = str(result.text or '')[:12000]
        receipt_text = json.dumps(receipts, ensure_ascii=False)[:12000]
        last_payload = payload
        last_result = result
        for attempt in (1, 2):
            write_format = (
                'The writes[].content value must be a VALID JSON STRING matching the exact top-level structure required by the current stage. '
                if required.endswith('.json')
                else 'The writes[].content value must be the complete Markdown QA report required by the current stage. '
            )
            if len(required_paths) == 1:
                required_clause = f'You MUST return exactly one JSON action envelope containing writes with path exactly "{required}". '
            else:
                required_clause = (
                    'You MUST return exactly one JSON action envelope with a TOP-LEVEL writes array containing EVERY required path exactly once: '
                    + json.dumps(required_paths, ensure_ascii=False)
                    + '. Do not nest writes under output, summary, or per-file wrapper objects. '
                )
                write_format = 'Each writes[].content value must be the complete Markdown body for that exact file. '
            repair_prompt = (
                'REQUIRED WORKSPACE FILE REPAIR. The previous action envelope completed the stage without creating its mandatory physical file(s). '
                'Do not perform new research and do not invent facts. Use ONLY the previous action JSON, original stage context, and host-tool receipts below. '
                + required_clause
                + write_format
                + 'Preserve honest empty arrays when evidence is insufficient; a valid empty evidence file is better than fabrication. '
                + 'Do not request host_actions, external_actions, action_recipes, sends, publications, payments, or account actions. '
                + ('For WATCHDOG preserve decision, reasons, instructions, and inspected_paths in the envelope as well. ' if agent_id == 'watchdog' else '')
                + '\nCURRENT STAGE INSTRUCTIONS:\n' + str(stage.get('instructions') or '')
                + ('\nORIGINAL STAGE CONTEXT:\n' + str(prompt or '')[-16000:] if len(required_paths) > 1 else '')
                + '\nPREVIOUS ACTION JSON:\n' + previous_text
                + '\nHOST TOOL RECEIPTS:\n' + receipt_text
                + '\nReturn JSON only.'
            )
            repaired = self.provider.generate(repair_prompt, context={**provider_context, 'required_write_repair_attempt': attempt})
            repaired_payload = self._parse_agent_payload(repaired.text, agent_id)
            if repaired_payload.get('host_actions') or repaired_payload.get('external_actions') or repaired_payload.get('action_recipes'):
                raise RuntimeError(f'{agent_id} required-write repair attempted forbidden actions')
            for key in ('research_sources', 'memory_candidates', 'decision', 'reasons', 'instructions', 'inspected_paths'):
                if key not in repaired_payload and key in last_payload:
                    repaired_payload[key] = last_payload[key]
            repaired_writes = repaired_payload.get('writes') if isinstance(repaired_payload.get('writes'), list) else []
            repaired_paths = {
                str(x.get('path') or '').replace('\\\\', '/').strip()
                for x in repaired_writes if isinstance(x, dict)
            }
            has_required = all(path in repaired_paths for path in required_paths)
            if has_required:
                bad = self._invalid_write_paths(agent_id, repaired_writes)
                if bad:
                    raise RuntimeError(f'{agent_id} required-write repair returned out-of-scope path(s): ' + ', '.join(bad[:8]))
                combined = ProviderResult(
                    text=repaired.text,
                    input_tokens=int(last_result.input_tokens or 0) + int(repaired.input_tokens or 0),
                    output_tokens=int(last_result.output_tokens or 0) + int(repaired.output_tokens or 0),
                    metadata={
                        **dict(last_result.metadata or {}),
                        **dict(repaired.metadata or {}),
                        'required_write_repair_attempts': attempt,
                        'required_write_path': required,
                        'required_write_paths': required_paths,
                    },
                )
                self.store.event(
                    'WRITE_REPAIR',
                    f'{agent_id} materialized required stage file {required} after {attempt} repair attempt(s)',
                    mission.get('id'),
                    stage_id=stage.get('id'),
                    required_path=required,
                )
                return combined, repaired_payload, attempt
            last_payload = repaired_payload
            last_result = ProviderResult(
                text=repaired.text,
                input_tokens=int(last_result.input_tokens or 0) + int(repaired.input_tokens or 0),
                output_tokens=int(last_result.output_tokens or 0) + int(repaired.output_tokens or 0),
                metadata={**dict(last_result.metadata or {}), **dict(repaired.metadata or {})},
            )
            previous_text = str(repaired.text or '')[:12000]
        if len(required_paths) > 1:
            raise RuntimeError(
                f"{agent_id} failed to create mandatory stage files after two repair attempts: "
                + ', '.join(required_paths)
            )

        # Small local models can still return the right structured stage data while
        # refusing to wrap it in writes[]. Deterministically materialize only those
        # already-present fields; never synthesize a candidate, source, score, or fact.
        material = dict(last_payload or payload or {})
        summary_value = material.get('summary')
        if isinstance(summary_value, str):
            stripped = summary_value.strip()
            if stripped.startswith('{') and stripped.endswith('}'):
                try:
                    parsed_summary = json.loads(stripped)
                    if isinstance(parsed_summary, dict):
                        material = {**parsed_summary, **material}
                except Exception:
                    pass
        if stage.get('id') == 'discover':
            body = {
                'candidates': material.get('candidates') if isinstance(material.get('candidates'), list) else [],
            }
            if isinstance(material.get('search_summary'), dict):
                body['search_summary'] = material.get('search_summary')
            elif material.get('research_sources'):
                body['search_summary'] = {'research_sources': material.get('research_sources')}
            content = json.dumps(body, ensure_ascii=False, indent=2)
        elif stage.get('id') in {'qualify', 'shortlist'}:
            body = {
                'qualified': material.get('qualified') if isinstance(material.get('qualified'), list) else [],
                'watchlist': material.get('watchlist') if isinstance(material.get('watchlist'), list) else [],
                'skips': material.get('skips') if isinstance(material.get('skips'), list) else [],
            }
            content = json.dumps(body, ensure_ascii=False, indent=2)
        elif stage.get('id') == 'verify':
            values = material.get('verifications')
            if not isinstance(values, list):
                values = material.get('verification') if isinstance(material.get('verification'), list) else []
            content = json.dumps({'verifications': values}, ensure_ascii=False, indent=2)
        elif stage.get('id') == 'qa':
            decision = str(material.get('decision') or 'REVISE').upper()
            reasons = material.get('reasons') if isinstance(material.get('reasons'), list) else []
            inspected = material.get('inspected_paths') if isinstance(material.get('inspected_paths'), list) else []
            instructions = str(material.get('instructions') or '')
            content = (
                '# Buyer Scout QA Report\n\n'
                f'Decision: {decision}\n\n'
                'Inspected paths:\n' + ''.join(f'- {x}\n' for x in inspected)
                + '\nReasons:\n' + ''.join(f'- {x}\n' for x in reasons)
                + ('\nInstructions:\n' + instructions + '\n' if instructions else '')
            )
        else:
            raise RuntimeError(f'{agent_id} failed to create mandatory stage file {required} after two repair attempts')
        materialized = dict(last_payload or payload or {})
        materialized['writes'] = [{'path': required, 'content': content}]
        self.store.event(
            'WRITE_MATERIALIZE',
            f'{agent_id} host-materialized required stage file {required} from already-returned structured fields',
            mission.get('id'),
            stage_id=stage.get('id'),
            required_path=required,
        )
        combined = ProviderResult(
            text=json.dumps(materialized, ensure_ascii=False),
            input_tokens=int(last_result.input_tokens or 0),
            output_tokens=int(last_result.output_tokens or 0),
            metadata={
                **dict(last_result.metadata or {}),
                'required_write_host_materialized': True,
                'required_write_path': required,
            },
        )
        return combined, materialized, 2

    def _execute_writes(self, mission: Dict[str, Any], stage: Dict[str, Any], agent_id: str, writes) -> list:
        actions = []
        if not isinstance(writes, list):
            raise RuntimeError('agent writes must be an array')
        for item in writes[:12]:
            if not isinstance(item, dict):
                continue
            rel = str(item.get('path') or '').strip()
            if not rel:
                continue
            content = str(item.get('content') or '')
            action = self.workspace.write_text(mission['id'], agent_id, rel, content)
            action.update({'ts': utcnow(), 'agent_id': agent_id, 'stage_id': stage['id']})
            actions.append(action)
            with self.store.lock:
                mission.setdefault('tool_audit', []).append(action)
                self.store.state['metrics']['tool_writes'] += 1
                self.store.save()
            self.store.event('TOOL', f"{agent_id} wrote {rel}", mission['id'], path=rel, sha256=action['sha256'])
        return actions

    @staticmethod
    def _next_stage_id(workflow: Dict[str, Any], stage_id: str) -> str:
        ids = [s['id'] for s in workflow['stages']]
        idx = ids.index(stage_id)
        return 'complete' if idx + 1 >= len(ids) else ids[idx + 1]

    def _build_prompt(self, agent_id: str, mission: Dict[str, Any], stage: Dict[str, Any], workspace_snapshot: str, worker=None) -> str:
        upstream = []
        for step in mission.get('steps', [])[-6:]:
            if step.get('output'):
                upstream.append(f"[{step.get('agent')} / {step.get('label')}]\n{step.get('output')}")
        allowed = self.permissions.agent(agent_id)
        memory_rows = self.memory.query(agent_id, f"{mission.get('title','')} {mission.get('brief','')} {stage.get('label','')} {mission.get('qa_feedback','')}", limit=6)
        memory_text = '\n'.join(f"- [{m.get('kind')}; confidence={m.get('confidence',0):.2f}] {m.get('text')}" for m in memory_rows) or '(no durable role memory matched)'
        evidence_text = self.evidence.prompt_summary(mission.get('evidence_ledger'))
        buyer_exclusion_text = ''
        if str(mission.get('workflow_id') or '') == 'active_cash_buyer_scout' and str(stage.get('id') or '') == 'discover':
            recent_buyers = self._recent_buyer_exclusions(hours=72, limit=24)
            if recent_buyers:
                buyer_exclusion_text = (
                    '\nRECENT BUYER EXCLUSIONS (host-derived, last 72h): '
                    + '; '.join(recent_buyers)
                    + '. Do not spend research time on these organizations unless a materially new trigger is explicitly visible in the current host receipts.'
                )
        approval = mission.get('approval') or {}
        approval_text = f"{approval.get('status','NOT_REQUESTED')} / scope={approval.get('scope','n/a')} / note={approval.get('note','')}"
        worker = worker or {}
        worker_note = (
            f"\nLOGICAL SWARM WORKER: {worker.get('worker_id','role-default')} / pool={worker.get('pool_id','role_default')} / "
            f"slot={worker.get('slot',1)}/{worker.get('logical_slots',1)} / model={worker.get('model') or self.provider.model}."
            + (f" Specialty: {worker.get('specialty')}" if worker.get('specialty') else '')
            + " This worker identity adds specialization only; it does not expand permissions or bypass host gates."
        )
        provider_note = (
            '\nPROVIDER MODE: StarNet native external-harness run. StarNet may expose tools according to the selected StarNet agent\'s own grants. '
            'Use only read-only/research tools where the role contract permits; ULTRON does not authorize external mutation.'
            if self.provider.name == 'starnet' else
            ('\nPROVIDER MODE: direct local Ollama. Use ULTRON host_actions for public web research when available; the model itself has no browser. '
             'Do not claim web access or current facts unless a successful web.search/web.fetch HOST TOOL RESULT supports them.'
             if self.provider.name == 'ollama' else
             f'\nPROVIDER MODE: {self.provider.name}. Do not claim tool access that this provider did not supply.')
        )
        return (
            AGENT_PROMPTS[agent_id]
            + f"\n\nMISSION TITLE: {mission['title']}"
            + f"\nMISSION BRIEF: {mission['brief']}"
            + f"\nWORKFLOW: {mission.get('workflow_name')}"
            + f"\nCURRENT STAGE: {stage['label']}"
            + (f"\nSTAGE-SPECIFIC HOST INSTRUCTIONS: {stage.get('instructions')}" if stage.get('instructions') else '')
            + buyer_exclusion_text
            + f"\nREVISION NUMBER: {mission.get('revision_count', 0)}"
            + (f"\nQA REVISION INSTRUCTIONS: {mission.get('qa_feedback')}" if mission.get('qa_feedback') else '')
            + f"\nREADABLE PATH PREFIXES: {allowed.get('read_paths', [])}"
            + f"\nWRITABLE PATH PREFIXES: {allowed.get('write_paths', [])}"
            + f"\nDELIVERY POLICY: {mission.get('delivery_policy', 'human_approved_shipping')} — artifact approval does NOT authorize external mutation. Preferred path: SHIPPING proposes host-defined action_recipes; raw external_actions are disabled unless the Commander explicitly enables legacy mode. A second approval is bound to the compiled exact action-plan hash."
            + f"\nTOKEN BUDGET REMAINING BEFORE THIS STAGE: {mission.get('budget_remaining')}"
            + f"\nCOMMANDER POWER TIER: {self.power.effective(agent_id, mission['id']).get('tier','NORMAL')}"
            + "\nHOST TOOL CONTRACT: If host tools are actually necessary, request them in host_actions as JSON objects. Available host tools may include fs.read, fs.list, fs.write, shell.exec, web.search, and web.fetch. web.search takes {tool:'web.search',query:'...',limit:8}; web.fetch takes {tool:'web.fetch',url:'https://...'}. Public-web tools are read-only, size/time bounded, and may be unavailable. ORACLE should use them for current public evidence when live research is required, then cite the returned URLs in its workspace output. The host may deny any request. Never claim a host action ran until a HOST TOOL RESULT is returned. For SHIPPING, prefer action_recipes using only the recipe ids/fields listed below. Proposal is not execution; the host compiles fixed destinations and creates a separate approval gate."
            + ("\nACTION RECIPE BAY:\n" + (json.dumps(self.action_recipes.list(), indent=2) if self.action_recipes else '(unavailable)') + f"\nCOMMANDER-SELECTED DELIVERY RECIPE: {mission.get('delivery_recipe_id') or '(none)'}")
            + worker_note
            + provider_note
            + "\nSTRUCTURED OUTPUT RELIABILITY: Return exactly one compact valid JSON object. No markdown fences or prose outside JSON. Keep summaries short, avoid unnecessary duplication, and keep each write focused so the response can finish cleanly before model/output limits."
            + "\n\nDURABLE ROLE MEMORY (prior shipped lessons; not current-mission evidence):\n" + memory_text
            + "\n\nHOST EVIDENCE LEDGER (current mission):\n" + evidence_text
            + "\n\nCOMMANDER APPROVAL STATE (host-controlled):\n" + approval_text
            + "\n\nPHYSICAL WORKSPACE SNAPSHOT:\n" + workspace_snapshot
            + "\n\nUPSTREAM RECORD:\n" + ('\n\n'.join(upstream) if upstream else '(none)')
            + "\n\nThe ULTRON host, not you, performs workspace writes after validating your JSON action envelope. Do not claim a file was written unless you request it in writes."
        )

    @staticmethod
    def _json_from_text(text: str) -> Dict[str, Any]:
        """Parse the first complete JSON object without rewriting model meaning.

        Local models sometimes prepend prose or append commentary. raw_decode lets ULTRON
        accept a complete embedded object while still rejecting genuinely truncated JSON.
        Truncated/invalid output is handled by one bounded model repair retry upstream.
        """
        candidate = str(text or '').strip().lstrip('\ufeff')
        if '```' in candidate:
            candidate = candidate.replace('```json', '').replace('```JSON', '').replace('```', '').strip()
        if not candidate:
            raise ValueError('agent output was empty')

        try:
            payload = json.loads(candidate)
            if not isinstance(payload, dict):
                raise ValueError('agent output must be a JSON object')
            return payload
        except Exception as whole_error:
            decoder = json.JSONDecoder()
            last_error = whole_error
            for idx, ch in enumerate(candidate):
                if ch != '{':
                    continue
                try:
                    payload, _ = decoder.raw_decode(candidate[idx:])
                except json.JSONDecodeError as exc:
                    last_error = exc
                    continue
                if isinstance(payload, dict):
                    return payload
            raise last_error

    def _parse_agent_payload(self, text: str, agent_id: str) -> Dict[str, Any]:
        try:
            payload = self._json_from_text(text)
        except Exception as exc:
            raise RuntimeError(f'{agent_id} returned invalid action JSON: {exc}') from exc
        writes = payload.get('writes')
        if isinstance(writes, dict) and str(writes.get('path') or '').strip() and 'content' in writes:
            payload['writes'] = [writes]
        if agent_id != 'watchdog':
            payload.setdefault('summary', '')
            payload.setdefault('writes', [])
        return payload

    @staticmethod
    def _parse_qa_payload(payload: Dict[str, Any]) -> Dict[str, Any]:
        decision = str(payload.get('decision', 'REVISE')).upper()
        if decision not in {'PASS', 'REVISE'}:
            decision = 'REVISE'
        reasons = payload.get('reasons', [])
        if not isinstance(reasons, list):
            reasons = [str(reasons)]
        return {
            'decision': decision,
            'reasons': [str(x) for x in reasons][:8],
            'instructions': str(payload.get('instructions', ''))[:1200],
            'inspected_paths': [str(x) for x in (payload.get('inspected_paths', []) or [])][:20],
        }

    def _complete_locked(self, mission: Dict[str, Any]):
        approval_required = bool((mission.get('policy') or {}).get('approval_required', True))
        approval = mission.get('approval') or {}
        if approval_required:
            if approval.get('status') != 'APPROVED':
                raise RuntimeError('cannot complete mission without fresh Commander approval')
            fresh = self._approval_snapshot(mission)
            if not self._approval_snapshot_equal(approval.get('snapshot'), fresh):
                approval['status'] = 'STALE'
                mission['approval'] = approval
                mission['status'] = 'AWAITING_APPROVAL'
                self.store.state['metrics']['approval_stale'] += 1
                raise RuntimeError('approved output snapshot changed before final shipping')
        else:
            mission['approval'] = {
                'status': 'NOT_REQUIRED',
                'completed_at': utcnow(),
                'reason': 'workflow policy approval_required=false; local/internal completion only',
            }
        mission['workspace_files'] = self.workspace.list_files(mission['id'], include_preview=False)
        filename = self.artifacts.ship(mission)
        mission['outbox_file'] = filename
        committed = self.memory.commit_candidates(mission['id'], mission.get('memory_candidates', []))
        mission['memories_committed'] = committed
        self.store.state['metrics']['memories_committed'] += len(committed)
        mission['status'] = 'COMPLETE'
        mission['next_stage_id'] = None
        mission['completed_at'] = utcnow()
        self.store.state['metrics']['completed'] += 1
        self.power.expire_mission(mission['id'])

    def _cancel_locked(self, mission: Dict[str, Any]):
        mission['status'] = 'CANCELLED'
        mission['completed_at'] = utcnow()
        mission['active_agent'] = None
        mission['active_worker'] = None
        mission['step_in_progress'] = False
        self.store.state['metrics']['cancelled'] += 1
        self.power.expire_mission(mission['id'])
        self.artifacts.write_manifest(mission)
        self._compact_terminal_mission_state(mission)
        self.store.save()
        self.store.event('CONTROL', 'mission cancelled', mission['id'])

    def _fail(self, mission_id: str, exc: Exception):
        with self.store.lock:
            mission = self._mission(mission_id)
            if mission and mission.get('status') not in {'FAILED', 'CANCELLED', 'COMPLETE'}:
                error_text = str(exc)
                for step in reversed(mission.get('steps') or []):
                    if step.get('status') == 'RUNNING':
                        step['status'] = 'FAILED'
                        step['completed_at'] = utcnow()
                        if not str(step.get('output') or '').strip():
                            step['output'] = self._bounded_state_text(f'[Stage aborted: {error_text}]', 1200)
                        break
                mission['status'] = 'FAILED'
                mission['error'] = error_text
                mission['completed_at'] = utcnow()
                mission['active_agent'] = None
                mission['active_worker'] = None
                mission['step_in_progress'] = False
                self.store.state['metrics']['failed'] += 1
                if 'token limit exceeded' in str(exc).lower() or 'token budget exceeded' in str(exc).lower():
                    self.store.state['metrics']['budget_failures'] += 1
                self.power.expire_mission(mission_id)
                self.artifacts.write_manifest(mission)
                self._compact_terminal_mission_state(mission)
            for agent in self.store.state.get('agents', []):
                if agent.get('mission_id') == mission_id:
                    agent.update(status='ERROR', mission_id=None, step=None, provider_run_id=None)
            self.store.save()
        self.store.event('ERROR', f'mission failed: {exc}', mission_id)