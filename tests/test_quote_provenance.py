"""Offline adversarial tests for per-file WATCHDOG quote attribution."""
import hashlib
import unittest

from engine.quote_provenance import verify_quote_attribution


class QuoteAttributionTests(unittest.TestCase):
    A = 'output/report.md'
    B = 'intelligence/research.md'
    A_TEXT = 'The invoice count is 27, not 72.\nThe totals need reconciliation.\n'
    B_TEXT = 'The vendor confirmed a 72-hour turnaround.\n'

    @classmethod
    def sources(cls):
        return {p: {'text': t, 'sha256': hashlib.sha256(t.encode()).hexdigest()}
                for p, t in [(cls.A, cls.A_TEXT), (cls.B, cls.B_TEXT)]}

    def finding(self, path=None, quote='The invoice count is 27, not 72.'):
        src = self.sources()
        path = path or self.A
        return {'path': path, 'quote': quote, 'sha256': src[path]['sha256']}

    def test_valid_exact_quote_is_accepted(self):
        self.assertEqual(verify_quote_attribution(self.sources(), [self.finding()]),
                         {'ok': True, 'verified': 1, 'checked': 1, 'errors': []})

    def test_quote_in_other_file_cannot_be_attributed_to_target(self):
        bad = self.finding(self.B)
        report = verify_quote_attribution(self.sources(), [bad])
        self.assertFalse(report['ok'])
        self.assertIn('absent', report['errors'][0])

    def test_fabricated_quote_is_rejected(self):
        bad = self.finding(quote='The invoice count is definitely 100.')
        self.assertFalse(verify_quote_attribution(self.sources(), [bad])['ok'])

    def test_quote_matching_is_case_sensitive_and_exact(self):
        bad = self.finding(quote='the invoice count is 27, not 72.')
        self.assertFalse(verify_quote_attribution(self.sources(), [bad])['ok'])

    def test_stale_source_hash_is_rejected(self):
        bad = self.finding()
        bad['sha256'] = '0' * 64
        self.assertIn('different source revision',
                      verify_quote_attribution(self.sources(), [bad])['errors'][0])

    def test_host_source_bytes_must_match_supplied_digest(self):
        src = self.sources()
        src[self.A]['text'] += 'Modified after receipt.'
        self.assertIn('source bytes',
                      verify_quote_attribution(src, [self.finding()])['errors'][0])

    def test_missing_source_fails(self):
        src = self.sources()
        del src[self.A]
        self.assertIn('not supplied',
                      verify_quote_attribution(src, [self.finding()])['errors'][0])

    def test_path_traversal_and_absolute_path_rejected(self):
        for path in ('output/../secrets.txt', '/etc/passwd', 'output\\report.md',
                     'output//report.md', 'output/report.md\n'):
            with self.subTest(path=path):
                bad = self.finding()
                bad['path'] = path
                self.assertFalse(verify_quote_attribution(self.sources(), [bad])['ok'])

    def test_malformed_findings_fail_closed(self):
        for findings in ([], 'not a list', [None], [{'path': self.A}],
                         [self.finding()] * 41):
            with self.subTest(findings_type=str(type(findings))):
                self.assertFalse(verify_quote_attribution(self.sources(), findings)['ok'])

    def test_blank_short_and_excessively_long_quotes_rejected(self):
        for quote in ('', '   ', 'too short', 'x' * 601):
            with self.subTest(length=len(quote)):
                self.assertFalse(verify_quote_attribution(
                    self.sources(), [self.finding(quote=quote)])['ok'])

    def test_one_invalid_quote_rejects_whole_batch(self):
        bad = self.finding(self.B)
        report = verify_quote_attribution(self.sources(), [self.finding(), bad])
        self.assertEqual((report['ok'], report['verified'], report['checked']), (False, 1, 2))

    def test_valid_multiline_quote(self):
        quote = 'The invoice count is 27, not 72.\nThe totals need reconciliation.'
        self.assertTrue(verify_quote_attribution(self.sources(),
                        [self.finding(quote=quote)])['ok'])

    def test_invalid_source_type_fails_closed(self):
        self.assertFalse(verify_quote_attribution([], [self.finding()])['ok'])


if __name__ == '__main__':
    unittest.main()
