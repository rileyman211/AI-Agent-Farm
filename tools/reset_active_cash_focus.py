# LEGACY STRATEGY REVERSION GUARD
from pathlib import Path as _ULTRON_GUARD_PATH
import json as _ULTRON_GUARD_JSON, os as _ULTRON_GUARD_OS
_ULTRON_GUARD_ROOT = _ULTRON_GUARD_PATH(__file__).resolve().parents[1]
def _ultron_guard_cash_mode(path):
    try:
        data = _ULTRON_GUARD_JSON.loads(path.read_text(encoding="utf-8-sig"))
        return bool(data.get("enabled")) and any(marker in str(data.get("mode") or "").upper() for marker in ("CASH", "CAPITAL_FLEXIBLE_REVENUE_LAUNCH"))
    except Exception:
        return False

def _ultron_guard_active(path):
    try:
        data = _ULTRON_GUARD_JSON.loads(path.read_text(encoding="utf-8-sig"))
        return bool(data.get("active"))
    except Exception:
        return False
if (
    _ULTRON_GUARD_OS.environ.get("ULTRON_ALLOW_LEGACY_STRATEGY_REVERSION") != "1"
    and (
        _ultron_guard_active(_ULTRON_GUARD_ROOT / "data" / "monetization_mode.json")
        or _ultron_guard_active(_ULTRON_GUARD_ROOT / "data" / "today_cash_sprint.json")
        or _ultron_guard_cash_mode(_ULTRON_GUARD_ROOT / "config" / "first_cash_bridge.json")
    )
):
    raise SystemExit(
        "REFUSED: this is a legacy strategy writer and cannot run while Monetization/Today-Cash mode is active. "
        "Set ULTRON_ALLOW_LEGACY_STRATEGY_REVERSION=1 only for an intentional rollback."
    )
# END LEGACY STRATEGY REVERSION GUARD
from pathlib import Path
import json, os
p=_ULTRON_GUARD_ROOT / "config" / "active_cash_offers.json"
d=json.loads(p.read_text(encoding="utf-8"))
allowed={"life_science_b2b_prospecting","white_label_fulfillment","ai_microservice"}
for x in d.get("offers",[]):
    x["enabled"]=x.get("id") in allowed
    if not x["enabled"]:
        x["cash_priority"]=0
tmp=p.with_name(f".{p.name}.{os.getpid()}.tmp")
tmp.write_text(json.dumps(d,indent=2,ensure_ascii=False)+"\n",encoding="utf-8")
os.replace(tmp,p)
print([(x["id"],x["enabled"],x.get("cash_priority")) for x in d["offers"]])