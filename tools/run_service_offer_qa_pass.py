"""One explicitly invoked loopback-Ollama proposal pass, never runtime QA.

This bridges unexecuted complete-unit candidates to host-recorded provider
observations. Optional host binding reserves engine admission and accounts usage;
it does not certify semantics, schedule a worker or apply model-proposed actions. An uncertain call blocks the session without replay.
"""
from __future__ import annotations

import argparse
import inspect
import json
import os
from pathlib import Path
import re
import tempfile
import time
from urllib.parse import urlsplit
import uuid

from engine.fs_safety import checked_path
from engine.provider_context import ProviderContextError, admit_ollama_prompt
from engine.providers import OllamaProvider
from engine.mission_review_binding import MissionReviewBinding, MissionReviewCancelled
from tools.build_service_offer_qa_requests import compile_requests, report, verify_requests
from tools.build_service_offer_review import ROOT, encoded, sha
from tools.collect_service_offer_qa_findings import (collect_findings, mission_evidence,
    parse_response, unique_pairs, MAX_RESPONSE_BYTES)


SUFFIX = '\nJSON only: {"outcome":"NO_FINDINGS","findings":[],"unknowns":[]}.\n'
MISSION_SUFFIX = ('\nJSON: outcome,findings,unknowns; finding='
                  '{evidence_path,evidence_quote,text}; exact quote.\n')
MAX_SESSION_BYTES = 1048576


def _suffix(request_mode):
    return MISSION_SUFFIX if request_mode == 'mission_complete_units' else SUFFIX


def _sync_directory(path):
    # Atomic rename alone does not make the new directory entry durable. Refuse
    # execution where this filesystem/platform cannot supply the required sync;
    # never silently downgrade intent durability to make a provider call work.
    descriptor = os.open(path, os.O_RDONLY | getattr(os, 'O_DIRECTORY', 0))
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _current(packet_dir, root, *, request_mode='complete_units', mission_binding=None):
    verified = verify_requests(packet_dir, root=root, mode=request_mode,
                               mission_binding=mission_binding)
    payloads, manifest = compile_requests(root=root, mode=request_mode,
                                          mission_binding=mission_binding)
    if report(payloads, manifest) != verified:
        raise ValueError('source changed during execution preparation')
    prompts = [payloads[row['path']].decode('utf-8') + _suffix(request_mode)
               for row in manifest['requests']]
    for prompt in prompts:
        admit_ollama_prompt(prompt, 'UNEXECUTED_LOCAL_PROVIDER_PASS', env={})
    return verified, manifest, prompts


def preview(packet_dir, *, root=ROOT, request_mode='complete_units', mission_binding=None):
    verified, _, prompts = _current(packet_dir, root, request_mode=request_mode,
                                     mission_binding=mission_binding)
    return {**verified, 'max_execution_prompt_bytes': max(len(p.encode()) for p in prompts),
            'calls_per_execution': 1, 'provider_called_by_runner': False}


def _decode(raw):
    def invalid(value):
        raise ValueError('nonfinite session data')
    return json.loads(raw.decode('utf-8'), object_pairs_hook=unique_pairs, parse_constant=invalid)


def _save(directory, session):
    data = encoded(session)
    if len(data) > MAX_SESSION_BYTES:
        raise ValueError('session exceeds bounded journal size')
    target = checked_path(directory, 'SESSION.json')
    temporary = checked_path(directory, '.session-' + uuid.uuid4().hex)
    try:
        with temporary.open('xb') as stream:
            stream.write(data); stream.flush(); os.fsync(stream.fileno())
        os.replace(temporary, checked_path(directory, 'SESSION.json'))
        _sync_directory(directory)
    finally:
        if temporary.exists():
            temporary.unlink()  # Only this invocation's exclusive temporary file.


