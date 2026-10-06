from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Dict


class SwarmRegistry:
    """Maps existing safety roles onto many logical worker identities.

    Logical workers do not grant new permissions and do not imply physical model
    concurrency. They provide specialization, deterministic identities, and model
    routing while the AutomationQueue separately bounds concurrent missions.
    """

    def __init__(self, path: Path):
        payload = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
        self.enabled = bool(payload.get("enabled", False))
        self.version = int(payload.get("version", 1) or 1)
        self.default_model = str(payload.get("default_model") or "").strip()
        self.light_model = str(payload.get("light_model") or "").strip()
        self.physical_concurrency = max(1, min(8, int(payload.get("physical_concurrency", 1) or 1)))
        self.pools = [p for p in payload.get("pools", []) if isinstance(p, dict) and p.get("id")]
        self.lanes = [p for p in payload.get("money_lanes", []) if isinstance(p, dict) and p.get("id")]
        self.low_priority_pack_ids = {str(x) for x in (payload.get("low_priority_pack_ids") or []) if str(x)}
        self.low_priority_boost = int(payload.get("low_priority_boost", -40) or -40)

    @staticmethod
    def _allowed(pool: Dict[str, Any], key: str, value: str) -> bool:
        values = [str(x) for x in (pool.get(key) or []) if str(x)]
        return not values or str(value) in values

    def lane_for_pack(self, pack_id: str) -> Dict[str, Any]:
        pack_id = str(pack_id or "")
        for lane in self.lanes:
            if pack_id in {str(x) for x in (lane.get("pack_ids") or [])}:
                return {
                    "id": str(lane["id"]),
                    "label": str(lane.get("label") or lane["id"]),
                    "priority_boost": int(lane.get("priority_boost", 0) or 0),
                    "allocation_percent": int(lane.get("allocation_percent", 0) or 0),
                }
        if pack_id in self.low_priority_pack_ids:
            return {"id": "legacy_low_priority", "label": "Legacy / deprioritized", "priority_boost": self.low_priority_boost, "allocation_percent": 0}
        return {"id": "general_support", "label": "General support", "priority_boost": 0, "allocation_percent": 0}

    def effective_priority(self, pack_id: str, base_priority: int) -> int:
        return int(base_priority or 0) + int(self.lane_for_pack(pack_id).get("priority_boost", 0) or 0)

    def select(self, *, mission_id: str, workflow_id: str, stage_id: str, agent_id: str, pack_id: str = "") -> Dict[str, Any]:
        fallback = {
            "enabled": False,
            "worker_id": f"{agent_id}_{str(mission_id)[:8]}",
            "pool_id": "role_default",
            "slot": 1,
            "logical_slots": 1,
            "model": self.default_model,
            "specialty": "",
        }
        if not self.enabled:
            return fallback
        for pool in self.pools:
            if not self._allowed(pool, "workflow_ids", workflow_id):
                continue
            if not self._allowed(pool, "stage_ids", stage_id):
                continue
            if not self._allowed(pool, "agent_ids", agent_id):
                continue
            if not self._allowed(pool, "pack_ids", pack_id):
                continue
            slots = max(1, min(500, int(pool.get("logical_slots", 1) or 1)))
            seed = f"{mission_id}|{workflow_id}|{stage_id}|{agent_id}|{pool['id']}".encode("utf-8")
            slot = int.from_bytes(hashlib.sha256(seed).digest()[:8], "big") % slots + 1
            width = max(2, len(str(slots)))
            return {
                "enabled": True,
                "worker_id": f"{pool['id']}_{slot:0{width}d}",
                "pool_id": str(pool["id"]),
                "slot": slot,
                "logical_slots": slots,
                "model": str(pool.get("model") or self.default_model).strip(),
                "specialty": str(pool.get("specialty") or "").strip(),
            }
        return fallback

    def summary(self) -> Dict[str, Any]:
        return {
            "enabled": self.enabled,
            "version": self.version,
            "physical_concurrency": self.physical_concurrency,
            "logical_slots": sum(max(1, int(p.get("logical_slots", 1) or 1)) for p in self.pools),
            "pools": len(self.pools),
            "money_lanes": [self.lane_for_pack((lane.get("pack_ids") or [""])[0]) | {"pack_ids": list(lane.get("pack_ids") or [])} for lane in self.lanes],
            "default_model": self.default_model,
            "light_model": self.light_model,
        }