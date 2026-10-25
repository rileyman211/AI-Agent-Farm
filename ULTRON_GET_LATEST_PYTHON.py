from __future__ import annotations

import argparse
import hashlib
import math
import re
import stat
import uuid
from contextlib import closing, contextmanager
from engine.runtime_lock import RuntimeSingletonLock
import json
import os
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import urllib.request
import zipfile
from datetime import datetime
from pathlib import Path

REPO = "rileyman211/AI-Agent-Farm"
REMOTE_URL = f"https://github.com/{REPO}.git"
BRANCH_API = f"https://api.github.com/repos/{REPO}/branches/main"
USER_AGENT = "ULTRON-Python-Updater/1.1"

EXCLUDED_DIRS = {
    ".git", "config", "active_cash", "research", "publication_drafts", "data", "runs", "outbox", "inbox", "_update_backups",
    "node_modules", ".venv", "venv", "__pycache__", "dist", "build",
}
EXCLUDED_NAMES = {".env", ".ultron_install.json"}
EXCLUDED_SUFFIXES = {".sqlite3", ".db", ".log"}
PROTOCOL_SOURCES = {"ULTRON_GET_LATEST_PYTHON.py", "ULTRON_GET_LATEST_WINDOWS.bat", "engine/runtime_lock.py", "engine/__init__.py"}

def request_bytes(url: str, attempts: int = 5, token: str | None = None) -> bytes:
    last = None
    for attempt in range(1, attempts + 1):
        try:
            headers = {
                "User-Agent": USER_AGENT,
                "Cache-Control": "no-cache",
                "Pragma": "no-cache",
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2022-11-28",
            }
            if token:
                headers["Authorization"] = f"Bearer {token}"
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=60) as resp:
                data = resp.read()
            if not data:
                raise RuntimeError("empty download")
            return data
        except Exception as exc:
            last = exc
            if attempt < attempts:
                time.sleep(min(attempt * 2, 8))
    raise RuntimeError(f"download failed after {attempts} attempts: {url}: {last}")

def request_json(url: str, token: str | None = None):
    return json.loads(request_bytes(url, token=token).decode("utf-8"))

def _git_env():
    env = os.environ.copy()
    env["GIT_TERMINAL_PROMPT"] = "0"
    env["GCM_INTERACTIVE"] = "Never"
    return env

def _quiet_command(cmd, *, cwd: Path | None = None, timeout: int = 120) -> str:
    proc = subprocess.run(
        [str(x) for x in cmd],
        cwd=str(cwd) if cwd else None,
        env=_git_env(),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"command failed with exit code {proc.returncode}: {Path(str(cmd[0])).name}")
    return (proc.stdout or "").strip()

def discover_github_token() -> str | None:
    for name in ("GH_TOKEN", "GITHUB_TOKEN"):
        value = str(os.environ.get(name) or "").strip()
        if value:
            return value
    gh = shutil.which("gh")
    if gh:
        try:
            value = _quiet_command([gh, "auth", "token"], timeout=20).strip()
            if value:
                return value
        except Exception:
            pass
    return None

def create_private_repo_archive(root: Path, work: Path, zip_path: Path) -> tuple[str, str]:
    git = shutil.which("git")
    git_errors = []
    if git and (root / ".git").exists():
        try:
            _quiet_command([git, "-C", str(root), "fetch", "--quiet", "origin", "main"], timeout=180)
            head = _quiet_command([git, "-C", str(root), "rev-parse", "FETCH_HEAD"], timeout=30)
            if len(head) < 7:
                raise RuntimeError("git fetch returned no valid head")
            subprocess.run(
                [git, "-C", str(root), "archive", "--format=zip", f"--prefix=AI-Agent-Farm-{head}/", f"--output={zip_path}", head],
                env=_git_env(),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=120,
                check=True,
            )
            if not zip_path.is_file() or zip_path.stat().st_size <= 0:
                raise RuntimeError("git archive was empty")
            return head, "authenticated local git origin"
        except Exception as exc:
            git_errors.append(f"local git origin: {exc}")

    if git:
        clone = work / "private-clone"
        try:
            subprocess.run(
                [git, "clone", "--quiet", "--depth", "1", "--single-branch", "--branch", "main", REMOTE_URL, str(clone)],
                env=_git_env(),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=240,
                check=True,
            )
            head = _quiet_command([git, "-C", str(clone), "rev-parse", "HEAD"], timeout=30)
            subprocess.run(
                [git, "-C", str(clone), "archive", "--format=zip", f"--prefix=AI-Agent-Farm-{head}/", f"--output={zip_path}", head],
                env=_git_env(),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=120,
                check=True,
            )
            if not zip_path.is_file() or zip_path.stat().st_size <= 0:
                raise RuntimeError("git clone archive was empty")
            return head, "authenticated Git credential clone"
        except Exception as exc:
            git_errors.append(f"Git credential clone: {exc}")

    token = discover_github_token()
    try:
        branch = request_json(BRANCH_API, token=token)
        head = str(((branch or {}).get("commit") or {}).get("sha") or "").strip()
        if len(head) < 7:
            raise RuntimeError("GitHub branch response contained no valid head SHA")
        archive = request_bytes(
            f"https://api.github.com/repos/{REPO}/zipball/{head}",
            token=token,
        )
        zip_path.write_bytes(archive)
        if zip_path.stat().st_size <= 0:
            raise RuntimeError("GitHub archive was empty")
        auth_label = "authenticated GitHub API" if token else "GitHub API"
        return head, auth_label
    except Exception as exc:
        detail = " | ".join(git_errors + [f"GitHub API: {exc}"])
        raise RuntimeError(
            "could not read private GitHub main. "
            "ULTRON needs the existing Git/GitHub login on this PC; no files were changed. "
            + detail
        ) from exc