def _proposal(text, *, evidence=None):
    raw = text.encode('utf-8')
    if not raw or len(raw) > MAX_RESPONSE_BYTES:
        raise ValueError('proposal exceeds bounded response size')
    value = _decode(raw)
    if not isinstance(value, dict) or set(value) != {'outcome', 'findings', 'unknowns'}:
        raise ValueError('provider returned actions or unsupported proposal fields')
    # Reuse the existing strict proposal limits/verdict contract. Bindings are
    # supplied by the host, never asserted by the model itself.
    row = {'path': 'host', 'prompt_sha256': 'host'}
    parse_response(encoded({**value, 'version': 1, 'request_path': 'host',
                            'binding_sha256': 'host', 'prompt_sha256': 'host'}), row, 'host',
                   evidence=evidence)
    return value


def _summary(session, total):
    calls = session['calls']
    recorded = sum(call['status'] == 'RECORDED' for call in calls)
    status = (calls[-1]['status'] if calls and calls[-1]['status'] != 'RECORDED' else
              'REQUIRES_FINAL_SEMANTIC_REVIEW' if recorded == total else 'PARTIAL_OBSERVED_PROPOSALS')
    return {'status': status, 'request_count': total, 'recorded_proposals': recorded,
            'pending_requests': total - recorded,
            'admission_refusal': calls[-1].get('admission_refusal') if calls else None,
            'reported_input_tokens': sum(c.get('input_tokens', 0) for c in calls),
            'reported_output_tokens': sum(c.get('output_tokens', 0) for c in calls),
            'all_usage_reported': bool(calls) and all(c.get('token_usage_observed') is True for c in calls),
            'runtime_qa_eligible': False, 'semantic_qa_passed': False, 'owner_approved': False,
            'assurance': 'Host-recorded local-provider proposal calls only. No actual-model usefulness, '
                         'full source/cross-unit/cross-file semantic review, approval or sale is established.'}


