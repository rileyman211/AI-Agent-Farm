import importlib.util, json, subprocess, sys, unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('op27',ROOT/'ultron_operator.py'); op=importlib.util.module_from_spec(spec); spec.loader.exec_module(op)
class OperatorRunbookTests(unittest.TestCase):
    def test_runbook_is_ordered_and_truth_bounded(self):
        x=op.operator_runbookp()
        self.assertEqual(x['version'],'0.50')
        self.assertEqual([r['priority'] for r in x['lanes']], sorted(r['priority'] for r in x['lanes']))
        self.assertEqual(len(x['lanes']),5)
        self.assertTrue(all(r['checkpoint'] for r in x['lanes']))
        self.assertFalse(x['github_remote']['blocking_local_work'])
        self.assertIn('does not perform or prove',x['truth_boundary'])
    def test_runbook_cli_json(self):
        p=subprocess.run([sys.executable,'ultron_operator.py','runbook'],cwd=ROOT,text=True,capture_output=True)
        self.assertEqual(p.returncode,0,p.stderr+p.stdout)
        x=json.loads(p.stdout); self.assertTrue(x['start_here']); self.assertIn('recovery',x)
    def test_cockpit_exposes_runbook(self):
        s=(ROOT/'ULTRON_OPERATOR_WINDOWS.bat').read_text(encoding='utf-8')
        self.assertIn('v0.50',s); self.assertIn('ultron_operator.py runbook',s)
if __name__=='__main__': unittest.main()
