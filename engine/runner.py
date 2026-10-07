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
            elif tool == 'jobfeed.search':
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
            # Keep life-science first-cash missions inside the sector. They need current
            # hiring/buyer intent rather than generic remote-content searches, while pure
            # life-science intelligence missions can still use business-trigger research.
            life_science_cash = broad_cash and life_terms >= 3
            life_science = any(marker in combined_lower for marker in (
                'life-science hourly prospecting', 'life science hourly prospecting',
                'life-science only', 'life science only', 'life-science b2b scout',
            )) or (life_terms >= 3 and not broad_cash)
            if life_science_cash:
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
                special_actions = [{'tool': 'jobfeed.search', 'query': feed_query, 'limit': 12}]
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