from __future__ import annotations

import hashlib
from typing import Any, Dict, List
from urllib.parse import urlparse

from .state import utcnow


WEB_TOOL_PREFIXES = ('web', 'browser')


class EvidenceLedger:
    """Host-owned evidence index joining immutable local inputs with agent-attested research sources."""

    def __init__(self, workspace):
        self.workspace = workspace

    @staticmethod
    def _source_id(seed: str) -> str:
        return 'src_' + hashlib.sha256(seed.encode('utf-8', 'replace')).hexdigest()[:14]

    @staticmethod
    def _valid_url(url: str) -> bool:
        try:
            u = urlparse(url)
            return u.scheme in {'http', 'https'} and bool(u.netloc)
        except Exception:
            return False

    @staticmethod
    def _provider_web_tools(step_rec: Dict[str, Any]) -> List[str]:
        tools = []
        for ev in step_rec.get('provider_events', []) or []:
            if str(ev.get('event') or '') not in {'tool.started', 'tool.completed'}:
                continue
            name = str(ev.get('tool') or '').strip()
            lower = name.lower().replace('_', '.').replace('-', '.')
            if lower.startswith(WEB_TOOL_PREFIXES):
                tools.append(name)
        return sorted(set(tools))

    def initialize(self, mission: Dict[str, Any]) -> Dict[str, Any]:
        sources = []
        ing_by_source = {str(x.get('source_path')): x for x in mission.get('ingestion', []) or []}
        for item in mission.get('input_files', []) or []:
            rel = str(item.get('path') or '')
            ing = ing_by_source.get(rel, {})
            sources.append({
                'source_id': self._source_id('local:' + rel + ':' + str(item.get('sha256') or '')),
                'type': 'local_input', 'path': rel, 'sha256': item.get('sha256'), 'bytes': item.get('size'),
                'semantic_sidecar': ing.get('sidecar_path'), 'verification': 'host_hashed', 'captured_at': utcnow(),
            })
        ledger = {'version': 1, 'mission_id': mission['id'], 'created_at': utcnow(), 'sources': sources}
        self.workspace.runtime_write_json(mission['id'], 'meta/evidence_ledger.json', ledger)
        return ledger

    def capture_research(self, mission: Dict[str, Any], payload: Dict[str, Any], step_rec: Dict[str, Any]) -> Dict[str, Any]:
        ledger = mission.get('evidence_ledger') or self.initialize(mission)
        sources = list(ledger.get('sources') or [])
        web_tools = self._provider_web_tools(step_rec)
        provider = str(step_rec.get('provider') or '')
        for raw in (payload.get('research_sources') or [])[:20]:
            if not isinstance(raw, dict):
                continue
            url = str(raw.get('url') or '').strip()[:2000]
            if not self._valid_url(url):
                continue
            title = ' '.join(str(raw.get('title') or '').split())[:300]
            claim = ' '.join(str(raw.get('claim') or '').split())[:900]
            excerpt = ' '.join(str(raw.get('evidence') or raw.get('excerpt') or '').split())[:500]
            declared_tool = str(raw.get('tool') or '').strip()[:120]
            sid = self._source_id(url + '\n' + claim)
            if any(x.get('source_id') == sid for x in sources):
                continue
            if provider == 'starnet' and web_tools:
                verification = 'starnet_web_tool_backed_attestation'
            elif provider == 'simulation':
                verification = 'simulation_attestation_only'
            else:
                verification = 'agent_attestation_only'
            sources.append({
                'source_id': sid, 'type': 'web_research', 'url': url, 'title': title, 'claim': claim,
                'excerpt': excerpt, 'declared_tool': declared_tool, 'observed_web_tools': web_tools,
                'verification': verification, 'captured_at': utcnow(), 'provider': provider,
                'provider_run_id': (step_rec.get('provider_metadata') or {}).get('run_id'),
            })
        ledger = {'version': 1, 'mission_id': mission['id'], 'created_at': ledger.get('created_at') or utcnow(), 'updated_at': utcnow(), 'sources': sources}
        self.workspace.runtime_write_json(mission['id'], 'meta/evidence_ledger.json', ledger)
        return ledger

    @staticmethod
    def prompt_summary(ledger: Dict[str, Any] | None, max_sources: int = 16) -> str:
        rows = []
        for src in (ledger or {}).get('sources', [])[:max_sources]:
            if src.get('type') == 'local_input':
                rows.append(f"- {src.get('source_id')}: LOCAL {src.get('path')} sha256={str(src.get('sha256') or '')[:16]}…")
            else:
                rows.append(f"- {src.get('source_id')}: WEB {src.get('url')} // {src.get('claim') or src.get('title') or '(no claim)'} // {src.get('verification')}")
        return '\n'.join(rows) if rows else '(no evidence sources indexed yet)'