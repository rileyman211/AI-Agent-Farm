import json
import tempfile
import unittest
from pathlib import Path

from engine.active_cash import ActiveCashEngine


class ActiveCashSeedTests(unittest.TestCase):
    def make_engine(self):
        td=tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        root=Path(td.name)
        offers={
            "version":1,
            "offers":[
                {
                    "id":"quick_marketing_audit",
                    "label":"Quick Marketing Audit",
                    "enabled":True,
                    "cash_priority":115,
                    "speed_score":42,
                    "typical_price":"$35",
                    "workflow_pack_id":"active_cash_microservice"
                }
            ]
        }
        cfg=root/"offers.json"
        cfg.write_text(json.dumps(offers),encoding="utf-8")
        return root,ActiveCashEngine(root/"active.sqlite3",cfg)

    def test_seed_file_is_idempotent(self):
        root,engine=self.make_engine()
        launch={
            "opportunities":[
                {
                    "name":"Warm Lead",
                    "offer_id":"quick_marketing_audit",
                    "channel":"email",
                    "warmth":"warm",
                    "expected_value":35,
                    "contact_reference":"owner@example.com",
                    "note":"Local prep only"
                }
            ]
        }
        p=root/"launch.json"
        p.write_text(json.dumps(launch),encoding="utf-8")
        first=engine.seed_from_file(p)
        second=engine.seed_from_file(p)
        snap=engine.snapshot()
        self.assertEqual(first["seeded"],1)
        self.assertEqual(first["existing"],0)
        self.assertEqual(second["seeded"],0)
        self.assertEqual(second["existing"],1)
        self.assertEqual(len(snap["opportunities"]),1)
        self.assertEqual(snap["opportunities"][0]["status"],"IDENTIFIED")

    def test_observed_send_seed_records_outreach_once(self):
        root,engine=self.make_engine()
        launch={
            "opportunities":[
                {
                    "name":"Warm Lead",
                    "offer_id":"quick_marketing_audit",
                    "channel":"email",
                    "warmth":"warm",
                    "expected_value":35,
                    "contact_reference":"owner@example.com",
                    "note":"Real Gmail send observed.",
                    "observed_send_reference":"gmail:abc123"
                }
            ]
        }
        p=root/"launch.json"
        p.write_text(json.dumps(launch),encoding="utf-8")
        first=engine.seed_from_file(p)
        second=engine.seed_from_file(p)
        self.assertEqual(first["items"][0]["status"],"OUTREACH_REPORTED")
        self.assertEqual(second["items"][0]["status"],"OUTREACH_REPORTED")
        self.assertEqual(len(engine.snapshot()["opportunities"]),1)

    def test_missing_seed_file_is_safe(self):
        root,engine=self.make_engine()
        out=engine.seed_from_file(root/"missing.json")
        self.assertEqual(out,{"seeded":0,"existing":0,"items":[]})


if __name__=="__main__":
    unittest.main()
