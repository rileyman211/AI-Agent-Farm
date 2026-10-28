"""Current-process evidence that a configured local role executed admitted work.

The saved receipt is history. Only the owning engine's post-save commit can
make it usable for launch admission; JSON import and restart cannot restore it.
"""
from __future__ import annotations

import hashlib
import json
import os
import time
import uuid
from pathlib import Path

from .fs_safety import checked_path
from .provider_context import admit_ollama_prompt
from .providers import OllamaProvider
from .source_identity import source_fingerprint
from .state import utcnow


def _sha(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':'),
                                     allow_nan=False).encode()).hexdigest()


class WorkerVerification:
    def __init__(self, engine):
        self.engine = engine
        self._source_root = Path(__file__).resolve().parents[1]
        self._loaded_source = source_fingerprint(self._source_root)
        self._loaded_workflows = self._workflow_sources()
        self._attempts = {}
        self._verified = {}
        self._latest = {}

    def _workflow_sources(self):
        return _sha({p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                     for p in sorted(self.engine.workflows.directory.glob('*.json'))})

    def _binding(self, model):
        e = self.engine
        if (type(e.provider) is not OllamaProvider
                or not e.permissions.source_is_current()
                or not e.workspace.permissions.source_is_current()
                or e.permissions.source_sha256 != e.workspace.permissions.source_sha256
                or source_fingerprint(self._source_root) != self._loaded_source
                or self._workflow_sources() != self._loaded_workflows):
            return None
        return _sha({
            'source': self._loaded_source, 'workflow_sources': self._loaded_workflows,
            'workflows': e.workflows.workflows, 'authority': e.permissions.agents,
            'authority_source': e.permissions.source_sha256,
            'swarm': {key: (sorted(value) if isinstance(value, set) else value)
                      for key, value in vars(e.swarm).items()} if e.swarm is not None else None,
            'provider': e.provider.name, 'default_model': e.provider.model,
            'url': e.provider.url, 'timeout': e.provider.timeout,
            'model': model, 'allocation': admit_ollama_prompt('', model),
            'temperature': os.environ.get('OLLAMA_TEMPERATURE', '0.1') or '0.1',
        })

    def begin(self, mission, step):
        if type(self.engine.provider) is not OllamaProvider:
            return
        key = (step['agent_id'], step.get('worker_model') or self.engine.provider.model)
        self._verified.pop(key, None)
        try:
            binding = self._binding(key[1])
        except (OSError, ValueError, TypeError):
            binding = None
        operation = uuid.uuid4().hex
        self._latest[key] = operation
        step['worker_verification'] = {'version': 1, 'operation_id': operation,
                                       'state': 'VERIFYING', 'mission_id': mission['id'],
                                       'agent_id': key[0], 'model': key[1]}
        self._attempts[operation] = {
            'key': key, 'provider': self.engine.provider, 'binding': binding,
            'mission': mission, 'step': step, 'started_ns': time.monotonic_ns(),
        }

    def prepare(self, mission, step):
        """Produce history before state save, without opening launch admission."""
        receipt = step.get('worker_verification') or {}
        attempt = self._attempts.get(receipt.get('operation_id'))
        if not attempt or attempt['step'] is not step:
            return
        receipt['state'] = 'UNVERIFIED'
        calls = step.get('provider_calls') or []
        metadata = step.get('provider_metadata') or {}
        try:
            if (attempt['provider'] is not self.engine.provider or not attempt['binding']
                    or self._latest.get(attempt['key']) != receipt['operation_id']
                    or attempt['binding'] != self._binding(attempt['key'][1])
                    or step.get('status') != 'COMPLETE' or mission.get('status') in {'FAILED', 'CANCELLED'}
                    or metadata.get('done') is not True or metadata.get('done_reason') != 'stop'
                    or not calls or any(
                        call.get('provider_returned_normally') is not True
                        or call.get('token_usage_observed') is not True
                        or (call.get('model_identity') or {}).get('status') != 'TAG_MATCH'
                        or not isinstance(call.get('host_timing', {}).get('elapsed_ns'), int)
                        for call in calls)):
                return
            relative = Path(mission['id']) / step['artifact']
            artifact = checked_path(self.engine.artifacts.runs_dir, relative)
            receipt.update(
                state='VERIFIED', verified_at=utcnow(), configuration_sha256=attempt['binding'],
                stage_id=step['stage_id'], attempt=step['attempt'],
                artifact={'path': relative.as_posix(), 'size': artifact.stat().st_size,
                          'sha256': hashlib.sha256(artifact.read_bytes()).hexdigest()},
                provider_calls=len(calls), input_tokens=step['input_tokens'], output_tokens=step['output_tokens'],
                host_elapsed_ns=sum(call['host_timing']['elapsed_ns'] for call in calls),
                scope='accepted_engine_stage; not mission quality, approval or delivery',
            )
        except (OSError, ValueError, TypeError, RuntimeError):
            return

    def commit(self, step):
        """Called under the engine lock only after successful manifest/state save."""
        receipt = step.get('worker_verification') or {}
        attempt = self._attempts.pop(receipt.get('operation_id'), None)
        if (attempt and receipt.get('state') == 'VERIFIED'
                and self._latest.get(attempt['key']) == receipt.get('operation_id')):
            self._verified[attempt['key']] = {**attempt, 'receipt': json.loads(json.dumps(receipt)),
                                             'verified_ns': time.monotonic_ns()}

    def abandon(self, step):
        receipt = step.get('worker_verification') or {}
        if self._attempts.pop(receipt.get('operation_id'), None):
            receipt.update(state='UNVERIFIED', reason='engine stage did not commit successfully')

    def snapshot(self, pack_rows):
        e = self.engine
        required = set()
        for pack in pack_rows:
            workflow = e.workflows.validate_for_execution(pack['workflow_id'], e.permissions)
            for stage in workflow['stages']:
                worker = e.swarm.select(mission_id='worker-verification', workflow_id=workflow['id'],
                                        stage_id=stage['id'], agent_id=stage['agent_id'],
                                        pack_id=pack['id']) if e.swarm else {}
                required.add((stage['agent_id'], worker.get('model') or e.provider.model))
        rows = []
        with e.store.lock:
            for key in sorted(required):
                verified = self._verified.get(key)
                row = {'agent_id': key[0], 'model': key[1], 'state': 'UNVERIFIED'}
                if verified:
                    receipt = verified['receipt']
                    artifact = receipt['artifact']
                    try:
                        path = checked_path(e.artifacts.runs_dir, artifact['path'])
                        current = (verified['provider'] is e.provider
                                   and self._latest.get(key) == receipt.get('operation_id')
                                   and verified['binding'] == self._binding(key[1])
                                   and time.monotonic_ns() - verified['verified_ns'] < 24 * 3600 * 10**9
                                   and verified['step'].get('status') == 'COMPLETE'
                                   and path.stat().st_size == artifact['size']
                                   and hashlib.sha256(path.read_bytes()).hexdigest() == artifact['sha256'])
                    except (OSError, ValueError, TypeError, RuntimeError):
                        current = False
                    if current:
                        row.update(state='VERIFIED', receipt=receipt)
                    else:
                        # Once observed stale, an old operation cannot revive
                        # merely because a configuration is later restored.
                        self._verified.pop(key, None)
                        row['reason'] = 'execution configuration, provider, age or physical step evidence changed'
                if row['state'] != 'VERIFIED' and any(
                        a['key'] == key and a['step'].get('status') == 'RUNNING'
                        and self._latest.get(key) == operation
                        for operation, a in self._attempts.items()):
                    row['state'] = 'VERIFYING'
                rows.append(row)
        ok = bool(rows) and all(row['state'] == 'VERIFIED' for row in rows)
        missing = ', '.join(row['agent_id'] + '/' + row['model'] for row in rows if row['state'] != 'VERIFIED')
        return {'ok': ok, 'workers': rows, 'scope': 'current process, role/model and configuration',
                'detail': ('Required local workers have current accepted engine execution evidence; mission QA remains separate.'
                           if ok else 'Worker execution is unverified: ' + missing +
                           '. Complete admitted manual mission stages; metadata, web probes and saved labels cannot verify a worker.')}
