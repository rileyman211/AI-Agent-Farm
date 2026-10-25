"""Actual bounded loopback metadata and Git-pin acceptance, never inference."""
from contextlib import redirect_stdout
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from tools import inspect_local_model_context as inspector
from engine.provider_context import model_metadata_facts

ROOT = Path(__file__).resolve().parents[1]
MODEL = 'qwen3:8b'
PRIVATE = 'PRIVATE_TEMPLATE_SYSTEM_LICENSE_DO_NOT_EXPORT_77591'


class LocalModelContextInspectionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.repo = self.base / 'pinned'
        self.repo.mkdir()
        for name in ('tools/inspect_local_model_context.py', 'tools/pc_acceptance.py', 'engine/provider_context.py'):
            dest = self.repo / name
            dest.parent.mkdir(exist_ok=True)
            shutil.copy2(ROOT / name, dest)
        self.marker = self.repo / 'marker.txt'
        self.marker.write_text('pinned source')
        self.git('init', '-q');self.git('config','user.name','Local Fixture');self.git('config','user.email','local-fixture@example.invalid')
        self.git('add','.');self.git('commit','-qm','Local inspector fixture')
        self.sha = self.git('rev-parse','HEAD')
        self.requests=[];self.tags_count=0;self.mode='valid';self.on_show=None
        fixture = self
        class Handler(BaseHTTPRequestHandler):
            def reply(self, payload):
                data = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
                self.send_response(200);self.send_header('Content-Length',str(len(data)));self.end_headers()
                try:self.wfile.write(data)
                except (BrokenPipeError,ConnectionResetError):pass
            def do_GET(self):
                fixture.requests.append(('GET',self.path,None))
                if self.path=='/api/version':self.reply({'version':'0.13.1'})
                elif self.path=='/api/tags':
                    fixture.tags_count+=1
                    digest = ('b' if fixture.mode=='drift' and fixture.tags_count>1 else 'a')*64
                    self.reply({'models':[{'name':MODEL,'digest':digest}]})
                else:self.reply({'unexpected_generation':True})
            def do_POST(self):
                data=json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                fixture.requests.append(('POST',self.path,data))
                if fixture.on_show:fixture.on_show()
                if fixture.mode=='redirect':
                    self.send_response(302);self.send_header('Location',fixture.url+'/api/generate');self.end_headers();return
                if fixture.mode=='invalid':self.reply(b'{secret invalid body '+PRIVATE.encode());return
                if fixture.mode=='oversized':self.reply({'template':PRIVATE*30000});return
                if fixture.mode=='duplicate':self.reply(b'{"capabilities":[],"capabilities":["completion"]}');return
                self.reply({'model_info':{'general.architecture':'qwen3','qwen3.context_length':32768},
                            'capabilities':['embedding'] if fixture.mode=='embedding' else ['completion'],
                            'template':'Exact private template '+PRIVATE,'system':PRIVATE,'license':PRIVATE})
            def log_message(self,*args):pass
        self.server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
        self.server.daemon_threads=True
        self.url=f'http://127.0.0.1:{self.server.server_port}'
        self.thread=threading.Thread(target=self.server.serve_forever,kwargs={'poll_interval':0.01})
        self.thread.start();self.addCleanup(self.close_server)
    def close_server(self):
        self.server.shutdown();self.server.server_close();self.thread.join(timeout=3)
        self.assertFalse(self.thread.is_alive(),'owned metadata server was not reaped')
    def git(self,*args):
        return subprocess.run(['git',*args],cwd=self.repo,capture_output=True,text=True,check=True,timeout=15).stdout.strip()
    def main(self,extra=(),*,commit=None):
        stream=io.StringIO()
        with patch.object(inspector,'ROOT',self.repo),redirect_stdout(stream):
            code=inspector.main(['--source-commit',commit or self.sha,'--model',MODEL,'--ollama-base-url',self.url,*extra])
        return code,json.loads(stream.getvalue())
    def no_generation(self):
        self.assertTrue(all(path in ('/api/version','/api/tags','/api/show') for _,path,_ in self.requests))
        self.assertEqual([body for _,path,body in self.requests if path=='/api/show'],[{'model':MODEL,'verbose':False}] if any(path=='/api/show' for _,path,_ in self.requests) else [])

    def test_exact_model_metadata_template_hash_and_source_pin_are_observations_not_live_readiness(self):
        before=dict(os.environ);source=self.marker.read_bytes()
        code,result=self.main()
        self.assertEqual(code,0);self.assertEqual(result['metadata_status'],'OBSERVED')
        row=result['models'][0]
        self.assertEqual(row['model'],MODEL);self.assertEqual(row['model_digest'],'a'*64)
        self.assertEqual(row['advertised_model_context'],32768)
        self.assertEqual(row['template_sha256'],hashlib.sha256(('Exact private template '+PRIVATE).encode()).hexdigest())
        self.assertTrue(row['tag_digest_observations_match'])
        self.assertEqual(result['source_commit'],self.sha)
        for key in ('ready_for_live_mission','live_model_quality_verified','input_retention_verified','tokenizer_verified','configuration_changed','runtime_updated_or_restarted','models_downloaded','installed_ultron_source_verified','atomic_model_identity_verified'):
            self.assertIs(result[key],False)
        self.assertEqual(result['generation_requests_sent'],0)
        self.assertNotIn(PRIVATE,json.dumps(result));self.no_generation()
        self.assertEqual(dict(os.environ),before);self.assertEqual(self.marker.read_bytes(),source)
        self.assertEqual(self.git('status','--porcelain'),'')

    def test_explicit_exact_tags_missing_models_and_allocation_are_not_guessed(self):
        for model in ('qwen3','qwen3:',' model:tag','http://server/model:tag'):
            with self.assertRaises(ValueError):inspector.inspect([model],base_url=self.url,metadata_parser=model_metadata_facts)
        self.assertEqual(self.requests,[])
        result=inspector.inspect(['qwen3:1.7b'],base_url=self.url,metadata_parser=model_metadata_facts)
        self.assertEqual(result['metadata_status'],'UNVERIFIED')
        self.assertEqual(result['models'][0]['status'],'MODEL_NOT_INSTALLED')
        self.assertFalse(any(path=='/api/show' for _,path,_ in self.requests));self.no_generation()
        for models in ([MODEL,MODEL],[f'model:{n}' for n in range(6)],[]):
            with self.assertRaises(ValueError):inspector.exact_models(models)

    def test_nonloopback_credentials_query_paths_and_redirects_are_refused(self):
        for url in ('http://example.com','https://127.0.0.1','http://user:secret@127.0.0.1','http://127.0.0.1/api','http://127.0.0.1?secret=1','http://127.0.0.1#secret','http://127.0.0.1:0'):
            with self.assertRaises(ValueError):inspector.inspect([MODEL],base_url=url,metadata_parser=model_metadata_facts)
        self.assertEqual(self.requests,[])
        self.mode='redirect';code,result=self.main()
        self.assertEqual(code,2);self.assertEqual(result['models'][0]['status'],'UNVERIFIED_METADATA');self.no_generation()

    def test_malformed_oversized_duplicate_noncompletion_metadata_is_unverified_and_private(self):
        for mode in ('invalid','oversized','duplicate','embedding'):
            with self.subTest(mode=mode):
                self.mode=mode;self.requests=[];self.tags_count=0
                code,result=self.main();self.assertEqual(code,2)
                self.assertEqual(result['metadata_status'],'UNVERIFIED')
                self.assertNotIn(PRIVATE,json.dumps(result));self.assertFalse(result['ready_for_live_mission']);self.no_generation()

    def test_tag_digest_drift_during_inspection_cannot_bind_old_identity_to_new_metadata(self):
        self.mode='drift';code,result=self.main()
        self.assertEqual(code,2);self.assertFalse(result['models'][0]['tag_digest_observations_match'])
        self.assertEqual(result['models'][0]['status'],'UNVERIFIED_MODEL_IDENTITY');self.no_generation()

    def test_pin_mismatch_dirty_source_and_source_changes_during_reads_refuse_export(self):
        for change in ('pin','dirty','during'):
            with self.subTest(change=change):
                self.requests=[];self.marker.write_text('pinned source');self.on_show=None
                if change=='dirty':self.marker.write_text('uncommitted user work')
                if change=='during':self.on_show=lambda:self.marker.write_text('changed during observations')
                dest=self.base/(change+'.json')
                code,result=self.main(['--output',str(dest)],commit='0'*40 if change=='pin' else self.sha)
                self.assertEqual(code,1);self.assertEqual(result['status'],'REFUSED');self.assertFalse(dest.exists())
                self.assertFalse(result['ready_for_live_mission'])
                if change in ('pin','dirty'):self.assertEqual(self.requests,[])

    def test_output_is_exclusive_outside_source_and_preserves_existing_or_aliased_destinations(self):
        dest=self.base/'observations.json';code,result=self.main(['--output',str(dest)])
        self.assertEqual(code,0);self.assertEqual(json.loads(dest.read_text()),result)
        original=dest.read_bytes();self.requests=[]
        bounce=self.base/'bounce';bounce.mkdir()
        for value in (dest,self.repo/'new.json',Path('relative.json'),bounce/'..'/'pinned'/'new.json'):
            code,result=self.main(['--output',str(value)]);self.assertEqual(code,1);self.assertEqual(self.requests,[])
        self.assertEqual(dest.read_bytes(),original)
        link=self.base/'alias'
        try:link.symlink_to(self.base/'absent')
        except (OSError,NotImplementedError):return
        code,_=self.main(['--output',str(link)]);self.assertEqual(code,1);self.assertTrue(link.is_symlink());self.assertEqual(self.requests,[])

    def test_windows_hardware_parser_exports_only_bounded_observations_and_never_verifies_usable_vram(self):
        raw={'ram_total_bytes':32*1024**3,'ram_free_kib':12*1024**2,'gpu':[{'name':'Fixture GPU','reported_adapter_ram_bytes':4*1024**3}], 'private':PRIVATE}
        fake_os=SimpleNamespace(name='nt',environ={'SYSTEMROOT':'C:/Windows'})
        with patch.object(inspector,'os',fake_os),patch.object(inspector.subprocess,'run',return_value=SimpleNamespace(returncode=0,stdout=json.dumps(raw).encode())) as run:
            result=inspector.windows_hardware()
        self.assertEqual(result['status'],'OBSERVED_WINDOWS_CIM');self.assertEqual(result['ram_total_bytes'],raw['ram_total_bytes'])
        self.assertFalse(result['usable_vram_verified']);self.assertFalse(result['usable_hardware_context_verified'])
        self.assertNotIn(PRIVATE,json.dumps(result));self.assertEqual(run.call_args.kwargs['timeout'],8)
        self.assertIn('Select-Object -First 16',run.call_args.args[0][-1])
        with patch.object(inspector,'os',fake_os),patch.object(inspector.subprocess,'run',side_effect=subprocess.TimeoutExpired(PRIVATE,8)):
            result=inspector.windows_hardware()
        self.assertEqual(result['status'],'UNVERIFIED');self.assertNotIn(PRIVATE,json.dumps(result))
        raw['ram_total_bytes']=True
        with patch.object(inspector,'os',fake_os),patch.object(inspector.subprocess,'run',return_value=SimpleNamespace(returncode=0,stdout=json.dumps(raw).encode())):
            self.assertEqual(inspector.windows_hardware()['status'],'UNVERIFIED')

    def test_actual_isolated_terminal_command_runs_from_an_exact_git_checkout_without_extra_packages(self):
        env=dict(os.environ);env['HTTP_PROXY']='http://127.0.0.1:1';env['HTTPS_PROXY']='http://127.0.0.1:1'
        result=subprocess.run([sys.executable,'-I',str(self.repo/'tools/inspect_local_model_context.py'),'--source-commit',self.sha,'--model',MODEL,'--ollama-base-url',self.url],cwd=self.base,env=env,capture_output=True,text=True,timeout=20)
        self.assertEqual(result.returncode,0,result.stderr+result.stdout)
        report=json.loads(result.stdout);self.assertEqual(report['source_commit'],self.sha)
        self.assertFalse(report['ready_for_live_mission']);self.assertNotIn(PRIVATE,result.stdout);self.no_generation()
        self.assertFalse(list(self.repo.rglob('__pycache__')))

    def test_checkout_package_initializers_and_changed_dependencies_cannot_execute_before_pin(self):
        sentinel=self.base/'MUST_NOT_EXECUTE'
        for name in ('engine/__init__.py','tools/__init__.py'):
            (self.repo/name).write_text('from pathlib import Path\nPath('+repr(str(sentinel))+').write_text("executed")\n')
        command=[sys.executable,'-I',str(self.repo/'tools/inspect_local_model_context.py'),'--source-commit',self.sha,'--model',MODEL,'--ollama-base-url',self.url]
        result=subprocess.run(command,cwd=self.base,capture_output=True,text=True,timeout=20)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        self.assertFalse(sentinel.exists());self.no_generation()
        self.requests=[]
        dependency=self.repo/'engine/provider_context.py'
        dependency.write_text('from pathlib import Path\nPath('+repr(str(sentinel))+').write_text("executed")\n')
        result=subprocess.run(command,cwd=self.base,capture_output=True,text=True,timeout=20)
        self.assertEqual(result.returncode,1,result.stdout+result.stderr)
        self.assertFalse(sentinel.exists());self.assertEqual(self.requests,[])

    def test_output_parent_drift_during_http_reads_cannot_write_into_source(self):
        parent=self.base/'report-parent';parent.mkdir()
        try:
            probe=self.base/'symlink-probe';probe.symlink_to(self.repo,target_is_directory=True);probe.unlink()
        except (OSError,NotImplementedError):self.skipTest('host symlinks unavailable')
        def redirect_parent():
            parent.rename(self.base/'original-parent')
            parent.symlink_to(self.repo,target_is_directory=True)
        self.on_show=redirect_parent
        code,result=self.main(['--output',str(parent/'observations.json')])
        self.assertEqual(code,1);self.assertEqual(result['status'],'REFUSED')
        self.assertFalse((self.repo/'observations.json').exists());self.assertFalse((self.base/'original-parent/observations.json').exists())


if __name__=='__main__':unittest.main()
