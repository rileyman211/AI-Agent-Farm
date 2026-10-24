"""Read-only aggregate runtime records without exporting prompts or deliverables."""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime
import hashlib
import json
from pathlib import Path
import statistics


MAX_STATE_BYTES = 20 * 1024 * 1024
ROLES = {'oracle', 'vector', 'forge', 'watchdog', 'shipper'}
PROVIDERS = {'simulation', 'ollama', 'starnet', 'openai'}


def _provider(value):
    value = str(value or '').strip().lower()
    return value if value in PROVIDERS else ('other_recorded' if value else 'unknown')


def _count(value):
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None


def _elapsed(step):
    try:
        start = datetime.fromisoformat(str(step['started_at']).replace('Z', '+00:00'))
        end = datetime.fromisoformat(str(step['completed_at']).replace('Z', '+00:00'))
        seconds = (end - start).total_seconds()
        return seconds if seconds >= 0 else None
    except (KeyError, ValueError, TypeError, OverflowError):
        return None


def summarize_state(state):
    """Summarize recorded attempts; completion is not independent quality proof."""
    if not isinstance(state, dict) or not isinstance(state.get('missions', []), list):
        raise ValueError('runtime state must contain a missions array')
    groups = {}
    missions = [m for m in state.get('missions', []) if isinstance(m, dict)]
    for mission in missions:
        seen_stages = set()
        for step in mission.get('steps', []) if isinstance(mission.get('steps', []), list) else []:
            if not isinstance(step, dict):
                continue
            role = str(step.get('agent_id') or step.get('agent') or '').lower()
            role = 'shipper' if role == 'shipping' else role
            role = role if role in ROLES else 'other'
            calls = [x for x in step.get('provider_calls', []) if isinstance(x, dict)] if isinstance(step.get('provider_calls', []), list) else []
            providers = {_provider(x.get('provider')) for x in calls}
            provider = _provider(step.get('provider')) if not providers else (next(iter(providers)) if len(providers) == 1 else 'mixed')
            row = groups.setdefault((role, provider), {
                'role': role, 'provider_cohort': provider, 'attempts': 0,
                'completed_attempts': 0, 'failed_attempts': 0, 'cancelled_attempts': 0,
                'other_or_open_attempts': 0, 'repeated_stage_attempts': 0,
                'recorded_provider_results': 0, 'rejected_provider_results': 0,
                'recorded_input_tokens': 0, 'recorded_output_tokens': 0,
                'attempts_missing_token_counters': 0,
                'host_qa_passes': 0, 'host_qa_revisions': 0,
                '_durations': [],
            })
            row['attempts'] += 1
            status = str(step.get('status') or '').upper()
            counter = {'COMPLETE': 'completed_attempts', 'FAILED': 'failed_attempts', 'CANCELLED': 'cancelled_attempts'}.get(status, 'other_or_open_attempts')
            row[counter] += 1
            stage = step.get('stage_id')
            if isinstance(stage, str) and stage:
                if stage in seen_stages:
                    row['repeated_stage_attempts'] += 1
                seen_stages.add(stage)
            row['recorded_provider_results'] += len(calls)
            row['rejected_provider_results'] += sum(x.get('provider_returned_normally') is False for x in calls)
            incoming, outgoing = _count(step.get('input_tokens')), _count(step.get('output_tokens'))
            if incoming is None or outgoing is None:
                row['attempts_missing_token_counters'] += 1
            if incoming is not None:
                row['recorded_input_tokens'] += incoming
            if outgoing is not None:
                row['recorded_output_tokens'] += outgoing
            qa = step.get('qa') if isinstance(step.get('qa'), dict) else {}
            host = qa.get('host_gate') if isinstance(qa.get('host_gate'), dict) else {}
            if host.get('decision') == 'PASS':
                row['host_qa_passes'] += 1
            elif host.get('decision') in {'REVISE', 'FAIL'}:
                row['host_qa_revisions'] += 1
            elapsed = _elapsed(step)
            if elapsed is not None:
                row['_durations'].append(elapsed)
    rows = []
    for key in sorted(groups):
        row = groups[key]
        durations = row.pop('_durations')
        row['timed_attempts'] = len(durations)
        row['median_recorded_seconds'] = round(statistics.median(durations), 3) if durations else None
        row['mean_recorded_seconds'] = round(statistics.mean(durations), 3) if durations else None
        rows.append(row)
    status_counts = Counter(str(m.get('status') or '').upper() for m in missions)
    blockers = Counter()
    for mission in missions:
        error = str(mission.get('error') or '').lower()
        if not error:
            continue
        if 'context_admission_blocked' in error:
            category = 'context_admission'
        elif 'project policy' in error or 'project-policy' in error or 'policy input' in error:
            category = 'policy_input'
        elif 'revision limit' in error or 'qa churn' in error:
            category = 'qa_revision_limit'
        elif 'out-of-scope' in error or 'not permitted' in error:
            category = 'role_scope'
        else:
            category = 'other_recorded_error'
        blockers[category] += 1
    known_statuses = {'COMPLETE', 'FAILED', 'CANCELLED', 'RUNNING', 'PAUSED', 'QUEUED', 'AWAITING_APPROVAL', 'AWAITING_ACTION_APPROVAL', 'ACTION_REVIEW', 'WAITING_HUMAN'}
    return {
        'schema_version': 1, 'scope': 'retained_runtime_state_snapshot_only',
        'mission_records': len(missions),
        'mission_status_counts': {key: sum(value for status, value in status_counts.items() if status == key) for key in sorted(known_statuses) if key in status_counts},
        'other_mission_status_records': sum(value for key, value in status_counts.items() if key not in known_statuses),
        'recorded_blocker_categories': dict(sorted(blockers.items())),
        'role_provider_cohorts': rows,
        'live_model_quality_verified': False, 'independent_quality_score': None,
        'verified_external_deliveries': None, 'verified_revenue': None,
        'note': 'Recorded provider labels do not prove live inference. Simulation and other cohorts remain separate. Completed attempts and host QA are not independent usefulness, delivery, uptime or payment evidence. Missing counters and durations are not filled with zero. No mission IDs, prompts, outputs, contacts or event text are exported.',
    }


def read_report(path):
    path = Path(path)
    try:
        with path.open('rb') as stream:
            raw = stream.read(MAX_STATE_BYTES + 1)
        if len(raw) > MAX_STATE_BYTES:
            raise ValueError('state exceeds bounded report limit')
        state = json.loads(raw.decode('utf-8-sig'))
        report = summarize_state(state)
        report.update(ok=True, state_sha256=hashlib.sha256(raw).hexdigest())
        return report
    except (OSError, ValueError, TypeError, UnicodeError) as exc:
        return {'ok': False, 'error_kind': type(exc).__name__,
                'note': 'Runtime state was unavailable or invalid; it was not changed or reset.',
                'live_model_quality_verified': False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--state', type=Path, required=True)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    if args.output and args.output.resolve() == args.state.resolve():
        parser.error('report output must not overwrite runtime state')
    report = read_report(args.state)
    text = json.dumps(report, indent=2, allow_nan=False)
    if args.output:
        # Never overwrite an existing report or user file.
        with args.output.open('x', encoding='utf-8') as stream:
            stream.write(text + '\n')
    print(text)
    return 0 if report['ok'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
