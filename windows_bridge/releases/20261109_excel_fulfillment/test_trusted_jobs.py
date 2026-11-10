import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch
import bridge
import trusted_jobs


class JobsTests(unittest.TestCase):
    def test_allowlisted_envelope(self):
        self.assertEqual(trusted_jobs.decode('ULTRON_JOB_V1\n{"kind":"powershell_probe"}'), 'powershell_probe')
        for body in ('{"kind":"powershell_probe"}',
                     'ULTRON_JOB_V1\n{"kind":"arbitrary_shell","command":"dir"}',
                     'ULTRON_JOB_V1\n{"kind":"powershell_probe","args":"del C:/"}',
                     'ULTRON_JOB_V1\n[]',
                     'ULTRON_JOB_V1\nnot-json'):
            with self.assertRaises(trusted_jobs.JobError):
                trusted_jobs.decode(body)

    def test_fixed_command_and_real_proof_hash(self):
        with tempfile.TemporaryDirectory() as td:
            captured=[]
            def runner(args, **kwargs):
                captured.append(args)
                return Mock(returncode=0, stdout='ULTRON_POWERSHELL_PROBE_OK\n')
            result = trusted_jobs.execute('powershell_probe', output_dir=Path(td), issue_number=150, runner=runner)
            self.assertEqual(captured[0][0], 'powershell.exe')
            self.assertEqual(captured[0][-1], "Write-Output 'ULTRON_POWERSHELL_PROBE_OK'")
            self.assertEqual(result['artifact_bytes'], len('ULTRON_POWERSHELL_PROBE_OK\n'))
            self.assertTrue((Path(td)/result['artifact_name']).is_file())
            self.assertEqual(result['sha256'], __import__('hashlib').sha256((Path(td)/result['artifact_name']).read_bytes()).hexdigest())
            with self.assertRaises(FileExistsError):
                trusted_jobs.execute('powershell_probe', output_dir=Path(td), issue_number=150, runner=runner)

    def test_failure_never_writes_proof(self):
        with tempfile.TemporaryDirectory() as td:
            with self.assertRaises(trusted_jobs.JobError):
                trusted_jobs.execute('powershell_probe', output_dir=Path(td), issue_number=150,
                                     runner=lambda *a, **kw: Mock(returncode=1, stdout='bad'))
            self.assertEqual(list(Path(td).iterdir()), [])

    def test_bridge_preserves_no_replay_and_constrained_reporting(self):
        body='ULTRON_JOB_V1\n{"kind":"powershell_probe"}'
        item={'number':150,'title':'[ULTRON task] approved fixed probe','state':'OPEN',
              'author':{'login':'rileyman211'}, 'labels':[{'name':bridge.APPROVAL_LABEL},{'name':bridge.AUTO_LABEL}],
              'body':body,'url':'https://example.invalid/150','comments':[]}
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            proof={'exit_code':0,'artifact_name':'issue-150-powershell-proof.txt','artifact_bytes':26,'sha256':'a'*64}
            with patch.object(bridge,'issue',return_value=item), patch.object(trusted_jobs,'execute',return_value=proof) as task, patch.object(bridge,'post_safe_report'):
                self.assertEqual(bridge.dispatch(150, root, automatic=True),'RETURNED_REQUIRES_REVIEW')
                self.assertEqual(bridge.dispatch(150, root, automatic=True),'EXISTS')
                task.assert_called_once()
            s=json.loads((root/'state'/'issue-150.json').read_text())
            self.assertEqual(s['safe_metadata']['artifact_sha256'],'a'*64)
            self.assertEqual(s['safe_metadata']['verdict'],'COMMAND_AND_FILE_VERIFIED_REVIEW_REQUIRED')
            report=bridge.safe_comment(150,s)
            self.assertIn('issue-150-powershell-proof.txt',report)
            self.assertNotIn('del C:',report)

if __name__=='__main__': unittest.main()