def safe_root(candidate: str | None) -> Path | None:
    if not candidate:
        return None
    raw = os.path.expandvars(str(candidate)).replace("\r", "").replace("\n", "").strip().strip('"')
    if not raw:
        return None
    lowered = raw.lower().replace("/", "\\")
    blocked = (
        "updater_hotfix", "\\_update_backups\\", "\\_safe_batch_requeue_backup_",
        "\\$recycle.bin\\", "\\system volume information\\", "\\recovery\\",
        "\\windows.old\\", "\\$windows.~bt\\", "\\$windows.~ws\\", "migration_backups",
    )
    if any(x in lowered for x in blocked):
        return None
    p = Path(raw)
    try:
        p = p.resolve()
    except Exception:
        return None
    if not (p / "runtime.py").is_file() or not (p / "data").is_dir():
        return None
    return p

def resolve_root(requested: str | None) -> Path:
    candidates = [
        os.environ.get("ULTRON_INSTALL_ROOT"),
        requested,
        r"F:\Documents\Ultron\ULTRON_CURRENT\src",
        r"F:\Documents\Ultron\Ultron v v0.4\src",
    ]
    home = Path.home()
    candidates += [
        str(home / "Documents" / "Ultron" / "ULTRON_CURRENT" / "src"),
        str(home / "Documents" / "Ultron" / "Ultron v v0.4" / "src"),
    ]
    for item in candidates:
        p = safe_root(item)
        if p:
            return p
    raise RuntimeError("Could not resolve a safe ULTRON install root. No files were changed.")

def excluded_relative(rel: Path) -> bool:
    if rel.as_posix() in PROTOCOL_SOURCES:
        return True
    parts = rel.parts
    if any(part in EXCLUDED_DIRS for part in parts):
        return True
    if rel.name in EXCLUDED_NAMES:
        return True
    if rel.suffix.lower() in EXCLUDED_SUFFIXES:
        return True
    return False

def run(cmd, cwd: Path, *, check=True):
    print("      RUN:", " ".join(str(x) for x in cmd))
    return subprocess.run(cmd, cwd=str(cwd), check=check)

def _port_open(host: str = "127.0.0.1", port: int = 8765, timeout: float = 0.25) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False

def verify_frontend(root: Path):
    app = root / "frontend" / "app.js"
    if not app.is_file():
        raise RuntimeError("frontend/app.js is missing after update")
    text = app.read_text(encoding="utf-8")
    expected = "excluding Price Marketing prospecting/services and excluding Etsy"
    stale = "Use the assets I already have: Price Marketing, my Wix site/blog"
    if expected not in text:
        raise RuntimeError("updated frontend does not contain the required non-Price/non-Etsy Commander default")
    if stale in text:
        raise RuntimeError("stale Price Marketing Commander default is still present after update")
    print("      Commander default prompt verified: NON-PRICE / NON-ETSY.")

def validate(root: Path):
    run(
        [
            sys.executable, "-m", "py_compile",
            "engine/commander.py",
            "engine/runner.py",
            "engine/state.py",
            "engine/hosttools.py",
            "engine/queueing.py",
            "runtime.py",
            "ULTRON_VACATION_MODE_WINDOWS.py",
            "ULTRON_CHAT_CONTROL_WINDOWS.py",
            "ULTRON_GET_LATEST_PYTHON.py",
        ],
        root,
    )
    run(
        [
            sys.executable, "-m", "unittest",
            "tests.test_commander_batch",
            "tests.test_vacation_mode",
            "tests.test_runner_web_research_fallback",
            "tests.test_windows_get_latest_bootstrap",
            "-v",
        ],
        root,
    )
    verify_frontend(root)
    node = shutil.which("node")
    if node:
        run([node, "--check", "frontend/app.js"], root)

# Offline maintenance helpers. No provider, recovery-job, stop or launch action.
_ACTIVE_MAINTENANCE = set()
SOURCE_MANIFEST = 'application_source_manifest.json'
AGENT_CONTRACT = 'config/agents.json'


def _digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _invalidate_python_bytecode(root, paths):
    # Timestamp/size-based .pyc files can still load incoming code after a
    # byte-identical source rollback. Remove only caches of managed Python files.
    for rel in paths:
        source = _target(root, rel)
        if source.suffix != '.py':
            continue
        caches = [source.with_suffix('.pyc'), source.with_suffix('.pyo')]
        cache_dir = source.parent / '__pycache__'
        _target(root, cache_dir.relative_to(root).as_posix())
        if cache_dir.exists():
            caches.extend(path for path in cache_dir.iterdir()
                          if path.name.startswith(source.stem + '.') and path.suffix in {'.pyc', '.pyo'})
        for cache in caches:
            _target(root, cache.relative_to(root).as_posix()).unlink(missing_ok=True)


