"""Runtime-only logon startup/recovery; no business, approval or bridge actions."""
from __future__ import annotations

import argparse
import ast
import csv
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import socket
import stat
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
TASK_NAME = 'ULTRON Runtime'
NS = 'http://schemas.microsoft.com/windows/2004/02/mit/task'
LOCK_SHA = 'd75ce2861434820e798bc19e3d5f3afb2c46da5be88dc183320d9d180d3a5498'
FENCE = "RUNTIME_SINGLETON = RuntimeSingletonLock(Path(__file__).resolve().parent / 'data' / 'runtime.singleton.lock')"


class TaskRegistrationUnverified(RuntimeError):
    """Registration was acknowledged, but the stored task was not verified."""


def managed(root, name):
    if root.is_symlink() or root.resolve() != root:
        raise RuntimeError('Autostart root became an alias')
    path = root
    for part in Path(name).parts:
        if part in {'..', '.'} or Path(name).is_absolute():
            raise RuntimeError('Unsafe autostart path')
        path = path / part
        try: info = path.lstat()
        except FileNotFoundError: continue
        if (stat.S_ISLNK(info.st_mode) or getattr(info, 'st_file_attributes', 0) & 0x400
                or not (stat.S_ISDIR(info.st_mode) or stat.S_ISREG(info.st_mode))
                or (stat.S_ISREG(info.st_mode) and info.st_nlink > 1)):
            raise RuntimeError('Unsafe alias/special file in autostart path')
    return path


def require_fence(root):
    with managed(root, 'runtime.py').open('rb') as stream: runtime = stream.read(2 * 1024 * 1024 + 1)
    with managed(root, 'engine/runtime_lock.py').open('rb') as stream: lock = stream.read(16385)
    with managed(root, 'engine/__init__.py').open('rb') as stream: init = stream.read(1)
    # Git's Windows text checkout may convert this reviewed Python source to
    # CRLF. Accept only a complete line-ending conversion, then hash and
    # execute the canonical LF bytes. Mixed/bare CR or any code edit still fails.
    if b'\r' in lock:
        if lock.count(b'\r\n') != lock.count(b'\r') or lock.count(b'\r\n') != lock.count(b'\n'):
            raise RuntimeError('Reviewed runtime singleton/maintenance protocol is required')
        lock = lock.replace(b'\r\n', b'\n')
    if (len(runtime) > 2 * 1024 * 1024 or FENCE.encode() not in runtime
            or init != b''
            or hashlib.sha256(lock).hexdigest() != LOCK_SHA):
        raise RuntimeError('Reviewed runtime singleton/maintenance protocol is required')
    try: nodes = ast.parse(runtime).body
    except SyntaxError as exc: raise RuntimeError('Malformed runtime source') from exc
    expected = ast.dump(ast.parse(FENCE).body[0])
    fences = [i for i, node in enumerate(nodes) if ast.dump(node) == expected]
    if len(fences) != 1:
        raise RuntimeError('Executable runtime singleton fence is missing')
    before = nodes[:fences[0]]
    if any((isinstance(node, ast.ImportFrom) and (node.module or '').startswith('engine')
            and node.module != 'engine.runtime_lock') or
           (isinstance(node, ast.Import) and any(name.name == 'engine' or name.name.startswith('engine.') for name in node.names)) for node in before):
        raise RuntimeError('Runtime must acquire its singleton before execution imports')
    scope = {'__name__': '_ultron_autostart_lock', '__file__': str(root / 'engine/runtime_lock.py')}
    exec(compile(lock, scope['__file__'], 'exec'), scope)
    return scope['RuntimeSingletonLock']


def environment(model, original=None):
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.:/-]{0,127}', model):
        raise ValueError('An explicit exact local Ollama model name is required')
    env = dict(os.environ if original is None else original)
    if env.get('ULTRON_HOST', '127.0.0.1') != '127.0.0.1':
        raise ValueError('Autostart requires the reviewed loopback runtime binding')
    port = env.get('ULTRON_PORT', '8765')
    if not re.fullmatch(r'[0-9]{1,5}', port) or not 1 <= int(port) <= 65535:
        raise ValueError('Invalid configured runtime port')
    if env.get('OLLAMA_URL', 'http://127.0.0.1:11434/api/generate') != 'http://127.0.0.1:11434/api/generate':
        raise ValueError('Autostart requires local Ollama; review the configured provider URL')
    env.update(ULTRON_MODE='ollama', OLLAMA_MODEL=model)
    return env, int(port)


