import json
from pathlib import Path

from engine.packs import WorkflowPackRegistry


def enabled_pack_registry(source: Path, destination: Path, enabled_ids):
    source = Path(source)
    destination = Path(destination)
    raw = json.loads(source.read_text(encoding="utf-8"))
    wanted = {str(x) for x in enabled_ids}
    for row in raw.get("packs") or []:
        if str(row.get("id") or "") in wanted:
            row["enabled"] = True
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(json.dumps(raw, indent=2), encoding="utf-8")
    return WorkflowPackRegistry(destination)