def _read_object(path):
    try:
        value = json.loads(Path(path).read_text(encoding='utf-8'))
        if not isinstance(value, dict):
            raise ValueError('expected object')
        return value
    except (OSError, ValueError) as exc:
        raise RuntimeError('unreadable maintenance metadata: ' + Path(path).name) from exc


def _relative(value):
    rel = Path(value)
    if not value or rel == Path('.') or '\\' in value or ':' in value or rel.is_absolute() or '..' in rel.parts or any(ord(c) < 32 for c in value):
        raise RuntimeError('unsafe update path')
    return rel


def _target(root, relative):
    rel = _relative(relative)
    path = Path(root)
    for part in rel.parts:
        path = path / part
        try:
            info = path.lstat()
        except FileNotFoundError:
            continue
        if stat.S_ISLNK(info.st_mode) or getattr(info, 'st_file_attributes', 0) & 0x400:
            raise RuntimeError('symlink or reparse point in update path: ' + relative)
    return path


def _atomic_json(path, value):
    path = Path(path)
    tmp = path.with_name(path.name + '.tmp')
    if path.is_symlink() or tmp.is_symlink():
        raise RuntimeError('symlink in maintenance metadata')
    path.parent.mkdir(parents=True, exist_ok=True)
    with tmp.open('w', encoding='utf-8') as stream:
        json.dump(value, stream, indent=2)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(tmp, path)


def _activity_file(root, relative, *, max_bytes=None):
    """Distinguish known absence from unsafe or unreadable native activity."""
    path = _target(root, relative)
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
            or getattr(info, 'st_file_attributes', 0) & 0x400):
        raise RuntimeError('unsafe maintenance activity file: ' + relative)
    if max_bytes is not None and info.st_size > max_bytes:
        raise RuntimeError('runtime state exceeds bounded maintenance observation')
    return path


def _activity_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('duplicate key in runtime state')
        result[key] = value
    return result


def _invalid_activity_number(value):
    raise ValueError('nonfinite runtime state')


def _activity_float(value):
    parsed = float(value)
    if not math.isfinite(parsed):
        raise ValueError('nonfinite runtime state')
    return parsed


def _assert_idle_state(root):
    ports = {8765, int(os.environ.get('ULTRON_PORT', '8765'))}
    if any(_port_open(port=port) for port in ports):
        raise RuntimeError('update requires a stopped runtime; listener is present')
    limit = 16 * 1024 * 1024
    state = _activity_file(root, 'data/state.json', max_bytes=limit)
    if state is not None:
        with state.open('rb') as stream:
            raw = stream.read(limit + 1)
        if len(raw) > limit:
            raise RuntimeError('runtime state grew beyond bounded maintenance observation')
        data = json.loads(raw.decode('utf-8-sig'), object_pairs_hook=_activity_pairs,
                          parse_constant=_invalid_activity_number, parse_float=_activity_float)
        if not isinstance(data, dict) or not isinstance(data.get('missions'), list):
            raise RuntimeError('invalid runtime state; maintenance cannot establish idle')
        known_missions = {'QUEUED', 'RUNNING', 'PAUSED', 'AWAITING_APPROVAL',
                          'AWAITING_ACTION_APPROVAL', 'ACTION_REVIEW', 'COMPLETE', 'FAILED', 'CANCELLED'}
        known_steps = {'PENDING', 'QUEUED', 'RUNNING', 'COMPLETE', 'FAILED',
                       'CANCELLED', 'SKIPPED', 'INTERRUPTED'}
        for mission in data['missions']:
            if not isinstance(mission, dict) or mission.get('status') not in known_missions:
                raise RuntimeError('invalid mission state')
            steps = mission.get('steps', [])
            if not isinstance(steps, list) or any(
                    not isinstance(step, dict) or step.get('status') not in known_steps for step in steps):
                raise RuntimeError('invalid mission step state')
            if (mission.get('status') == 'RUNNING' or mission.get('step_in_progress') or mission.get('active_agent')
                    or any(step.get('status') == 'RUNNING' for step in steps)):
                raise RuntimeError('active mission blocks maintenance')
    db = _activity_file(root, 'data/automation.sqlite3')
    sidecars = [_activity_file(root, 'data/automation.sqlite3' + suffix) for suffix in ('-wal', '-shm')]
    if db is None and any(path is not None for path in sidecars):
        raise RuntimeError('automation sidecar without its database blocks maintenance')
    if db is not None:
        with closing(sqlite3.connect(db.as_uri() + '?mode=ro', uri=True, timeout=1)) as con:
            deadline = time.monotonic() + 3
            con.set_progress_handler(lambda: int(time.monotonic() > deadline), 1000)
            con.execute('BEGIN')
            if not con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='jobs'").fetchone():
                raise RuntimeError('unrecognized automation database; maintenance cannot establish idle')
            known_jobs = ('QUEUED', 'STARTING', 'RUNNING', 'WAITING_HUMAN', 'PAUSED',
                          'COMPLETE', 'FAILED', 'CANCELLED', 'SKIPPED')
            if con.execute('SELECT 1 FROM jobs WHERE state IS NULL OR state NOT IN ('
                           + ','.join('?' for _ in known_jobs) + ') LIMIT 1', known_jobs).fetchone():
                raise RuntimeError('unknown automation state blocks maintenance')
            if con.execute("SELECT 1 FROM jobs WHERE state IN ('STARTING','RUNNING') LIMIT 1").fetchone():
                raise RuntimeError('active automation job blocks maintenance')