def run_next(packet_dir, state_dir, *, root=ROOT, provider=None, mission_binding=None,
             request_mode='complete_units'):
    provider = provider if provider is not None else OllamaProvider()
    if type(provider) is not OllamaProvider:
        raise ValueError('only the existing local Ollama provider is supported')
    endpoint = urlsplit(provider.url)
    if (endpoint.scheme != 'http' or endpoint.hostname not in ('127.0.0.1', '::1', 'localhost')
            or endpoint.username or endpoint.password or endpoint.query or endpoint.fragment
            or endpoint.path != '/api/generate'):
        raise ValueError('execution requires a loopback Ollama endpoint without credentials')
    verified, manifest, prompts = _current(packet_dir, root, request_mode=request_mode,
                                           mission_binding=mission_binding)
    def current_mission_binding(current_manifest):
        if mission_binding is None:
            return None
        if (type(mission_binding) is not MissionReviewBinding
                or mission_binding.project_root != Path(root).resolve()
                or mission_binding.engine.provider is not provider):
            raise ValueError('mission binding requires the current engine/root/provider')
        return mission_binding.snapshot(current_manifest)
    current_mission_binding(manifest)  # Refuse cancelled/mismatched work before state creation.
    directory = Path(state_dir)
    if not directory.is_absolute() or not directory.parent.is_dir():
        raise ValueError('session requires an absolute path with an existing parent')
    directory = directory.absolute()
    directory = checked_path(directory, '.')
    for other in (Path(root).resolve(), Path(packet_dir).absolute()):
        if directory == other or directory in other.parents or other in directory.parents:
            raise ValueError('session must be separate from source and request packet')
    directory.mkdir(exist_ok=True)
    _sync_directory(directory.parent)
    lock = checked_path(directory, 'LOCK')
    token = uuid.uuid4().hex
    try:
        with lock.open('x') as stream:
            stream.write(token); stream.flush(); os.fsync(stream.fileno())
        _sync_directory(directory)
    except FileExistsError as exc:
        raise RuntimeError('active or interrupted session lock requires explicit reconciliation') from exc
    lease_started = completed = provider_started = False
    call = None
    try:
        # Re-read under the lock; neither a packet nor source drift can be hidden
        # by a journal carried over from another invocation.
        verified, manifest, prompts = _current(packet_dir, root, request_mode=request_mode,
                                               mission_binding=mission_binding)
        rows = manifest['requests']
        snapshot = {'binding_sha256': manifest['binding_sha256'],
                    'packet_sha256': verified['packet_sha256'], 'model': provider.model,
                    'endpoint_sha256': sha(provider.url.encode()),
                    'suffix_sha256': sha(_suffix(request_mode).encode()),
                    'runner_sha256': sha(Path(__file__).read_bytes()),
                    'provider_source_sha256': sha(Path(inspect.getfile(OllamaProvider)).read_bytes())}
        bound_mission = current_mission_binding(manifest)
        if bound_mission is not None:
            snapshot['mission_binding'] = bound_mission
        path = checked_path(directory, 'SESSION.json')
        if path.exists():
            with path.open('rb') as stream:
                raw = stream.read(MAX_SESSION_BYTES + 1)
            if len(raw) > MAX_SESSION_BYTES:
                raise ValueError('session exceeds bounded journal size')
            session = _decode(raw)
            if (not isinstance(session, dict) or set(session) != {'version', 'snapshot', 'calls'}
                    or type(session['version']) is not int or session['version'] != 1
                    or session['snapshot'] != snapshot or not isinstance(session['calls'], list)
                    or len(session['calls']) > len(rows)):
                raise ValueError('session differs from current source/provider snapshot')
        else:
            session = {'version': 1, 'snapshot': snapshot, 'calls': []}
        for index, call in enumerate(session['calls']):
            if (not isinstance(call, dict) or call.get('request_path') != rows[index]['path']
                    or call.get('source_prompt_sha256') != rows[index]['prompt_sha256']
                    or call.get('execution_prompt_sha256') != sha(prompts[index].encode())):
                raise ValueError('stored call no longer binds the exact request prefix')
            if call.get('status') != 'RECORDED':
                raise RuntimeError('unresolved/rejected prior call requires explicit reconciliation; no automatic replay')
            if (any(type(call.get(key)) is not int or call[key] < 0
                    for key in ('input_tokens', 'output_tokens', 'host_elapsed_ns'))
                    or type(call.get('token_usage_observed')) is not bool):
                raise ValueError('stored usage/timing receipt is malformed')
            proposal = _proposal(json.dumps(call.get('proposal')),
                evidence=mission_evidence(packet_dir, rows[index])
                if request_mode == 'mission_complete_units' else None)
            if call.get('proposal_sha256') != sha(encoded(proposal)):
                raise ValueError('stored proposal changed')
        if len(session['calls']) == len(rows):
            return _summary(session, len(rows))
        if mission_binding is not None and request_mode == 'mission_complete_units':
            # A full mission review cannot be completed if even the conservative
            # minimum for every pending request exceeds a finite host budget.
            # Inspect the exact journal prefix first so an interrupted/uncertain
            # call is never hidden by this read-only admission result.
            remaining = mission_binding.remaining_packet_budget(manifest)
            admissions = [admit_ollama_prompt(prompt, provider.model)
                          for prompt in prompts[len(session['calls']):]]
            floor = sum(row['prompt_utf8_bytes'] + row['template_token_reserve']
                        + row['minimum_output_reserve'] for row in admissions)
            if any(value is not None and floor > value for value in remaining.values()):
                return {**_summary(session, len(rows)), **remaining,
                        'status': 'INCOMPLETE_BUDGET',
                        'conservative_pending_floor_units': floor,
                        'provider_called_this_invocation': False,
                        'assurance': 'Complete pending review exceeds the conservative finite host budget. '
                                     'No provider call, semantic QA pass or approval occurred in this invocation.'}
        index = len(session['calls'])
        row, prompt = rows[index], prompts[index]
        if current_mission_binding(manifest) != bound_mission:
            raise ValueError('mission dependencies changed before provider intent')
        call = {'request_path': row['path'], 'source_prompt_sha256': row['prompt_sha256'],
                'execution_prompt_sha256': sha(prompt.encode()), 'status': 'IN_FLIGHT'}
        budget_context = None
        if mission_binding is not None:
            call['engine_call_id'] = uuid.uuid4().hex
            budget_context = mission_binding.begin(manifest, call['engine_call_id'])
            lease_started = True
        session['calls'].append(call)
        _save(directory, session)  # Durable intent precedes any provider HTTP.
        if mission_binding is not None:
            try:
                if current_mission_binding(manifest) != bound_mission:
                    raise ValueError('mission dependencies changed after intent')
            except MissionReviewCancelled:
                call['status'] = 'CANCELLED'
                _save(directory, session)
                completed = True
                return _summary(session, len(rows))
            except (OSError, ValueError, RuntimeError):
                call['status'] = 'STALE_SOURCE'
                _save(directory, session)
                completed = True
                return _summary(session, len(rows))
        started = time.monotonic_ns()
        result = None
        try:
            provider_started = True
            result = (provider.generate(prompt, context=budget_context)
                      if mission_binding is not None else provider.generate(prompt))
        except Exception as exc:
            result = getattr(exc, 'observed_result', None)
            call['status'] = ('ADMISSION_BLOCKED' if isinstance(exc, ProviderContextError) else
                              'PROVIDER_REJECTED' if result is not None else 'UNCERTAIN')
            if isinstance(exc, ProviderContextError):
                call['admission_refusal'] = ('BUDGET_ADMISSION_BLOCKED'
                    if str(exc).startswith('BUDGET_ADMISSION_BLOCKED:') else 'CONTEXT_ADMISSION_BLOCKED')
            call['error_kind'] = type(exc).__name__  # Never persist private exception bodies.
        call['host_elapsed_ns'] = max(0, time.monotonic_ns() - started)
        call['host_timing_scope'] = 'provider.generate including metadata/transport, not inference-only'
        if result is not None:
            call.update(input_tokens=result.input_tokens, output_tokens=result.output_tokens,
                        token_usage_observed=(result.metadata or {}).get('token_usage_observed') is True,
                        response_sha256=sha(result.text.encode()))
            if mission_binding is not None:
                mission_binding.account(result, call['host_elapsed_ns'],
                                        returned_normally=call['status'] == 'IN_FLIGHT')
                if call['status'] == 'IN_FLIGHT' and mission_binding.budget_error():
                    call['status'] = 'BUDGET_EXCEEDED'
        _save(directory, session)  # Keep returned usage even when later validation fails.
        if call['status'] != 'IN_FLIGHT':
            completed = True
            return _summary(session, len(rows))
        try:
            current, current_manifest, _ = _current(packet_dir, root, request_mode=request_mode,
                                                     mission_binding=mission_binding)
            if current != verified or snapshot['runner_sha256'] != sha(Path(__file__).read_bytes()) or snapshot['provider_source_sha256'] != sha(Path(inspect.getfile(OllamaProvider)).read_bytes()):
                raise ValueError('source changed during provider call')
            if current_mission_binding(current_manifest) != bound_mission:
                raise ValueError('mission dependencies changed during provider call')
        except MissionReviewCancelled:
            call['status'] = 'CANCELLED'
        except (OSError, ValueError, RuntimeError):
            call['status'] = 'STALE_SOURCE'
        else:
            try:
                proposal = _proposal(result.text,
                    evidence=mission_evidence(packet_dir, row)
                    if request_mode == 'mission_complete_units' else None)
                call.update(status='RECORDED', proposal=proposal, proposal_sha256=sha(encoded(proposal)))
            except (ValueError, UnicodeError, TypeError):
                call['status'] = 'INVALID_PROPOSAL'
        _save(directory, session)
        completed = True
        return _summary(session, len(rows))
    finally:
        if lease_started:
            mission_binding.finish(call['status'] if completed else 'ABORTED',
                uncertain=(call['status'] == 'UNCERTAIN' or (provider_started and not completed)))
        # A hard crash intentionally leaves LOCK and/or IN_FLIGHT evidence.
        # Never remove a different invocation's lock or auto-clear uncertainty.
        if checked_path(directory, 'LOCK').read_text() == token:
            lock.unlink()
            _sync_directory(directory)


