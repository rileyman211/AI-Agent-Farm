"""Pinned-source terminal acceptance, with no installed runtime update or start.

The caller supplies a temporary Git checkout and an exact reviewed commit. Tests
run in a second, verified source copy. This is not a live-model quality benchmark.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import runpy
import shutil
import signal
import sqlite3
import stat
import subprocess
import sys
from urllib.request import ProxyHandler, Request, build_opener
import zipfile


MAX_FILE_BYTES = 16 * 1024 * 1024
MAX_SOURCE_BYTES = 64 * 1024 * 1024
MAX_SOURCE_FILES = 10000
RETIRED = (
    'ULTRON_COMPLETE_ENGINE_SYNC_AND_RUN.bat', 'ULTRON_SYNC_CONFIG_AND_RESUME.bat',
    'ULTRON_FIX_LOCAL_CASH_QUEUE.bat', 'ULTRON_FIX_COMMANDER_OLLAMA_ROUTE.bat',
    'ULTRON_FORCE_LOCAL_OLLAMA_FARM.bat', 'ULTRON_DIRECT_LOCAL_OLLAMA_REPAIR_AND_RUN.bat',
    'ULTRON_RESUME_DIRECT_LOCAL_OLLAMA.bat', 'ULTRON_RESUME_AFTER_FONT_FIX.bat',
    'ULTRON_FAST_LOCAL_BRAIN_WINDOWS.bat', 'ULTRON_FAST_LOCAL_BRAIN_WINDOWS_V2.bat',
)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def git_blob_digest(data):
    return hashlib.sha1(b'blob ' + str(len(data)).encode('ascii') + b'\0' + data).hexdigest()


def safe_source_name(raw, *, directory=False):
    """Refuse traversal, Windows aliases and archive names that normalize away."""
    name = raw[:-1] if directory and raw.endswith('/') else raw
    path = PurePosixPath(name)
    if (not name or not path.parts or path.is_absolute() or path.as_posix() != name or
            '..' in path.parts or '\\' in raw or ':' in raw or '\x00' in raw):
        raise RuntimeError('Unsafe source path: ' + repr(raw))
    for part in path.parts:
        stem = part.split('.', 1)[0].upper()
        if (part.endswith((' ', '.')) or stem in {'CON', 'PRN', 'AUX', 'NUL'} or
                re.fullmatch(r'(?:COM|LPT)[1-9]', stem)):
            raise RuntimeError('Nonportable source path: ' + repr(raw))
    return name


def safe_environment(work):
    keep = {'PATH', 'SYSTEMROOT', 'WINDIR', 'COMSPEC', 'PATHEXT',
            'USERPROFILE', 'HOMEDRIVE', 'HOMEPATH', 'LANG', 'LC_ALL',
            'SSL_CERT_FILE', 'SSL_CERT_DIR', 'REQUESTS_CA_BUNDLE',
            'HTTP_PROXY', 'HTTPS_PROXY', 'ALL_PROXY', 'NO_PROXY'}
    env = {k: v for k, v in os.environ.items() if k.upper() in keep}
    env.update(ULTRON_MODE='simulation', ULTRON_LOCAL_WEB_RESEARCH='0',
               ULTRON_ALLOW_RAW_EXTERNAL_ACTIONS='0', PYTHONUTF8='1',
               PIP_DISABLE_PIP_VERSION_CHECK='1', PIP_CACHE_DIR=str(work / 'pip-cache'),
               TEMP=str(work / 'temp'), TMP=str(work / 'temp'), TMPDIR=str(work / 'temp'),
               GIT_TERMINAL_PROMPT='0', GCM_INTERACTIVE='Never')
    return env


def verify_temporary_root(expected):
    """Refuse a platform fallback to the system drive before test workloads."""
    import tempfile
    expected = Path(expected).resolve(strict=True)
    actual = Path(tempfile.gettempdir()).resolve(strict=True)
    if actual != expected:
        raise RuntimeError('Test temporary directory differs from the owned work directory')
    # Exercise the path as well as its selector. The context manager removes
    # only this process's exclusive probe, never another directory's contents.
    with tempfile.TemporaryDirectory(prefix='ultron-temp-probe-') as probe:
        if Path(probe).resolve().parent != expected:
            raise RuntimeError('Test temporary probe escaped the owned work directory')
        (Path(probe) / 'probe.txt').write_bytes(b'ULTRON disposable test storage\n')
    return str(actual)


def git_read(checkout, *arguments, env=None):
    git = shutil.which('git')
    if not git:
        raise RuntimeError('Git is required to verify the exact source checkout')
    result = subprocess.run(
        [git, '-C', str(checkout), '-c', 'core.fsmonitor=false', *arguments],
        env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
        stderr=subprocess.PIPE, timeout=60, check=False,
    )
    if result.returncode:
        # Git errors can include local configuration; retain only the operation.
        raise RuntimeError('Local Git verification failed: ' + arguments[0])
    return result.stdout


def checkout_inventory(checkout, commit, *, env=None):
    if not re.fullmatch(r'[0-9a-fA-F]{40}', str(commit or '')):
        raise RuntimeError('--source-commit must be an exact 40-character Git commit SHA')
    commit = commit.lower()
    checkout = Path(checkout).resolve()
    top = Path(git_read(checkout, 'rev-parse', '--show-toplevel', env=env).decode().strip()).resolve()
    if checkout != top:
        raise RuntimeError('--source-root must be the Git checkout root')
    actual = git_read(checkout, 'rev-parse', 'HEAD', env=env).decode().strip()
    if actual.lower() != commit.lower():
        raise RuntimeError('Source HEAD differs from the explicitly reviewed commit')
    dirty = git_read(checkout, 'status', '--porcelain=v1', '--untracked-files=no', env=env)
    if dirty.strip():
        raise RuntimeError('Source has changed tracked files; acceptance will not overwrite or test them')
    tree = git_read(checkout, 'rev-parse', commit + '^{tree}', env=env).decode().strip()
    listing = git_read(checkout, 'ls-tree', '-rz', '--full-tree', commit, env=env)
    files, folded = {}, set()
    for row in listing.split(b'\0'):
        if not row:
            continue
        header, raw_name = row.split(b'\t', 1)
        mode, kind, blob = header.decode('ascii').split(' ')
        name = safe_source_name(raw_name.decode('utf-8'))
        if mode not in {'100644', '100755'} or kind != 'blob':
            raise RuntimeError('Source contains an alias, submodule or nonregular file: ' + name)
        if name.casefold() in folded:
            raise RuntimeError('Source contains colliding Windows file names')
        folded.add(name.casefold())
        files[name] = {'git_blob_sha': blob, 'mode': mode}
    if not files or len(files) > MAX_SOURCE_FILES:
        raise RuntimeError('Source file inventory is empty or exceeds the acceptance bound')
    return {'source_commit': actual, 'source_tree': tree, 'files': files}


def extract_verified_archive(archive, destination, inventory):
    expected = inventory['files']
    allowed_directories = {parent.as_posix() for name in expected
                           for parent in PurePosixPath(name).parents if parent.parts}
    with zipfile.ZipFile(archive) as bundle:
        members, folded, total = {}, set(), 0
        for item in bundle.infolist():
            name = safe_source_name(item.filename, directory=item.is_dir())
            mode = (item.external_attr >> 16) & 0o170000
            if mode not in {0, stat.S_IFREG, stat.S_IFDIR}:
                raise RuntimeError('Source archive contains an alias or nonregular member')
            if item.is_dir():
                if mode not in {0, stat.S_IFDIR}:
                    raise RuntimeError('Source archive directory has an invalid file type')
                if name not in allowed_directories:
                    raise RuntimeError('Source archive contains an unexpected directory')
                continue
            if mode not in {0, stat.S_IFREG}:
                raise RuntimeError('Source archive file has an invalid file type')
            if name.casefold() in folded:
                raise RuntimeError('Source archive contains duplicate or colliding paths')
            folded.add(name.casefold())
            if item.file_size > MAX_FILE_BYTES:
                raise RuntimeError('Source file exceeds the acceptance byte bound')
            total += item.file_size
            if total > MAX_SOURCE_BYTES or len(members) >= MAX_SOURCE_FILES:
                raise RuntimeError('Source archive exceeds the acceptance bound')
            members[name] = item
        if set(members) != set(expected):
            raise RuntimeError('Source archive file set differs from the reviewed Git tree')
        destination.mkdir(parents=True, exist_ok=False)
        for name, item in members.items():
            content = bundle.read(item)
            if git_blob_digest(content) != expected[name]['git_blob_sha']:
                raise RuntimeError('Source Git blob hash mismatch: ' + name)
            path = destination.joinpath(*PurePosixPath(name).parts)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
            if os.name != 'nt':
                path.chmod(0o755 if expected[name]['mode'] == '100755' else 0o644)
            expected[name]['sha256'] = digest(content)
            expected[name]['bytes'] = len(content)
    actual = set()
    for path in destination.rglob('*'):
        info = path.lstat()
        if stat.S_ISLNK(info.st_mode) or getattr(info, 'st_file_attributes', 0) & 0x400:
            raise RuntimeError('Extracted source became an alias')
        if stat.S_ISDIR(info.st_mode):
            continue
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise RuntimeError('Extracted source is not a unique regular file')
        name = path.relative_to(destination).as_posix()
        actual.add(name)
        if git_blob_digest(path.read_bytes()) != expected[name]['git_blob_sha']:
            raise RuntimeError('Extracted source integrity failed: ' + name)
    if actual != set(expected):
        raise RuntimeError('Extracted source file set differs from the reviewed Git tree')


def prepare_verified_source(checkout, commit, work, *, env=None):
    inventory = checkout_inventory(checkout, commit, env=env)
    archive = work / 'source.zip'
    git_read(checkout, 'archive', '--format=zip', '--output=' + str(archive), inventory['source_commit'], env=env)
    inventory['archive_sha256'] = digest(archive.read_bytes())
    extract_verified_archive(archive, work / 'source', inventory)
    (work / 'SOURCE_INVENTORY.json').write_text(json.dumps(inventory, indent=2), encoding='utf-8')
    return inventory


def terminate_owned_process(child, output, *, windows=None):
    """Always attempt direct-child kill/wait, even if tree termination fails."""
    windows = os.name == 'nt' if windows is None else windows
    try:
        if windows:
            try:
                subprocess.run(['taskkill', '/PID', str(child.pid), '/T', '/F'],
                               stdout=output, stderr=output, timeout=10, check=False)
            except (OSError, subprocess.SubprocessError):
                pass
        else:
            try:
                os.killpg(child.pid, signal.SIGTERM)
                child.wait(timeout=3)
            except (OSError, subprocess.TimeoutExpired):
                pass
            finally:
                try:
                    os.killpg(child.pid, signal.SIGKILL)
                except OSError:
                    pass
    finally:
        try:
            if child.poll() is None:
                child.kill()
        finally:
            child.wait(timeout=10)


def _regular_read(path):
    info = path.lstat()
    if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or
            getattr(info, 'st_file_attributes', 0) & 0x400 or info.st_size > MAX_FILE_BYTES):
        raise RuntimeError('Installed observation is not a bounded unique regular file')
    with path.open('rb') as stream:
        data = stream.read(MAX_FILE_BYTES + 1)
    if len(data) > MAX_FILE_BYTES:
        raise RuntimeError('Installed observation grew beyond its bounded read limit')
    return data


def _installed_path(root, relative):
    relative = safe_source_name(relative)
    parts = PurePosixPath(relative).parts
    for index in range(len(parts) + 1):
        node = root.joinpath(*parts[:index])
        info = node.lstat()
        if (stat.S_ISLNK(info.st_mode) or getattr(info, 'st_file_attributes', 0) & 0x400
                or not (stat.S_ISDIR(info.st_mode) or stat.S_ISREG(info.st_mode))
                or (stat.S_ISREG(info.st_mode) and info.st_nlink != 1)):
            raise RuntimeError('Installed observation path contains an alias or special file')
    return root.joinpath(*parts)


def _installed_read(root, relative):
    return _regular_read(_installed_path(root, relative))


def existing_listener_snapshot():
    with build_opener(ProxyHandler({})).open(Request('http://127.0.0.1:8765/api/health'), timeout=2) as response:
        raw = response.read(16385)
    if len(raw) > 16384:
        raise RuntimeError('Existing listener observation exceeded the bounded response size')
    health = json.loads(raw.decode('utf-8'))
    if not isinstance(health, dict):
        raise RuntimeError('Existing listener observation is not a JSON object')
    observed = {}
    if isinstance(health.get('ok'), bool):
        observed['ok'] = health['ok']
    version = health.get('version')
    if isinstance(version, str) and re.fullmatch(r'[0-9][A-Za-z0-9_.+-]{0,63}', version):
        observed['version'] = version
    if health.get('mode') in {'simulation', 'ollama', 'starnet', 'openai'}:
        observed['mode'] = health['mode']
    return observed


def installed_snapshot(installed, expected):
    result = {'configured': installed is not None, 'exists': False,
              'installed_source_version_verified': False,
              'installed_configuration_version_verified': False,
              'installed_source_and_config_version_verified': False,
              'file_observation_complete': False, 'file_observations': {},
              'source_hashes': {}, 'configuration_hashes': {}}
    if installed is None:
        return result
    result['path'] = str(installed)
    try:
        # Resolve the explicitly configured base once. Descendant aliases are
        # refused before reading, including a normal leaf under a linked config/.
        installed = Path(installed).resolve(strict=True)
        if not installed.is_dir():
            raise RuntimeError('Configured installed root is not a directory')
    except FileNotFoundError:
        return result  # Known absence is separate from unreadable existing bytes.
    except (OSError, RuntimeError) as exc:
        result['root_observation_error_kind'] = type(exc).__name__
        return result
    result['exists'] = True
    result['observation_root_sha256'] = digest(str(installed).encode('utf-8'))
    source_names = {name for name in expected if Path(name).suffix.lower() in {'.py', '.bat', '.ps1'}}
    config_names = {name for name in expected if name.startswith('config/')}
    for name in sorted(source_names | config_names):
        try:
            content_hash = digest(_installed_read(installed, name))
            observation = {'status': 'readable', 'sha256': content_hash}
        except FileNotFoundError:
            observation = {'status': 'missing'}
        except (OSError, RuntimeError) as exc:
            # Export only a bounded error kind, never a private exception body.
            observation = {'status': 'unreadable', 'error_kind': type(exc).__name__}
        result['file_observations'][name] = observation
    result['file_observation_complete'] = all(
        row['status'] != 'unreadable' for row in result['file_observations'].values())
    for group, names, hash_key, version_key in (
            ('source', source_names, 'source_hashes', 'installed_source_version_verified'),
            ('configuration', config_names, 'configuration_hashes', 'installed_configuration_version_verified')):
        missing, different, unreadable, matched = [], [], {}, 0
        for name in sorted(names):
            row = result['file_observations'][name]
            if row['status'] == 'missing':
                missing.append(name)
            elif row['status'] == 'unreadable':
                unreadable[name] = row['error_kind']
            else:
                result[hash_key][name] = row['sha256']
                if row['sha256'] == expected[name].get('sha256'):
                    matched += 1
                else:
                    different.append(name)
        result.update({f'matched_{group}_files': matched, f'missing_{group}_files': missing,
                       f'different_{group}_files': different, f'unreadable_{group}_files': unreadable})
        result[version_key] = bool(names) and not (missing or different or unreadable)
    result['installed_source_and_config_version_verified'] = (
        result['installed_source_version_verified'] and result['installed_configuration_version_verified'])
    state = installed / 'data/state.json'
    try:
        state_bytes = _installed_read(installed, 'data/state.json')
        reader = runpy.run_path(str(Path(__file__).with_name('agent_performance_report.py')))['read_report']
        result['agent_performance'] = reader(state)
        data = json.loads(state_bytes.decode('utf-8-sig'))
        counts = {}
        known = {'QUEUED', 'RUNNING', 'PAUSED', 'AWAITING_APPROVAL', 'AWAITING_ACTION_APPROVAL',
                 'ACTION_REVIEW', 'WAITING_HUMAN', 'COMPLETE', 'FAILED', 'CANCELLED'}
        for mission in data.get('missions', []):
            status = str(mission.get('status') or 'UNKNOWN')
            status = status if status in known else 'UNKNOWN'
            counts[status] = counts.get(status, 0) + 1
        result['mission_status_counts'] = counts
    except Exception as exc:
        result['state_read_error'] = type(exc).__name__
        result.setdefault('agent_performance', {
            'ok': False, 'error_kind': type(exc).__name__, 'live_model_quality_verified': False,
            'note': 'Installed state was unavailable, unsafe or invalid; it was not changed or reset.',
        })
    queue = installed / 'data/automation.sqlite3'
    if queue.is_file() and not queue.is_symlink():
        try:
            queue = _installed_path(installed, 'data/automation.sqlite3')
            # Immutable mode prevents SQLite from creating any installed sidecar.
            with sqlite3.connect(queue.resolve().as_uri() + '?mode=ro&immutable=1', uri=True, timeout=2) as db:
                counts = {}
                known = {'QUEUED', 'STARTING', 'RUNNING', 'PAUSED', 'WAITING_HUMAN',
                         'COMPLETE', 'FAILED', 'CANCELLED', 'REVIEW_REQUIRED'}
                for state, count in db.execute('SELECT state,COUNT(*) FROM jobs GROUP BY state'):
                    key = state if state in known else 'UNKNOWN'
                    counts[key] = counts.get(key, 0) + count
                result['queue_state_counts'] = counts
                result['enabled_schedule_count'] = db.execute('SELECT COUNT(*) FROM schedules WHERE enabled=1').fetchone()[0]
            result['queue_observation_consistency'] = 'immutable read may exclude uncheckpointed WAL updates'
        except Exception as exc:
            result['queue_read_error'] = type(exc).__name__
    if os.name == 'nt':
        try:
            result['existing_listener'] = existing_listener_snapshot()
        except Exception as exc:
            result['existing_listener_observation'] = type(exc).__name__
    return result


def installed_preservation(before, after):
    """True only for complete equal observations, False for known change.

    None means no installation was observed or observation is insufficient. Two
    identical permission/alias failures never establish preservation.
    """
    if not before.get('configured'):
        return None
    if before.get('root_observation_error_kind') or after.get('root_observation_error_kind'):
        return None
    if before.get('exists') != after.get('exists'):
        return False
    if not before.get('exists'):
        return None
    # Differing readable hashes already prove a change, even in legacy fixtures.
    for key in ('source_hashes', 'configuration_hashes'):
        left, right = before.get(key, {}), after.get(key, {})
        if any(left[name] != right[name] for name in left.keys() & right.keys()):
            return False
    if before.get('file_observation_complete') is not True or after.get('file_observation_complete') is not True:
        return None
    return (before.get('observation_root_sha256') == after.get('observation_root_sha256')
            and before.get('file_observations') == after.get('file_observations'))


def native_windows_checks(source, run):
    # Execute only verified literal notice scripts. Ordinary launchers are only
    # parsed as text and are never run against the installed application.
    sys.path.insert(0, str(source))
    from tests.test_retired_local_launchers import notice_commands
    for index, name in enumerate(RETIRED):
        notice_commands((source / name).read_text(encoding='utf-8-sig'))
        command = '"' + os.environ.get('COMSPEC', 'cmd.exe') + '" /d /s /c ""' + str(source / name) + '""'
        run('native-retired-cmd-' + str(index + 1), command, 10, 2)
    parse = "$errs=@(); Get-ChildItem -LiteralPath '" + str(source).replace("'", "''") + "' -Filter '*.ps1' | ForEach-Object { $t=$null; $e=$null; [void][System.Management.Automation.Language.Parser]::ParseFile($_.FullName,[ref]$t,[ref]$e); if($e){$errs += $e} }; if($errs.Count){$errs | Format-List; exit 1}; Write-Output 'PowerShell source syntax PASS'"
    run('native-powershell-syntax', ['powershell.exe', '-NoProfile', '-NonInteractive', '-Command', parse], 30)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source-root', type=Path, required=True)
    parser.add_argument('--source-commit', required=True)
    parser.add_argument('--work-dir', type=Path, required=True)
    parser.add_argument('--installed-root', type=Path, help='Optional read-only installed-source observation')
    parser.add_argument('--use-existing-python', action='store_true', help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    work = args.work_dir.resolve()
    try:
        checkout = args.source_root.resolve()
        if work == checkout or checkout in work.parents or work in checkout.parents:
            raise RuntimeError('Acceptance work and source checkout directories must be separate')
        if args.installed_root is not None and not args.installed_root.is_absolute():
            raise RuntimeError('--installed-root must be an explicit absolute path')
        if args.installed_root is not None and (work == args.installed_root.resolve() or args.installed_root.resolve() in work.parents):
            raise RuntimeError('Acceptance work directory must be outside the installed runtime')
        work.mkdir(parents=True, exist_ok=False, mode=0o700)
    except (OSError, RuntimeError) as exc:
        print('ULTRON TERMINAL TEST REFUSED: ' + str(exc))
        return 1  # Never overwrite an existing work directory to write a report.
    source, logs = work / 'source', work / 'logs'
    logs.mkdir()
    report = {'started_at_utc': datetime.now(timezone.utc).isoformat(), 'platform': sys.platform,
              'python': sys.version.split()[0], 'windows_native_execution': os.name == 'nt',
              'live_models_executed': False, 'installed_runtime_updated_or_restarted': False,
              'business_actions_executed': False, 'phases': [], 'work_dir': str(work),
              'source_commit_requested': args.source_commit, 'ok': False}
    summary_path = work / 'ULTRON_TEST_SUMMARY.json'
    before, inventory, owned_active = None, None, set()
    env = safe_environment(work)

    def run(name, command, timeout=300, expected_code=0):
        print('Running: ' + name, flush=True)
        with (logs / (name + '.log')).open('wb') as output:
            child = subprocess.Popen(command, cwd=source if source.is_dir() else work, env=env,
                                     stdout=output, stderr=subprocess.STDOUT,
                                     start_new_session=os.name != 'nt')
            owned_active.add(child.pid)
            try:
                code = child.wait(timeout=timeout)
            except BaseException:
                terminate_owned_process(child, output)
                raise
            finally:
                if child.poll() is not None:
                    owned_active.discard(child.pid)
        report['phases'].append({'phase': name, 'exit_code': code, 'expected_code': expected_code})
        if code != expected_code:
            raise RuntimeError(name + ' failed; see ' + str(logs / (name + '.log')))

    try:
        if sys.version_info < (3, 10):
            raise RuntimeError('Python 3.10 or newer is required')
        (work / 'temp').mkdir(mode=0o700)
        inventory = prepare_verified_source(args.source_root, args.source_commit, work, env=env)
        report.update(source_commit=inventory['source_commit'], source_tree=inventory['source_tree'],
                      verified_source_files=len(inventory['files']))
        before = installed_snapshot(args.installed_root, inventory['files'])
        report['installed_before'] = before
        if (before.get('root_observation_error_kind') or
                (before.get('exists') and before.get('file_observation_complete') is not True)):
            raise RuntimeError('Installed source/config could not be completely observed; no files were restored')
        temp_check = ('import runpy,sys; '\
                      'helper=runpy.run_path(sys.argv[1]); '\
                      'print(helper["verify_temporary_root"](sys.argv[2]))')
        run('verify-test-temporary-storage', [sys.executable, '-I', '-B', '-c', temp_check,
                                            str(source / 'tools/pc_acceptance.py'), str(work / 'temp')], 15)
        report['test_temporary_directory'] = str(work / 'temp')
        if args.use_existing_python:
            python = Path(sys.executable)
        else:
            run('create-isolated-python', [sys.executable, '-I', '-m', 'venv', str(work / 'venv')], 90)
            python = work / 'venv' / ('Scripts/python.exe' if os.name == 'nt' else 'bin/python')
            run('install-free-test-dependencies', [str(python), '-I', '-m', 'pip', '--isolated',
                '--disable-pip-version-check', '--cache-dir', str(work / 'pip-cache'), 'install',
                '--require-virtualenv', '--index-url', 'https://pypi.org/simple',
                '-r', str(source / 'tools/requirements-pc-acceptance.txt')], 600)
        bootstrap = '''import runpy,sys
from pathlib import Path
root=Path(sys.argv.pop(1));sys.path.insert(0,str(root))
from tools.cloud_runtime_smoke import _CHILD
exec(_CHILD.split("runtime = Path",1)[0])
target=sys.argv.pop(1)
if target=="unittest":
    sys.argv=["unittest"]+sys.argv[1:];runpy.run_module("unittest",run_name="__main__")
else:
    sys.argv=[str(root/target)]+sys.argv[1:];runpy.run_path(str(root/target),run_name="__main__")
'''
        def guarded(target, *arguments):
            return [str(python), '-I', '-c', bootstrap, str(source), target, *arguments]
        run('prepare-buyer-fixture', guarded('digital_product_launch/build_buyer_download.py'))
        run('validate-buyer-fixture', guarded('digital_product_launch/validate_upload.py', 'digital_product_launch/BUYER_DOWNLOAD.zip'))
        run('full-regression-suite', guarded('unittest', 'discover', '-s', 'tests', '-v'), 600)
        run('five-role-simulation-http', guarded('tools/cloud_runtime_smoke.py', '--timeout', '60'), 90)
        smoke = json.loads((logs / 'five-role-simulation-http.log').read_text().strip().splitlines()[-1])
        report['simulation_smoke'] = smoke
        if not (smoke.get('ok') and smoke.get('runtime_reaped') and smoke.get('temporary_state_removed')):
            raise RuntimeError('Disposable runtime cleanup was not verified')
        if os.name == 'nt':
            native_windows_checks(source, run)
        report['ok'] = True
    except BaseException as exc:
        report.update(ok=False, error=str(exc) or type(exc).__name__)
    finally:
        suite_log = logs / 'full-regression-suite.log'
        if suite_log.is_file():
            text = suite_log.read_text(encoding='utf-8', errors='replace')
            counts = re.search(r'Ran (\d+) tests in ([\d.]+)s', text)
            status = re.search(r'^(?:OK|FAILED)[^\r\n]*$', text, re.M)
            if counts:
                report['regression_result'] = {'tests_run': int(counts[1]), 'seconds': float(counts[2]),
                                              'status': status[0] if status else 'summary missing'}
        if before is not None:
            try:
                after = installed_snapshot(args.installed_root, inventory['files'])
                report['installed_after'] = after
                preserved = installed_preservation(before, after)
                report['installed_source_and_config_preserved'] = preserved
                if preserved is False:
                    report.update(ok=False, error='Installed source/config changed during acceptance; no files were restored')
                elif (before.get('root_observation_error_kind') or after.get('root_observation_error_kind')
                      or (before.get('exists') and preserved is None)):
                    report.update(ok=False, error='Installed source/config preservation could not be verified; no files were restored')
            except Exception as exc:
                report.update(ok=False, error='Installed preservation could not be verified: ' + type(exc).__name__)
        report['owned_test_processes_remaining'] = sorted(owned_active)
        if owned_active:
            report.update(ok=False, error='Owned test processes were not all reaped')
        report['finished_at_utc'] = datetime.now(timezone.utc).isoformat()
        summary_path.write_text(json.dumps(report, indent=2), encoding='utf-8')
    print('\nULTRON TERMINAL TEST ' + ('PASS' if report.get('ok') else 'FAILED'))
    print('Source: ' + str(report.get('source_commit') or args.source_commit))
    print('Native Windows: ' + str(report['windows_native_execution']))
    if report.get('regression_result'):
        print('Tests: ' + str(report['regression_result']['tests_run']) + ' - ' + report['regression_result']['status'])
    print('Installed copy updated/restarted: False')
    if before is not None:
        print('Installed source matches tested revision: ' + str(before.get('installed_source_version_verified', False)))
        print('Installed configuration matches tested defaults: ' + str(before.get('installed_configuration_version_verified', False)))
        print('Installed source/config preservation verified: ' + str(report.get('installed_source_and_config_preserved')))
    print('Summary: ' + str(summary_path))
    print('Logs: ' + str(logs))
    if report.get('error'):
        print('Reason: ' + report['error'])
    return 0 if report.get('ok') else 1


if __name__ == '__main__':
    raise SystemExit(main())
