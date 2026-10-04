import importlib.util, json, subprocess, sys, unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('op22',ROOT/'ultron_operator.py'); op=importlib.util.module_from_spec(spec); spec.loader.exec_module(op)
class ActionQueueTests(unittest.TestCase):
    def test_queue_is_ranked_and_truth_bounded(self):
        x=op.action_queue()
        self.assertEqual(x['version'],'0.50')
        self.assertEqual([t['priority'] for t in x['tasks']], sorted(t['priority'] for t in x['tasks']))
        self.assertEqual(len(x['tasks']),6)
        self.assertTrue(all(t.get('host_gate') for t in x['tasks']))
        self.assertTrue(all(t.get('id') for t in x['tasks']))
        self.assertEqual(x['tasks'][-1]['id'],'global:github_repository_ready')
        self.assertIn('truth_boundary',x)
    def test_queue_cli_is_json(self):
        p=subprocess.run([sys.executable,str(ROOT/'ultron_operator.py'),'queue'],capture_output=True,text=True,check=True)
        x=json.loads(p.stdout); self.assertEqual(x['version'],'0.50'); self.assertTrue(x['tasks'])
    def test_cockpit_exposes_queue(self):
        s=(ROOT/'ULTRON_OPERATOR_WINDOWS.bat').read_text(encoding='utf-8')
        self.assertIn('operator.py queue',s); self.assertIn('v0.50',s)
    def test_doctor_checks_cockpit(self):
        names={x['name'] for x in op.doctor()['local_checks']}
        self.assertIn('operator cockpit launcher',names)
if __name__=='__main__': unittest.main()