from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Dict, List


class PackError(ValueError):
    pass


class _Safe(dict):
    def __missing__(self, key):
        raise PackError(f'missing required pack parameter: {key}')


class WorkflowPackRegistry:
    """Host-owned reusable mission templates.

    Models never define packs. A queue job supplies only bounded parameters and inputs;
    the host resolves workflow, budgets, delivery recipe and templates from this registry.
    """

    def __init__(self, path: Path):
        self.path = path
        self.version = 1
        self.packs: Dict[str, Dict[str, Any]] = {}
        self.reload()

    def reload(self) -> None:
        raw = json.loads(self.path.read_text(encoding='utf-8')) if self.path.exists() else {'version': 1, 'packs': []}
        self.version = int(raw.get('version', 1))
        packs = {}
        for item in raw.get('packs', []):
            self._validate(item)
            packs[item['id']] = dict(item)
        self.packs = packs

    @staticmethod
    def _validate(pack: Dict[str, Any]) -> None:
        pid = str(pack.get('id') or '').strip()
        if not pid or not pid.replace('_', '').replace('-', '').isalnum():
            raise PackError('pack id must be a simple identifier')
        if not pack.get('workflow_id'):
            raise PackError(f'pack {pid} requires workflow_id')
        for p in pack.get('parameters', []):
            name = str(p.get('name') or '').strip()
            if not name or not name.replace('_', '').isalnum():
                raise PackError(f'pack {pid} has invalid parameter name')

    def list(self) -> List[Dict[str, Any]]:
        return [dict(x) for x in self.packs.values()]

    def get(self, pack_id: str, *, require_enabled: bool = False) -> Dict[str, Any]:
        try:
            pack = self.packs[str(pack_id)]
        except KeyError:
            raise PackError(f'unknown workflow pack: {pack_id}')
        if require_enabled and not pack.get('enabled', False):
            raise PackError(f'workflow pack is disabled: {pack_id}')
        return dict(pack)

    def compile(self, pack_id: str, params: Dict[str, Any] | None = None) -> Dict[str, Any]:
        pack = self.get(pack_id, require_enabled=True)
        params = dict(params or {})
        allowed = {str(p.get('name')): p for p in pack.get('parameters', [])}
        unknown = sorted(set(params) - set(allowed))
        if unknown:
            raise PackError('unknown pack parameter(s): ' + ', '.join(unknown))
        normalized = {}
        for name, spec in allowed.items():
            value = params.get(name)
            if value is None:
                value = spec.get('default', '')
            value = str(value)
            if spec.get('required') and not value.strip():
                raise PackError(f'missing required pack parameter: {name}')
            max_len = max(1, int(spec.get('max_length', 4000)))
            if len(value) > max_len:
                raise PackError(f'pack parameter {name} exceeds {max_len} characters')
            normalized[name] = value
        title = str(pack.get('title_template') or pack.get('label') or pack_id).format_map(_Safe(normalized))
        brief = str(pack.get('brief_template') or '').format_map(_Safe(normalized))
        compiled = {
            'pack_id': pack_id,
            'pack_label': pack.get('label', pack_id),
            'pack_version': self.version,
            'workflow_id': pack.get('workflow_id', 'core_handoff'),
            'run_mode': pack.get('run_mode', 'auto'),
            'delivery_recipe_id': pack.get('delivery_recipe_id'),
            'token_budget': int(pack.get('token_budget', 0) or 0),
            'stage_token_limit': int(pack.get('stage_token_limit', 0) or 0),
            'title': title[:120],
            'brief': brief,
            'params': normalized,
        }
        canonical = json.dumps(compiled, sort_keys=True, separators=(',', ':')).encode('utf-8')
        compiled['pack_hash'] = hashlib.sha256(canonical).hexdigest()
        return compiled