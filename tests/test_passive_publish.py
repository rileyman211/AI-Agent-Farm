import json
import tempfile
import unittest
from pathlib import Path

from engine.passive_publish import PassivePublishPacketBuilder, DISTRIBUTION_DOCS, FACTORY_PACKAGES


class PassivePublishPacketTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.factory_root = self.base / 'factory'
        self.dist_root = self.base / 'distribution'
        self.builder = PassivePublishPacketBuilder()
        for rel in FACTORY_PACKAGES.values():
            p = self.factory_root / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes((rel + '\n').encode())
        for key, rel in DISTRIBUTION_DOCS.items():
            p = self.dist_root / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            marker = 'PRIMARY_PROVIDER: payhip\n' if key in {'strategy','primary_launch'} else ''
            p.write_text(marker + 'PROVENANCE: test\nuseful distribution copy\n', encoding='utf-8')

    def tearDown(self):
        self.tmp.cleanup()

    @staticmethod
    def mission(mid, pack):
        return {
            'id': mid,
            'status': 'COMPLETE',
            'workflow_pack': {'pack_id': pack},
            'approval': {'status': 'APPROVED'},
            'host_quality': {'decision': 'PASS'},
            'steps': [{'agent_id': 'shipper', 'status': 'COMPLETE'}],
        }

    def test_ready_packet_binds_exact_local_artifacts(self):
        packet = self.builder.build(
            self.mission('factory-1', 'passive_income_factory'),
            self.mission('dist-1', 'passive_distribution_prep'),
            self.factory_root,
            self.dist_root,
        )
        self.assertEqual(packet['status'], 'READY_FOR_OPERATOR_SETUP')
        self.assertEqual(packet['provider']['id'], 'payhip')
        self.assertTrue(packet['provider']['verified_marker_match'])
        self.assertEqual(len(packet['catalog_actions']), 4)
        self.assertTrue(all(a['listing']['sha256'] for a in packet['catalog_actions']))
        self.assertTrue(all(f['sha256'] for a in packet['catalog_actions'] for f in a['delivery_files']))
        self.assertEqual(packet['execution']['mode'], 'MANUAL_EXTERNAL_GATE')
        self.assertFalse(packet['execution']['external_connector_configured'])
        self.assertIn('public_url_or_provider_receipt_reference', packet['receipt_contract']['required_for_verified_publication'])
        self.assertEqual(len(packet['packet_hash']), 64)

    def test_direct_stripe_wix_marker_is_supported(self):
        for key in ('strategy', 'primary_launch'):
            (self.dist_root / DISTRIBUTION_DOCS[key]).write_text(
                'PRIMARY_PROVIDER: direct_stripe_wix\nPROVENANCE: test\n',
                encoding='utf-8',
            )
        packet = self.builder.build(
            self.mission('factory-1', 'passive_income_factory'),
            self.mission('dist-1', 'passive_distribution_prep'),
            self.factory_root,
            self.dist_root,
        )
        self.assertEqual(packet['status'], 'READY_FOR_OPERATOR_SETUP')
        self.assertEqual(packet['provider']['id'], 'direct_stripe_wix')
        self.assertEqual(packet['provider']['label'], 'Direct Stripe + Wix')

    def test_mismatched_provider_markers_fail_closed(self):
        (self.dist_root / DISTRIBUTION_DOCS['primary_launch']).write_text(
            'PRIMARY_PROVIDER: gumroad\nPROVENANCE: test\n',
            encoding='utf-8',
        )
        packet = self.builder.build(
            self.mission('factory-1', 'passive_income_factory'),
            self.mission('dist-1', 'passive_distribution_prep'),
            self.factory_root,
            self.dist_root,
        )
        self.assertEqual(packet['status'], 'PROVIDER_REVIEW_REQUIRED')
        self.assertFalse(packet['preconditions']['provider_marker_match'])

    def test_missing_customer_download_blocks_packet(self):
        (self.factory_root / FACTORY_PACKAGES['product_2']).unlink()
        packet = self.builder.build(
            self.mission('factory-1', 'passive_income_factory'),
            self.mission('dist-1', 'passive_distribution_prep'),
            self.factory_root,
            self.dist_root,
        )
        self.assertEqual(packet['status'], 'BLOCKED_LOCAL_PRECONDITION')
        self.assertFalse(packet['preconditions']['required_artifacts_present'])
        self.assertTrue(any('PRODUCT_2_DOWNLOAD.zip' in x for x in packet['missing_artifacts']))

    def test_write_is_atomic_json_and_preserves_packet_hash(self):
        packet = self.builder.build(
            self.mission('factory-1', 'passive_income_factory'),
            self.mission('dist-1', 'passive_distribution_prep'),
            self.factory_root,
            self.dist_root,
        )
        path = self.builder.write(packet, self.dist_root)
        self.assertEqual(path.name, 'passive_publish_packet.json')
        loaded = json.loads(path.read_text(encoding='utf-8'))
        self.assertEqual(loaded['packet_hash'], packet['packet_hash'])
        self.assertFalse(path.with_suffix('.json.tmp').exists())


if __name__ == '__main__':
    unittest.main()
