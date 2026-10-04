import importlib.util, json, subprocess, sys, unittest
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('ultron_operator',ROOT/'ultron_operator.py')
op=importlib.util.module_from_spec(spec); spec.loader.exec_module(op)

class LaunchPreflightTests(unittest.TestCase):
    def test_preflight_separates_local_health_from_external_truth(self):
        x=op.launch_preflight()
        self.assertEqual(x['version'],'0.50')
        self.assertTrue(x['local_ready'])
        self.assertEqual(x['launch_class'],'LOCAL_READY_EXTERNAL_GATES_REMAIN')
        self.assertEqual(x['local_failures'],[])
        self.assertIn('External accounts',x['truth_boundary'])
        self.assertIsNotNone(x['next_operator_task'])

    def test_cli_preflight_is_machine_readable(self):
        p=subprocess.run([sys.executable,'ultron_operator.py','preflight'],cwd=ROOT,text=True,capture_output=True)
        self.assertEqual(p.returncode,0,p.stderr+p.stdout)
        x=json.loads(p.stdout)
        self.assertTrue(x['local_ready'])
        self.assertIn('external_waits',x)

    def test_local_failure_never_hidden_by_external_waits(self):
        old=op.doctor
        try:
            op.doctor=lambda: {'local_pass':False,'local_checks':[{'name':'runtime.py','ok':False}], 'dependency_checks':[]}
            x=op.launch_preflight()
            self.assertFalse(x['local_ready'])
            self.assertEqual(x['launch_class'],'LOCAL_REPAIR_REQUIRED')
            self.assertIn('doctor:runtime.py',x['local_failures'])
        finally:
            op.doctor=old

if __name__=='__main__': unittest.main()
