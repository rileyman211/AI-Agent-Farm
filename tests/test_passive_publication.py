import json
import tempfile
import unittest
from pathlib import Path

from engine.passive_publication import PassivePublicationLedger, PassivePublicationError


class PassivePublicationLedgerTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.base=Path(self.tmp.name)
        self.runs=self.base/'runs'
        self.mid='dist-1'
        root=self.runs/self.mid/'workspace'/'meta'
        root.mkdir(parents=True,exist_ok=True)
        self.packet={
            'status':'READY_FOR_OPERATOR_SETUP',
            'distribution_mission_id':self.mid,
            'factory_mission_id':'factory-1',
            'provider':{'id':'payhip','label':'Payhip','verified_marker_match':True},
            'packet_hash':'a'*64,
            'catalog_actions':[
                {
                    'product_key':'product_1','external_action':'listing.publish',
                    'listing':{'path':'output/product_1_listing.md','sha256':'b'*64},
                    'delivery_files':[{'path':'output/PRODUCT_1_DOWNLOAD.zip','sha256':'c'*64}],
                },
                {
                    'product_key':'bundle','external_action':'listing.publish',
                    'listing':{'path':'output/bundle_listing.md','sha256':'d'*64},
                    'delivery_files':[
                        {'path':'output/PRODUCT_1_DOWNLOAD.zip','sha256':'c'*64},
                        {'path':'output/PRODUCT_2_DOWNLOAD.zip','sha256':'e'*64},
                    ],
                },
            ],
        }
        (root/'passive_publish_packet.json').write_text(json.dumps(self.packet),encoding='utf-8')
        self.ledger=PassivePublicationLedger(self.base/'pub.sqlite3',self.runs)

    def tearDown(self):
        self.tmp.cleanup()

    def payload(self):
        return {
            'distribution_mission_id':self.mid,
            'product_key':'product_1',
            'provider':'payhip',
            'public_url':'https://payhip.com/b/example',
            'external_ref':'product-123',
            'evidence':'Opened the public product page after manual publishing.',
            'confirm':'REPORT EXTERNAL LISTING',
        }

    def test_operator_report_is_hash_bound_but_unverified(self):
        row=self.ledger.report(self.payload())
        self.assertEqual(row['state'],'OPERATOR_REPORTED_UNVERIFIED')
        self.assertFalse(row['artifact_verified'])
        self.assertEqual(row['packet_hash'],'a'*64)
        self.assertEqual(row['listing_sha256'],'b'*64)
        self.assertEqual(row['delivery_sha256'],['c'*64])
        snap=self.ledger.snapshot()
        self.assertEqual(snap['counts']['OPERATOR_REPORTED_UNVERIFIED'],1)
        self.assertEqual(snap['verified_bound_artifact_publications'],0)

    def test_report_rejects_wrong_provider_or_product_or_confirmation(self):
        for field,value in [('provider','gumroad'),('product_key','missing'),('confirm','PUBLISHED')]:
            data=self.payload();data[field]=value
            with self.assertRaises(PassivePublicationError):
                self.ledger.report(data)

    def test_same_report_is_idempotent_but_history_cannot_be_overwritten(self):
        first=self.ledger.report(self.payload())
        second=self.ledger.report(self.payload())
        self.assertEqual(first['id'],second['id'])
        changed=self.payload();changed['public_url']='https://payhip.com/b/another'
        with self.assertRaises(PassivePublicationError):
            self.ledger.report(changed)

    def test_provider_observation_does_not_verify_artifact_hash(self):
        row=self.ledger.report(self.payload())
        observed=self.ledger.record_provider_observation({
            'id':row['id'],
            'status':'LIVE',
            'provider_reference':'provider API/browser observed product live',
            'observed_at':'2026-10-04T22:30:00-04:00',
            'confirm':'RECORD PROVIDER OBSERVATION',
        })
        self.assertEqual(observed['state'],'PROVIDER_LIVE_OBSERVED_ARTIFACT_UNVERIFIED')
        self.assertFalse(observed['artifact_verified'])
        self.assertEqual(self.ledger.snapshot()['verified_bound_artifact_publications'],0)

    def test_packet_must_be_ready_and_public_url_https(self):
        self.packet['status']='PROVIDER_REVIEW_REQUIRED'
        p=self.runs/self.mid/'workspace'/'meta'/'passive_publish_packet.json'
        p.write_text(json.dumps(self.packet),encoding='utf-8')
        with self.assertRaises(PassivePublicationError):
            self.ledger.report(self.payload())
        self.packet['status']='READY_FOR_OPERATOR_SETUP';p.write_text(json.dumps(self.packet),encoding='utf-8')
        data=self.payload();data['public_url']='javascript:alert(1)'
        with self.assertRaises(PassivePublicationError):
            self.ledger.report(data)


if __name__=='__main__':
    unittest.main()