def _assert_idle(root):
    try:
        _assert_idle_state(root)
    except (OSError, ValueError, TypeError, sqlite3.Error) as exc:
        raise RuntimeError('maintenance cannot establish idle from local state: ' + type(exc).__name__) from exc


@contextmanager
def maintenance(root):
    root = Path(root).resolve()
    _target(root, 'data/runtime.singleton.lock')
    lock = RuntimeSingletonLock(root / 'data/runtime.singleton.lock', allow_update_marker=True)
    try:
        _assert_idle(root)
        _ACTIVE_MAINTENANCE.add(root)
        yield
    finally:
        _ACTIVE_MAINTENANCE.discard(root)
        lock.release()


def _require_maintenance(root):
    if Path(root).resolve() not in _ACTIVE_MAINTENANCE:
        raise RuntimeError('application mutation requires the maintenance lock')


def _application_files(source):
    result = []
    for path in sorted(Path(source).rglob('*')):
        if path.is_symlink():
            raise RuntimeError('update source contains a symlink')
        if path.is_file():
            rel = path.relative_to(source)
            if not excluded_relative(rel):
                result.append(rel.as_posix())
    return result


def _verify_application_baseline(root, files):
    manifest = _target(root, 'data/' + SOURCE_MANIFEST)
    if manifest.exists():
        data = _read_object(manifest)
        known = data.get('files')
        if not isinstance(known, dict):
            raise RuntimeError('invalid application source manifest')
        known = {rel: sha for rel, sha in known.items() if not excluded_relative(_relative(rel))}
        for rel in set(files) | set(known):
            current = _target(root, rel)
            if (rel in known and not current.exists()) or current.exists() and (not current.is_file() or known.get(rel) != _digest(current)):
                raise RuntimeError('local application differs from verified baseline: ' + rel)
        return known
    if (root / '.git').exists():
        baseline_head = _quiet_command(['git', '-C', str(root), 'rev-parse', 'HEAD'])
        changed = _quiet_command(['git', '-C', str(root), 'diff', '--name-only', '-z', 'HEAD']).split('\0')
        untracked = _quiet_command(['git', '-C', str(root), 'ls-files', '--others', '--exclude-standard', '-z']).split('\0')
        tracked = _quiet_command(['git', '-C', str(root), 'ls-files', '-z']).split('\0')
        managed = {rel for rel in tracked if rel and not excluded_relative(_relative(rel))}
        conflicts = (set(files) | managed) & (set(changed) | set(untracked))
        if conflicts:
            raise RuntimeError('local application work blocks update: ' + sorted(conflicts)[0])
        known = {rel: _digest(_target(root, rel)) for rel in managed}
        # Hash capture must not promote an edit made after the clean-tree check
        # into the verified baseline. A later edit is fenced by apply_update.
        changed = _quiet_command(['git', '-C', str(root), 'diff', '--name-only', '-z', 'HEAD']).split('\0')
        untracked = _quiet_command(['git', '-C', str(root), 'ls-files', '--others', '--exclude-standard', '-z']).split('\0')
        conflicts = (set(files) | managed) & (set(changed) | set(untracked))
        if conflicts or _quiet_command(['git', '-C', str(root), 'rev-parse', 'HEAD']) != baseline_head:
            raise RuntimeError('local application work changed during baseline capture')
        return known
    if any(_target(root, rel).exists() for rel in files):
        raise RuntimeError('installed application has no verified source baseline; offline migration is required')
    return {}


def _assert_revision_order(root, revision):
    manifest = _target(root, 'data/' + SOURCE_MANIFEST)
    base = _read_object(manifest).get('revision') if manifest.exists() else None
    if base == revision:
        return
    if not (root / '.git').exists():
        raise RuntimeError('revision ancestry cannot be verified without a local Git history; offline migration is required')
    base = base or _quiet_command(['git', '-C', str(root), 'rev-parse', 'HEAD'])
    _quiet_command(['git', '-C', str(root), 'merge-base', '--is-ancestor', base, revision])


def _managed_workflow(path):
    return bool(re.fullmatch(r'config/workflows/[A-Za-z0-9_][A-Za-z0-9_.-]*\.json', str(path)))


def _workflow_hash(path):
    info = path.lstat()
    if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > 262144
            or getattr(info, 'st_file_attributes', 0) & 0x400):
        raise RuntimeError('workflow is not a bounded unique regular file')
    with path.open('rb') as stream:
        data = stream.read(262145)
    if len(data) != info.st_size or len(data) > 262144:
        raise RuntimeError('workflow changed during its bounded read')
    return hashlib.sha256(data).hexdigest()


