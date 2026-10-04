import tempfile
import unittest
from pathlib import Path

from engine.external_evidence import ExternalEvidenceVault, ExternalEvidenceError
from engine.farm_control import FarmControlPlane, FarmControlError

ROOT = Path(__file__).resolve().parents[1]


class Lock:
    def __enter__(self): return self
    def __exit__(self, *args): pass


class Store:
    def __init__(self):
        self.lock = Lock(); self.state = {'missions': []}


class Revenue:
    def snapshot(self, missions): return {'prospects': []}


class Conversion:
    def snapshot(self): return {'cases': [], 'cash_collected_recorded': 0}


class Readiness:
    def snapshot(self): return {'ready_to_arm': False, 'recommendation': 'FIX REQUIRED CHECKS', 'checks': []}


class Packs:
    def list(self): return [{'id': 'content_affiliate_pilot', 'enabled': True}]


class Market:
    def snapshot(self): return {'listings': [], 'sales': [], 'observed': {}}


class ExternalEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.vault = ExternalEvidenceVault(base / 'evidence', base / 'evidence.sqlite3')
        self.control = FarmControlPlane(
            ROOT, base / 'farm.sqlite3', Store(), Revenue(), Conversion(), Readiness(), Packs(), Market(),
            evidence_vault=self.vault,
        )
        self.proof = base / 'etsy-proof.txt'
        self.proof.write_text('Observed Etsy seller onboarding complete. No credentials included.\n', encoding='utf-8')

    def tearDown(self):
        self.tmp.cleanup()

    def _report_etsy(self):
        return self.control.record_checkpoint({
            'key': 'etsy_seller_ready',
            'reference': 'https://www.etsy.com/shop/demo',
            'note': 'Operator observed seller setup.',
            'confirm': 'ETSY SELLER READY',
        })

    def test_report_alone_stays_blocked_then_attested_evidence_unlocks(self):
        reported = self._report_etsy()
        self.assertFalse(reported['verified'])
        snap = self.control.snapshot()
        self.assertEqual({x['id']: x['state'] for x in snap['lanes']}['digital_product_etsy'], 'BLOCKED_EXTERNAL_EVIDENCE')

        evidence = self.vault.add_file('etsy_seller_ready', self.proof, 'Screenshot/transcript substitute for test only.')
        attested = self.control.attest_checkpoint({
            'key': 'etsy_seller_ready',
            'evidence_id': evidence['id'],
            'confirm': 'ATTEST ETSY SELLER READY EVIDENCE',
        })
        self.assertTrue(attested['verified'])
        self.assertTrue(attested['evidence_integrity'])
        self.assertEqual(attested['verification_basis'], 'OPERATOR_ATTESTED_WITH_HASHED_EVIDENCE')
        snap = self.control.snapshot()
        self.assertEqual({x['id']: x['state'] for x in snap['lanes']}['digital_product_etsy'], 'READY_TO_PUBLISH')

    def test_tampering_reblocks_attested_checkpoint(self):
        self._report_etsy()
        evidence = self.vault.add_file('etsy_seller_ready', self.proof)
        self.control.attest_checkpoint({
            'key': 'etsy_seller_ready',
            'evidence_id': evidence['id'],
            'confirm': 'ATTEST ETSY SELLER READY EVIDENCE',
        })
        stored = next((self.vault.root / evidence['id']).iterdir())
        stored.write_text('tampered after attestation', encoding='utf-8')
        snap = self.control.snapshot()
        cp = snap['checkpoints']['etsy_seller_ready']
        self.assertFalse(cp['verified'])
        self.assertEqual(cp['verification_basis'], 'EVIDENCE_INTEGRITY_FAILED')
        self.assertEqual({x['id']: x['state'] for x in snap['lanes']}['digital_product_etsy'], 'BLOCKED_EXTERNAL_EVIDENCE')

    def test_secret_like_text_and_key_files_are_rejected(self):
        secret = Path(self.tmp.name) / 'secret.txt'
        secret.write_text('api_key=supersecretcredentialvalue', encoding='utf-8')
        with self.assertRaises(ExternalEvidenceError):
            self.vault.add_file('content_channel_ready', secret)
        key = Path(self.tmp.name) / 'private.pem'
        key.write_text('not a real key', encoding='utf-8')
        with self.assertRaises(ExternalEvidenceError):
            self.vault.add_file('github_repository_ready', key)

    def test_symlink_source_is_rejected(self):
        link = Path(self.tmp.name) / 'proof-link.txt'
        try:
            link.symlink_to(self.proof)
        except (OSError, NotImplementedError):
            self.skipTest('symlinks unavailable on this platform')
        with self.assertRaises(ExternalEvidenceError):
            self.vault.add_file('etsy_seller_ready', link)

    def test_wrong_checkpoint_or_confirmation_cannot_attest(self):
        self._report_etsy()
        evidence = self.vault.add_file('content_channel_ready', self.proof)
        with self.assertRaises(FarmControlError):
            self.control.attest_checkpoint({
                'key': 'etsy_seller_ready', 'evidence_id': evidence['id'],
                'confirm': 'ATTEST ETSY SELLER READY EVIDENCE',
            })
        evidence = self.vault.add_file('etsy_seller_ready', self.proof)
        with self.assertRaises(FarmControlError):
            self.control.attest_checkpoint({
                'key': 'etsy_seller_ready', 'evidence_id': evidence['id'], 'confirm': 'yes',
            })

    def test_runtime_and_operator_version_provenance_are_v030(self):
        runtime = (ROOT / 'runtime.py').read_text(encoding='utf-8')
        operator = (ROOT / 'ultron_operator.py').read_text(encoding='utf-8')
        self.assertIn("store.state['version'] = '0.50'", runtime)
        self.assertIn("ULTRON Replica v0.50 Windows Safe Upgrade + Payout Journal initialized", runtime)
        self.assertIn("VERSION = '0.50'", operator)
        self.assertNotIn("store.state['version'] = '0.27'", runtime)
        self.assertNotIn("ULTRON Replica v0.24 Live Commander Reliability initialized", runtime)


if __name__ == '__main__':
    unittest.main()
