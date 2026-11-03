"""Adversarial offline checks for per-file WATCHDOG quote attribution."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from tools.validate_service_offer_file_reviews import FILES, validate_reviews


class ServiceOfferFileReviewTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.workspace = self.base / 'mission'
        self.workspace.mkdir()
        self.responses = self.base / 'responses'
        self.responses.mkdir()
        for index, name in enumerate(FILES):
            path = self.workspace / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(f'Unique evidence line {index} for {name}.\n', encoding='utf-8')

    def response(self, name, *, quote=None, issue='Check this claim.', unknowns=None):
        source = (self.workspace / name).read_bytes()
        value = {'version': 1, 'path': name,
                 'sha256': hashlib.sha256(source).hexdigest(),
                 'findings': ([{'quote': quote, 'issue': issue}] if quote is not None else []),
                 'unknowns': unknowns or []}
        path = self.responses / (Path(name).stem + '.json')
        path.write_text(json.dumps(value), encoding='utf-8')
        return path, value

    def complete(self):
        for name in FILES:
            self.response(name)

    def test_missing_response_is_incomplete_and_complete_set_never_approves(self):
        first = validate_reviews(self.workspace, self.responses)
        self.assertEqual(first['status'], 'INCOMPLETE_REVIEW')
        self.assertEqual(len(first['missing_response_files']), 8)
        self.complete()
        final = validate_reviews(self.workspace, self.responses)
        self.assertEqual(final['status'], 'REQUIRES_SEMANTIC_REVIEW')
        self.assertEqual(final['missing_response_files'], [])
        for key in ('semantic_qa_passed', 'runtime_qa_eligible', 'owner_approved',
                    'provider_execution_verified'):
            self.assertIs(final[key], False)

    def test_neighboring_file_quote_and_fabricated_quote_refuse(self):
        sample = 'output/sample_deliverable.md'
        plan = 'plans/service_offer_plan.md'
        wrong_quote = (self.workspace / plan).read_text().strip()
        self.response(sample, quote=wrong_quote)
        with self.assertRaisesRegex(ValueError, 'quote is absent'):
            validate_reviews(self.workspace, self.responses)
        self.response(sample, quote='No file actually contains this quotation.')
        with self.assertRaisesRegex(ValueError, 'quote is absent'):
            validate_reviews(self.workspace, self.responses)

    def test_valid_quote_retains_false_positive_for_semantic_review(self):
        name = 'output/pricing_test_note.md'
        quote = 'The $49 test price is unvalidated.'
        (self.workspace / name).write_text(quote + '\n', encoding='utf-8')
        # A model may criticize the price as if it had been presented as live.
        # Quote grounding cannot decide that criticism's truth.
        self.complete()
        self.response(name, quote=quote, issue='Claims the $49 test price is already live.',
                      unknowns=['No observed checkout evidence.'])
        report = validate_reviews(self.workspace, self.responses)
        self.assertEqual(report['status'], 'REQUIRES_SEMANTIC_REVIEW')
        proposal = next(row for row in report['proposals'] if row['path'] == name)
        self.assertEqual(proposal['findings'][0]['quote'], quote)
        self.assertEqual(proposal['unknowns'], ['No observed checkout evidence.'])
        self.assertIs(report['semantic_qa_passed'], False)

    def test_explicit_current_source_can_ground_missing_output_without_approval(self):
        self.complete()
        source_name = 'input/buyer_evidence.md'
        source = self.workspace / source_name
        source.parent.mkdir(parents=True, exist_ok=True)
        quote = 'SOURCE REQUIREMENT: include a handoff checklist.'
        source.write_text(quote + '\n', encoding='utf-8')
        name = 'output/sample_deliverable.md'
        path, value = self.response(name)
        value['findings'] = [{
            'evidence_path': source_name, 'evidence_quote': quote,
            'issue': 'The sample omits the sourced checklist.',
        }]
        path.write_text(json.dumps(value), encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'current delivered source'):
            validate_reviews(self.workspace, self.responses)
        report = validate_reviews(self.workspace, self.responses,
                                  evidence_sources=[source_name])
        self.assertEqual(report['evidence_source_sha256'][source_name],
                         hashlib.sha256(source.read_bytes()).hexdigest())
        self.assertEqual(report['status'], 'REQUIRES_SEMANTIC_REVIEW')
        for key in ('semantic_qa_passed', 'runtime_qa_eligible', 'owner_approved',
                    'provider_execution_verified', 'mission_brief_verified'):
            self.assertIs(report[key], False)
        result = subprocess.run(
            [sys.executable, '-m', 'tools.validate_service_offer_file_reviews',
             '--workspace', str(self.workspace), '--responses', str(self.responses),
             '--evidence-source', source_name],
            cwd=Path(__file__).resolve().parents[1], capture_output=True, text=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)['evidence_source_sha256'],
                         report['evidence_source_sha256'])
        value['findings'][0]['evidence_quote'] = 'Invented source text.'
        path.write_text(json.dumps(value), encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'evidence quote is absent'):
            validate_reviews(self.workspace, self.responses,
                             evidence_sources=[source_name])

    def test_explicit_source_path_must_be_canonical_bounded_and_not_a_symlink(self):
        self.complete()
        source = self.workspace / 'input/buyer_evidence.md'
        source.parent.mkdir(parents=True, exist_ok=True)
        source.write_text('Current source.\n', encoding='utf-8')
        for names in ([source.relative_to(self.workspace).as_posix()] * 2,
                      ['input/../input/buyer_evidence.md'], ['input//buyer_evidence.md'],
                      ['input/_ultron_policy/claimed.txt'], ['output/offer_sheet.md']):
            with self.subTest(names=names), self.assertRaises(ValueError):
                validate_reviews(self.workspace, self.responses,
                                 evidence_sources=names)
        source.write_text('X' * 12001, encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'bounded review input'):
            validate_reviews(self.workspace, self.responses,
                             evidence_sources=['input/buyer_evidence.md'])
        source.unlink()
        source.symlink_to(self.workspace / FILES[0])
        with self.assertRaisesRegex(RuntimeError, 'symlink'):
            validate_reviews(self.workspace, self.responses,
                             evidence_sources=['input/buyer_evidence.md'])

    def test_missing_required_file_and_stale_hash_refuse(self):
        name = 'output/sample_deliverable.md'
        self.response(name)
        (self.workspace / name).write_text('Changed sample bytes.\n', encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'current file bytes'):
            validate_reviews(self.workspace, self.responses)
        (self.workspace / name).unlink()
        with self.assertRaisesRegex(ValueError, 'required service-offer file is missing'):
            validate_reviews(self.workspace, self.responses)

    def test_forged_schema_unknown_file_and_symlink_refuse(self):
        name = FILES[0]
        path, value = self.response(name)
        for variant in (dict(value, version=True), dict(value, owner_approved=True),
                        dict(value, path=FILES[1]), dict(value, findings=[{'quote': '', 'issue': 'bad'}]),
                        dict(value, findings='not a list')):
            with self.subTest(variant=variant):
                path.write_text(json.dumps(variant), encoding='utf-8')
                with self.assertRaises(ValueError):
                    validate_reviews(self.workspace, self.responses)
        path.unlink()
        (self.responses / 'unexpected.json').write_text('{}', encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'unknown or replayed'):
            validate_reviews(self.workspace, self.responses)
        (self.responses / 'unexpected.json').unlink()
        path.symlink_to(self.workspace / name)
        with self.assertRaisesRegex(RuntimeError, 'symlink'):
            validate_reviews(self.workspace, self.responses)

    def test_duplicate_key_nonfinite_and_oversized_response_refuse(self):
        path, value = self.response(FILES[0])
        raw = json.dumps(value)
        for payload in (raw[:-1] + ',"version":1}', raw.replace('"version": 1', '"version": NaN'),
                        'x' * 16385):
            path.write_text(payload, encoding='utf-8')
            with self.assertRaises(ValueError):
                validate_reviews(self.workspace, self.responses)

    def test_module_cli_returns_unapproved_attribution_receipt(self):
        self.complete()
        root = Path(__file__).resolve().parents[1]
        result = subprocess.run(
            [sys.executable, '-m', 'tools.validate_service_offer_file_reviews',
             '--workspace', str(self.workspace), '--responses', str(self.responses)],
            cwd=root, capture_output=True, text=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report['status'], 'REQUIRES_SEMANTIC_REVIEW')
        self.assertIs(report['owner_approved'], False)


if __name__ == '__main__':
    unittest.main()
