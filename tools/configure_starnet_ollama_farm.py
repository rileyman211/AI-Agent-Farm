from __future__ import annotations
import json, os, shutil, sys, time
from pathlib import Path

MODEL = os.environ.get("ULTRON_LOCAL_MODEL", "qwen3:1.7b").strip() or "qwen3:1.7b"
NOW = int(time.time() * 1000)

ROLES = [
    ("oracle", "ORACLE", "Reconnaissance / intelligence. Research and verify evidence; do not invent sources or external outcomes."),
    ("vector", "VECTOR", "Strategy / routing. Turn evidence into prioritized executable plans and acceptance criteria."),
    ("forge", "FORGE", "Production / build. Produce the requested deliverables from verified inputs."),
    ("watchdog", "WATCHDOG", "QA / verification. Inspect outputs, reject weak or unsupported work, and require corrections."),
    ("shipping", "SHIPPING", "Approved delivery / packaging. Prepare delivery only after the required approval gates."),
]

def candidates():
    home = Path.home()
    vals = []
    local = os.environ.get("LOCALAPPDATA")
    app = os.environ.get("APPDATA")
    if local:
        vals += [Path(local) / "StarNet" / "workspaces", Path(local) / "Skynet" / "workspaces"]
    if app:
        vals += [Path(app) / "ai.skynet.harness" / "workspaces"]
    vals += [
        home / "AppData" / "Local" / "StarNet" / "workspaces",
        home / "AppData" / "Roaming" / "ai.skynet.harness" / "workspaces",
    ]
    out=[]
    for p in vals:
        if p not in out:
            out.append(p)
    return out

def load_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8-sig"))

def backup(path: Path):
    if path.exists():
        dst = path.with_name(path.name + f".pre-ultron-ollama-{NOW}.bak")
        shutil.copy2(path, dst)
        return dst
    return None

def role_record(agent_id, name, system, prior=None):
    row = dict(prior or {})
    row.update({
        "agentId": agent_id,
        "name": name,
        "provider": "ollama",
        "model": MODEL,
        "role": row.get("role") or system.split(".")[0],
        "approvalMode": "ask",
        "system": row.get("system") or system,
    })
    return row

def patch_roster(path: Path):
    doc = load_json(path) if path.exists() else {"version": 1, "agents": []}
    existing = doc.get("agents")
    if not isinstance(existing, list):
        existing = []
    by_id = {str(x.get("agentId","")).casefold(): x for x in existing if isinstance(x, dict)}
    by_name = {str(x.get("name","")).casefold(): x for x in existing if isinstance(x, dict)}
    used=set()
    patched=[]
    role_names={name.casefold() for _,name,_ in ROLES}
    role_ids={aid.casefold() for aid,_,_ in ROLES}
    for aid,name,system in ROLES:
        prior = by_id.get(aid.casefold()) or by_name.get(name.casefold())
        row = role_record(aid,name,system,prior)
        patched.append(row)
        if prior is not None:
            used.add(id(prior))
    # Preserve unrelated user-created crew, but force any accidental duplicate role-named
    # records out so /v1 model resolution is deterministic.
    for row in existing:
        if not isinstance(row, dict) or id(row) in used:
            continue
        if str(row.get("agentId","")).casefold() in role_ids or str(row.get("name","")).casefold() in role_names:
            continue
        patched.append(row)
    doc["version"] = max(1, int(doc.get("version", 1) or 1))
    doc["updatedAt"] = NOW
    doc["agents"] = patched
    path.write_text(json.dumps(doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return patched

def patch_save(path: Path):
    if not path.exists():
        return
    data = load_json(path)
    doc = data.get("doc")
    if not isinstance(doc, dict):
        return

    hero = doc.get("agent")
    if not isinstance(hero, dict):
        hero = {}
    # VECTOR is the existing lead/overseer in the user's station. Preserve its docs/persona/stats.
    hero["id"] = "vector"
    hero["name"] = "VECTOR"
    hero["provider"] = "ollama"
    hero["model"] = MODEL
    doc["agent"] = hero
    doc["prov"] = "ollama"

    current = doc.get("agents")
    if not isinstance(current, list):
        current = []
    by_id = {str(x.get("id","")).casefold(): x for x in current if isinstance(x, dict)}
    by_name = {str(x.get("name","")).casefold(): x for x in current if isinstance(x, dict)}
    role_ids={aid.casefold() for aid,_,_ in ROLES}
    role_names={name.casefold() for _,name,_ in ROLES}

    crew=[]
    for aid,name,system in ROLES:
        if aid == "vector":
            continue
        prior = by_id.get(aid.casefold()) or by_name.get(name.casefold()) or {}
        row = dict(prior)
        row["id"] = aid
        row["name"] = name
        row["provider"] = "ollama"
        row["model"] = MODEL
        if not row.get("role"):
            row["role"] = system.split(".")[0]
        crew.append(row)

    for row in current:
        if not isinstance(row, dict):
            continue
        if str(row.get("id","")).casefold() in role_ids or str(row.get("name","")).casefold() in role_names:
            continue
        crew.append(row)

    doc["agents"] = crew
    doc["updatedAt"] = NOW
    data["updatedAt"] = NOW
    data["savedAt"] = NOW
    data["doc"] = doc
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

def main():
    workspace = None
    for p in candidates():
        if (p / "agent.roster.json").exists() or (p / "agent.save.json").exists():
            workspace = p
            break
    if workspace is None:
        print("BLOCKED: StarNet workspace not found.", file=sys.stderr)
        print("Checked:", file=sys.stderr)
        for p in candidates():
            print("  " + str(p), file=sys.stderr)
        return 2

    roster = workspace / "agent.roster.json"
    save = workspace / "agent.save.json"
    b1=backup(roster)
    b2=backup(save)
    rows=patch_roster(roster)
    patch_save(save)

    print("STARNET_WORKSPACE=" + str(workspace))
    print("MODEL=" + MODEL)
    print("ROSTER=" + ", ".join(f"{r['name']}:{r['provider']}:{r['model']}" for r in rows[:5]))
    if b1: print("ROSTER_BACKUP=" + str(b1))
    if b2: print("SAVE_BACKUP=" + str(b2))
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
