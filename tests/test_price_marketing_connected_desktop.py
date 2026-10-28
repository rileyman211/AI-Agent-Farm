"""Extracted-ZIP local acceptance. No claim of native Windows execution."""
from __future__ import annotations

import http.client
import importlib.util
import json
from pathlib import Path
import queue
import re
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from urllib.parse import parse_qs,urlsplit
import uuid
import zipfile

from tools.build_price_marketing_desktop import build_desktop

ROOT=Path(__file__).resolve().parents[1]


class ExtractedDesktopTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary=tempfile.TemporaryDirectory(prefix='price clean desktop ')
        cls.folder=Path(cls.temporary.name)
        result=build_desktop(ROOT,cls.folder/'build'/'Price Marketing Connected')
        cls.archive=Path(result['archive'])
        cls.extraction=cls.folder/'extracted'
        with zipfile.ZipFile(cls.archive) as archive:archive.extractall(cls.extraction)
        cls.package=cls.extraction/'Price Marketing Connected'

    @classmethod
    def tearDownClass(cls):cls.temporary.cleanup()

    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(prefix='price desktop state ');self.addCleanup(self.temp.cleanup)
        self.data=Path(self.temp.name)/'persistent records'
        self.processes=[];self.addCleanup(self.stop_all)

    def stop(self,process):
        if process.poll() is None:
            process.send_signal(signal.SIGINT)
            try:process.wait(timeout=5)
            except subprocess.TimeoutExpired:process.kill();process.wait(timeout=3)
        for handle in (process.stdout,process.stderr):
            if handle:handle.close()

    def stop_all(self):
        for process in self.processes:self.stop(process)

    def run_launcher(self,*arguments):
        # -I excludes repository/user PYTHONPATH and site customizations. The
        # extracted package must supply its own complete namespace dependencies.
        return subprocess.run([sys.executable,'-I',str(self.package/'connected_preview.py'),*arguments],cwd=self.package,
            capture_output=True,text=True,timeout=12)

    def launch(self,website_port=0,review_port=0):
        command=[sys.executable,'-I',str(self.package/'connected_preview.py'),'--no-browser','--data-dir',str(self.data),
                 '--website-port',str(website_port),'--review-port',str(review_port)]
        process=subprocess.Popen(command,cwd=self.package,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,bufsize=1)
        self.processes.append(process);lines=queue.Queue()
        def read():
            for line in process.stdout:lines.put(line.rstrip())
        reader=threading.Thread(target=read,daemon=True);reader.start()
        found={};deadline=time.monotonic()+8
        while time.monotonic()<deadline:
            if process.poll() is not None:
                error=process.stderr.read();self.fail('Extracted launcher exited before readiness: '+error[:500])
            try:line=lines.get(timeout=.1)
            except queue.Empty:continue
            for prefix,key in [('Website: ','website'),('Owner review (private): ','review'),('Data directory: ','data')]:
                if line.startswith(prefix):found[key]=line[len(prefix):]
            if len(found)==3:break
        self.assertEqual(set(found),{'website','review','data'},'Launcher did not announce local endpoints.')
        found['process']=process;found['website_port']=urlsplit(found['website']).port;found['review_port']=urlsplit(found['review']).port
        found['token']=parse_qs(urlsplit(found['review']).fragment)['session'][0]
        return found

    def request(self,port,path='/',*,body=None,token=None):
        headers={}
        if token:headers['X-Review-Token']=token
        if body is not None:headers.update({'Content-Type':'application/json','Origin':f'http://127.0.0.1:{port}'})
        client=http.client.HTTPConnection('127.0.0.1',port,timeout=4)
        try:
            client.request('POST' if body is not None else 'GET',path,body=json.dumps(body) if body is not None else None,headers=headers)
            response=client.getresponse();return response.status,response.read()
        finally:client.close()

    def test_clean_extracted_package_intake_review_duplicate_and_restart_persistence(self):
        app=self.launch()
        for path in ('/','/websites.html','/ai-workflows.html','/index.html?service=website','/index.html?service=ai','/privacy.html','/styles.css','/app.js'):
            self.assertEqual(self.request(app['website_port'],path)[0],200)
        value=dict(event_id=str(uuid.uuid4()),name='Alex Fictional',business='Fictional Desktop Test',email='alex@example.com',
            interest='Website + AI workflow',website='https://example.com',challenge='Please route our fictional website enquiries to the owner.',followup=True)
        status,body=self.request(app['website_port'],'/api/enquiries',body=value)
        receipt=json.loads(body);self.assertEqual(status,201);self.assertEqual(receipt['receipt'],'PM-000001')
        duplicate=json.loads(self.request(app['website_port'],'/api/enquiries',body=value)[1]);self.assertTrue(duplicate['duplicate'])
        self.assertEqual(self.request(app['review_port'],'/api/enquiries')[0],401)
        status,body=self.request(app['review_port'],'/api/enquiries/1',token=app['token']);self.assertEqual(status,200)
        detail=json.loads(body);self.assertEqual(detail['record']['enquiry']['business_name'],value['business'])
        self.assertEqual(detail['record']['model_status'],'NOT_RUN')
        status,body=self.request(app['review_port'],'/api/enquiries/1/review',token=app['token'],body={
            'expected_version':1,'disposition':'READY_FOR_DISCOVERY','owner':'Riley','note':'Fictional extracted-package acceptance.'})
        self.assertEqual(status,200);self.assertEqual(json.loads(body)['record']['status'],'READY_FOR_DISCOVERY')
        # A date-dependent opportunity read checks the packaged New York zone.
        status,body=self.request(app['review_port'],'/api/enquiries/1/opportunity',token=app['token'],body={
            'expected_enquiry_version':2,'owner':'Riley','next_action':'Review fictional scope.','next_action_due_date':'2026-10-28','note':'Fictional local action.'})
        self.assertEqual(status,200);self.assertFalse(json.loads(body)['opportunity']['sale_verified'])
        self.stop(app['process']);self.assertEqual(app['process'].returncode,0)
        restarted=self.launch(app['website_port'],app['review_port'])
        self.assertNotEqual(restarted['token'],app['token'])
        status,body=self.request(restarted['review_port'],'/api/enquiries/1',token=restarted['token'])
        self.assertEqual(status,200);detail=json.loads(body)
        self.assertEqual(detail['record']['status'],'READY_FOR_DISCOVERY');self.assertEqual(detail['opportunity']['owner'],'Riley')
        self.assertEqual(len(json.loads(self.request(restarted['review_port'],'/api/enquiries',token=restarted['token'])[1])['records']),1)
        self.assertFalse(detail['record']['can_send']);self.assertEqual(detail['record']['model_status'],'NOT_RUN')
        self.assertIsNone(detail['service_qualification']['latest'])
        self.assertIsNone(detail['sales_messages']['latest'])
        self.assertIsNone(detail['support']['basis'])
        self.assertFalse(detail['support']['live_support_enabled'])
        self.assertTrue(detail['sales_messages']['basis']['holds'])
        self.assertEqual(len(detail['service_qualification']['proofs']),4)
        self.assertTrue(all(row['status']=='AVAILABLE_LOCAL_RECORD' for row in detail['service_qualification']['proofs']))
        self.assertTrue((self.data/'price_marketing_preview.sqlite3').is_file())
        self.assertFalse(any(self.package.rglob('*.sqlite3')))

    def test_check_is_read_only_and_smoke_exits_without_session_tokens(self):
        result=self.run_launcher('--check','--data-dir',str(self.data))
        self.assertEqual(result.returncode,0,result.stderr);self.assertFalse(self.data.exists())
        self.assertEqual(json.loads(result.stdout)['mode'],'CONNECTED_PACKAGE_CHECK')
        result=self.run_launcher('--smoke','--no-browser','--data-dir',str(self.data),'--website-port','0','--review-port','0')
        self.assertEqual(result.returncode,0,result.stderr);report=json.loads(result.stdout)
        self.assertEqual(report['mode'],'CONNECTED_LOCAL_SMOKE');self.assertEqual(len(report['checks']),17)
        self.assertNotIn('session=',result.stdout);self.assertNotIn('token',result.stdout);self.assertFalse(report['scheduled'])

    def test_unrelated_installed_engine_cannot_override_extracted_preview(self):
        fake=Path(self.temp.name)/'unrelated-site';(fake/'engine').mkdir(parents=True)
        (fake/'engine/__init__.py').write_text('raise RuntimeError("unrelated installed engine imported")\n')
        code='import sys,runpy; sys.path.insert(0,sys.argv[1]); sys.argv=[sys.argv[2],"--smoke","--no-browser","--data-dir",sys.argv[3],"--website-port","0","--review-port","0"]; runpy.run_path(sys.argv[0],run_name="__main__")'
        result=subprocess.run([sys.executable,'-I','-c',code,str(fake),str(self.package/'connected_preview.py'),str(self.data)],
            cwd=self.package,capture_output=True,text=True,timeout=12)
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertTrue(json.loads(result.stdout)['ok'])

    def test_packaged_zone_works_without_system_or_site_timezone_data(self):
        # Force both native and optional site-package timezone lookup unavailable,
        # then prove date-dependent operations use only the bundled resource.
        command='''import datetime,json,sys,zoneinfo
class NoTzdata:
    def find_spec(self,name,*args):
        if name=="tzdata" or name.startswith("tzdata."):raise ModuleNotFoundError(name)
sys.meta_path.insert(0,NoTzdata())
zoneinfo.reset_tzpath([]);zoneinfo.ZoneInfo.clear_cache()
try:zoneinfo.ZoneInfo("America/New_York")
except zoneinfo.ZoneInfoNotFoundError:pass
else:raise AssertionError("Native timezone unexpectedly available")
sys.path.insert(0,sys.argv[1])
from connected_preview import ConnectedPreview
app=ConnectedPreview(sys.argv[1],sys.argv[2],0,0).start()
try:
    from engine.price_marketing_opportunities import _today
    zone=zoneinfo.ZoneInfo("America/New_York")
    assert zone.utcoffset(datetime.datetime(2026,1,15))==datetime.timedelta(hours=-5)
    assert zone.utcoffset(datetime.datetime(2026,7,15))==datetime.timedelta(hours=-4)
    print(json.dumps({"business_date":_today().isoformat(),"bundled_timezone":True}))
finally:app.close()
'''
        result=subprocess.run([sys.executable,'-I','-c',command,str(self.package),str(self.data)],cwd=self.package,capture_output=True,text=True,timeout=12)
        self.assertEqual(result.returncode,0,result.stderr);self.assertTrue(json.loads(result.stdout)['bundled_timezone'])

    def test_port_collision_preserves_existing_listener_and_releases_owned_socket(self):
        with socket.socket() as existing, socket.socket() as free:
            existing.bind(('127.0.0.1',0));existing.listen(1)
            free.bind(('127.0.0.1',0));owned_port=free.getsockname()[1];free.close()
            result=self.run_launcher('--smoke','--data-dir',str(self.data),'--website-port',str(owned_port),'--review-port',str(existing.getsockname()[1]))
            self.assertEqual(result.returncode,2);self.assertIn('No other process was stopped',result.stderr)
            with socket.socket() as available:available.bind(('127.0.0.1',owned_port))
            self.assertGreater(existing.getsockname()[1],0)

    def test_data_inside_package_is_rejected_and_private_files_are_not_http_assets(self):
        result=self.run_launcher('--smoke','--data-dir',str(self.package/'records'),'--website-port','0','--review-port','0')
        self.assertEqual(result.returncode,2);self.assertFalse((self.package/'records').exists())
        app=self.launch()
        for port in (app['website_port'],app['review_port']):
            for path in ('/engine/price_marketing_enquiries.py','/package-manifest.json','/timezone/America/New_York','/data/price_marketing_preview.sqlite3','/README.md','/business_setup/verification/enquiry-recovery-local.json'):
                self.assertEqual(self.request(port,path)[0],404)

    def test_hardlinked_existing_database_is_rejected_without_mutating_it(self):
        self.data.mkdir(parents=True)
        protected=Path(self.temp.name)/'protected.sqlite3';protected.write_bytes(b'Existing unrelated content')
        try:(self.data/'price_marketing_preview.sqlite3').hardlink_to(protected)
        except (OSError,NotImplementedError):self.skipTest('Hardlinks unavailable')
        result=self.run_launcher('--smoke','--data-dir',str(self.data),'--website-port','0','--review-port','0')
        self.assertEqual(result.returncode,2);self.assertIn('not an ordinary file',result.stderr)
        self.assertEqual(protected.read_bytes(),b'Existing unrelated content')


if __name__=='__main__':unittest.main()