def _git_workflows(root, revision):
    """Read defaults from exact local Git objects, never a caller's hash claims."""
    from engine.workflows import WorkflowRegistry

    if not re.fullmatch(r'[a-fA-F0-9]{40}', str(revision)):
        raise RuntimeError('workflow reconciliation requires an exact Git revision')
    listing = _quiet_command(['git', '-C', str(root), '--no-replace-objects',
                              'ls-tree', '-rz', '--full-tree', revision, '--', 'config/workflows'])
    rows = [row for row in listing.split('\0') if row]
    if not rows or len(rows) > 256:
        raise RuntimeError('workflow Git inventory is empty or exceeds its bound')
    result, total = {}, 0
    for row in rows:
        header, rel = row.split('\t', 1)
        mode, kind, blob = header.split()
        if mode not in {'100644', '100755'} or kind != 'blob' or not _managed_workflow(rel):
            raise RuntimeError('workflow Git inventory contains an unsupported path')
        size = int(_quiet_command(['git', '-C', str(root), '--no-replace-objects', 'cat-file', '-s', blob]))
        total += size
        if size <= 0 or size > 262144 or total > 4194304:
            raise RuntimeError('workflow Git content exceeds its bound')
        read = subprocess.run(['git', '-C', str(root), '--no-replace-objects', 'cat-file', 'blob', blob],
                              env=_git_env(), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, timeout=15, check=False)
        if read.returncode or len(read.stdout) != size:
            raise RuntimeError('workflow Git content could not be verified')
        try:
            value = json.loads(read.stdout.decode('utf-8'))
            WorkflowRegistry._validate(value, rel)
            if value['id'] != Path(rel).stem:
                raise ValueError('workflow ID differs from its filename')
        except (ValueError, UnicodeError, TypeError) as exc:
            raise RuntimeError('workflow Git definition is invalid: ' + rel) from exc
        result[rel] = hashlib.sha256(read.stdout).hexdigest()
    return result


def _workflow_reconciliation(source, root, revision, previous_manifest):
    _require_maintenance(root)
    if not (root / '.git').exists():
        raise RuntimeError('workflow reconciliation requires accessible local Git baseline history')
    if 'workflow_files' in previous_manifest or 'workflow_revision' in previous_manifest:
        base = previous_manifest.get('workflow_revision')
        known = _git_workflows(root, base)
        if previous_manifest.get('workflow_files') != known:
            raise RuntimeError('workflow source manifest differs from verified Git defaults')
    else:
        # Application-only updates deliberately leave configuration untouched.
        # Their newer application revision cannot certify the old config baseline.
        base = _quiet_command(['git', '-C', str(root), 'rev-parse', 'HEAD'])
        known = _git_workflows(root, base)
    _quiet_command(['git', '-C', str(root), '--no-replace-objects',
                    'merge-base', '--is-ancestor', base, revision])
    incoming = _git_workflows(root, revision)
    directory = _target(source, 'config/workflows')
    actual = {path.relative_to(source).as_posix() for path in directory.iterdir()}
    if actual != set(incoming):
        raise RuntimeError('incoming workflow inventory differs from exact Git revision')
    for rel, sha in incoming.items():
        if _workflow_hash(_target(source, rel)) != sha:
            raise RuntimeError('incoming workflow differs from exact Git revision: ' + rel)
    if set(known) - set(incoming):
        raise RuntimeError('upstream workflow removal requires separate pack/reference reconciliation')
    changes = {}
    for rel, new in incoming.items():
        dest = _target(root, rel)
        current = _workflow_hash(dest) if dest.exists() else None
        old = known.get(rel)
        if old == new:
            continue  # Preserve an upstream-unchanged local override or deletion.
        if current != old:
            raise RuntimeError('local workflow conflict blocks reconciliation: ' + rel)
        changes[rel] = {'old_sha256': old, 'new_sha256': new}
    return changes, {'workflow_revision': revision, 'workflow_files': incoming}


def _git_agent_contract(root, revision, *, incoming=False):
    """Bind the one role-permission file to an exact local Git object."""
    if not re.fullmatch(r'[a-fA-F0-9]{40}', str(revision)):
        raise RuntimeError('agent reconciliation requires an exact Git revision')
    listing = _quiet_command(['git', '-C', str(root), '--no-replace-objects',
                              'ls-tree', '-rz', '--full-tree', revision, '--', AGENT_CONTRACT])
    rows = [row for row in listing.split('\0') if row]
    if len(rows) != 1:
        raise RuntimeError('agent Git contract is missing or ambiguous')
    header, path = rows[0].split('\t', 1)
    mode, kind, blob = header.split()
    if path != AGENT_CONTRACT or mode not in {'100644', '100755'} or kind != 'blob':
        raise RuntimeError('agent Git contract is not a regular source file')
    size = int(_quiet_command(['git', '-C', str(root), '--no-replace-objects', 'cat-file', '-s', blob]))
    if not 0 < size <= 262144:
        raise RuntimeError('agent Git contract exceeds its bound')
    read = subprocess.run(['git', '-C', str(root), '--no-replace-objects', 'cat-file', 'blob', blob],
                          env=_git_env(), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, timeout=15, check=False)
    raw = read.stdout
    if read.returncode or len(raw) != size or hashlib.sha1(b'blob ' + str(size).encode() + b'\0' + raw).hexdigest() != blob:
        raise RuntimeError('agent Git contract bytes could not be verified')
    try:
        value = json.loads(raw.decode('utf-8'), object_pairs_hook=_activity_pairs,
                           parse_constant=_invalid_activity_number, parse_float=_activity_float)
        if not isinstance(value, dict) or set(value) != {'agents'} or not isinstance(value['agents'], list):
            raise ValueError('invalid agent document')
        writers = {'oracle': 'intelligence', 'vector': 'plans', 'forge': 'output', 'watchdog': 'qa', 'shipper': 'shipping'}
        ids = []
        for agent in value['agents']:
            if not isinstance(agent, dict) or set(agent) != {'id', 'name', 'role', 'capabilities', 'read_paths', 'write_paths', 'deny'}:
                raise ValueError('invalid role record')
            if any(not isinstance(agent[key], str) or not agent[key] for key in ('id', 'name', 'role')):
                raise ValueError('invalid role identity')
            ids.append(agent['id'])
            for key in ('capabilities', 'read_paths', 'write_paths', 'deny'):
                items = agent[key]
                if not isinstance(items, list) or not items or any(not isinstance(x, str) or not x for x in items) or len(set(items)) != len(items):
                    raise ValueError('invalid role permissions')
            for path in agent['read_paths'] + agent['write_paths']:
                _relative(path)
            if incoming:
                if agent['write_paths'] != [writers.get(agent['id'])]:
                    raise ValueError('role write boundary changed')
                if not set(agent['read_paths']) <= {'input', 'intelligence', 'plans', 'output', 'qa', 'shipping'}:
                    raise ValueError('role read boundary changed')
                if not {'write_outbox', 'publish', 'shell', 'external_mutation'} <= set(agent['deny']):
                    raise ValueError('host approval boundary changed')
                if agent['id'] == 'shipper' and 'network' not in agent['deny']:
                    raise ValueError('shipping network boundary changed')
        if len(ids) != len(set(ids)) or set(ids) != set(writers):
            raise ValueError('canonical mission roles are missing or duplicated')
    except (ValueError, TypeError, UnicodeError, RuntimeError) as exc:
        raise RuntimeError('agent Git contract is invalid') from exc
    return {AGENT_CONTRACT: hashlib.sha256(raw).hexdigest()}


