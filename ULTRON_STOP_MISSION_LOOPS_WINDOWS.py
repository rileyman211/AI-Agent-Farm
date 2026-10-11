from pathlib import Path
import json
import sqlite3
from datetime import datetime, timezone
ROOT = Path(__file__).resolve().parent
db = ROOT / "data" / "automation.sqlite3"
if not db.exists():
    raise SystemExit("Missing automation database; no changes made")
con = sqlite3.connect(db, timeout=20)
con.row_factory = sqlite3.Row
backup = ROOT / "data" / ("automation_before_loop_breaker_" + datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S") + ".sqlite3")
with sqlite3.connect(backup) as destination:
    con.backup(destination)
rows = con.execute("SELECT id,pack_id,name,enabled,kind FROM schedules WHERE enabled=1").fetchall()
paused = []
for schedule in rows:
    recent = con.execute("SELECT state FROM jobs WHERE schedule_id=? ORDER BY created_at DESC, rowid DESC LIMIT 3", (schedule["id"],)).fetchall()
    if schedule["kind"] != "interval" or len(recent) != 3 or not all(x["state"] == "FAILED" for x in recent):
        continue
    with con:
        con.execute("UPDATE schedules SET enabled=0,updated_at=? WHERE id=? AND enabled=1", (datetime.now(timezone.utc).isoformat(),schedule["id"]))
        con.execute("INSERT INTO scheduler_events(kind,schedule_id,job_id,message) VALUES('CIRCUIT_OPEN',?,NULL,'paused after three consecutive failed jobs; operator review required')", (schedule["id"],))
    paused.append(dict(schedule))
counts = [dict(row) for row in con.execute("SELECT state,count(*) AS count FROM jobs GROUP BY state")]
print(json.dumps({"backup":str(backup),"active_schedules_before":len(rows),"paused":paused,"job_states":counts},indent=2))
con.close()
