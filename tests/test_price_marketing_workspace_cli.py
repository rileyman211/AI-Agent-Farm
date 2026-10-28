"""Explicit CLI/extracted-tool acceptance; every database is fictional and private."""
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest

from test_price_marketing_workspace_recovery import setup_recovery, logical_rows, CONTROL_TABLES
from tools.build_price_marketing_desktop import build_desktop

ROOT=Path(__file__).resolve().parents[1]
SCRIPT=ROOT/'tools/price_marketing_workspace.py'


class WorkspaceCliTests(unittest.TestCase):
    def setUp(self):
        temporary=tempfile.TemporaryDirectory(prefix='price recovery cli ');self.addCleanup(temporary.cleanup)
        self.root=Path(temporary.name);self.source=self.root/'fictional source.sqlite3';setup_recovery(self.source)
        self.backup=self.root/'private backup';self.restored=self.root/'new held copy.sqlite3'

    def run_cli(self,*args,script=SCRIPT,environment=None):
        return subprocess.run([sys.executable,str(script),*map(str,args)],cwd=self.root,env=environment,text=True,capture_output=True,timeout=25)

    def success(self,result):
        self.assertEqual(result.returncode,0,result.stderr);data=json.loads(result.stdout)
        self.assertEqual(data['external_actions'],0);self.assertEqual(data['model_calls'],0);self.assertEqual(data['servers_started'],0)
        for sensitive in ('alex@example.com','session=','Fictional Recovery Example','Fixture intake:'):
            self.assertNotIn(sensitive,result.stdout+result.stderr)
        return data

    def test_explicit_cli_roundtrip_preserves_history_and_prints_no_customer_data(self):
        before=logical_rows(self.source)
        self.success(self.run_cli('backup','--db',self.source,'--destination',self.backup))
        self.success(self.run_cli('verify','--backup',self.backup))
        result=self.success(self.run_cli('restore','--backup',self.backup,'--destination',self.restored))
        self.assertTrue(result['processing_paused']);self.assertEqual(logical_rows(self.source),before)
        restored=logical_rows(self.restored)
        for name in before:
            if name not in CONTROL_TABLES:self.assertEqual(restored[name],before[name],name)

    def test_cli_errors_are_json_and_never_create_an_empty_source_or_replace_output(self):
        missing=self.root/'missing.sqlite3'
        result=self.run_cli('backup','--db',missing,'--destination',self.backup)
        self.assertEqual(result.returncode,2);self.assertFalse(missing.exists());self.assertFalse(self.backup.exists())
        self.assertFalse(json.loads(result.stderr)['saved']);self.assertNotIn('Traceback',result.stderr)
        self.success(self.run_cli('backup','--db',self.source,'--destination',self.backup))
        result=self.run_cli('restore','--backup',self.backup,'--destination',self.source)
        self.assertEqual(result.returncode,2);self.assertFalse(json.loads(result.stderr)['saved'])

    def test_cli_never_initializes_an_unrelated_regular_engine_package(self):
        installed=self.root/'installed';package=installed/'engine';package.mkdir(parents=True)
        marker=self.root/'UNRELATED_ENGINE_RAN'
        (package/'__init__.py').write_text('from pathlib import Path\nPath('+repr(str(marker))+').write_text("bad")\nraise RuntimeError("unrelated engine")\n')
        environment=dict(os.environ);environment['PYTHONPATH']=str(installed)
        self.success(self.run_cli('backup','--db',self.source,'--destination',self.backup,environment=environment))
        self.assertFalse(marker.exists())

    def test_clean_extracted_package_contains_named_contract_and_recovers_without_checkout_imports(self):
        package=self.root/'connected package';build_desktop(ROOT,package)
        script=package/'tools/price_marketing_workspace.py'
        self.assertTrue((package/'engine/price_marketing_workspace_recovery.py').is_file())
        self.assertTrue((package/'business_setup/client_operations/workspace-schema.json').is_file())
        self.success(self.run_cli('backup','--db',self.source,'--destination',self.backup,script=script))
        self.success(self.run_cli('verify','--backup',self.backup,script=script))
        self.success(self.run_cli('restore','--backup',self.backup,'--destination',self.restored,script=script))
        with sqlite3.connect(self.restored) as db:self.assertEqual(db.execute('select paused from price_enquiry_processing_control where id=1').fetchone()[0],1)
        result=self.run_cli('backup','--db',self.source,'--destination',package/'private-backup',script=script)
        self.assertEqual(result.returncode,2);self.assertFalse((package/'private-backup').exists())


if __name__=='__main__':unittest.main()