def _agent_reconciliation(source, root, revision, previous_manifest):
    _require_maintenance(root)
    if not (root / '.git').exists():
        raise RuntimeError('agent reconciliation requires accessible local Git baseline history')
    if 'agent_files' in previous_manifest or 'agent_revision' in previous_manifest:
        base = previous_manifest.get('agent_revision')
        known = _git_agent_contract(root, base)
        if previous_manifest.get('agent_files') != known:
            raise RuntimeError('agent source manifest differs from verified Git defaults')
    else:
        base = _quiet_command(['git', '-C', str(root), 'rev-parse', 'HEAD'])
        known = _git_agent_contract(root, base)
    _quiet_command(['git', '-C', str(root), '--no-replace-objects', 'merge-base', '--is-ancestor', base, revision])
    incoming = _git_agent_contract(root, revision, incoming=True)
    try:
        staged_hash = _workflow_hash(_target(source, AGENT_CONTRACT))
    except OSError as exc:
        raise RuntimeError('incoming agent contract is unavailable') from exc
    if staged_hash != incoming[AGENT_CONTRACT]:
        raise RuntimeError('incoming agent contract differs from exact Git revision')
    destination = _target(root, AGENT_CONTRACT)
    current = _workflow_hash(destination) if destination.exists() else None
    old, new = known[AGENT_CONTRACT], incoming[AGENT_CONTRACT]
    changes = {}
    if old != new:
        if current != old:
            raise RuntimeError('local agent conflict blocks reconciliation')
        changes[AGENT_CONTRACT] = {'old_sha256': old, 'new_sha256': new}
    return changes, {'agent_revision': revision, 'agent_files': incoming}


def _workflow_recovery_bundle(backup):
    """Keep the compatible interpreter after a temporary source checkout is gone."""
    lock_source = Path(sys.modules[RuntimeSingletonLock.__module__].__file__)
    contents = {'ULTRON_GET_LATEST_PYTHON.py': Path(__file__).read_bytes(),
                'engine/runtime_lock.py': lock_source.read_bytes(), 'engine/__init__.py': b''}
    hashes = {}
    for rel, data in contents.items():
        if len(data) > 262144:
            raise RuntimeError('workflow recovery interpreter exceeds its bound')
        path = _target(backup, 'workflow_recovery/' + rel)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open('xb') as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        hashes[rel] = hashlib.sha256(data).hexdigest()
    return hashes


