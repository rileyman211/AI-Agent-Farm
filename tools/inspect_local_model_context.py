"""Pinned read-only Ollama/Windows observations; never generate, pull or tune."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import ipaddress
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import time
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

if __name__ == '__main__':
    sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]

MAX_BYTES = 262144
MAX_MODELS = 5


def pinned_helpers(root, commit, env):
    """Load only reviewed Git bytes; checkout packages/bytecode are never imported."""
    if not re.fullmatch(r'[a-fA-F0-9]{40}', commit):
        raise ValueError('exact reviewed commit required')
    git = shutil.which('git')
    if not git: raise RuntimeError('local Git required')
    def read(*args):
        result = subprocess.run([git, '--no-replace-objects', '-C', str(root),
                                 '-c', 'core.fsmonitor=false', *args], env=env,
                                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, timeout=15, check=False)
        if result.returncode or len(result.stdout) > 1048576:
            raise RuntimeError('local pinned source verification failed')
        return result.stdout
    if (Path(read('rev-parse','--show-toplevel').decode().strip()).resolve() != root.resolve()
            or read('rev-parse','HEAD').decode().strip().lower() != commit.lower()):
        raise ValueError('source HEAD differs from reviewed commit')
    blobs = {}
    for name in ('tools/inspect_local_model_context.py','tools/pc_acceptance.py','engine/provider_context.py'):
        expected = read('show', commit + ':' + name)
        path = root / name
        for part in (path.parent, path):
            info = part.lstat()
            if stat.S_ISLNK(info.st_mode) or getattr(info,'st_file_attributes',0) & 0x400:
                raise ValueError('source dependency alias')
        info = path.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > 1048576:
            raise ValueError('source dependency is not a bounded ordinary file')
        with path.open('rb') as stream: actual = stream.read(1048577)
        if actual != expected: raise ValueError('source dependency changed')
        blobs[name] = expected
    namespaces = {}
    for name in ('tools/pc_acceptance.py','engine/provider_context.py'):
        namespace = {'__name__':'ultron_pinned_helper', '__file__':str(root/name), '__package__':None}
        exec(compile(blobs[name], str(root/name), 'exec'), namespace)
        namespaces[name] = namespace
    return (namespaces['tools/pc_acceptance.py']['checkout_inventory'],
            namespaces['engine/provider_context.py']['model_metadata_facts'])


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def endpoint(value):
    parts = urlsplit(value)
    try:
        local = ipaddress.ip_address(parts.hostname or '').is_loopback
        port = parts.port if parts.port is not None else 80
    except ValueError:
        local, port = False, 0
    if (parts.scheme != 'http' or not local or not 1 <= port <= 65535
            or parts.username is not None or parts.password is not None
            or parts.path not in ('', '/') or parts.query or parts.fragment):
        raise ValueError('Ollama base URL must be credential-free literal loopback HTTP')
    return value.rstrip('/')


def exact_models(models):
    if not 1 <= len(models) <= MAX_MODELS or len(set(models)) != len(models):
        raise ValueError('provide one to five distinct exact model tags')
    for model in models:
        if (not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.:/-]{0,199}', model)
                or '://' in model or ':' not in model.rsplit('/', 1)[-1]
                or not model.rsplit(':', 1)[-1]):
            raise ValueError('model must be an explicit exact tag, for example qwen3:8b')
    return models


def json_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('duplicate JSON key')
        result[key] = value
    return result


def fetch(opener, base, route, body=None):
    # Only these metadata operations are available; no inference or mutation API.
    if route not in ('/api/version', '/api/tags', '/api/show'):
        raise ValueError('metadata route required')
    request = Request(base + route, data=json.dumps(body).encode() if body is not None else None,
                      method='POST' if body is not None else 'GET',
                      headers={'Content-Type':'application/json'})
    deadline = time.monotonic() + 3
    with opener.open(request, timeout=3) as response:
        reader = getattr(response, 'read1', response.read)
        data = bytearray()
        while True:
            if time.monotonic() >= deadline: raise TimeoutError('metadata deadline')
            chunk = reader(min(16384, MAX_BYTES + 1 - len(data)))
            if time.monotonic() >= deadline: raise TimeoutError('metadata deadline')
            if not chunk: break
            data.extend(chunk)
            if len(data) > MAX_BYTES: raise ValueError('oversized metadata')
    return json.loads(data.decode('utf-8'), object_pairs_hook=json_pairs,
                      parse_constant=lambda value: (_ for _ in ()).throw(ValueError('nonfinite JSON')))


def windows_hardware():
    unknown = {'status':'UNVERIFIED', 'usable_vram_verified':False,
               'usable_hardware_context_verified':False}
    if os.name != 'nt': return {**unknown, 'status':'NOT_WINDOWS'}
    # Fixed read-only query, bounded at its source. No identifiers, command lines,
    # account names, paths, environment dumps or arbitrary shell input are read.
    script = r"""$ErrorActionPreference='Stop'; [Console]::OutputEncoding=[System.Text.UTF8Encoding]::new($false);