def collect_recorded_mission_findings(packet_dir, state_dir, *, root=ROOT, provider,
                                      mission_binding):
    """Join recorded proposal text to current files and engine usage, without QA.

    This is an in-process host read of the durable journal. It never replays a
    call or treats a locally editable journal as independent model attestation.
    """
    if (type(provider) is not OllamaProvider or type(mission_binding) is not MissionReviewBinding
            or mission_binding.project_root != Path(root).resolve()
            or mission_binding.engine.provider is not provider):
        raise ValueError('recorded collection requires the current host engine and provider')
    endpoint = urlsplit(provider.url)
    if (endpoint.scheme != 'http' or endpoint.hostname not in ('127.0.0.1', '::1', 'localhost')
            or endpoint.username or endpoint.password or endpoint.query or endpoint.fragment
            or endpoint.path != '/api/generate'):
        raise ValueError('recorded collection requires the current loopback Ollama endpoint')
    verified, manifest, prompts = _current(packet_dir, root,
        request_mode='mission_complete_units', mission_binding=mission_binding)
    if not Path(state_dir).is_absolute():
        raise ValueError('recorded collection requires an absolute session path')
    directory = checked_path(Path(state_dir).absolute(), '.')
    if not directory.is_dir() or checked_path(directory, 'LOCK').exists():
        raise RuntimeError('recorded collection requires an idle existing journal')
    path = checked_path(directory, 'SESSION.json')
    with path.open('rb') as stream:
        raw = stream.read(MAX_SESSION_BYTES + 1)
    if not raw or len(raw) > MAX_SESSION_BYTES:
        raise ValueError('recorded collection journal is empty or oversized')
    session = _decode(raw)
    snapshot = {'binding_sha256': manifest['binding_sha256'],
                'packet_sha256': verified['packet_sha256'], 'model': provider.model,
                'endpoint_sha256': sha(provider.url.encode()),
                'suffix_sha256': sha(_suffix('mission_complete_units').encode()),
                'runner_sha256': sha(Path(__file__).read_bytes()),
                'provider_source_sha256': sha(Path(inspect.getfile(OllamaProvider)).read_bytes()),
                'mission_binding': mission_binding.snapshot(manifest)}
    rows = manifest['requests']
    if (not isinstance(session, dict) or set(session) != {'version', 'snapshot', 'calls'}
            or type(session['version']) is not int or session['version'] != 1
            or session['snapshot'] != snapshot or not isinstance(session['calls'], list)
            or len(session['calls']) > len(rows)):
        raise ValueError('recorded journal differs from exact current mission/provider')
    with mission_binding.engine.store.lock:
        mission = mission_binding.engine._mission(mission_binding.mission_id)
        usage_rows = (mission.get('policy_proposal_usage') or {}).get('provider_calls') or []
        usage_by_id = {}
        for usage in usage_rows:
            if not isinstance(usage, dict):
                raise ValueError('engine proposal usage ledger is malformed')
            call_id = usage.get('provider_call_id')
            if not isinstance(call_id, str) or call_id in usage_by_id:
                raise ValueError('engine proposal usage ledger has missing or duplicate call IDs')
            usage_by_id[call_id] = usage
        usage_by_id = dict(usage_by_id)
    recorded = []
    seen_ids = set()
    for index, call in enumerate(session['calls']):
        row = rows[index]
        if (not isinstance(call, dict) or call.get('status') != 'RECORDED'
                or call.get('request_path') != row['path']
                or call.get('source_prompt_sha256') != row['prompt_sha256']
                or call.get('execution_prompt_sha256') != sha(prompts[index].encode())
                or any(type(call.get(key)) is not int or call[key] < 0
                       for key in ('input_tokens', 'output_tokens', 'host_elapsed_ns'))
                or type(call.get('token_usage_observed')) is not bool
                or call.get('host_timing_scope') != 'provider.generate including metadata/transport, not inference-only'
                or not isinstance(call.get('response_sha256'), str)
                or re.fullmatch(r'[0-9a-f]{64}', call['response_sha256']) is None):
            raise ValueError('unrecorded or mismatched journal call blocks collection')
        call_id = call.get('engine_call_id')
        if (not isinstance(call_id, str) or re.fullmatch(r'[0-9a-f]{32}', call_id) is None
                or call_id in seen_ids):
            raise ValueError('recorded call lacks a unique engine call ID')
        seen_ids.add(call_id)
        usage = usage_by_id.get(call_id)
        if (usage is None or usage.get('purpose') != 'policy_proposal'
                or usage.get('provider') != 'ollama'
                or usage.get('provider_returned_normally') is not True
                or usage.get('input_tokens') != call['input_tokens']
                or usage.get('output_tokens') != call['output_tokens']
                or usage.get('token_usage_observed') is not call['token_usage_observed']
                or (usage.get('host_timing') or {}).get('elapsed_ns') != call['host_elapsed_ns']):
            raise ValueError('journal call differs from engine-accounted provider usage')
        proposal = _proposal(json.dumps(call.get('proposal'), allow_nan=False),
                             evidence=mission_evidence(packet_dir, row))
        if call.get('proposal_sha256') != sha(encoded(proposal)):
            raise ValueError('recorded proposal differs from its journal digest')
        recorded.append((row, call, proposal))
    # Temporary response envelopes are host-derived from validated journal
    # proposals. The private directory is removed before returning any report.
    with tempfile.TemporaryDirectory(prefix='ultron-recorded-findings-') as temporary:
        for row, _, proposal in recorded:
            envelope = {**proposal, 'version': 1, 'request_path': row['path'],
                        'binding_sha256': manifest['binding_sha256'],
                        'prompt_sha256': row['prompt_sha256']}
            (Path(temporary) / (Path(row['path']).stem + '.json')).write_bytes(encoded(envelope))
        report = collect_findings(packet_dir, temporary, root=root,
            mode='mission_complete_units', mission_binding=mission_binding)
    with path.open('rb') as stream:
        if stream.read(MAX_SESSION_BYTES + 1) != raw:
            raise ValueError('recorded journal changed during collection')
    if checked_path(directory, 'LOCK').exists():
        raise RuntimeError('a new proposal call began during collection')
    report.update(host_recorded_calls=len(recorded), journal_sha256=sha(raw),
                  engine_usage_ledger_matched=True,
                  reported_input_tokens=sum(call['input_tokens'] for _, call, _ in recorded),
                  reported_output_tokens=sum(call['output_tokens'] for _, call, _ in recorded),
                  host_elapsed_ns_total=sum(call['host_elapsed_ns'] for _, call, _ in recorded),
                  all_usage_reported=bool(recorded) and all(
                      call['token_usage_observed'] for _, call, _ in recorded),
                  usage_reconciliation_required=any(
                      not call['token_usage_observed'] for _, call, _ in recorded),
                  observation_scope='Host-recorded loopback proposal journal and engine usage ledger; '
                      'actual model identity, semantic QA and original response bytes are not independently verified.')
    report['assurance'] = ('Host-recorded proposal text matches the exact current request packet and '
        'engine-accounted call IDs, usage and timing. The locally editable journal and engine store '
        'do not independently prove actual model identity, response bytes or semantic judgment. '
        'Missing peers, unreported usage and any uncertain call remain blocking; no runtime QA, '
        'SHIPPING or owner approval follows from this report.')
    if report['usage_reconciliation_required']:
        report['collection_status'] = report['status']
        report['status'] = 'USAGE_RECONCILIATION_REQUIRED'
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--packet-dir', type=Path, required=True)
    parser.add_argument('--state-dir', type=Path, required=True)
    parser.add_argument('--execute-local-ollama', action='store_true')
    args = parser.parse_args(argv)
    try:
        result = (run_next(args.packet_dir, args.state_dir) if args.execute_local_ollama
                  else preview(args.packet_dir))
        print(json.dumps(result, indent=2))
        return 0 if result['status'] in ('UNEXECUTED_COMPLETE_UNIT_REQUEST_CANDIDATES',
            'PARTIAL_OBSERVED_PROPOSALS', 'REQUIRES_FINAL_SEMANTIC_REVIEW') else 1
    except (OSError, ValueError, RuntimeError, KeyError, TypeError):
        print(json.dumps({'status': 'EXECUTION_REFUSED', 'runtime_qa_eligible': False,
                          'semantic_qa_passed': False, 'owner_approved': False}))
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
