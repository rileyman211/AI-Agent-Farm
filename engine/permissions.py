from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Dict, Any


class CapabilityError(PermissionError):
    pass


class CapabilityRegistry:
    def __init__(self, path: Path):
        self.path = Path(path)
        raw = self.path.read_bytes()
        payload = json.loads(raw)
        self.source_sha256 = hashlib.sha256(raw).hexdigest()
        self.agents: Dict[str, Dict[str, Any]] = {a['id']: a for a in payload.get('agents', [])}

    def source_is_current(self) -> bool:
        """A changed policy must be loaded before recovery can test it."""
        try:
            return hashlib.sha256(self.path.read_bytes()).hexdigest() == self.source_sha256
        except OSError:
            return False

    def agent(self, agent_id: str) -> Dict[str, Any]:
        if agent_id not in self.agents:
            raise CapabilityError(f'unknown agent: {agent_id}')
        return self.agents[agent_id]

    def allows(self, agent_id: str, capability: str) -> bool:
        agent = self.agent(agent_id)
        if capability in set(agent.get('deny', [])):
            return False
        return capability in set(agent.get('capabilities', []))

    def require(self, agent_id: str, capability: str) -> None:
        if not self.allows(agent_id, capability):
            raise CapabilityError(f"{agent_id} is not permitted to use capability '{capability}'")

    def path_allowed(self, agent_id: str, rel: str, mode: str) -> bool:
        agent = self.agent(agent_id)
        clean = str(rel or '').replace('\\', '/').lstrip('/')
        key = 'read_paths' if mode == 'read' else 'write_paths'
        allowed = agent.get(key, []) or []
        return any(clean == prefix.rstrip('/') or clean.startswith(prefix.rstrip('/') + '/') for prefix in allowed)
