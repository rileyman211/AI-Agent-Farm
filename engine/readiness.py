from __future__ import annotations

import importlib.util
import json
import os
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable

from .state import utcnow


class ReadinessError(ValueError):
    pass


def _parse_ts(value: str | None):
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value).replace('Z', '+00:00'))
    except Exception:
        return None


def _tool_key(value: Any) -> str:
    return ''.join(ch for ch in str(value or '').lower() if ch.isalnum())


class RevenueLaunchDoctor:
    """Host-owned production-launch preflight for the Price Marketing revenue line.

    The doctor is intentionally stricter than a simple provider-health light. Live Scout may be armed only when
    an evidence-capable research path is healthy: either StarNet with its native tool lifecycle, or direct Ollama
    with ULTRON's bounded host web broker enabled. The workflow packs/render stack/queue must also be ready, and a
    recent active probe must prove an actual web tool produced a public result.

    StarNet probing may consume provider tokens. Direct-Ollama probing exercises the host web broker directly and
    does not ask the model to claim that browsing worked.
    """

    WEB_TOOL_KEYS = {
        'websearch', 'webfetch', 'webrequest',
        'browsernavigate', 'browsergettext', 'browsersnapshot', 'browserinspect',
    }

    def __init__(self, root: Path, provider, packs, automation, revenue, store, state_path: Path | None = None, host_tools=None):
        self.root = Path(root).resolve()
        self.provider = provider
        self.packs = packs
        self.automation = automation
        self.revenue = revenue
        self.store = store
        self.host_tools = host_tools
        self.path = Path(state_path or (self.root / 'data' / 'readiness.json'))
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._state = self._load()

    def _load(self) -> Dict[str, Any]:
        if not self.path.exists():
            return {'version': 1, 'web_probe': None, 'launch_profile': None}
        try:
            raw = json.loads(self.path.read_text(encoding='utf-8'))
            return raw if isinstance(raw, dict) else {'version': 1}
        except Exception:
            return {'version': 1, 'web_probe': None, 'launch_profile': None}

    def _save(self):
        tmp = self.path.with_suffix('.tmp')
        tmp.write_text(json.dumps(self._state, indent=2, sort_keys=True), encoding='utf-8')
        os.replace(tmp, self.path)

    @staticmethod
    def _check(check_id: str, label: str, ok: bool, detail: str, *, required=True) -> Dict[str, Any]:
        return {'id': check_id, 'label': label, 'ok': bool(ok), 'detail': str(detail), 'required': bool(required)}

    def _pack_enabled(self, pack_id: str):
        try:
            row = next((x for x in self.packs.list() if x.get('id') == pack_id), None)
            return bool(row and row.get('enabled')), row
        except Exception:
            return False, None

    def _web_probe_fresh(self, hours=24):
        probe = self._state.get('web_probe') if isinstance(self._state.get('web_probe'), dict) else None
        if not probe or not probe.get('ok'):
            return False, probe
        ts = _parse_ts(probe.get('ts'))
        if ts is None:
            return False, probe
        now = datetime.now(timezone.utc)
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=timezone.utc)
        return (now - ts).total_seconds() <= max(1, int(hours)) * 3600, probe

    def _local_context_viability(self, pack_rows):
        """Refuse a known-impossible local workflow without generating a mission.

        Role instructions and mandatory policy text form only a lower bound:
        title, brief, dynamic instructions, ordinary workspace and upstream text
        still need the provider's complete per-request admission later.
        """
        from .policy_context import PolicyContext
        from .provider_context import ProviderContextError, admit_ollama_prompt, workflow_context_floors
        from .runner import AGENT_PROMPTS
        from .workflows import WorkflowRegistry

        report = {'ok': False, 'checked_stages': 0, 'blocked_stages': [],
                  'minimum_context_only': True,
                  'provider_input_retention_verified': False,
                  'detail': 'Required local workflow context has not been assessed'}
        try:
            model = str(getattr(self.provider, 'model', '') or 'unknown')
            # Reject invalid/unbounded allocation settings before reading policies.
            allocation = admit_ollama_prompt('', model)
            report['max_prompt_utf8_bytes'] = allocation['max_prompt_utf8_bytes']
            engine = getattr(self.automation, 'engine', None)
            workflows = getattr(engine, 'workflows', None)
            permissions = getattr(engine, 'permissions', None)
            policies = getattr(engine, 'policy_context', None)
            if not isinstance(workflows, WorkflowRegistry) or not isinstance(policies, PolicyContext) or permissions is None:
                raise ValueError('loaded execution context unavailable')
            workflow_ids = set()
            for pack in pack_rows:
                if not isinstance(pack, dict) or not isinstance(pack.get('workflow_id'), str) or not pack['workflow_id'].strip():
                    raise ValueError('required workflow binding unavailable')
                workflow_ids.add(pack['workflow_id'])
            for workflow_id in sorted(workflow_ids):
                workflow = workflows.validate_for_execution(workflow_id, permissions)
                prepared = policies.prepare(workflow)
                for stage_id, minimum in workflow_context_floors(workflow, prepared, AGENT_PROMPTS):
                    report['checked_stages'] += 1
                    try:
                        admit_ollama_prompt(minimum, model)
                    except ProviderContextError as exc:
                        report['blocked_stages'].append({
                            'workflow_id': workflow_id, 'stage_id': stage_id,
                            'minimum_prompt_utf8_bytes': len(minimum.encode('utf-8')),
                            'max_prompt_utf8_bytes': exc.admission.get('max_prompt_utf8_bytes', 0),
                        })
            if report['blocked_stages']:
                first = report['blocked_stages'][0]
                report['detail'] = (
                    f"{len(report['blocked_stages'])} stage context floor(s) exceed the declared local allowance; "
                    f"{first['workflow_id']}/{first['stage_id']} needs at least "
                    f"{first['minimum_prompt_utf8_bytes']} UTF-8 bytes versus {first['max_prompt_utf8_bytes']}. "
                    'Decompose required context or explicitly review calibrated capacity before arming. '
                    'No limit was increased or model request made by this check.'
                )
                report['blocked_stages'] = report['blocked_stages'][:64]
            else:
                report.update(ok=True, detail=(
                    'Required role/stage/policy context floors fit the declared local allocation. '
                    'Full dynamic requests still require provider admission; model retention and quality are unverified.'
                ))
        except ProviderContextError as exc:
            report['detail'] = 'Declared local context configuration is invalid: ' + str(exc)
        except Exception as exc:
            # Do not expose policy contents or incidental provider/engine metadata.
            report['detail'] = 'Required local workflow context could not be assessed (' + type(exc).__name__ + ')'
        return report

    def _worker_execution_viability(self, pack_rows):
        from .runner import WorkflowEngine

        engine = getattr(self.automation, 'engine', None)
        try:
            if not isinstance(engine, WorkflowEngine) or engine.provider is not self.provider:
                raise ValueError('owning engine unavailable')
            return engine.worker_verification.snapshot(pack_rows)
        except Exception:
            return {'ok': False, 'workers': [],
                    'detail': 'Worker execution evidence is unavailable; verify an admitted manual mission on the owning engine.'}

    def snapshot(self) -> Dict[str, Any]:
        try:
            provider_status = self.provider.status()
        except Exception as exc:
            provider_status = {'ok': False, 'provider': getattr(self.provider, 'name', 'unknown'), 'error': str(exc)}
        scout_pack_ok, scout_pack = self._pack_enabled('price_marketing_scout')
        prospect_pack_ok, prospect_pack = self._pack_enabled('price_marketing_prospect')
        try:
            auto = self.automation.snapshot()
        except Exception as exc:
            auto = {'active': False, 'error': str(exc), 'jobs': [], 'schedules': []}
        render_ok = importlib.util.find_spec('reportlab') is not None and importlib.util.find_spec('fitz') is not None
        data_writable = os.access(self.path.parent, os.W_OK)
        probe_fresh, probe = self._web_probe_fresh(24)
        provider_name = str(getattr(self.provider, 'name', '') or provider_status.get('provider') or '').lower()
        starnet_mode = provider_name == 'starnet'
        ollama_mode = provider_name == 'ollama'
        host_web_ready = bool(self.host_tools is not None and getattr(self.host_tools, 'web_enabled', False))
        evidence_provider_ready = starnet_mode or (ollama_mode and host_web_ready)
        local_context = self._local_context_viability((scout_pack, prospect_pack)) if ollama_mode else None
        worker_execution = self._worker_execution_viability((scout_pack, prospect_pack)) if ollama_mode else None
        checks = [
            self._check(
                'provider_mode',
                'Evidence-capable research provider selected',
                evidence_provider_ready,
                ('StarNet native tools' if starnet_mode else ('Ollama + ULTRON host web broker' if ollama_mode and host_web_ready else f'provider={provider_name or "unknown"}')),
            ),
            self._check(
                'provider_health',
                'Research provider healthy',
                bool(provider_status.get('ok')),
                provider_status.get('error') or str(provider_status.get('base_url') or provider_status.get('model') or 'ready'),
            ),
            self._check(
                'floor_roles',
                'ORACLE/VECTOR/FORGE/WATCHDOG/SHIPPING mapped',
                bool(provider_status.get('floor_roles_ready')) if starnet_mode else True,
                ('5/5 roles' if provider_status.get('floor_roles_ready') else 'missing: ' + ', '.join(provider_status.get('missing_floor_roles') or [])) if starnet_mode else 'not required in direct Ollama mode',
                required=starnet_mode,
            ),
            self._check(
                'async_runs',
                'Native async run lifecycle available',
                bool(provider_status.get('async_runs')) if starnet_mode else True,
                'StarNet /v1/runs + lifecycle events' if starnet_mode else 'not required in direct Ollama mode',
                required=starnet_mode,
            ),
            self._check(
                'host_web',
                'ULTRON bounded host web broker enabled',
                host_web_ready if ollama_mode else True,
                'ULTRON_LOCAL_WEB_RESEARCH=1' if ollama_mode else 'StarNet uses native provider tool lifecycle',
                required=ollama_mode,
            ),
            self._check('scout_policy', 'Prospect Finder policy loaded', bool(getattr(self.revenue, 'scout_policy', None)), 'host 10-point + second-pass law'),
            self._check('live_research', 'Revenue OS live-research mode enabled', bool(getattr(self.revenue, 'live_research', False)), 'Live Scout hardline'),
            self._check('scout_pack', 'Live Scout workflow pack enabled', scout_pack_ok, (scout_pack or {}).get('label') or 'missing/disabled'),
            self._check('prospect_pack', 'Prospect production pack enabled', prospect_pack_ok, (prospect_pack or {}).get('label') or 'missing/disabled'),
            self._check(
                'local_context', 'Required local workflow context is eligible',
                bool(local_context.get('ok')) if ollama_mode else True,
                local_context['detail'] if ollama_mode else 'not assessed by the direct Ollama context policy',
                required=ollama_mode,
            ),
            self._check(
                'worker_execution', 'Required local workers executed admitted work',
                bool(worker_execution.get('ok')) if ollama_mode else True,
                worker_execution['detail'] if ollama_mode else 'StarNet has a separate native web execution probe',
                required=ollama_mode,
            ),
            self._check('render_stack', 'PDF + 300-DPI PNG renderer installed', render_ok, 'reportlab + PyMuPDF'),
            self._check('automation', 'Durable automation queue running', bool(auto.get('active')), f"concurrency={auto.get('max_concurrency', 'n/a')}"),
            self._check('data_write', 'Local durable state writable', data_writable, str(self.path.parent)),
            self._check('web_probe', 'ORACLE real web tool proven in last 24h', probe_fresh, (probe or {}).get('detail') or 'active probe not passed'),
        ]
        required = [c for c in checks if c.get('required')]
        ready_to_probe = all(c['ok'] for c in required if c['id'] not in {'web_probe', 'worker_execution'})
        ready_to_arm = all(c['ok'] for c in required)
        schedules = [s for s in (auto.get('schedules') or []) if s.get('pack_id') == 'price_marketing_scout']
        return {
            'version': '0.17',
            'checks': checks,
            'required_passed': sum(1 for c in required if c['ok']),
            'required_total': len(required),
            'ready_to_probe': ready_to_probe,
            'ready_to_arm': ready_to_arm,
            'provider': provider_status,
            'local_context': local_context,
            'worker_execution': worker_execution,
            'web_probe': probe,
            'launch_profile': self._state.get('launch_profile'),
            'scout_schedules': schedules,
            'recommendation': (
                'ARM REVENUE MODE' if ready_to_arm else
                'RUN WEB PROBE' if ready_to_probe and not probe_fresh else
                'RUN ADMITTED MANUAL MISSION TO VERIFY LOCAL WORKERS'
                if ready_to_probe and ollama_mode and not worker_execution.get('ok') else
                'FIX REQUIRED CHECKS'
            ),
        }

    def probe_web(self) -> Dict[str, Any]:
        pre = self.snapshot()
        if not pre.get('ready_to_probe'):
            failed = [x['label'] for x in pre.get('checks', []) if x.get('required') and not x.get('ok') and x.get('id') not in {'web_probe', 'worker_execution'}]
            raise ReadinessError('web probe blocked until required checks pass: ' + '; '.join(failed))
        events = []
        mission_id = 'readiness-' + uuid.uuid4().hex[:16]
        provider_name = str(getattr(self.provider, 'name', '') or '').lower()

        if provider_name == 'ollama':
            if self.host_tools is None or not bool(getattr(self.host_tools, 'web_enabled', False)):
                raise ReadinessError('direct Ollama readiness probe requires ULTRON bounded host web research')
            receipt = self.host_tools.execute(
                'oracle',
                mission_id,
                {'tool':'web.search', 'query':'OpenAI official website', 'limit':3},
            )
            results = receipt.get('results') or [] if isinstance(receipt, dict) else []
            ok = bool(receipt.get('ok')) and any(isinstance(x, dict) and str(x.get('url') or '').strip() for x in results)
            tools = ['web.search'] if isinstance(receipt, dict) else []
            detail = (
                f'ULTRON host web.search returned {len(results)} public result(s)'
                if ok else
                'ULTRON host web.search returned no usable public result'
            )
            probe = {
                'ok': ok, 'ts': utcnow(), 'detail': detail,
                'provider_run_id': 'host:' + mission_id,
                'model': getattr(self.provider, 'model', None),
                'input_tokens': 0, 'output_tokens': 0,
                'tools': tools,
                'transport': 'ultron_host_web',
            }
        else:
            prompt = (
                'ULTRON REVENUE READINESS PROBE. This is not prospect research and must not create or modify files. '
                'Use a real web search/read tool exactly once to verify public-web reach. Search for the official OpenAI website. '
                'Then return strict JSON with keys ok, checked, and note. Do not send messages, publish, purchase, log in, or mutate any account.'
            )
            result = self.provider.generate(prompt, context={
                'agent_id': 'oracle', 'mission_id': mission_id, 'event_sink': events.append,
            })
            tool_events = list((result.metadata or {}).get('tool_events') or [])
            completed = [e for e in tool_events if e.get('event') == 'tool.completed' and not e.get('error')]
            web_completed = [e for e in completed if _tool_key(e.get('tool')) in self.WEB_TOOL_KEYS]
            ok = bool(web_completed)
            tools = [str(e.get('tool') or '') for e in tool_events if e.get('tool')]
            detail = ('real web tool completed: ' + ', '.join(sorted(set(str(e.get('tool')) for e in web_completed)))) if ok else ('no successful web tool event observed; tools=' + ', '.join(tools or ['none']))
            probe = {
                'ok': ok, 'ts': utcnow(), 'detail': detail,
                'provider_run_id': (result.metadata or {}).get('run_id') or (result.metadata or {}).get('completion_id'),
                'model': (result.metadata or {}).get('model'),
                'input_tokens': int(result.input_tokens or 0), 'output_tokens': int(result.output_tokens or 0),
                'tools': tools,
                'transport': (result.metadata or {}).get('transport'),
            }
        self._state['web_probe'] = probe
        self._save()
        self.store.event('READINESS', detail, provider_run_id=probe.get('provider_run_id'), ok=ok)
        if not ok:
            raise ReadinessError(detail)
        return self.snapshot()

    def arm_revenue(self, *, area='Pinellas County, FL', quantity=10, categories='', auto_prepare_count=3, interval_hours=24, max_runs=None) -> Dict[str, Any]:
        snap = self.snapshot()
        if not snap.get('ready_to_arm'):
            failed = [x['label'] for x in snap.get('checks', []) if x.get('required') and not x.get('ok')]
            raise ReadinessError('revenue mode is not ready: ' + '; '.join(failed))
        # Avoid silently stacking identical recurring scouts when the operator clicks twice.
        area = str(area or 'Pinellas County, FL').strip()[:160]
        interval_hours = max(1, min(720, int(interval_hours or 24)))
        quantity = max(1, min(50, int(quantity or 10)))
        auto_prepare_count = max(0, min(20, int(auto_prepare_count or 3)))
        auto = self.automation.snapshot()
        for sched in auto.get('schedules') or []:
            if sched.get('pack_id') != 'price_marketing_scout' or not sched.get('enabled'):
                continue
            params = sched.get('params') if isinstance(sched.get('params'), dict) else None
            if params is None:
                try:
                    params = json.loads(sched.get('params_json') or '{}')
                except Exception:
                    params = {}
            if str(params.get('area') or '') == area and int(sched.get('interval_minutes') or 0) == interval_hours * 60:
                profile = {'armed_at': utcnow(), 'schedule_id': sched.get('id'), 'area': area, 'quantity': quantity, 'auto_prepare_count': auto_prepare_count, 'interval_hours': interval_hours, 'reused_existing_schedule': True}
                self._state['launch_profile'] = profile; self._save()
                return {'ok': True, 'schedule': sched, 'profile': profile, 'readiness': self.snapshot()}
        sched = self.revenue.schedule_scout(area, quantity, categories, auto_prepare_count, interval_hours, max_runs=max_runs)
        profile = {'armed_at': utcnow(), 'schedule_id': sched.get('id'), 'area': area, 'quantity': quantity, 'auto_prepare_count': auto_prepare_count, 'interval_hours': interval_hours, 'reused_existing_schedule': False}
        self._state['launch_profile'] = profile
        self._save()
        self.store.event('LAUNCH', f'Revenue mode armed: scout {area} every {interval_hours}h / up to {quantity} prospects / auto-build {auto_prepare_count}', schedule_id=sched.get('id'))
        return {'ok': True, 'schedule': sched, 'profile': profile, 'readiness': self.snapshot()}

    def clear_probe(self):
        self._state['web_probe'] = None
        self._save()
        return self.snapshot()
