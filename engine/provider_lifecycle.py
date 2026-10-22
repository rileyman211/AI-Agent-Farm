"""Host-observed remote lifecycle facts used by stage and queue retry gates."""
from __future__ import annotations

from .state import utcnow


TERMINAL_EVENTS = frozenset({
    'run.completed', 'run.failed', 'run.cancelled', 'run.interrupted',
    'run.limited', 'run.awaiting_input', 'run.refused',
})


def observe_provider_event(mission, step, event):
    name = str(event.get('event') or '')
    request_id = str(event.get('request_id') or '')
    run_id = str(event.get('run_id') or '')
    rows = mission.setdefault('provider_runs', {})
    if name == 'ultron.provider.request_started' and request_id:
        rows[request_id] = {
            'request_id': request_id, 'run_id': None,
            'transport': event.get('transport'), 'session_id': event.get('session_id'),
            'provider_identity': event.get('provider_identity'), 'model': event.get('model'),
            'stage_id': step.get('stage_id'), 'attempt': step.get('attempt'),
            'status': 'CREATING', 'terminal_verified': False, 'started_at': utcnow(),
        }
    row = rows.get(request_id) if request_id else None
    if name == 'ultron.provider.request_refused' and row is not None:
        row.update(status='CREATION_REFUSED', terminal_verified=True, completed_at=utcnow())
    elif name == 'ultron.provider.run_created' and row is not None and run_id:
        row.update(run_id=run_id, status='RUNNING')
    elif name in TERMINAL_EVENTS:
        for candidate in rows.values():
            if (run_id and candidate.get('run_id') == run_id) or (candidate is row and not candidate.get('run_id')):
                candidate.update(run_id=run_id or candidate.get('run_id'), status=name,
                                 terminal_verified=True, completed_at=utcnow())
    elif name in {'ultron.provider.stop_requested', 'ultron.provider.stop_result'}:
        for candidate in rows.values():
            if run_id and candidate.get('run_id') == run_id:
                candidate['stop_requested_at'] = candidate.get('stop_requested_at') or utcnow()
                if name.endswith('stop_result'):
                    candidate['stop_outcome'] = event.get('outcome')
                # A stop response is not terminal proof. Preserve a terminal
                # event already observed rather than downgrading that fact.
                if not candidate.get('terminal_verified'):
                    candidate['status'] = 'STOP_REQUESTED'


def pending_provider_runs(mission):
    """Include saved modern requests and known legacy runs without terminal proof."""
    rows = (mission or {}).get('provider_runs') or {}
    pending = [dict(row) for row in rows.values() if not row.get('terminal_verified')]
    tracked = {str(row.get('run_id')) for row in rows.values() if row.get('run_id')}
    # Older states lack a request ledger. Keep known run IDs fenced, including
    # terminal-history compaction that retained only tool/lifecycle events.
    for step in (mission or {}).get('steps') or []:
        legacy = {}
        for event in step.get('provider_events') or []:
            run_id = str(event.get('run_id') or '')
            if not run_id or run_id == 'simulation' or run_id in tracked:
                continue
            if event.get('event') in TERMINAL_EVENTS:
                legacy[run_id] = True
            else:
                legacy.setdefault(run_id, False)
        pending.extend({'run_id': run_id, 'status': 'LEGACY_UNRECONCILED', 'terminal_verified': False}
                       for run_id, terminal in legacy.items() if not terminal)
    return pending