def recover_interrupted_update(root):
    root = Path(root).resolve()
    _require_maintenance(root)
    marker = _target(root, 'data/update_transaction.json')
    if not marker.exists():
        return False
    journal = _read_object(marker)
    backup_rel = journal.get('backup')
    if not isinstance(backup_rel, str) or not backup_rel.startswith('_update_backups/'):
        raise RuntimeError('invalid update recovery journal')
    backup = _target(root, backup_rel)
    entries = journal.get('files')
    if not isinstance(entries, list):
        raise RuntimeError('invalid update recovery file list')
    workflow_paths = journal.get('workflow_paths', [])
    agent_paths = journal.get('agent_paths', [])
    if (not isinstance(workflow_paths, list) or any(not _managed_workflow(x) for x in workflow_paths)
            or len(workflow_paths) != len(set(workflow_paths))
            or workflow_paths and journal.get('version') not in {2, 3}
            or not isinstance(agent_paths, list) or agent_paths not in ([], [AGENT_CONTRACT])
            or agent_paths and journal.get('version') != 3
            or set(workflow_paths + agent_paths) != {e.get('path') for e in entries
                                      if str(e.get('path', '')).startswith('config/')}):
        raise RuntimeError('invalid explicit workflow recovery scope')
    if workflow_paths or agent_paths:
        hashes = journal.get('workflow_recovery_hashes')
        if not isinstance(hashes, dict) or set(hashes) != {
                'ULTRON_GET_LATEST_PYTHON.py', 'engine/runtime_lock.py', 'engine/__init__.py'}:
            raise RuntimeError('workflow recovery interpreter metadata is invalid')
        for rel, sha in hashes.items():
            if _workflow_hash(_target(backup, 'workflow_recovery/' + rel)) != sha:
                raise RuntimeError('workflow recovery interpreter changed; retain startup fence')
    # Validate every recovery input and current file before changing anything.
    for entry in entries:
        rel = entry['path']
        if excluded_relative(_relative(rel)) and rel not in workflow_paths + agent_paths:
            raise RuntimeError('recovery journal targets preserved local state')
        dest = _target(root, rel)
        old = entry['old_sha256']
        if old is not None and _digest(_target(backup, 'old/' + rel)) != old:
            raise RuntimeError('rollback backup verification failed: ' + rel)
        if not dest.exists() and old is not None and entry['new_sha256'] is not None:
            raise RuntimeError('application deleted after interrupted update: ' + rel)
        if dest.exists() and (not dest.is_file() or _digest(dest) not in {old, entry['new_sha256']}):
            raise RuntimeError('application changed after interrupted update: ' + rel)
    manifest = _target(root, 'data/' + SOURCE_MANIFEST)
    previous = journal.get('previous_manifest_sha256')
    if previous is not None and _digest(_target(backup, 'previous_manifest.json')) != previous:
        raise RuntimeError('source manifest backup verification failed')
    if manifest.exists() and _digest(manifest) not in {previous, journal.get('new_manifest_sha256')}:
        raise RuntimeError('source manifest changed after interrupted update')
    if previous is not None and not manifest.exists():
        raise RuntimeError('source manifest deleted after interrupted update')
    for entry in entries:
        rel = entry['path']; dest = _target(root, rel)
        if entry['old_sha256'] is None:
            dest.unlink(missing_ok=True)
        else:
            staged = _target(backup, 'restore/' + rel)
            staged.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(_target(backup, 'old/' + rel), staged)
            dest.parent.mkdir(parents=True, exist_ok=True)
            os.replace(staged, dest)
    if previous is None:
        manifest.unlink(missing_ok=True)
    else:
        staged = _target(backup, 'restore_manifest.json')
        shutil.copy2(_target(backup, 'previous_manifest.json'), staged)
        os.replace(staged, manifest)
    _invalidate_python_bytecode(root, [entry['path'] for entry in entries])
    marker.unlink()
    return True


def apply_update(source, root, *, revision, validator=None, reconcile_workflows=False, reconcile_agents=False):
    source = Path(source).resolve(); root = Path(root).resolve()
    _require_maintenance(root)
    marker = _target(root, 'data/update_transaction.json')
    if marker.exists():
        raise RuntimeError('recover interrupted maintenance before another update')
    if not re.fullmatch(r'[a-fA-F0-9]{40}|[a-fA-F0-9]{64}', revision):
        raise RuntimeError('update requires an exact commit revision')
    files = _application_files(source)
    manifest = _target(root, 'data/' + SOURCE_MANIFEST)
    baseline_manifest_sha = _digest(manifest) if manifest.exists() else None
    previous_manifest = _read_object(manifest) if manifest.exists() else {}
    known = _verify_application_baseline(root, files)
    _assert_revision_order(root, revision)
    workflow_changes, workflow_metadata = ({}, {key: previous_manifest[key]
        for key in ('workflow_revision', 'workflow_files') if key in previous_manifest})
    if reconcile_workflows:
        workflow_changes, workflow_metadata = _workflow_reconciliation(source, root, revision, previous_manifest)
    agent_changes, agent_metadata = ({}, {key: previous_manifest[key]
        for key in ('agent_revision', 'agent_files') if key in previous_manifest})
    if reconcile_agents:
        agent_changes, agent_metadata = _agent_reconciliation(source, root, revision, previous_manifest)
    config_changes = {**workflow_changes, **agent_changes}
    files.extend(config_changes)
    known.update({rel: row['old_sha256'] for rel, row in config_changes.items()
                  if row['old_sha256'] is not None})
    backup = _target(root, '_update_backups/' + uuid.uuid4().hex)
    backup.mkdir(parents=True)
    entries = []
    for rel in sorted(set(files) | set(known)):
        dest = _target(root, rel)
        old = known.get(rel)
        if (_digest(dest) if dest.exists() else None) != old:
            raise RuntimeError('application changed after baseline verification: ' + rel)
        if old is not None:
            saved = _target(backup, 'old/' + rel); saved.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(dest, saved)
            if _digest(saved) != old:
                raise RuntimeError('application changed while backing up: ' + rel)
        new_sha = None
        if rel in files:
            incoming = _target(backup, 'new/' + rel); incoming.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source / rel, incoming)
            new_sha = _digest(incoming)
            if rel in config_changes and new_sha != config_changes[rel]['new_sha256']:
                raise RuntimeError('configuration source changed while staging: ' + rel)
        entries.append({'path': rel, 'old_sha256': old, 'new_sha256': new_sha})
    previous = _digest(manifest) if manifest.exists() else None
    if previous != baseline_manifest_sha:
        raise RuntimeError('source manifest changed during maintenance')
    if previous is not None:
        shutil.copy2(manifest, backup / 'previous_manifest.json')
        if _digest(backup / 'previous_manifest.json') != previous:
            raise RuntimeError('source manifest changed while backing up')
    next_manifest = {'revision': revision, 'files': {e['path']: e['new_sha256'] for e in entries
                     if e['new_sha256'] is not None and e['path'] not in config_changes}, **workflow_metadata, **agent_metadata}
    next_sha = hashlib.sha256(json.dumps(next_manifest, indent=2).encode('utf-8')).hexdigest()
    journal = {'version': 1, 'revision': revision, 'backup': backup.relative_to(root).as_posix(),
               'previous_manifest_sha256': previous, 'new_manifest_sha256': next_sha, 'files': entries}
    if config_changes:
        journal.update(version=3 if agent_changes else 2, workflow_paths=sorted(workflow_changes),
                       workflow_recovery_hashes=_workflow_recovery_bundle(backup))
        if agent_changes:
            journal['agent_paths'] = sorted(agent_changes)
    # The runtime rejects this marker even if a crash releases the OS lock.
    _atomic_json(marker, journal)
    try:
        _invalidate_python_bytecode(root, [entry['path'] for entry in entries])
        for entry in entries:
            current = _target(root, entry['path'])
            if (_digest(current) if current.exists() else None) != entry['old_sha256']:
                raise RuntimeError('application changed during maintenance: ' + entry['path'])
        for entry in entries:
            dest = _target(root, entry['path']); dest.parent.mkdir(parents=True, exist_ok=True)
            if (_digest(dest) if dest.exists() else None) != entry['old_sha256']:
                raise RuntimeError('application changed during maintenance: ' + entry['path'])
            if entry['new_sha256'] is None:
                dest.unlink()
            else:
                os.replace(_target(backup, 'new/' + entry['path']), dest)
        (validator or validate)(root)
        _atomic_json(manifest, next_manifest)
        marker.unlink()
    except Exception:
        recover_interrupted_update(root)
        raise
    return {'revision': revision, 'files_updated': len(entries), 'backup': str(backup),
            'workflows_updated': len(workflow_changes),
            'agents_updated': len(agent_changes),
            'workflow_recovery_interpreter': str(backup / 'workflow_recovery/ULTRON_GET_LATEST_PYTHON.py')
                if workflow_changes else None,
            'configuration_recovery_interpreter': str(backup / 'workflow_recovery/ULTRON_GET_LATEST_PYTHON.py')
                if config_changes else None}