def listener_present(port):
    try:
        with socket.create_connection(('127.0.0.1', port), timeout=1): return True
    except ConnectionRefusedError:
        return False
    # Timeout or another OS error is unknown, never proof that startup is safe.


class RuntimeGuard:
    def __init__(self, root, model, *, original_env=None):
        self.root = Path(root).resolve()
        self.env, self.port = environment(model, original_env)
        self.child = None
        lock_class = require_fence(self.root)
        managed(self.root, 'data').mkdir(exist_ok=True)
        self.lock = lock_class(managed(self.root, 'data/autostart.singleton.lock'))

    def close(self):
        if self.child is not None and self.child.poll() is not None:
            self.child.wait()
        self.lock.release()  # Never terminate an active runtime when a guard exits.

    def tick(self):
        if self.child is not None:
            if self.child.poll() is None: return 'OWNED_RUNTIME_ALIVE'
            self.child.wait()
            self.child = None
        marker = self.root / 'data/update_transaction.json'
        if os.path.lexists(marker): return 'HOLD_MAINTENANCE'
        try:
            if listener_present(self.port): return 'EXISTING_LISTENER_PRESERVED'
        except OSError:
            return 'HOLD_UNKNOWN_LISTENER'
        require_fence(self.root)
        log = managed(self.root, 'data/runtime_autostart.child.log')
        previous = managed(self.root, 'data/runtime_autostart.previous.log')
        if log.exists() and log.stat().st_size > 2 * 1024 * 1024:
            os.replace(log, previous)
        code = 'import runpy,sys;from pathlib import Path;root=sys.argv.pop(1);sys.path.insert(0,root);runpy.run_path(str(Path(root)/"runtime.py"),run_name="__main__")'
        options = ({'creationflags': subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP}
                   if os.name == 'nt' else {'start_new_session': True})
        with log.open('ab') as output:
            self.child = subprocess.Popen([sys.executable, '-I', '-B', '-c', code, str(self.root)],
                cwd=self.root, env=self.env, stdin=subprocess.DEVNULL, stdout=output,
                stderr=subprocess.STDOUT, **options)
        return 'RUNTIME_START_REQUESTED'


def task_xml(root, python, model, sid, *, keep_awake=False):
    root = Path(root).resolve()
    environment(model, {})
    if not re.fullmatch(r'S-[0-9]+(?:-[0-9]+)+', sid) or sid in {'S-1-5-18', 'S-1-5-19', 'S-1-5-20'}:
        raise ValueError('A real interactive user SID is required')
    def add(parent, name, text=None):
        item = ET.SubElement(parent, name)
        if text is not None: item.text = text
        return item
    task = ET.Element('Task', {'xmlns': NS, 'version': '1.4'})
    registration = add(task, 'RegistrationInfo')
    owner = 'ULTRON_RUNTIME_AUTOSTART_V1:' + hashlib.sha256(os.path.normcase(str(root)).encode()).hexdigest()
    add(registration, 'Description', owner)
    trigger = add(add(task, 'Triggers'), 'LogonTrigger')
    add(trigger, 'Enabled', 'true'); add(trigger, 'UserId', sid); add(trigger, 'Delay', 'PT0S')
    principal = add(add(task, 'Principals'), 'Principal'); principal.set('id', 'Author')
    add(principal, 'UserId', sid); add(principal, 'LogonType', 'InteractiveToken'); add(principal, 'RunLevel', 'LeastPrivilege')
    settings = add(task, 'Settings')
    for name, value in [('MultipleInstancesPolicy','IgnoreNew'), ('DisallowStartIfOnBatteries','false'),
                        ('StopIfGoingOnBatteries','false'), ('StartWhenAvailable','true'),
                        ('RunOnlyIfIdle','false'), ('RunOnlyIfNetworkAvailable','false'),
                        ('Enabled','true'), ('ExecutionTimeLimit','PT0S')]: add(settings, name, value)
    restart = add(settings, 'RestartOnFailure'); add(restart, 'Interval', 'PT1M'); add(restart, 'Count', '999')
    actions = add(task, 'Actions'); actions.set('Context', 'Author'); action = add(actions, 'Exec')
    args = ['-I', '-B', str(root / 'tools/runtime_autostart.py'), 'run', '--model', model]
    if keep_awake: args.append('--keep-awake')
    add(action, 'Command', str(python)); add(action, 'Arguments', subprocess.list2cmdline(args)); add(action, 'WorkingDirectory', str(root))
    return ET.tostring(task, encoding='utf-16', xml_declaration=True)


