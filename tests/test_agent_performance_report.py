import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from tools.agent_performance_report import read_report, summarize_state


class AgentPerformanceReportTests(unittest.TestCase):
    def test_separate_provider_cohorts_and_observed_usage_without_exporting_content(self):
        steps = []
        for provider, tokens in [('simulation', 2), ('ollama', 7)]:
            steps.append({'agent_id': 'forge', 'stage_id': 'build', 'status': 'COMPLETE',
                          'input_tokens': tokens, 'output_tokens': 3,
                          'provider_calls': [{'provider': provider, 'provider_returned_normally': True}],
                          'output': 'PRIVATE_MESSAGE_DO_NOT_EXPORT'})
        report = summarize_state({'missions': [{'id': 'PRIVATE_ID', 'brief': 'PRIVATE_BRIEF', 'steps': steps}]})
        rows = {row['provider_cohort']: row for row in report['role_provider_cohorts']}
        self.assertEqual(set(rows), {'simulation', 'ollama'})
        self.assertEqual(rows['ollama']['recorded_input_tokens'], 7)
        self.assertEqual(rows['ollama']['repeated_stage_attempts'], 1)
        self.assertNotIn('PRIVATE_', json.dumps(report))
        self.assertFalse(report['live_model_quality_verified'])
        self.assertIsNone(report['independent_quality_score'])

    def test_missing_counters_and_timing_are_unknown_not_measured_zero(self):
        report = summarize_state({'missions': [{'steps': [{'agent': 'WATCHDOG', 'status': 'RUNNING', 'input_tokens': True}]}]})
        row = report['role_provider_cohorts'][0]
        self.assertEqual(row['provider_cohort'], 'unknown')
        self.assertEqual(row['attempts_missing_token_counters'], 1)
        self.assertEqual(row['timed_attempts'], 0)
        self.assertIsNone(row['median_recorded_seconds'])

    def test_host_qa_rejection_is_not_lost_when_stage_completed_or_semantic_passed(self):
        step = {'agent_id': 'watchdog', 'status': 'COMPLETE', 'provider': 'ollama',
                'input_tokens': 37, 'output_tokens': 11,
                'provider_calls': [{'provider': 'ollama', 'provider_returned_normally': False}],
                'started_at': '2026-10-23T00:00:00Z', 'completed_at': '2026-10-23T00:00:04Z',
                'qa': {'semantic_decision': 'PASS', 'decision': 'REVISE', 'host_gate': {'decision': 'REVISE'}}}
        row = summarize_state({'missions': [{'steps': [step]}]})['role_provider_cohorts'][0]
        self.assertEqual((row['completed_attempts'], row['host_qa_revisions'], row['host_qa_passes']), (1, 1, 0))
        self.assertEqual(row['rejected_provider_results'], 1)
        self.assertEqual(row['median_recorded_seconds'], 4)
        self.assertEqual((row['recorded_input_tokens'], row['recorded_output_tokens']), (37, 11))

    def test_malformed_state_is_not_reset_or_returned_in_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'state.json'
            content = b'{PRIVATE_BAD_STATE'
            path.write_bytes(content)
            report = read_report(path)
            self.assertFalse(report['ok'])
            self.assertEqual(path.read_bytes(), content)
            self.assertNotIn('PRIVATE', json.dumps(report))
            missing = Path(tmp) / 'absent.json'
            self.assertFalse(read_report(missing)['ok'])
            self.assertFalse(missing.exists())

    def test_freeform_identifiers_and_status_are_not_exported(self):
        report = summarize_state({'missions': [{'status': 'PRIVATE_CONTACT', 'steps': [{'agent_id': 'PRIVATE_USER', 'provider': 'PRIVATE_ENDPOINT'}]}]})
        self.assertNotIn('PRIVATE', json.dumps(report))
        self.assertEqual(report['other_mission_status_records'], 1)
        self.assertEqual(report['role_provider_cohorts'][0]['role'], 'other')

    def test_blocker_categories_export_counts_without_private_error_details(self):
        report = summarize_state({'missions': [
            {'error': 'CONTEXT_ADMISSION_BLOCKED: PRIVATE_MISSION'},
            {'error': 'project policy input changed: PRIVATE_PATH'},
            {'error': 'QA revision limit exceeded PRIVATE_COPY'},
            {'error': 'PRIVATE_OTHER_ERROR'},
        ]})
        self.assertEqual(report['recorded_blocker_categories'], {
            'context_admission': 1, 'policy_input': 1,
            'qa_revision_limit': 1, 'other_recorded_error': 1,
        })
        self.assertNotIn('PRIVATE_', json.dumps(report))

    def test_cli_refuses_state_output_collision_and_preserves_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp) / 'state.json'
            state.write_text('{"missions":[]}')
            result = subprocess.run([sys.executable, '-I', str(Path(__file__).resolve().parents[1] / 'tools/agent_performance_report.py'), '--state', str(state), '--output', str(state)], capture_output=True, timeout=5)
            self.assertEqual(result.returncode, 2)
            self.assertEqual(state.read_text(), '{"missions":[]}')


if __name__ == '__main__':
    unittest.main()
