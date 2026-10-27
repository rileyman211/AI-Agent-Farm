"""Real bounded controller processes; Task Scheduler itself remains native QA."""
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET

from tools import runtime_autostart as auto


class RuntimeAutostartTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve() / 'installed with spaces'
        (self.root / 'engine').mkdir(parents=True)
        shutil.copyfile(auto.ROOT / 'engine/__init__.py', self.root / 'engine/__init__.py')
        shutil.copyfile(auto.ROOT / 'engine/runtime_lock.py', self.root / 'engine/runtime_lock.py')
        self.runtime = self.root / 'runtime.py'
        self.runtime.write_text("from pathlib import Path\nfrom engine.runtime_lock import RuntimeSingletonLock\n" + auto.FENCE + '''
import json,os,time
root=Path(__file__).resolve().parent
with (root/'data/starts.jsonl').open('a') as stream:
    stream.write(json.dumps({'pid':os.getpid(),'mode':os.environ['ULTRON_MODE'],'model':os.environ['OLLAMA_MODEL']})+'\\n')
time.sleep(30)
''')
        reserve = socket.socket(); reserve.bind(('127.0.0.1', 0)); self.port = reserve.getsockname()[1]; reserve.close()
        self.env = {'PATH': os.environ.get('PATH',''), 'ULTRON_PORT': str(self.port)}
        for name in ('SYSTEMROOT','WINDIR','TEMP','TMP','TMPDIR'):
            if name in os.environ: self.env[name] = os.environ[name]
        self.guards = []
        self.children = []
        def cleanup():
            for guard in self.guards:
                if guard.child is not None and guard.child not in self.children: self.children.append(guard.child)
                guard.close()
            for child in self.children:
                if child.poll() is None: child.terminate()
                child.wait(timeout=5)
        self.addCleanup(cleanup)

    def guard(self):
        guard = auto.RuntimeGuard(self.root, 'fixture:small', original_env=self.env)
        self.guards.append(guard)
        return guard

    def wait_started(self, count=1):
        path = self.root / 'data/starts.jsonl'; deadline = time.monotonic()+5
        while time.monotonic() < deadline:
            if path.exists():
                rows = path.read_text().splitlines()
                if len(rows) >= count: return [json.loads(row) for row in rows]
            time.sleep(.02)
        self.fail('Owned fixture child did not start within deadline')

    def test_actual_foreground_child_is_single_preserved_and_recovered_after_exit(self):
        guard = self.guard()
        self.assertEqual(guard.tick(), 'RUNTIME_START_REQUESTED')
        first = guard.child; self.children.append(first)
        rows = self.wait_started()
        self.assertEqual(rows[0]['mode'], 'ollama')
        self.assertEqual(rows[0]['model'], 'fixture:small')
        self.assertEqual(guard.tick(), 'OWNED_RUNTIME_ALIVE')
        self.assertIs(guard.child, first)
        first.terminate(); first.wait(timeout=5)  # Only our synthetic child.
        self.assertEqual(guard.tick(), 'RUNTIME_START_REQUESTED')
        self.assertNotEqual(guard.child.pid, first.pid)
        self.assertEqual(len(self.wait_started(2)), 2)
        guard.close()
        self.assertIsNone(guard.child.poll(), 'Controller shutdown must not kill its live child')

    def test_busy_listener_and_unknown_probe_never_start_or_replace_a_host(self):
        guard = self.guard()
        with socket.socket() as server:
            server.bind(('127.0.0.1', self.port)); server.listen()
            with patch.object(auto.subprocess, 'Popen') as launch:
                self.assertEqual(guard.tick(), 'EXISTING_LISTENER_PRESERVED')
            launch.assert_not_called()
        with patch.object(auto, 'listener_present', side_effect=TimeoutError()), patch.object(auto.subprocess, 'Popen') as launch:
            self.assertEqual(guard.tick(), 'HOLD_UNKNOWN_LISTENER')
        launch.assert_not_called()
        self.assertFalse((self.root/'data/starts.jsonl').exists())

    def test_actual_controller_lock_rejects_second_process_before_any_child(self):
        guard = self.guard()
        source = str(auto.ROOT)
        code = '''import sys
sys.path.insert(0,sys.argv[1])
from tools.runtime_autostart import RuntimeGuard
RuntimeGuard(sys.argv[2],'fixture:small',original_env={'ULTRON_PORT':sys.argv[3]})
'''
        child = subprocess.run([sys.executable,'-I','-B','-c',code,source,str(self.root),str(self.port)],
                               capture_output=True,text=True,timeout=8)
        self.assertNotEqual(child.returncode, 0)
        self.assertIn('singleton lock unavailable',child.stderr)
        self.assertFalse((self.root/'data/starts.jsonl').exists())

    def test_maintenance_or_changed_fence_refuses_cold_start_without_mutating_config(self):
        guard = self.guard()
        marker = self.root/'data/update_transaction.json';marker.write_text('pending maintenance')
        with patch.object(auto.subprocess,'Popen') as launch:
            self.assertEqual(guard.tick(),'HOLD_MAINTENANCE')
        launch.assert_not_called();self.assertEqual(marker.read_text(),'pending maintenance');marker.unlink()
        original = self.runtime.read_text()
        for changed in (original.replace(auto.FENCE,'# '+auto.FENCE),
                        original.replace(auto.FENCE,'import engine.worker\n'+auto.FENCE)):
            self.runtime.write_text(changed)
            with patch.object(auto.subprocess,'Popen') as launch:
                with self.assertRaises(RuntimeError): guard.tick()
            launch.assert_not_called()
        self.runtime.write_text(original)
        (self.root/'engine/runtime_lock.py').write_bytes(b'changed helper')
        with self.assertRaises(RuntimeError):guard.tick()

    def test_environment_keeps_context_concurrency_and_other_config_unchanged(self):
        original={**self.env,'OLLAMA_NUM_CTX':'8192','OLLAMA_NUM_PREDICT':'4096','ULTRON_AUTOMATION_CONCURRENCY':'1'}
        copied=dict(original);env,port=auto.environment('qwen3:8b',original)
        self.assertEqual(original,copied);self.assertEqual(port,self.port)
        for key in ('OLLAMA_NUM_CTX','OLLAMA_NUM_PREDICT','ULTRON_AUTOMATION_CONCURRENCY'):
            self.assertEqual(env[key],original[key])
        for changed in ({'OLLAMA_URL':'https://remote.invalid/api/generate'},{'ULTRON_HOST':'0.0.0.0'},{'ULTRON_PORT':'0'}):
            with self.assertRaises(ValueError):auto.environment('qwen3:8b',{**self.env,**changed})
        for model in ('', 'x & unsafe', '../model'):
            with self.assertRaises(ValueError):auto.environment(model,self.env)

    def test_task_contract_is_user_logon_unlimited_single_instance_without_business_actions(self):
        xml=auto.task_xml(self.root,sys.executable,'qwen3:8b','S-1-5-21-123',keep_awake=True)
        contract=auto.task_contract(xml)
        self.assertEqual(contract['Settings/ExecutionTimeLimit'],'PT0S')
        self.assertEqual(contract['Settings/MultipleInstancesPolicy'],'IgnoreNew')
        self.assertEqual(contract['Principals/Principal/LogonType'],'InteractiveToken')
        self.assertEqual(contract['Principals/Principal/RunLevel'],'LeastPrivilege')
        self.assertEqual(contract['Settings/RunOnlyIfIdle'],'false')
        self.assertEqual(contract['Settings/RunOnlyIfNetworkAvailable'],'false')
        self.assertEqual(contract['Triggers/LogonTrigger/Delay'],'PT0S')
        self.assertIn('--keep-awake',contract['Actions/Exec/Arguments'])
        self.assertNotIn('VACATION',xml.decode('utf-16'))
        for sid in ('S-1-5-18','S-1-5-19','not a SID'):
            with self.assertRaises(ValueError):auto.task_xml(self.root,sys.executable,'qwen3:8b',sid)
        task=ET.fromstring(xml);triggers=task.find('{'+auto.NS+'}Triggers');ET.SubElement(triggers,'{'+auto.NS+'}BootTrigger')
        with self.assertRaises(RuntimeError):auto.task_contract(ET.tostring(task))

    def test_mocked_native_install_is_idempotent_and_never_overwrites_different_tasks(self):
        sid='S-1-5-21-123';python=Path(sys.executable).with_name('pythonw.exe')
        if not python.is_file():python=Path(sys.executable)
        expected=auto.task_xml(self.root,python,'qwen3:8b',sid)
        def installed(args,**kwargs):
            if '/user' in args:return subprocess.CompletedProcess(args,0,'"fixture","'+sid+'"\n','')
            return subprocess.CompletedProcess(args,0,expected,b'')
        with patch.dict(os.environ,{'SYSTEMROOT':str(self.root)}),patch.object(auto.subprocess,'run',side_effect=installed) as calls:
            result=auto.install(self.root,'qwen3:8b',_windows=True)
        self.assertEqual(result['state'],'ALREADY_CONFIGURED')
        self.assertEqual(calls.call_count,2)
        conflicts=[auto.task_xml(self.root,python,'different:model',sid)]
        for path,value in [('Settings/RunOnlyIfIdle','true'),('Settings/RunOnlyIfNetworkAvailable','true'),('Triggers/LogonTrigger/Delay','P7D')]:
            tree=ET.fromstring(expected)
            tree.find('./t:'+path.replace('/','/t:'),{'t':auto.NS}).text=value
            conflicts.append(ET.tostring(tree))
        def changed(args,**kwargs):
            if '/user' in args:return subprocess.CompletedProcess(args,0,'"fixture","'+sid+'"\n','')
            return subprocess.CompletedProcess(args,0,other,b'')
        for other in conflicts:
            with self.subTest(conflicting_task=hash(other)):
                with patch.dict(os.environ,{'SYSTEMROOT':str(self.root)}),patch.object(auto.subprocess,'run',side_effect=changed) as calls:
                    with self.assertRaisesRegex(RuntimeError,'differs'):auto.install(self.root,'qwen3:8b',_windows=True)
                self.assertEqual(calls.call_count,2)

    def test_native_create_contract_is_noninteractive_and_cleans_only_owned_xml(self):
        observed=[];queries=0
        python=Path(sys.executable).with_name('pythonw.exe')
        if not python.is_file():python=Path(sys.executable)
        expected=auto.task_xml(self.root,python,'qwen3:8b','S-1-5-21-123')
        def runner(args,**kwargs):
            nonlocal queries
            if '/user' in args:return subprocess.CompletedProcess(args,0,'"fixture","S-1-5-21-123"\n','')
            if '/Query' in args:
                queries+=1
                return subprocess.CompletedProcess(args,1 if queries==1 else 0,b'' if queries==1 else expected,b'')
            observed.append((args,kwargs))
            self.assertNotIn('/F',args)
            self.assertEqual(kwargs['stdin'],subprocess.DEVNULL)
            self.assertTrue(Path(args[-1]).is_file())
            return subprocess.CompletedProcess(args,0,b'',b'')
        with patch.dict(os.environ,{'SYSTEMROOT':str(self.root)}),patch.object(auto.subprocess,'run',side_effect=runner):
            result=auto.install(self.root,'qwen3:8b',_windows=True)
        self.assertEqual(len(observed),1);self.assertTrue(result['installed']);self.assertFalse(result['started_now'])
        self.assertEqual(queries,2);self.assertTrue(result['task_contract_readback_verified'])
        self.assertFalse(list((self.root/'data').glob('*.xml')))


if __name__=='__main__':unittest.main()
