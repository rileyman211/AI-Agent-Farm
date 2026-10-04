import importlib.util, json, subprocess, sys, unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('op21',ROOT/'ultron_operator.py'); op=importlib.util.module_from_spec(spec); spec.loader.exec_module(op)
class CockpitTests(unittest.TestCase):
    def test_brief_has_four_truth_bounded_lanes(self):
        x=op.operator_brief()
        self.assertEqual(x['version'],'0.50')
        self.assertEqual(len(x['lanes']),5)
        self.assertTrue(all('host_gate' in lane for lane in x['lanes']))
        self.assertFalse(x['github']['blocking_local_development'])
        self.assertIn('truth_boundary',x)
    def test_brief_cli_is_json(self):
        p=subprocess.run([sys.executable,str(ROOT/'ultron_operator.py'),'brief'],capture_output=True,text=True,check=True)
        x=json.loads(p.stdout); self.assertEqual(x['version'],'0.50')
    def test_windows_cockpit_exposes_safe_operations(self):
        s=(ROOT/'ULTRON_OPERATOR_WINDOWS.bat').read_text(encoding='utf-8')
        for term in ['operator.py brief','operator.py doctor','operator.py backup','ULTRON_START_WINDOWS.bat','ULTRON_RECOVER_WINDOWS.bat']:
            self.assertIn(term,s)
if __name__=='__main__': unittest.main()