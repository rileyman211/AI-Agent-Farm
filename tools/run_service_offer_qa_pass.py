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
import time
from urllib.parse import urlsplit
import uuid

from engine.fs_safety import checked_path
from engine.provider_context import ProviderContextError, admit_ollama_prompt
from engine.providers import OllamaProvider
from engine.mission_review_binding import MissionReviewBinding, MissionReviewCancelled
from tools.build_service_offer_qa_requests import compile_requests, report, verify_requests
from tools.build_service_offer_review import ROOT, encoded, sha
from tools.collect_service_offer_qa_findings import parse_response, unique_pairs, MAX_RESPONSE_BYTES


SUFFIX = '\nJSON only: {"outcome":"NO_FINDINGS","findings":[],"unknowns":[]}.\n'
MAX_SESSION_BYTES = 1048576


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
    prompts = [payloads[row['path']].decode('utf-8') + SUFFIX for row in manifest['requests']]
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


def _proposal(text):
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
                            'binding_sha256': 'host', 'prompt_sha256': 'host'}), row, 'host')
    return value


def _summary(session, total):
    calls = session['calls']
    recorded = sum(call['status'] == 'RECORDED' for call in calls)
    status = (calls[-1]['status'] if calls and calls[-1]['status'] != 'RECORDED' else
              'REQUIRES_FINAL_SEMANTIC_REVIEW' if recorded == total else 'PARTIAL_OBSERVED_PROPOSALS')
    return {'status': status, 'request_count': total, 'recorded_proposals': recorded,
            'pending_requests': total - recorded,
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
                    'endpoint_sha256': sha(provider.url.encode()), 'suffix_sha256': sha(SUFFIX.encode()),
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
            proposal = _proposal(json.dumps(call.get('proposal')))
            if call.get('proposal_sha256') != sha(encoded(proposal)):
                raise ValueError('stored proposal changed')
        if len(session['calls']) == len(rows):
            return _summary(session, len(rows))
        index = len(session['calls'])
        row, prompt = rows[index], prompts[index]
        if current_mission_binding(manifest) != bound_mission:
            raise ValueError('mission dependencies changed before provider intent')
        call = {'request_path': row['path'], 'source_prompt_sha256': row['prompt_sha256'],
                'execution_prompt_sha256': sha(prompt.encode()), 'status': 'IN_FLIGHT'}
        if mission_binding is not None:
            call['engine_call_id'] = uuid.uuid4().hex
            mission_binding.begin(manifest, call['engine_call_id'])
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
            result = provider.generate(prompt)
        except Exception as exc:
            result = getattr(exc, 'observed_result', None)
            call['status'] = ('ADMISSION_BLOCKED' if isinstance(exc, ProviderContextError) else
                              'PROVIDER_REJECTED' if result is not None else 'UNCERTAIN')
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
                proposal = _proposal(result.text)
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
