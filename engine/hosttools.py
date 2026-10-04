from __future__ import annotations

import hashlib
import os
import re
import shlex
import subprocess
from pathlib import Path
from typing import Any, Dict, Iterable

from .power import PowerBroker, PowerError
from .state import utcnow


class HostToolError(PermissionError):
    pass


EXTERNAL_COMMAND_RE = re.compile(
    r'(?i)(?:\bcurl\b|\bwget\b|\binvoke-webrequest\b|\binvoke-restmethod\b|\bssh\b|\bscp\b|\bsftp\b|\bftp\b|\bnc\b|\bnetcat\b|\bgit\s+push\b|\bgh\s+(?:pr|repo|api|release|workflow)\b|https?://)'
)
SECRET_PATH_RE = re.compile(r'(?i)(?:^|[\\/])(?:\.ssh|\.aws|\.azure|\.gnupg|\.git|credentials?)(?:[\\/]|$)|(?:^|[\\/])\.env(?:\.|$)')
CATASTROPHIC_RE = re.compile(r'(?i)(?:\brm\s+-rf\s+[/~]|\bdel\s+/[fsq].*[a-z]:\\|\bformat\s+[a-z]:|\bdiskpart\b|\bmkfs\b|\bshutdown\b|\breboot\b)')


class HostToolBroker:
    """Executes model-requested host tools only after a host-owned power decision.

    This is not a general sandbox. FULL_POWER is explicitly powerful. The broker still keeps
    non-negotiable hardlines around outbound/exfiltration-shaped commands and common credential stores.
    """

    def __init__(self, project_root: Path, runs_root: Path, power: PowerBroker):
        self.project_root = Path(project_root).resolve()
        self.runs_root = Path(runs_root).resolve()
        self.power = power
        self.max_read = 20000
        self.max_output = 20000
        self.timeout = max(3, min(int(os.environ.get('ULTRON_HOST_TOOL_TIMEOUT', '20') or 20), 120))

    def _workspace_root(self, mission_id: str) -> Path:
        return (self.runs_root / mission_id / 'workspace').resolve()

    @staticmethod
    def _inside(path: Path, root: Path) -> bool:
        return path == root or root in path.parents

    def _resolve(self, raw: str, mission_id: str) -> Path:
        raw = str(raw or '').strip()
        ws = self._workspace_root(mission_id)
        if raw.startswith('workspace:'):
            return (ws / raw.split(':', 1)[1].lstrip('/\\')).resolve()
        p = Path(raw).expanduser()
        if not p.is_absolute():
            p = ws / p
        return p.resolve()

    def _guard_path(self, path: Path, mission_id: str, tier: str, *, write=False):
        ws = self._workspace_root(mission_id)
        if SECRET_PATH_RE.search(str(path)):
            raise HostToolError('credential/secret path is on the host hardline')
        if tier == 'NORMAL':
            raise HostToolError('NORMAL tier does not grant host filesystem tools')
        if tier == 'ELEVATED':
            if write and not self._inside(path, ws):
                raise HostToolError('ELEVATED writes are confined to the mission workspace')
            if not write and not (self._inside(path, ws) or self._inside(path, self.project_root)):
                raise HostToolError('ELEVATED reads are confined to ULTRON project + mission workspace')
        # FULL_POWER may reach any local non-hardline path.

    def _safe_env(self):
        keep = ('PATH', 'SYSTEMROOT', 'WINDIR', 'COMSPEC', 'TEMP', 'TMP', 'HOME', 'USERPROFILE', 'LANG')
        return {k: v for k, v in os.environ.items() if k.upper() in keep}

    def execute(self, agent_id: str, mission_id: str, action: Dict[str, Any]) -> Dict[str, Any]:
        grant = self.power.effective(agent_id, mission_id)
        tier = grant.get('tier', 'NORMAL')
        tool = str(action.get('tool') or '').strip().lower()
        base = {'ts': utcnow(), 'agent_id': agent_id, 'mission_id': mission_id, 'tier': tier, 'tool': tool, 'grant_id': grant.get('id')}
        if tier == 'NORMAL':
            raise HostToolError(f'{agent_id} has NORMAL power; host tool {tool!r} denied')

        if tool in {'fs.read', 'fs.list', 'fs.write'}:
            path = self._resolve(action.get('path', ''), mission_id)
            self._guard_path(path, mission_id, tier, write=(tool == 'fs.write'))
            if tool == 'fs.read':
                if not path.is_file():
                    raise HostToolError('fs.read target is not a file')
                data = path.read_bytes()
                if b'\x00' in data[:4096]:
                    raise HostToolError('binary host file read is not exposed to the model')
                text = data.decode('utf-8', 'replace')[:self.max_read]
                return {**base, 'ok': True, 'path': str(path), 'size': len(data), 'content': text, 'sha256': hashlib.sha256(data).hexdigest()}
            if tool == 'fs.list':
                if not path.is_dir():
                    raise HostToolError('fs.list target is not a directory')
                rows = []
                for p in sorted(path.iterdir(), key=lambda x: x.name.lower())[:250]:
                    rows.append({'name': p.name, 'type': 'dir' if p.is_dir() else 'file', 'size': p.stat().st_size if p.is_file() else 0})
                return {**base, 'ok': True, 'path': str(path), 'entries': rows}
            content = str(action.get('content') or '')
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding='utf-8')
            data = path.read_bytes()
            return {**base, 'ok': True, 'path': str(path), 'size': len(data), 'sha256': hashlib.sha256(data).hexdigest()}

        if tool == 'shell.exec':
            command = str(action.get('command') or '').strip()
            if not command:
                raise HostToolError('shell.exec requires a command')
            if EXTERNAL_COMMAND_RE.search(command):
                raise HostToolError('outbound/network/publish-shaped shell command is hard-gated; separate external-action approval is required')
            if CATASTROPHIC_RE.search(command):
                raise HostToolError('catastrophic host command is on the hardline')
            cwd = self._resolve(action.get('cwd') or 'workspace:', mission_id)
            self._guard_path(cwd, mission_id, tier, write=False)
            if tier == 'ELEVATED' and not self._inside(cwd, self._workspace_root(mission_id)):
                raise HostToolError('ELEVATED shell cwd must stay inside the mission workspace')
            if not cwd.is_dir():
                raise HostToolError('shell cwd is not a directory')
            proc = subprocess.run(command, cwd=str(cwd), shell=True, capture_output=True, text=True, timeout=self.timeout, env=self._safe_env())
            stdout = (proc.stdout or '')[:self.max_output]
            stderr = (proc.stderr or '')[:self.max_output]
            return {**base, 'ok': proc.returncode == 0, 'command': command, 'cwd': str(cwd), 'exit_code': proc.returncode, 'stdout': stdout, 'stderr': stderr}

        raise HostToolError(f'unknown host tool: {tool}')

    def execute_many(self, agent_id: str, mission_id: str, actions: Iterable[Dict[str, Any]]) -> list[Dict[str, Any]]:
        results = []
        for raw in list(actions or [])[:8]:
            if not isinstance(raw, dict):
                continue
            try:
                results.append(self.execute(agent_id, mission_id, raw))
            except Exception as exc:
                results.append({'ts': utcnow(), 'agent_id': agent_id, 'mission_id': mission_id, 'tier': self.power.effective(agent_id, mission_id).get('tier', 'NORMAL'), 'tool': str(raw.get('tool') or ''), 'ok': False, 'error': str(exc)[:1200]})
        return results