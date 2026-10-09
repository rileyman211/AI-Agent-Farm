import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class OutreachApprovalDeskUITests(unittest.TestCase):
    def test_active_cash_ui_exposes_exact_draft_approval_controls(self):
        app = (ROOT / 'frontend' / 'app.js').read_text(encoding='utf-8')
        self.assertIn('data-approve-gmail-send', app)
        self.assertIn('data-revoke-gmail-send', app)
        self.assertIn('/api/outreach-bridge/approve-send', app)
        self.assertIn('/api/outreach-bridge/revoke-send-approval', app)
        self.assertIn('EXACT DRAFT APPROVED', app)
        self.assertIn('Any changed/replaced draft requires fresh approval', app)

    def test_send_observed_button_is_not_exposed_by_unapproved_branch(self):
        app = (ROOT / 'frontend' / 'app.js').read_text(encoding='utf-8')
        self.assertIn("h.status==='GMAIL_DRAFT_CREATED'&&!approved", app)
        self.assertIn("h.status==='GMAIL_DRAFT_CREATED'&&approved", app)
        self.assertNotIn("h.status==='GMAIL_DRAFT_CREATED'?<button data-record-gmail-send", app)

    def test_email_closer_cases_do_not_expose_direct_report_send_shortcut(self):
        app = (ROOT / 'frontend' / 'app.js').read_text(encoding='utf-8')
        self.assertIn("const emailCase=String(opp.channel||'').toLowerCase()==='email'", app)
        self.assertIn("emailCase?'':", app)
        self.assertIn('draft → exact-draft approval → external send → observed-send record', app)

    def test_conversion_learning_panel_is_visible_and_truth_bounded(self):
        app = (ROOT / 'frontend' / 'app.js').read_text(encoding='utf-8')
        self.assertIn('CONVERSION LEARNING', app)
        self.assertIn('NEXT BATCH:', app)
        self.assertIn('UNAPPROVED', app)
        self.assertIn('LEARNING BY OFFER', app)
        self.assertIn('LEARNING BY SEGMENT', app)
        self.assertIn('POS RATE', app)
        self.assertIn('DECLINE/NO-FIT', app)
        self.assertIn('Suppressed segments:', app)
        self.assertIn('CONVERSION RECONCILIATION', app)
        self.assertIn('OUTCOME CHECK QUEUE', app)
        self.assertIn('UNAUTHORIZED SENDS', app)
        self.assertIn('UNAPPROVED / OBSERVE ONLY', app)
        self.assertIn('OUTCOME OBSERVER', app)
        self.assertIn('READ-ONLY PROVIDER WORK', app)
        self.assertIn('Read-only observation jobs cannot send or approve email.', app)
        self.assertIn('CAUSAL SALES ATTRIBUTION', app)
        self.assertIn('ATTRIBUTION REJECTIONS', app)
        self.assertIn('NO SEND TIMESTAMP', app)
        self.assertIn('NO PROVIDER TIMESTAMP', app)
        self.assertIn('UNSUPPORTED PROVIDER EVENT', app)
        self.assertIn('PRE-SEND', app)
        self.assertIn('OUTSIDE WINDOW', app)
        self.assertIn('IDENTITY MATCHED', app)
        self.assertIn('NO CAUSAL CANDIDATE', app)
        self.assertIn('LOW_SAMPLE_SIGNAL', app)
        self.assertIn('OUTCOME-INFORMED RANKING', app)
        self.assertIn('EXPLORATION RESERVE', app)
        self.assertIn('Priority offers:', app)
        self.assertIn('ADAPTIVE', app)
        self.assertIn('EXPLOIT', app)
        self.assertIn('EXPLORE', app)
        self.assertIn('AUTONOMOUS REFILL:', app)
        self.assertIn('REUSABLE STRONG LEADS', app)
        self.assertIn('OPEN SCOUTS', app)
        self.assertIn('LIVE RESEARCH', app)
        self.assertIn('REVIEW QUEUE COMPRESSION', app)
        self.assertIn('ACTIVE_REVIEW', app)
        self.assertIn('DEFERRED_REVIEW', app)
        self.assertIn('HOLD_VERIFY', app)
        self.assertIn('APPROVE ACTIVE EXACT DRAFTS', app)
        self.assertIn('/api/outreach-bridge/approve-batch', app)
        self.assertIn('This approval does NOT send any email.', app)


if __name__ == '__main__':
    unittest.main()
