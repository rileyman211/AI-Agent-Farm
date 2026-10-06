from __future__ import annotations
import json, subprocess, sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
MARKER = ROOT / "data" / "monetization_mode.json"

def main():
    MARKER.parent.mkdir(parents=True, exist_ok=True)
    MARKER.write_text(json.dumps({
        "version": 1,
        "active": True,
        "mode": "MONETIZATION_MODE",
        "activated_at": datetime.now(timezone.utc).isoformat(),
        "allocation": {"conversion_existing_opportunities": 80, "current_product_completion": 20, "new_discovery": 0},
        "discovery_locked": True,
        "recurring_product_spawning_locked": True,
        "allow_current_in_progress_product_to_finish": True,
        "milestone_gate": "M6_FIRST_VERIFIED_PAYMENT",
        "prompt_path": "docs/MONETIZATION_MODE_PROMPT.md",
    }, indent=2) + "\n", encoding="utf-8")
    result = subprocess.run([sys.executable, str(ROOT / "ULTRON_FIRST_CASH_BRIDGE_WINDOWS.py")], cwd=str(ROOT))
    raise SystemExit(result.returncode)

if __name__ == "__main__":
    main()