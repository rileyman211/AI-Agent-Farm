import importlib.util, json, subprocess, sys, unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('op28',ROOT/'ultron_operator.py'); op=importlib.util.module_from_spec(spec); spec.loader.exec_module(op)
class EvidenceGuideTests(unittest.TestCase):
    def test_guide_is_truth_bounded_and_secret_safe(self):
        x=op.evidence_guide()
        self.assertEqual(x['version'],'0.50')
        self.assertEqual({r['key'] for r in x['checkpoints']},{'etsy_seller_ready','content_channel_ready','affiliate_program_ready','github_repository_ready'})
        self.assertTrue(all(r['state'] in {'EVIDENCE_NOT_RECORDED','OPERATOR_REPORTED_UNVERIFIED'} for r in x['checkpoints']))
        self.assertTrue(all(r['verified'] in {None,False} for r in x['checkpoints']))
        self.assertIn('Never place passwords',x['secret_safety'])
        self.assertIn('operator attestation',x['truth_boundary']); self.assertIn('never inferred',x['truth_boundary'])
    def test_cli_json(self):
        p=subprocess.run([sys.executable,'ultron_operator.py','evidence-guide'],cwd=ROOT,text=True,capture_output=True)
        self.assertEqual(p.returncode,0,p.stderr+p.stdout)
        x=json.loads(p.stdout); self.assertIn('remaining_count',x); self.assertEqual(len(x['checkpoints']),4)
    def test_windows_cockpit_exposes_guide(self):
        s=(ROOT/'ULTRON_OPERATOR_WINDOWS.bat').read_text(encoding='utf-8')
        self.assertIn('v0.50',s); self.assertIn('operator.py evidence-guide',s)
if __name__=='__main__': unittest.main()
