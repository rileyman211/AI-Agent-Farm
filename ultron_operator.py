from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import shutil
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

VERSION = '0.50'
ROOT = Path(__file__).resolve().parent
DATA = ROOT / 'data'
BACKUPS = ROOT / 'backups'
EVIDENCE_ROOT = DATA / 'external_evidence'
EVIDENCE_DB = DATA / 'external_evidence.sqlite3'
def _farm_db():
    return Path(DATA) / 'farm_control.sqlite3'

CHECKPOINTS = {
    'etsy_seller_ready': ('ETSY SELLER READY', 'Etsy seller signup/identity/billing/2FA is complete.'),
    'content_channel_ready': ('CONTENT CHANNEL READY', 'At least one publication channel is available for manual publishing.'),
    'affiliate_program_ready': ('AFFILIATE PROGRAM READY', 'At least one affiliate program/account is available and its terms were reviewed.'),
    'github_repository_ready': ('GITHUB REPOSITORY READY', 'GitHub repository is available to the operator for remote CI/push.'),
}

TRUTH = ('Local checks prove local software/state only. External accounts, sends, replies, payments, '
         'publication, commissions, delivery, acceptance, GitHub state, and withdrawable cash are never inferred.')


def _now():
    return datetime.now(timezone.utc).isoformat()


def _json(obj):
    print(json.dumps(obj, indent=2, sort_keys=True))