$cs=Get-CimInstance Win32_ComputerSystem;
$os=Get-CimInstance Win32_OperatingSystem;
$gpu=@(Get-CimInstance Win32_VideoController | Select-Object -First 16 | ForEach-Object {
 $n=[string]$_.Name; if($n.Length -gt 120){$n=$n.Substring(0,120)};
 @{name=$n;reported_adapter_ram_bytes=[int64]$_.AdapterRAM}
});
@{ram_total_bytes=[int64]$cs.TotalPhysicalMemory;ram_free_kib=[int64]$os.FreePhysicalMemory;gpu=$gpu} | ConvertTo-Json -Depth 4 -Compress
"""
    exe = Path(os.environ.get('SYSTEMROOT', r'C:\Windows')) / 'System32/WindowsPowerShell/v1.0/powershell.exe'
    try:
        result = subprocess.run([str(exe), '-NoProfile', '-NonInteractive', '-Command', script],
                                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                timeout=8, check=False)
        if result.returncode or len(result.stdout) > 32768: raise ValueError('hardware unavailable')
        raw = json.loads(result.stdout.decode('utf-8-sig'))
        for key in ('ram_total_bytes','ram_free_kib'):
            if type(raw[key]) is not int or not 0 <= raw[key] <= 2**60: raise ValueError('invalid memory')
        if raw['ram_total_bytes'] <= 0 or not isinstance(raw['gpu'], list) or len(raw['gpu']) > 16:
            raise ValueError('invalid hardware')
        gpu = []
        for row in raw['gpu']:
            if (not isinstance(row['name'], str) or len(row['name']) > 120
                    or type(row['reported_adapter_ram_bytes']) is not int
                    or not 0 <= row['reported_adapter_ram_bytes'] <= 2**60):
                raise ValueError('invalid adapter observation')
            gpu.append({'name':row['name'], 'reported_adapter_ram_bytes':row['reported_adapter_ram_bytes']})
        return {**unknown, 'status':'OBSERVED_WINDOWS_CIM', 'ram_total_bytes':raw['ram_total_bytes'],
                'ram_free_kib':raw['ram_free_kib'], 'gpu':gpu,
                'gpu_memory_caveat':'AdapterRAM may truncate or wrap; it is not verified usable VRAM.'}
    except Exception as exc:
        return {**unknown, 'error_kind':type(exc).__name__}


def inspect(models, *, base_url='http://127.0.0.1:11434', metadata_parser=None):
    base = endpoint(base_url)
    exact_models(models)
    if not callable(metadata_parser): raise ValueError('verified metadata parser required')
    opener = build_opener(ProxyHandler({}), NoRedirect())
    result = {'schema_version':1, 'status':'OBSERVATIONS_ONLY', 'models':[],
              'hardware':windows_hardware(), 'generation_requests_sent':0, 'models_downloaded':False,
              'configuration_changed':False, 'runtime_updated_or_restarted':False,
              'tokenizer_verified':False, 'input_retention_verified':False,
              'live_model_quality_verified':False, 'ready_for_live_mission':False,
              'installed_ultron_source_verified':False, 'atomic_model_identity_verified':False}
    try:
        version = fetch(opener, base, '/api/version').get('version')
        result['server_version'] = version if isinstance(version, str) and re.fullmatch(r'[0-9][A-Za-z0-9.+-]{0,63}', version) else None
    except Exception:
        result['server_version'] = None
    try:
        payload = fetch(opener, base, '/api/tags')
        tags = payload.get('models')
        if not isinstance(tags, list) or len(tags) > 512: raise ValueError('invalid tags')
        names = {}
        for row in tags:
            if not isinstance(row, dict) or not isinstance(row.get('name'), str): raise ValueError('invalid tag')
            if row['name'] in names: raise ValueError('ambiguous tag')
            names[row['name']] = row
    except Exception as exc:
        result['metadata_status'] = 'UNVERIFIED'
        result['error_kind'] = type(exc).__name__
        return result
    for model in models:
        row = {'model':model, 'status':'MODEL_NOT_INSTALLED', 'tag_digest_observations_match':False}
        if model in names:
            try:
                facts = metadata_parser(fetch(opener, base, '/api/show', {'model':model,'verbose':False}))
                digest = names[model].get('digest')
                row.update(facts, status='ADVERTISED_METADATA_OBSERVED' if facts['completion_capability_advertised'] else 'NOT_COMPLETION_CAPABLE',
                           model_digest=digest if isinstance(digest, str) and re.fullmatch(r'(?:sha256:)?[a-f0-9]{64}', digest) else None)
            except Exception as exc:
                row.update(status='UNVERIFIED_METADATA', error_kind=type(exc).__name__)
        result['models'].append(row)
    try:
        after = fetch(opener, base, '/api/tags').get('models')
        if not isinstance(after, list) or len(after) > 512: raise ValueError('invalid tags')
        final = {}
        for tag in after:
            if not isinstance(tag, dict) or not isinstance(tag.get('name'), str) or tag['name'] in final:
                raise ValueError('ambiguous tag')
            final[tag['name']] = tag
        for row in result['models']:
            if row['status'] != 'ADVERTISED_METADATA_OBSERVED': continue
            if row['model_digest'] is None or final.get(row['model'], {}).get('digest') != names[row['model']].get('digest'):
                row.update(status='UNVERIFIED_MODEL_IDENTITY')
            else:
                row['tag_digest_observations_match'] = True
    except Exception:
        for row in result['models']:
            if row['status'] == 'ADVERTISED_METADATA_OBSERVED': row['status'] = 'UNVERIFIED_MODEL_IDENTITY'
    result['metadata_status'] = 'OBSERVED' if all(row['status']=='ADVERTISED_METADATA_OBSERVED' for row in result['models']) else 'UNVERIFIED'
    return result


def output_path(value, root):
    if value is None: return None
    target = Path(value)
    if not target.is_absolute(): raise ValueError('output must be a new absolute file')
    if '..' in target.parts: raise ValueError('output must not contain parent traversal')
    try: target.lstat()
    except FileNotFoundError: pass
    else: raise ValueError('output already exists; it will not be overwritten')
    for parent in target.parents:
        info = parent.lstat()
        if not stat.S_ISDIR(info.st_mode) or getattr(info, 'st_file_attributes', 0) & 0x400:
            raise ValueError('output parents must be ordinary existing directories')
    if root == target or root in target.parents: raise ValueError('output must be outside source')
    return target


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source-commit', required=True)
    parser.add_argument('--model', action='append', required=True)
    parser.add_argument('--ollama-base-url', default='http://127.0.0.1:11434')
    parser.add_argument('--output', type=Path)
    args = parser.parse_args(argv)
    try:
        exact_models(args.model);endpoint(args.ollama_base_url)
        target = output_path(args.output, ROOT)
        git_env = {**os.environ, 'GIT_OPTIONAL_LOCKS':'0', 'GIT_TERMINAL_PROMPT':'0', 'GIT_NO_REPLACE_OBJECTS':'1'}
        checkout_inventory, metadata_parser = pinned_helpers(ROOT, args.source_commit, git_env)
        inventory = checkout_inventory(ROOT, args.source_commit, env=git_env)
        result = inspect(args.model, base_url=args.ollama_base_url, metadata_parser=metadata_parser)
        if checkout_inventory(ROOT, args.source_commit, env=git_env) != inventory:
            raise ValueError('inspector source changed during observation')
        result.update(source_commit=inventory['source_commit'], source_tree=inventory['source_tree'],
                      observed_at_utc=datetime.now(timezone.utc).isoformat(), windows_native_execution=os.name=='nt')
        data = json.dumps(result, indent=2, allow_nan=False) + '\n'
        if target:
            output_path(target, ROOT)
            with target.open('x', encoding='utf-8') as stream: stream.write(data)
        print(data, end='')
        return 0 if result['metadata_status']=='OBSERVED' else 2
    except Exception as exc:
        print(json.dumps({'status':'REFUSED','error_kind':type(exc).__name__,
                          'ready_for_live_mission':False,'generation_requests_sent':0}))
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