def task_contract(xml):
    task = ET.fromstring(xml)
    def get(path): return task.findtext('./t:' + path.replace('/', '/t:'), namespaces={'t': NS})
    triggers = task.findall('./t:Triggers/*', {'t': NS})
    actions = task.findall('./t:Actions/*', {'t': NS})
    principals = task.findall('./t:Principals/*', {'t': NS})
    action_group = task.find('./t:Actions', {'t': NS})
    if (len(triggers) != 1 or triggers[0].tag != '{' + NS + '}LogonTrigger'
            or len(actions) != 1 or actions[0].tag != '{' + NS + '}Exec'
            or len(principals) != 1 or principals[0].get('id') != 'Author'
            or action_group.get('Context') != 'Author'
            or triggers[0].find('{'+NS+'}Repetition') is not None
            or triggers[0].find('{'+NS+'}EndBoundary') is not None):
        raise RuntimeError('Existing task has a different trigger/action contract')
    paths = ['RegistrationInfo/Description', 'Triggers/LogonTrigger/UserId', 'Triggers/LogonTrigger/Enabled', 'Triggers/LogonTrigger/Delay',
             'Principals/Principal/UserId', 'Principals/Principal/LogonType', 'Principals/Principal/RunLevel',
             'Settings/MultipleInstancesPolicy', 'Settings/Enabled', 'Settings/ExecutionTimeLimit',
             'Settings/DisallowStartIfOnBatteries', 'Settings/StopIfGoingOnBatteries', 'Settings/StartWhenAvailable',
             'Settings/RunOnlyIfIdle', 'Settings/RunOnlyIfNetworkAvailable',
             'Settings/RestartOnFailure/Interval', 'Settings/RestartOnFailure/Count',
             'Actions/Exec/Command', 'Actions/Exec/Arguments', 'Actions/Exec/WorkingDirectory']
    contract = {path: get(path) for path in paths}
    # Windows may omit schema defaults when returning registered XML.
    for path, default in [('Triggers/LogonTrigger/Delay','PT0S'), ('Settings/RunOnlyIfIdle','false'), ('Settings/RunOnlyIfNetworkAvailable','false')]:
        if contract[path] is None: contract[path] = default
    return contract