def _sha(path: Path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        for block in iter(lambda: f.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def _safe_rel(value: str):
    p = Path(str(value))
    return bool(value) and not p.is_absolute() and '..' not in p.parts


def _rows(path, sql, params=()):
    path = Path(path)
    if not path.is_file():
        return []
    c = sqlite3.connect(path)
    c.row_factory = sqlite3.Row
    try:
        return [dict(x) for x in c.execute(sql, params).fetchall()]
    finally:
        c.close()


def _table_columns(c, table):
    try:
        return {r[1] for r in c.execute(f'PRAGMA table_info({table})').fetchall()}
    except sqlite3.Error:
        return set()


def doctor():
    required = [
        ('runtime.py', ROOT / 'runtime.py'),
        ('frontend app', ROOT / 'frontend' / 'app.js'),
        ('agent config', ROOT / 'config' / 'agents.json'),
        ('workflow config', ROOT / 'config' / 'workflows'),
        ('operator cockpit launcher', ROOT / 'ULTRON_OPERATOR_WINDOWS.bat'),
    ]
    local_checks = [{'name': name, 'ok': path.exists(), 'path': str(path)} for name, path in required]
    deps = [('reportlab', 'reportlab'), ('PyMuPDF', 'fitz'), ('Pillow', 'PIL')]
    dependency_checks = [{'name': label, 'ok': importlib.util.find_spec(module) is not None} for label, module in deps]
    ok = all(x['ok'] for x in local_checks + dependency_checks)
    return {'version': VERSION, 'local_pass': ok, 'local_checks': local_checks,
            'dependency_checks': dependency_checks, 'truth_boundary': TRUTH}


def status():
    return {'version': VERSION, 'mode': 'local', 'external_dependencies': list(CHECKPOINTS),
            'truth_boundary': TRUTH}


def launch_plan(mode='simulation'):
    return {'version': VERSION, 'mode': mode, 'external_dependencies': evidence_guide()['by_key'],
            'start': 'runtime.py', 'truth_boundary': TRUTH}


def operator_brief():
    lanes = [
        {'id': 'active_cash', 'priority': 10, 'host_gate': 'live research/provider for autonomous scouting'},
        {'id': 'digital_product_etsy', 'priority': 20, 'host_gate': 'etsy_seller_ready'},
        {'id': 'content_affiliate', 'priority': 30, 'host_gate': 'content_channel_ready + affiliate_program_ready'},
        {'id': 'price_marketing_fulfillment', 'priority': 40, 'host_gate': 'paid/onboarded client'},
        {'id': 'price_marketing_acquisition', 'priority': 50, 'host_gate': 'live research/provider readiness'},
    ]
    return {'version': VERSION, 'lanes': lanes,
            'github': {'blocking_local_development': False, 'checkpoint': 'github_repository_ready'},
            'truth_boundary': TRUTH}


def action_queue():
    tasks = [
        {'id': 'lane:active_cash', 'priority': 10, 'host_gate': 'local/live-research gate', 'operator_required': False},
        {'id': 'lane:digital_product_etsy', 'priority': 20, 'host_gate': 'etsy_seller_ready', 'operator_required': True},
        {'id': 'lane:content_affiliate', 'priority': 30, 'host_gate': 'content/affiliate checkpoints', 'operator_required': True},
        {'id': 'lane:price_marketing_fulfillment', 'priority': 40, 'host_gate': 'paid client upstream', 'operator_required': False},
        {'id': 'lane:price_marketing_acquisition', 'priority': 50, 'host_gate': 'live research readiness', 'operator_required': False},
        {'id': 'global:github_repository_ready', 'priority': 90, 'host_gate': 'operator-attested GitHub evidence', 'operator_required': True,
         'blocking_local_operation': False},
    ]
    return {'version': VERSION, 'tasks': tasks, 'truth_boundary': TRUTH}


def integrity_audit():
    checks = []
    json_errors = []
    if Path(DATA).exists():
        for p in sorted(Path(DATA).rglob('*.json')):
            try:
                json.loads(p.read_text(encoding='utf-8-sig'))
            except Exception as exc:
                json_errors.append(f'{p}: {exc}')
    checks.append({'name': 'json_parse', 'ok': not json_errors, 'errors': json_errors})

    sqlite_errors = []
    if Path(DATA).exists():
        for p in sorted(Path(DATA).rglob('*.sqlite3')):
            try:
                c = sqlite3.connect(p)
                result = c.execute('PRAGMA integrity_check').fetchone()[0]
                c.close()
                if str(result).lower() != 'ok':
                    sqlite_errors.append(f'{p}: {result}')
            except Exception as exc:
                sqlite_errors.append(f'{p}: {exc}')
    checks.append({'name': 'sqlite_integrity', 'ok': not sqlite_errors, 'errors': sqlite_errors})

    try:
        ids = [x.get('id') for x in action_queue().get('tasks', [])]
        queue_ok = bool(ids) and None not in ids and len(ids) == len(set(ids))
    except Exception:
        ids = []
        queue_ok = False
    checks.append({'name': 'operator_queue_ids', 'ok': queue_ok, 'ids': ids})

    local = [(ROOT / 'runtime.py').is_file(), (ROOT / 'frontend' / 'app.js').is_file()]
    checks.append({'name': 'core_files', 'ok': all(local)})
    return {'version': VERSION, 'ok': all(x['ok'] for x in checks), 'checks': checks,
            'truth_boundary': 'Integrity audit validates local bytes/state and never proves external readiness or outcomes.'}


def launch_preflight():
    d = doctor()
    failures = [f"doctor:{x['name']}" for x in d.get('local_checks', []) if not x.get('ok')]
    failures += [f"dependency:{x['name']}" for x in d.get('dependency_checks', []) if not x.get('ok')]
    audit = integrity_audit() if d.get('local_pass') else None
    if audit and not audit.get('ok'):
        failures += [f"audit:{x['name']}" for x in audit.get('checks', []) if not x.get('ok')]
    guide = evidence_guide()
    local_ready = not failures
    q = action_queue()['tasks']
    return {'version': VERSION, 'local_ready': local_ready,
            'launch_class': 'LOCAL_READY_EXTERNAL_GATES_REMAIN' if local_ready else 'LOCAL_REPAIR_REQUIRED',
            'local_failures': failures, 'external_waits': [x for x in guide['checkpoints'] if not x.get('verified')],
            'next_operator_task': q[0] if q else None,
            'truth_boundary': 'External accounts and outcomes remain host-owned; local readiness cannot prove them.'}


def operator_runbookp():
    lanes = []
    for i, lane in enumerate(operator_brief()['lanes'], start=1):
        item = dict(lane)
        item['priority'] = i * 10
        item['checkpoint'] = item.get('host_gate') or 'local gate'
        lanes.append(item)
    return {'version': VERSION, 'start_here': 'Run preflight, then queue, then start the local runtime.',
            'lanes': lanes,
            'github_remote': {'blocking_local_work': False, 'checkpoint': 'github_repository_ready'},
            'recovery': 'Use checksum-verified backup/restore; restored external attestations require re-attestation.',
            'truth_boundary': 'This runbook does not perform or prove external actions, accounts, payments, publication, or acceptance.'}


def operator_runbook():
    return operator_runbookp()


_TRANSIENT_BACKUP_SUFFIXES = ('-wal', '-shm', '-journal', '.tmp', '.lock')

def _backup_candidate(path: Path):
    name = path.name.lower()
    return path.is_file() and not any(name.endswith(s) for s in _TRANSIENT_BACKUP_SUFFIXES)

def _snapshot_sqlite(src: Path, dest: Path):
    if not src.is_file():
        raise FileNotFoundError(str(src))
    source_db = sqlite3.connect(src.resolve().as_uri() + '?mode=ro', uri=True, timeout=10)
    dest_db = sqlite3.connect(dest)
    try:
        source_db.backup(dest_db)
        dest_db.commit()
        row = dest_db.execute('PRAGMA integrity_check').fetchone()
        if not row or str(row[0]).lower() != 'ok':
            raise RuntimeError(f'SQLite backup integrity check failed for {src.name}')
    finally:
        dest_db.close()
        source_db.close()

def backup(out=None, *, data_dir=None, skip_empty=False):
    source = Path(data_dir or DATA).resolve()
    if out is None:
        out = BACKUPS / ('backup_' + datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ'))
    out = Path(out).resolve()
    if not source.exists():
        if skip_empty:
            return {'version': VERSION, 'ok': True, 'skipped': True, 'files': [], 'path': str(out)}
        source.mkdir(parents=True, exist_ok=True)
    files = [p for p in sorted(source.rglob('*')) if _backup_candidate(p)]
    if skip_empty and not files:
        return {'version': VERSION, 'ok': True, 'skipped': True, 'files': [], 'path': str(out)}
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True, exist_ok=False)
    manifest_files = []
    for src in files:
        rel = src.relative_to(source).as_posix()
        dest = out / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        if src.suffix.lower() == '.sqlite3':
            _snapshot_sqlite(src, dest)
        else:
            shutil.copy2(src, dest)
        manifest_files.append({'path': rel, 'size': dest.stat().st_size, 'sha256': _sha(dest)})
    manifest = {'schema': 3, 'version': VERSION, 'created_at': _now(), 'source': str(source),
                'files': manifest_files,
                'truth_boundary': 'Backup integrity proves local bytes only; external facts require fresh operator attestation after restore.'}
    (out / 'BACKUP_MANIFEST.json').write_text(json.dumps(manifest, indent=2, sort_keys=True), encoding='utf-8')
    verified = verify_backup(out)
    if not verified.get('ok'):
        raise RuntimeError('Backup self-verification failed: ' + '; '.join(verified.get('errors') or []))
    return {'version': VERSION, 'ok': True, 'verified': True, 'path': str(out),
            'files': [x['path'] for x in manifest_files],
            'manifest': str(out / 'BACKUP_MANIFEST.json')}


def verify_backup(folder):
    folder = Path(folder).resolve()
    errors = []
    manifest_path = folder / 'BACKUP_MANIFEST.json'
    try:
        manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
    except Exception as exc:
        return {'version': VERSION, 'ok': False, 'errors': [f'manifest error: {exc}'], 'path': str(folder)}
    if manifest.get('schema') != 3 or not isinstance(manifest.get('files'), list):
        errors.append('unsupported backup manifest schema')
    for item in manifest.get('files', []):
        rel = str(item.get('path') or '')
        if not _safe_rel(rel):
            errors.append(f'unsafe backup path: {rel}')
            continue
        p = (folder / rel).resolve()
        if folder != p and folder not in p.parents:
            errors.append(f'unsafe backup path: {rel}')
            continue
        if not p.is_file():
            errors.append(f'missing backup file: {rel}')
            continue
        if p.stat().st_size != int(item.get('size', -1)):
            errors.append(f'size mismatch: {rel}')
        if _sha(p) != item.get('sha256'):
            errors.append(f'checksum mismatch: {rel}')
    return {'version': VERSION, 'ok': not errors, 'errors': errors, 'path': str(folder), 'manifest': manifest}


def _restore_revalidate(data_dir: Path):
    result = {'reattestation_required': False, 'checkpoints_demoted': 0, 'evidence_demoted': 0}
    farm = data_dir / 'farm_control.sqlite3'
    if farm.is_file():
        c = sqlite3.connect(farm)
        try:
            cols = _table_columns(c, 'farm_checkpoints')
            audit_cols = _table_columns(c, 'farm_checkpoint_audit')
            if {'verified', 'key'} <= cols:
                rows = c.execute('SELECT key,evidence_id,verified FROM farm_checkpoints WHERE verified=1').fetchall() if 'evidence_id' in cols else []
                for key, evidence_id, verified in rows:
                    c.execute('UPDATE farm_checkpoints SET verified=0 WHERE key=?', (key,))
                    result['checkpoints_demoted'] += 1
                    if {'key', 'action', 'data', 'created_at'} <= audit_cols:
                        c.execute('INSERT INTO farm_checkpoint_audit(key,action,data,created_at) VALUES(?,?,?,?)',
                                  (key, 'RESTORE_REATTESTATION_REQUIRED', json.dumps({'evidence_id': evidence_id}), _now()))
                c.commit()
        finally:
            c.close()
    evdb = data_dir / 'external_evidence.sqlite3'
    if evdb.is_file():
        c = sqlite3.connect(evdb)
        try:
            cols = _table_columns(c, 'external_evidence')
            audit_cols = _table_columns(c, 'external_evidence_audit')
            if {'id', 'status', 'attested_at'} <= cols:
                rows = c.execute("SELECT id FROM external_evidence WHERE status='OPERATOR_ATTESTED_WITH_EVIDENCE' OR attested_at IS NOT NULL").fetchall()
                for (evid,) in rows:
                    c.execute("UPDATE external_evidence SET status='RECORDED_UNATTESTED',attested_at=NULL WHERE id=?", (evid,))
                    result['evidence_demoted'] += 1
                    if {'evidence_id', 'action', 'data', 'created_at'} <= audit_cols:
                        c.execute('INSERT INTO external_evidence_audit(evidence_id,action,data,created_at) VALUES(?,?,?,?)',
                                  (evid, 'RESTORE_REATTESTATION_REQUIRED', '{}', _now()))
                c.commit()
        finally:
            c.close()
    result['reattestation_required'] = bool(result['checkpoints_demoted'] or result['evidence_demoted'])
    return result


def restore(folder, confirm, *, data_dir=None, enforce_runtime_check=True, backup_root=None):
    if confirm != 'RESTORE LOCAL STATE':
        raise ValueError('Restore requires exact confirmation: RESTORE LOCAL STATE')
    check = verify_backup(folder)
    if not check['ok']:
        raise ValueError('Backup verification failed: ' + '; '.join(check['errors']))
    target = Path(data_dir or DATA).resolve()
    pre = None
    if target.exists() and any(target.rglob('*')):
        root = Path(backup_root or BACKUPS).resolve()
        root.mkdir(parents=True, exist_ok=True)
        pre_path = root / ('pre_restore_' + datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ'))
        pre = backup(pre_path, data_dir=target)
    if target.exists():
        shutil.rmtree(target)
    target.mkdir(parents=True, exist_ok=True)
    src = Path(folder).resolve()
    for item in check['manifest']['files']:
        rel = item['path']
        s = src / rel
        d = target / rel
        d.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(s, d)
    revalidation = _restore_revalidate(target)
    return {'version': VERSION, 'ok': True, 'restored_to': str(target), 'pre_restore_backup': pre,
            'external_revalidation': revalidation,
            'truth_boundary': 'Restored bytes are locally verified; external readiness is demoted and must be re-attested.'}


def _vault():
    from engine.external_evidence import ExternalEvidenceVault
    return ExternalEvidenceVault(EVIDENCE_ROOT, EVIDENCE_DB)


def evidence_add(key, source, note=''):
    return _vault().add_file(key, source, note)


def _farm_row(key):
    rows = _rows(_farm_db(), 'SELECT * FROM farm_checkpoints WHERE key=?', (key,))
    return rows[0] if rows else None


def _farm_audit(key, action, data):
    if not Path(_farm_db()).is_file():
        return
    c = sqlite3.connect(_farm_db())
    try:
        cols = _table_columns(c, 'farm_checkpoint_audit')
        if {'key', 'action', 'data', 'created_at'} <= cols:
            c.execute('INSERT INTO farm_checkpoint_audit(key,action,data,created_at) VALUES(?,?,?,?)',
                      (key, action, json.dumps(data, sort_keys=True), _now()))
            c.commit()
    finally:
        c.close()


def _checkpoint_evidence_ok(row):
    if not row or not bool(row.get('verified')) or not row.get('evidence_id'):
        return False
    try:
        checked = _vault().verify(row['evidence_id'])
        return (checked.get('checkpoint_key') == row.get('key') and
                checked.get('status') == 'OPERATOR_ATTESTED_WITH_EVIDENCE' and
                bool((checked.get('integrity') or {}).get('ok')) and
                bool((checked.get('freshness') or {}).get('fresh')))
    except Exception:
        return False


def evidence_attest(key, evidence_id, confirm):
    if key not in CHECKPOINTS:
        raise ValueError('Unknown external checkpoint key')
    expected = f'ATTEST {CHECKPOINTS[key][0]} EVIDENCE'
    if confirm != expected:
        raise ValueError(f'Attestation requires exact confirmation: {expected}')
    row = _farm_row(key)
    if not row:
        raise ValueError('Record the operator checkpoint before attesting evidence')
    checked = _vault().verify(evidence_id)
    if checked['checkpoint_key'] != key:
        raise ValueError('Evidence belongs to a different checkpoint')
    evidence = _vault().mark_attested(evidence_id)
    c = sqlite3.connect(_farm_db())
    try:
        cols = _table_columns(c, 'farm_checkpoints')
        sets = ['verified=1']
        args = []
        if 'evidence_id' in cols:
            sets.append('evidence_id=?'); args.append(evidence_id)
        args.append(key)
        c.execute(f"UPDATE farm_checkpoints SET {','.join(sets)} WHERE key=?", tuple(args))
        c.commit()
    finally:
        c.close()
    _farm_audit(key, 'EVIDENCE_ATTESTED', {'evidence_id': evidence_id, 'sha256': evidence['sha256']})
    return evidence


def evidence_revoke(key, evidence_id, confirm, reason=''):
    if key not in CHECKPOINTS:
        raise ValueError('Unknown external checkpoint key')
    expected = f'REVOKE {CHECKPOINTS[key][0]} EVIDENCE'
    if confirm != expected:
        raise ValueError(f'Revocation requires exact confirmation: {expected}')
    checked = _vault().verify(evidence_id)
    if checked['checkpoint_key'] != key:
        raise ValueError('Evidence belongs to a different checkpoint')
    evidence = _vault().revoke_attestation(evidence_id, reason)
    if Path(_farm_db()).is_file():
        c = sqlite3.connect(_farm_db())
        try:
            cols = _table_columns(c, 'farm_checkpoints')
            if 'verified' in cols:
                c.execute('UPDATE farm_checkpoints SET verified=0 WHERE key=?', (key,))
                c.commit()
        finally:
            c.close()
    _farm_audit(key, 'EVIDENCE_REVOKED', {'evidence_id': evidence_id, 'reason': reason})
    return {'version': VERSION, 'checkpoint': key, 'evidence': evidence, 'truth_boundary': TRUTH}


def evidence_guide():
    checkpoints = []
    for key, (label, desc) in CHECKPOINTS.items():
        row = _farm_row(key)
        verified = _checkpoint_evidence_ok(row) if row else None
        if not row:
            state = 'EVIDENCE_NOT_RECORDED'
        elif verified:
            state = 'OPERATOR_ATTESTED_WITH_HASHED_EVIDENCE'
        else:
            state = 'OPERATOR_REPORTED_UNVERIFIED'
        checkpoints.append({'key': key, 'label': label, 'description': desc, 'state': state,
                            'verified': verified, 'evidence_id': row.get('evidence_id') if row else None})
    return {'version': VERSION, 'checkpoints': checkpoints, 'by_key': {x['key']: x for x in checkpoints},
            'remaining_count': sum(not bool(x.get('verified')) for x in checkpoints),
            'secret_safety': 'Never place passwords, API keys, tokens, private keys, or other secrets in evidence.',
            'truth_boundary': 'External readiness requires intact hashed evidence plus a separate operator attestation; facts are never inferred from local files.'}


def evidence_list():
    snap = _vault().snapshot()
    snap['version'] = VERSION
    return snap


def evidence_review(max_age_days=21):
    snap = evidence_list()
    due = []
    for rec in snap.get('records', []):
        fr = rec.get('freshness') or {}
        age = fr.get('age_seconds')
        if age is not None and age >= int(max_age_days) * 86400:
            due.append(rec)
    return {'version': VERSION, 'max_age_days': max_age_days, 'due': due, 'count': len(due), 'truth_boundary': TRUTH}


def evidence_renewal_sync():
    return evidence_review(21)


def evidence_renewal_queue():
    return evidence_review(21)


def evidence_renewal_brief():
    return evidence_review(21)


def daily_plan():
    return {'version': VERSION, 'preflight': launch_preflight(), 'queue': action_queue(),
            'instruction': 'Work the highest-priority locally actionable lane; do not fake external checkpoints.',
            'truth_boundary': TRUTH}


def _cli():
    p = argparse.ArgumentParser(prog='ultron_operator.py')
    sub = p.add_subparsers(dest='cmd', required=True)
    for name in ['status','doctor','brief','queue','audit','preflight','runbook','evidence-guide','evidence-list','daily-plan','evidence-renewal-sync','evidence-renewal-queue','evidence-renewal-brief']:
        sub.add_parser(name)
    lp = sub.add_parser('launch-plan'); lp.add_argument('--mode', default='simulation')
    bp = sub.add_parser('backup'); bp.add_argument('path', nargs='?'); bp.add_argument('--skip-empty', action='store_true')
    vb = sub.add_parser('verify-backup'); vb.add_argument('path')
    rs = sub.add_parser('restore'); rs.add_argument('path'); rs.add_argument('--confirm', required=True)
    ea = sub.add_parser('evidence-add'); ea.add_argument('key'); ea.add_argument('source'); ea.add_argument('--note', default='')
    et = sub.add_parser('evidence-attest'); et.add_argument('key'); et.add_argument('evidence_id'); et.add_argument('--confirm', required=True)
    er = sub.add_parser('evidence-revoke'); er.add_argument('key'); er.add_argument('evidence_id'); er.add_argument('--confirm', required=True); er.add_argument('--reason', default='')
    rv = sub.add_parser('evidence-review'); rv.add_argument('--max-age-days', type=int, default=21)
    a = p.parse_args()
    if a.cmd == 'status': out = status()
    elif a.cmd == 'doctor': out = doctor()
    elif a.cmd == 'brief': out = operator_brief()
    elif a.cmd == 'queue': out = action_queue()
    elif a.cmd == 'audit': out = integrity_audit()
    elif a.cmd == 'preflight': out = launch_preflight()
    elif a.cmd == 'runbook': out = operator_runbookp()
    elif a.cmd == 'evidence-guide': out = evidence_guide()
    elif a.cmd == 'evidence-list': out = evidence_list()
    elif a.cmd == 'daily-plan': out = daily_plan()
    elif a.cmd == 'launch-plan': out = launch_plan(a.mode)
    elif a.cmd == 'backup': out = backup(a.path, skip_empty=a.skip_empty)
    elif a.cmd == 'verify-backup': out = verify_backup(a.path)
    elif a.cmd == 'restore': out = restore(a.path, a.confirm)
    elif a.cmd == 'evidence-add': out = evidence_add(a.key, a.source, a.note)
    elif a.cmd == 'evidence-attest': out = evidence_attest(a.key, a.evidence_id, a.confirm)
    elif a.cmd == 'evidence-revoke': out = evidence_revoke(a.key, a.evidence_id, a.confirm, a.reason)
    elif a.cmd == 'evidence-review': out = evidence_review(a.max_age_days)
    elif a.cmd == 'evidence-renewal-sync': out = evidence_renewal_sync()
    elif a.cmd == 'evidence-renewal-queue': out = evidence_renewal_queue()
    elif a.cmd == 'evidence-renewal-brief': out = evidence_renewal_brief()
    else: raise SystemExit(2)
    _json(out)
    if a.cmd in {'doctor','audit','preflight','verify-backup'}:
        good = out.get('local_pass', out.get('ok', out.get('local_ready', True)))
        raise SystemExit(0 if good else 1)


if __name__ == '__main__':
    _cli()