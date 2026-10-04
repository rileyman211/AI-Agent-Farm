import gc
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

class SQLiteHygieneTests(unittest.TestCase):
    def test_full_suite_emits_no_unclosed_database_resourcewarning(self):
        """Run representative engine tests in a fresh interpreter and inspect stderr."""
        targets = [
            'tests.test_content', 'tests.test_affiliate', 'tests.test_publication',
            'tests.test_farm_control', 'tests.test_marketplace', 'tests.test_campaigns'
        ]
        existing=[]
        for t in targets:
            if (ROOT / (t.replace('.', '/') + '.py')).exists(): existing.append(t)
        if not existing:
            self.skipTest('representative module test names differ in this tree')
        p=subprocess.run([sys.executable,'-W','always::ResourceWarning','-m','unittest',*existing],cwd=ROOT,text=True,capture_output=True)
        self.assertEqual(p.returncode,0,p.stdout+p.stderr)
        self.assertNotIn('unclosed database',p.stderr.lower(),p.stderr)

    def test_closing_connection_context_really_closes(self):
        from engine.sqlite_utils import connect
        c=connect(':memory:')
        with c as db:
            db.execute('select 1')
        with self.assertRaises(Exception):
            c.execute('select 1')
        gc.collect()

if __name__ == '__main__': unittest.main()
