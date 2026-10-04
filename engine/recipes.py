from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Dict, Iterable


def canonical(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, separators=(',', ':'), ensure_ascii=False)


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


class RecipeError(RuntimeError):
    pass


class ActionRecipeRegistry:
    """Host-owned typed delivery recipes.

    Models provide only a recipe id + bounded parameters. Connector id, action kind,
    destination and any fixed fields live in host configuration. The compiled recipe
    is hash-bound to the approved artifact snapshot before it becomes an external action.
    """

    def __init__(self, path: Path):
        self.path = Path(path)
        self.version = 1
        self.recipes: Dict[str, Dict[str, Any]] = {}
        self._load()

    def _load(self) -> None:
        if not self.path.exists():
            return
        raw = json.loads(self.path.read_text(encoding='utf-8'))
        self.version = int(raw.get('version', 1) or 1) if isinstance(raw, dict) else 1
        for row in raw.get('recipes', []) if isinstance(raw, dict) else []:
            if not isinstance(row, dict):
                continue
            rid = str(row.get('id') or '').strip()
            if rid:
                self.recipes[rid] = dict(row)

    def list(self) -> list[Dict[str, Any]]:
        rows = []
        for rid, r in self.recipes.items():
            rows.append({
                'id': rid,
                'label': str(r.get('label') or rid),
                'description': str(r.get('description') or ''),
                'enabled': bool(r.get('enabled')),
                'connector_id': str(r.get('connector_id') or ''),
                'action_kind': str(r.get('action_kind') or ''),
                'fields': r.get('fields') or {},
                'risk': str(r.get('risk') or 'external_write'),
            })
        return rows

    def enabled(self, recipe_id: str) -> Dict[str, Any]:
        r = self.recipes.get(str(recipe_id or '').strip())
        if not r:
            raise RecipeError(f'unknown action recipe: {recipe_id}')
        if not r.get('enabled'):
            raise RecipeError(f'action recipe disabled: {recipe_id}')
        return r

    @staticmethod
    def _coerce_field(name: str, spec: Dict[str, Any], value: Any) -> Any:
        typ = str(spec.get('type') or 'string')
        required = bool(spec.get('required'))
        if value is None or value == '':
            if 'default' in spec:
                value = spec.get('default')
            elif required:
                raise RecipeError(f'missing required recipe field: {name}')
            else:
                return None
        if typ == 'string':
            value = str(value)
            max_len = int(spec.get('max_length') or 4000)
            if len(value) > max_len:
                raise RecipeError(f'recipe field {name} exceeds {max_len} characters')
            allowed = spec.get('allowed')
            if isinstance(allowed, list) and value not in [str(x) for x in allowed]:
                raise RecipeError(f'recipe field {name} is not allowlisted')
            return value
        if typ == 'integer':
            try:
                value = int(value)
            except Exception as exc:
                raise RecipeError(f'recipe field {name} must be an integer') from exc
            lo = spec.get('min'); hi = spec.get('max')
            if lo is not None and value < int(lo): raise RecipeError(f'recipe field {name} below minimum')
            if hi is not None and value > int(hi): raise RecipeError(f'recipe field {name} above maximum')
            return value
        if typ == 'boolean':
            if isinstance(value, bool): return value
            if str(value).lower() in {'1','true','yes','on'}: return True
            if str(value).lower() in {'0','false','no','off'}: return False
            raise RecipeError(f'recipe field {name} must be boolean')
        if typ == 'string_list':
            if not isinstance(value, list):
                raise RecipeError(f'recipe field {name} must be a list')
            max_items = int(spec.get('max_items') or 8)
            if len(value) > max_items: raise RecipeError(f'recipe field {name} has too many items')
            max_len = int(spec.get('item_max_length') or 500)
            out = [str(x) for x in value]
            if any(len(x) > max_len for x in out): raise RecipeError(f'recipe field {name} item is too long')
            return out
        raise RecipeError(f'unsupported recipe field type {typ} for {name}')

    def compile(self, mission: Dict[str, Any], proposals: Iterable[Dict[str, Any]]) -> Dict[str, Any]:
        compiled = []
        selected = str(mission.get('delivery_recipe_id') or '').strip()
        for raw in list(proposals or [])[:8]:
            if not isinstance(raw, dict):
                raise RecipeError('recipe proposal must be an object')
            rid = str(raw.get('recipe_id') or selected or '').strip()
            if not rid:
                raise RecipeError('recipe proposal requires recipe_id')
            if selected and rid != selected:
                raise RecipeError(f'mission selected recipe {selected}; SHIPPING cannot substitute {rid}')
            spec = self.enabled(rid)
            params = raw.get('params') or {}
            if not isinstance(params, dict):
                raise RecipeError('recipe params must be an object')
            field_specs = spec.get('fields') or {}
            unknown = sorted(set(params) - set(field_specs))
            if unknown:
                raise RecipeError('unrecognized recipe field(s): ' + ', '.join(unknown))
            clean = {}
            for name, field_spec in field_specs.items():
                val = self._coerce_field(name, field_spec if isinstance(field_spec, dict) else {}, params.get(name))
                if val is not None:
                    clean[name] = val
            snap = mission.get('approval', {}).get('snapshot') or {}
            bind = {
                'mission_id': mission.get('id'),
                'mission_title': mission.get('title'),
                'recipe_id': rid,
                'approved_outputs': snap.get('outputs') or [],
                'quality_report_sha256': snap.get('quality_report_sha256'),
                'lineage_sha256': snap.get('lineage_sha256'),
            }
            compiled.append({
                'recipe_id': rid,
                'recipe_label': str(spec.get('label') or rid),
                'connector_id': str(spec.get('connector_id') or ''),
                'action_kind': str(spec.get('action_kind') or ''),
                'params': clean,
                'fixed': dict(spec.get('fixed') or {}),
                'artifact_binding': bind,
                'recipe_hash': sha256_text(canonical({'spec_id': rid, 'connector_id': spec.get('connector_id'), 'action_kind': spec.get('action_kind'), 'params': clean, 'fixed': spec.get('fixed') or {}, 'binding': bind})),
            })
        return {'version': 1, 'mission_id': mission.get('id'), 'selected_recipe_id': selected or None, 'recipes': compiled, 'recipe_plan_hash': sha256_text(canonical(compiled))}

    def to_actions(self, recipe_plan: Dict[str, Any]) -> list[Dict[str, Any]]:
        actions = []
        for row in recipe_plan.get('recipes', []) or []:
            kind = row.get('action_kind')
            cid = row.get('connector_id')
            p = row.get('params') or {}
            fixed = row.get('fixed') or {}
            binding = row.get('artifact_binding') or {}
            if kind == 'webhook.post':
                payload = {
                    'recipe_id': row.get('recipe_id'),
                    'mission': {'id': binding.get('mission_id'), 'title': binding.get('mission_title')},
                    'params': p,
                    'approved_artifacts': binding.get('approved_outputs') or [],
                    'quality_report_sha256': binding.get('quality_report_sha256'),
                    'lineage_sha256': binding.get('lineage_sha256'),
                }
                payload.update(fixed.get('payload') or {})
                actions.append({'kind': kind, 'connector_id': cid, 'payload': payload, '_recipe': row})
            elif kind == 'github.issue.create':
                title_prefix = str(fixed.get('title_prefix') or '')
                title = title_prefix + str(p.get('title') or binding.get('mission_title') or 'ULTRON delivery')
                body = str(p.get('body') or '')
                footer = f"\n\n---\nULTRON mission: {binding.get('mission_id')}\nRecipe: {row.get('recipe_id')}\nRecipe hash: {row.get('recipe_hash')}"
                actions.append({'kind': kind, 'connector_id': cid, 'title': title, 'body': body + footer, '_recipe': row})
            elif kind == 'github.issue.comment':
                body = str(p.get('body') or '')
                footer = f"\n\n---\nULTRON mission: {binding.get('mission_id')}\nRecipe hash: {row.get('recipe_hash')}"
                actions.append({'kind': kind, 'connector_id': cid, 'issue_number': p.get('issue_number'), 'body': body + footer, '_recipe': row})
            elif kind == 'email.send':
                body = str(p.get('body') or '')
                footer = f"\n\n---\nULTRON mission: {binding.get('mission_id')}\nRecipe: {row.get('recipe_id')}\nRecipe hash: {row.get('recipe_hash')}"
                actions.append({
                    'kind': kind, 'connector_id': cid,
                    'recipient_alias': p.get('recipient_alias'),
                    'subject': str(p.get('subject') or binding.get('mission_title') or 'ULTRON delivery'),
                    'body': body + footer,
                    'attachment_paths': p.get('attachment_paths') or [],
                    '_recipe': row,
                })
            else:
                raise RecipeError(f'unsupported recipe action kind: {kind}')
        return actions