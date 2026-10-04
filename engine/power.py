from __future__ import annotations

import json
import threading
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional


TIERS = ('NORMAL', 'ELEVATED', 'FULL_POWER')
TIER_RANK = {name: i for i, name in enumerate(TIERS)}


def utcnow() -> str:
    return datetime.now(timezone.utc).isoformat()


def parse_ts(value: str | None):
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace('Z', '+00:00'))
    except Exception:
        return None


class PowerError(PermissionError):
    pass


class PowerBroker:
    """Host-owned, mission-scoped privilege grants.

    Grants never originate from model output. FULL_POWER is intentionally mission-bound and
    cannot silently become a standing/global permission. A NEXT_STAGE grant is consumed only
    after a stage finishes; a timed grant additionally expires by wall clock.
    """

    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.data = {'version': 1, 'grants': [], 'audit': []}
        self._load()

    def _load(self):
        if not self.path.exists():
            self._save()
            return
        try:
            raw = json.loads(self.path.read_text(encoding='utf-8'))
            if isinstance(raw, dict):
                self.data.update(raw)
        except Exception:
            # Fail closed: a corrupt privilege file does not imply any privilege.
            self.data = {'version': 1, 'grants': [], 'audit': [{'ts': utcnow(), 'event': 'corrupt_store_fail_closed'}]}
            self._save()

    def _save(self):
        tmp = self.path.with_suffix(self.path.suffix + '.tmp')
        tmp.write_text(json.dumps(self.data, indent=2, sort_keys=True), encoding='utf-8')
        tmp.replace(self.path)

    def _record(self, event: str, **fields):
        self.data.setdefault('audit', []).append({'ts': utcnow(), 'event': event, **fields})
        self.data['audit'] = self.data['audit'][-500:]

    def grant(self, agent_id: str, tier: str, mission_id: str, *, scope: str = 'MISSION', duration_minutes: int = 0, reason: str = '') -> Dict[str, Any]:
        tier = str(tier or '').upper().strip()
        scope = str(scope or 'MISSION').upper().strip()
        if tier not in TIERS:
            raise PowerError(f'unknown power tier: {tier}')
        if tier == 'NORMAL':
            self.revoke(agent_id=agent_id, mission_id=mission_id)
            return {'agent_id': agent_id, 'mission_id': mission_id, 'tier': 'NORMAL', 'status': 'ACTIVE'}
        if not mission_id:
            raise PowerError('ELEVATED/FULL_POWER grants must be bound to a specific mission')
        if scope not in {'NEXT_STAGE', 'MISSION', 'TIMED'}:
            raise PowerError('scope must be NEXT_STAGE, MISSION, or TIMED')
        if tier == 'FULL_POWER' and scope not in {'NEXT_STAGE', 'MISSION', 'TIMED'}:
            raise PowerError('FULL_POWER cannot be persistent/global')
        duration_minutes = max(0, min(int(duration_minutes or 0), 24 * 60))
        if scope == 'TIMED' and duration_minutes <= 0:
            raise PowerError('TIMED grants require duration_minutes > 0')
        expires_at = None
        if duration_minutes > 0:
            expires_at = (datetime.now(timezone.utc) + timedelta(minutes=duration_minutes)).isoformat()
        grant = {
            'id': str(uuid.uuid4()), 'agent_id': str(agent_id), 'mission_id': str(mission_id),
            'tier': tier, 'scope': scope, 'created_at': utcnow(), 'expires_at': expires_at,
            'remaining_stages': 1 if scope == 'NEXT_STAGE' else None,
            'reason': str(reason or '')[:500], 'status': 'ACTIVE',
            'external_actions': False,
        }
        with self.lock:
            # One effective grant per agent+mission. New explicit Commander choice replaces the old one.
            for row in self.data.get('grants', []):
                if row.get('status') == 'ACTIVE' and row.get('agent_id') == agent_id and row.get('mission_id') == mission_id:
                    row['status'] = 'REVOKED'; row['revoked_at'] = utcnow(); row['revoke_reason'] = 'superseded'
            self.data.setdefault('grants', []).append(grant)
            self._record('grant', grant_id=grant['id'], agent_id=agent_id, mission_id=mission_id, tier=tier, scope=scope, expires_at=expires_at)
            self._save()
        return dict(grant)

    def _active(self, row: Dict[str, Any]) -> bool:
        if row.get('status') != 'ACTIVE':
            return False
        exp = parse_ts(row.get('expires_at'))
        if exp and datetime.now(timezone.utc) >= exp:
            row['status'] = 'EXPIRED'; row['expired_at'] = utcnow()
            return False
        rem = row.get('remaining_stages')
        if rem is not None and int(rem) <= 0:
            row['status'] = 'EXPIRED'; row['expired_at'] = utcnow()
            return False
        return True

    def effective(self, agent_id: str, mission_id: str | None) -> Dict[str, Any]:
        with self.lock:
            changed = False
            candidates = []
            for row in self.data.get('grants', []):
                before = row.get('status')
                active = self._active(row)
                if row.get('status') != before:
                    changed = True
                if active and row.get('agent_id') == agent_id and row.get('mission_id') == mission_id:
                    candidates.append(row)
            if changed:
                self._save()
            if not candidates:
                return {'tier': 'NORMAL', 'scope': 'BASELINE', 'agent_id': agent_id, 'mission_id': mission_id, 'external_actions': False}
            row = max(candidates, key=lambda r: (TIER_RANK.get(r.get('tier'), 0), r.get('created_at') or ''))
            return dict(row)

    def consume_stage(self, agent_id: str, mission_id: str):
        with self.lock:
            changed = False
            for row in self.data.get('grants', []):
                if row.get('status') == 'ACTIVE' and row.get('agent_id') == agent_id and row.get('mission_id') == mission_id and row.get('scope') == 'NEXT_STAGE':
                    row['remaining_stages'] = max(0, int(row.get('remaining_stages') or 0) - 1)
                    if row['remaining_stages'] <= 0:
                        row['status'] = 'EXPIRED'; row['expired_at'] = utcnow()
                    self._record('consume_stage', grant_id=row.get('id'), agent_id=agent_id, mission_id=mission_id)
                    changed = True
            if changed:
                self._save()

    def revoke(self, *, grant_id: str | None = None, agent_id: str | None = None, mission_id: str | None = None, reason: str = 'commander_revoke') -> int:
        count = 0
        with self.lock:
            for row in self.data.get('grants', []):
                if row.get('status') != 'ACTIVE':
                    continue
                if grant_id and row.get('id') != grant_id:
                    continue
                if agent_id and row.get('agent_id') != agent_id:
                    continue
                if mission_id and row.get('mission_id') != mission_id:
                    continue
                row['status'] = 'REVOKED'; row['revoked_at'] = utcnow(); row['revoke_reason'] = reason
                self._record('revoke', grant_id=row.get('id'), agent_id=row.get('agent_id'), mission_id=row.get('mission_id'), reason=reason)
                count += 1
            if count:
                self._save()
        return count

    def expire_mission(self, mission_id: str):
        return self.revoke(mission_id=mission_id, reason='mission_terminal')

    def snapshot(self, mission_id: str | None = None) -> Dict[str, Any]:
        with self.lock:
            # Touch effective state so timed grants fail closed before reporting.
            for row in list(self.data.get('grants', [])):
                self._active(row)
            self._save()
            rows = [dict(x) for x in self.data.get('grants', []) if not mission_id or x.get('mission_id') == mission_id]
            return {
                'tiers': {
                    'NORMAL': {'host_tools': [], 'description': 'Bounded mission workspace only.'},
                    'ELEVATED': {'host_tools': ['fs.read', 'fs.list', 'fs.write(workspace)', 'shell.exec(workspace)'], 'description': 'Project-aware reads plus workspace-confined execution.'},
                    'FULL_POWER': {'host_tools': ['fs.read(any-local)', 'fs.list(any-local)', 'fs.write(any-local)', 'shell.exec(any-local)'], 'description': 'Mission-scoped local machine authority. External actions remain hard-gated.'},
                },
                'hardlines': ['external_publish', 'external_send', 'purchase', 'account_mutation', 'credential_exfiltration'],
                'grants': rows,
                'audit': list(self.data.get('audit', [])[-100:]),
            }