def _assert_runtime_protocol(root):
    lock = root / 'engine/runtime_lock.py'
    runtime = (root / 'runtime.py').read_text(encoding='utf-8')
    if not lock.is_file() or 'UPDATE_MARKER_NAME' not in lock.read_text(encoding='utf-8'):
        raise RuntimeError('legacy runtime lacks interrupted-update fencing; verified offline migration is required')
    pin = runtime.find('RUNTIME_SINGLETON = RuntimeSingletonLock')
    imports = runtime.find('from engine.artifacts')
    if pin < 0 or imports < 0 or pin > imports:
        raise RuntimeError('legacy runtime must acquire maintenance fencing before imports')


def extract_archive(zip_path, extract):
    with zipfile.ZipFile(zip_path) as archive:
        for entry in archive.infolist():
            _relative(entry.filename.rstrip('/'))
            if stat.S_ISLNK(entry.external_attr >> 16):
                raise RuntimeError('archive contains a symlink')
        archive.extractall(extract)
    dirs = [p for p in extract.iterdir() if p.is_dir()]
    if len(dirs) != 1 or not (dirs[0] / 'runtime.py').is_file() or not (dirs[0] / 'engine/commander.py').is_file():
        raise RuntimeError('archive lacks one complete application source tree')
    return dirs[0]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--root', default=None)
    ap.add_argument('--no-start', action='store_true', help='updates are always offline; retained for compatibility')
    ap.add_argument('--maintenance-protocol', choices=['1'], default='1')
    ap.add_argument('--reconcile-workflows', action='store_true',
                    help='explicit offline Git-verified workflow-only configuration reconciliation')
    ap.add_argument('--reconcile-agents', action='store_true',
                    help='explicit offline Git-verified config/agents.json permission reconciliation')
    ap.add_argument('--recover-only', action='store_true', help='recover interrupted maintenance and exit without downloading')
    args = ap.parse_args()
    root = resolve_root(args.root)
    print('ULTRON - PYTHON GET LATEST / OFFLINE MAINTENANCE')
    with maintenance(root):
        if recover_interrupted_update(root):
            print('Interrupted update rolled back; inspect the preserved backup before retrying.')
            return
        if args.recover_only:
            print('No interrupted update marker; no update or download performed.')
            return
        _assert_runtime_protocol(root)
        with tempfile.TemporaryDirectory(prefix='ultron-python-update-') as td:
            temp = Path(td); archive = temp / 'main.zip'; extract = temp / 'extract'; extract.mkdir()
            revision, _ = create_private_repo_archive(root, temp, archive)
            source = extract_archive(archive, extract)
            _assert_runtime_protocol(source)
            result = apply_update(source, root, revision=revision, reconcile_workflows=args.reconcile_workflows,
                                  reconcile_agents=args.reconcile_agents)
        print('Offline update validated:', result['revision'])
    print('Runtime remains stopped. Review preserved local config and source compatibility before an explicit start.')

if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        raise
    except Exception as exc:
        print()
        print("[FAILED]", exc)
        raise SystemExit(1)