def install(root, model, *, keep_awake=False, _windows=None):
    if not (os.name == 'nt' if _windows is None else _windows): raise RuntimeError('Windows Task Scheduler installation requires native Windows')
    require_fence(root)
    system = Path(os.environ['SYSTEMROOT']) / 'System32'
    identity = subprocess.run([str(system / 'whoami.exe'), '/user', '/fo', 'csv', '/nh'],
                             capture_output=True, text=True, check=True, timeout=10)
    try: sid = next(csv.reader(identity.stdout.splitlines()))[1].strip()
    except (IndexError, StopIteration, csv.Error) as exc:
        raise RuntimeError('Current Windows user identity could not be verified') from exc
    python = Path(sys.executable).with_name('pythonw.exe')
    if not python.is_file(): python = Path(sys.executable)
    expected = task_xml(root, python, model, sid, keep_awake=keep_awake)
    expected_contract = task_contract(expected)
    verified = {'installed': True, 'task': TASK_NAME,
                'task_contract_readback_verified': True, 'started_now': False,
                'boot_before_login_configured': False, 'continuous_uptime_verified': False}
    scheduler = str(system / 'schtasks.exe')
    current = subprocess.run([scheduler, '/Query', '/TN', TASK_NAME, '/XML'],
                             capture_output=True, timeout=15, stdin=subprocess.DEVNULL)
    if current.returncode == 0:
        # Compare owned semantics while tolerating Windows-added defaults. Never
        # overwrite a prior/user-edited task, including another installation.
        if task_contract(current.stdout) == expected_contract:
            return {**verified, 'state': 'ALREADY_CONFIGURED'}
        raise RuntimeError('Existing ULTRON Runtime task differs; review it before replacement')
    data = managed(root, 'data'); data.mkdir(exist_ok=True)
    with tempfile.NamedTemporaryFile('wb', dir=data, suffix='.xml', delete=False) as stream:
        path = Path(stream.name); stream.write(expected)
    try:
        result = subprocess.run([scheduler, '/Create', '/TN', TASK_NAME, '/XML', str(path)],
                                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL, timeout=20)
        if result.returncode: raise RuntimeError('Task registration failed; no existing task was replaced')
    finally:
        path.unlink(missing_ok=True)
    try:
        # A successful /Create acknowledgment does not establish what Task
        # Scheduler stored. Inspect once; never retry registration or repair a
        # conflicting/unknown task automatically after this side effect.
        stored = subprocess.run([scheduler, '/Query', '/TN', TASK_NAME, '/XML'],
                                capture_output=True, timeout=15, stdin=subprocess.DEVNULL)
        if stored.returncode or task_contract(stored.stdout) != expected_contract:
            raise RuntimeError('Registered task contract was not confirmed')
    except (OSError, subprocess.SubprocessError, ET.ParseError, RuntimeError, TypeError, ValueError) as exc:
        raise TaskRegistrationUnverified(
            'Task registration readback is unverified; preserve the task and inspect it before retrying'
        ) from exc
    return {**verified, 'state': 'REGISTERED_FOR_USER_LOGON'}


def awake(enable):
    if os.name != 'nt': raise RuntimeError('Keep-awake requires native Windows')
    import ctypes
    if not ctypes.windll.kernel32.SetThreadExecutionState(0x80000001 if enable else 0x80000000):
        raise RuntimeError('Windows keep-awake request failed')


def run(root, model, *, keep_awake=False, interval=60):
    guard = RuntimeGuard(root, model)
    enabled, previous = False, None
    try:
        if keep_awake: awake(True); enabled = True
        while True:
            state = guard.tick()
            if state != previous:
                print(json.dumps({'at_utc': datetime.now(timezone.utc).isoformat(), 'state': state,
                                  'continuous_uptime_verified': False, 'live_model_quality_verified': False}), flush=True)
                previous = state
            time.sleep(interval)
    finally:
        try:
            if enabled: awake(False)
        finally: guard.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['plan', 'install', 'run'])
    parser.add_argument('--model', required=True)
    parser.add_argument('--keep-awake', action='store_true')
    parser.add_argument('--user-sid', help='Explicit SID for offline task planning only')
    args = parser.parse_args()
    try:
        if args.action == 'plan':
            if not args.user_sid: raise ValueError('--user-sid is required for task planning')
            xml = task_xml(ROOT, sys.executable, args.model, args.user_sid, keep_awake=args.keep_awake)
            print(ET.tostring(ET.fromstring(xml), encoding='us-ascii', xml_declaration=True).decode('ascii'))
        elif args.action == 'install': print(json.dumps(install(ROOT, args.model, keep_awake=args.keep_awake)))
        else: run(ROOT, args.model, keep_awake=args.keep_awake)
        return 0
    except KeyboardInterrupt: return 0
    except TaskRegistrationUnverified as exc:
        print(json.dumps({'ok': False, 'error_kind': type(exc).__name__, 'message': str(exc),
                          'task': TASK_NAME, 'installation_state': 'UNVERIFIED_AFTER_REGISTRATION',
                          'registration_attempted': True, 'task_contract_readback_verified': False,
                          'automatic_retry_performed': False, 'started_now': False,
                          'boot_before_login_configured': False, 'continuous_uptime_verified': False}))
        return 1
    except (OSError, RuntimeError, ValueError, ET.ParseError, subprocess.SubprocessError) as exc:
        print(json.dumps({'ok': False, 'error_kind': type(exc).__name__, 'message': str(exc)}))
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
