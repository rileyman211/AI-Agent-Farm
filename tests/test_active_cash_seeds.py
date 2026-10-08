import json
import tempfile
import unittest
from pathlib import Path

from engine.active_cash import ActiveCashEngine, ActiveCashError


class ActiveCashSeedTests(unittest.TestCase):
    def make_engine(self):
        td=tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        root=Path(td.name)
        offers={
            "version":1,
            "blocked_source_hosts":["upwork.com","fiverr.com","etsy.com"],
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

    def test_invalid_primary_config_recovers_from_last_good(self):
        root,engine=self.make_engine()
        cfg=root/"offers.json"
        backup=root/"offers.last_good.json"
        self.assertTrue(backup.is_file())
        original=json.loads(cfg.read_text(encoding="utf-8"))
        cfg.write_text("{",encoding="utf-8")
        recovered=ActiveCashEngine(root/"active2.sqlite3",cfg)
        self.assertEqual(recovered.config["offers"][0]["id"],"quick_marketing_audit")
        self.assertEqual(json.loads(cfg.read_text(encoding="utf-8")),original)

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

    def test_blocked_marketplace_source_never_reenters_ranked_open(self):
        root,engine=self.make_engine()
        with self.assertRaisesRegex(ActiveCashError, "blocked paid marketplace"):
            engine.create({
                "name":"Legacy marketplace row",
                "offer_id":"quick_marketing_audit",
                "channel":"marketplace",
                "warmth":"cold",
                "expected_value":500,
                "source_url":"https://www.upwork.com/jobs/example",
            })
        direct=engine.create({
            "name":"Direct employer row",
            "offer_id":"quick_marketing_audit",
            "channel":"direct",
            "warmth":"cold",
            "expected_value":35,
            "source_url":"https://jobs.example.com/role",
        })
        snap=engine.snapshot()
        self.assertTrue(direct["source_policy_allowed"])
        self.assertEqual([x["id"] for x in snap["ranked_open"]],[direct["id"]])


if __name__=="__main__":
    unittest.main()