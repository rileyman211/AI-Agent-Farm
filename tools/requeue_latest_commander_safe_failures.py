from __future__ import annotations

import argparse
import json
import os
import shutil
import sqlite3
from datetime import datetime, timezone
from pathlib import Path


SAFE_QA_REQUEUE_PACKS = {
    'money_opportunity_scout',
    'active_cash_white_label',
    'active_cash_microservice',
}

SAFE_MARKERS = (
    'may not write workspace path',
    'out-of-scope workspace path',
    'invalid action json',
    'unterminated string',
    'starnet run ended interrupted',
    'starnet async run completed without output',
    'ollama response was empty',
    'starnet unavailable at',
    'ollama unavailable at',
    'connection reset',
    'connection refused',
    'forcibly closed by the remote host',
    'winerror 10054',
    'connection aborted',
    'timed out',
    'live scout oracle did not produce any successful host-observed web research evidence',
)


def now():
    return datetime.now(timezone.utc).isoformat()


def load_json(path: Path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


def safe_failure(error: str, pack_id: str = '') -> bool:
    msg = str(error or '').lower()
    if not msg:
        return False
    if any(x in msg for x in SAFE_MARKERS):
        return True
    # v0.50 field fix: the legacy money_opportunity_scout used core_handoff and could
    # exhaust semantic QA after FORGE collapsed two named outputs into deliverable.md.
    # This is safe to requeue only for that local-only pack; mission_safe() still blocks
    # anything that reached approval, shipping, or an external action.
    return msg == 'qa revision limit exceeded' and str(pack_id or '') in SAFE_QA_REQUEUE_PACKS


def mission_safe(mission):
    if not mission:
        return True, ''
    if str(mission.get('status') or '').upper() != 'FAILED':
        return False, 'mission is not FAILED'
    if mission.get('cancel_requested'):
        return False, 'mission was cancelled'
    if mission.get('external_action_plan') or mission.get('external_action_receipts'):
        return False, 'external actions exist'
    approval = mission.get('approval') or {}
    if str(approval.get('status') or '').upper() in {'APPROVED', 'PENDING'}:
        return False, 'artifact approval exists'
    ext = mission.get('external_action_approval') or {}
    if str(ext.get('status') or '').upper() in {'APPROVED', 'PENDING', 'EXECUTION_REVIEW'}:
        return False, 'external-action approval exists'
    steps = mission.get('steps') or []
    if any(str(s.get('agent_id') or '').lower() == 'shipper' for s in steps):
        return False, 'shipping stage was reached'
    return True, ''


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--root', default=None)
    args = ap.parse_args()

    raw_root = args.root or os.environ.get('ULTRON_REQUEUE_ROOT') or '.'
    raw_root = str(raw_root).replace('\r', '').replace('\n', '').strip().strip('"').strip()
    if not raw_root:
        raise SystemExit('BLOCKED empty ULTRON requeue root')
    root = Path(raw_root).resolve()
    data = root / 'data'
    batch_path = data / 'commander_batch.json'
    db_path = data / 'automation.sqlite3'
    state_path = data / 'state.json'

    for p in (batch_path, db_path, state_path):
        if not p.exists():
            raise SystemExit(f'BLOCKED missing required file: {p}')

    batch = load_json(batch_path)
    runs = batch.get('runs') or []
    if not runs:
        raise SystemExit('BLOCKED commander_batch.json contains no runs')
    latest = runs[0]
    job_ids = [str(x.get('job_id') or '') for x in latest.get('jobs') or [] if x.get('job_id')]
    if not job_ids:
        raise SystemExit('BLOCKED latest Commander run contains no job IDs')

    state = load_json(state_path)
    missions = {str(m.get('id')): m for m in state.get('missions') or [] if m.get('id')}

    stamp = datetime.now().strftime('%Y%m%d_%H%M%S')
    backup = root / f'_safe_batch_requeue_backup_{stamp}'
    backup.mkdir(parents=True, exist_ok=True)
    shutil.copy2(batch_path, backup / batch_path.name)
    shutil.copy2(state_path, backup / state_path.name)

    con = sqlite3.connect(db_path, timeout=10)
    con.row_factory = sqlite3.Row
    with sqlite3.connect(backup / 'automation.sqlite3') as dest:
        con.backup(dest)

    recovered = []
    skipped = []
    try:
        for job_id in job_ids:
            row = con.execute('SELECT * FROM jobs WHERE id=?', (job_id,)).fetchone()
            if not row:
                skipped.append((job_id, '', 'job not found', ''))
                continue
            if str(row['state'] or '') != 'FAILED':
                skipped.append((job_id, str(row['pack_id'] or ''), f"state={row['state']}", str(row['error'] or '')))
                continue
            mission = missions.get(str(row['mission_id'] or ''))
            error = str((mission or {}).get('error') or row['error'] or '')
            if not safe_failure(error, str(row['pack_id'] or '')):
                skipped.append((job_id, str(row['pack_id'] or ''), 'failure is not in safe transient allowlist', error))
                continue
            ok, reason = mission_safe(mission)
            if not ok:
                skipped.append((job_id, str(row['pack_id'] or ''), reason, error))
                continue

            con.execute(
                """UPDATE jobs
                   SET state='QUEUED', mission_id=NULL, retry_count=0,
                       finished_at=NULL, started_at=NULL,
                       error=?, updated_at=?
                   WHERE id=?""",
                (
                    ('Upgrade recovery queued after safe transient failure: ' + error)[:2000],
                    now(),
                    job_id,
                ),
            )
            recovered.append((job_id, str(row['pack_id'] or ''), error))
        con.commit()
    finally:
        con.close()

    print(f'LATEST_COMMANDER_JOBS={len(job_ids)}')
    print(f'SAFE_JOBS_REQUEUED={len(recovered)}')
    print(f'BACKUP={backup}')
    for job_id, pack, error in recovered:
        print(f'REQUEUED {job_id} pack={pack} prior_error={error[:180]}')
    for job_id, pack, reason, error in skipped:
        print(f'SKIPPED {job_id} pack={pack} reason={reason} error={error[:180]}')

    if not recovered:
        raise SystemExit(5)


if __name__ == '__main__':
    main()
