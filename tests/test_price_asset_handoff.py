import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from zipfile import ZipFile

from PIL import Image

from engine.scouting import ProspectFinderPolicy
from tools.price_asset_handoff import build_request, stage_shortlist, run_ready_batch


ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tests" / "fixtures" / "price_le_sample.json"


def candidate(email="",email_url=""):
    return {
        "business_name":"Le's Alterations",
        "location":"343 39th Ave N, St. Petersburg, FL 33703",
        "city":"St. Petersburg, FL 33703",
        "category":"Clothing alterations",
        "status":"active",
        "established_enough_to_pay":True,
        "chain_or_franchise":False,
        "polished_full_package":False,
        "verified_strengths":["positive public feedback"],
        "verified_marketing_gaps":["no verified online fitting-request form"],
        "best_first_project":"Review fitting inquiry/customer contact journey",
        "spec_asset":"Customer fitting information page",
        "pitch_angle":"Reduce repeat questions",
        "component_scores":{
            "website_conversion":2,
            "branding_visual":2,
            "google_local_discovery":2,
            "reviews_reputation_visibility":0,
            "photography_media":0,
            "direct_revenue_opportunity":2,
        },
        "second_pass":{"final_verdict":"keep","source_urls":["https://example.org/research"]},
        "contact_information":{"email":email,"email_source_url":email_url},
        "sources":[{"url":"https://example.org/research","title":"Synthetic test data"}]
    }


def make_db(path, *, blocked=False, name="Le's Alterations"):
    con=sqlite3.connect(path)
    con.execute("CREATE TABLE prospects (business_name TEXT, city TEXT, "
                "crm_stage TEXT, scout_fingerprint TEXT)")
    if blocked:
        con.execute("INSERT INTO prospects VALUES (?,?,?,?)",(
          name, "St. Petersburg, FL 33703", "CONTACTED",
          ProspectFinderPolicy.fingerprint(candidate())))
    con.commit();con.close()


class PriceAssetHandoffTests(unittest.TestCase):
    def test_empty_or_irrelevant_scout_results_do_not_create_fake_leads(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            db=root/"crm.sqlite";make_db(db)
            shortlist=root/"list.json"
            shortlist.write_text(json.dumps({"strong_leads":[],"possibilities":[],"skips":[]}))
            r=stage_shortlist(shortlist,db,root/"handoff")
            self.assertEqual(r["strong_leads"],0)
            self.assertEqual(r["staged"],[])
            self.assertFalse((root/"handoff"/"requests").exists())
            self.assertTrue(r["no_email_sent"])

    def test_scored_qualified_scout_creates_request_only(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            db=root/"crm.sqlite";make_db(db)
            shortlist=root/"list.json"
            shortlist.write_text(json.dumps({"strong_leads":[candidate()],"possibilities":[],"skips":[]}))
            result=stage_shortlist(shortlist,db,root/"handoff")
            self.assertEqual(len(result["staged"]),1)
            p=Path(result["staged"][0]["request_file"])
            req=json.loads(p.read_text())
            self.assertEqual(req["email_status"],"HOLD_NO_ASSETS_NO_APPROVAL")
            self.assertEqual(req["public_contact"]["email"],"")
            self.assertTrue(req["verified_marketing_gaps"])
            self.assertFalse((root/"handoff"/"gmail_draft_review_queue.json").exists())

    def test_zero_limit_is_true_noop_for_full_review_backlog(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            db=root/"crm.sqlite";make_db(db)
            shortlist=root/"list.json"
            shortlist.write_text(json.dumps({"strong_leads":[candidate()]}))
            result=stage_shortlist(shortlist,db,root/"handoff",limit=0,allowed_fingerprints=set())
            self.assertEqual(result["status"],"PAUSED_BY_CONVERSION_BACKLOG")
            self.assertEqual(result["staged"],[])
            self.assertFalse((root/"handoff"/"requests").exists())
            self.assertTrue(result["no_email_sent"])

    def test_allowed_fingerprint_limits_asset_requests_to_selected_batch(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            db=root/"crm.sqlite";make_db(db)
            first=candidate()
            second=candidate()
            second["business_name"]="Second Qualified Shop"
            second["location"]="999 Central Ave, St. Petersburg, FL"
            shortlist=root/"list.json"
            shortlist.write_text(json.dumps({"strong_leads":[first,second]}))
            allowed={ProspectFinderPolicy.fingerprint(second)}
            result=stage_shortlist(shortlist,db,root/"handoff",limit=2,allowed_fingerprints=allowed)
            self.assertEqual(len(result["staged"]),1)
            self.assertEqual(result["staged"][0]["business_name"],"Second Qualified Shop")
            self.assertTrue(any("outcome-informed batch plan" in x["reasons"][0] for x in result["skipped"]))

    def test_duplicate_contact_stage_suppresses_build_request(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            db=root/"crm.sqlite";make_db(db,blocked=True)
            shortlist=root/"list.json"
            shortlist.write_text(json.dumps({"strong_leads":[candidate()]}))
            result=stage_shortlist(shortlist,db,root/"handoff")
            self.assertEqual(result["staged"],[])
            self.assertTrue(any("already contacted" in x["reasons"][0] for x in result["skipped"]))

    def test_unqualified_second_pass_cannot_stage(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            db=root/"crm.sqlite";make_db(db)
            p=candidate()
            p["second_pass"]["final_verdict"]="skip"
            shortlist=root/"list.json"
            shortlist.write_text(json.dumps({"strong_leads":[p]}))
            result=stage_shortlist(shortlist,db,root/"handoff")
            self.assertEqual(result["strong_leads"],0)
            self.assertEqual(result["staged"],[])

    def test_completed_source_backed_spec_creates_private_abc_and_draft_review_not_send(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            db=root/"crm.sqlite";make_db(db)
            p=candidate("info@example.org","https://example.org/research")
            shortlist=root/"list.json"
            shortlist.write_text(json.dumps({"strong_leads":[p]}))
            staged=stage_shortlist(shortlist,db,root/"handoff")
            request=Path(staged["staged"][0]["request_file"])
            req=json.loads(request.read_text())
            self.assertEqual(req["public_contact"]["status"],"RESEARCH_SOURCED_EMAIL_RECHECK_REQUIRED")
            spec=json.loads(FIXTURE.read_text())
            spec["prospect_id"]=req["prospect_id"]
            authored=root/"authored.json"
            authored.write_text(json.dumps(spec))
            photo=root/"real_photo.jpg"
            Image.new("RGB",(900,700),(152,144,128)).save(photo)
            result=build_request(request,authored,photo,root/"output")
            self.assertEqual(result["status"],"DRAFT_REVIEW_ONLY_NO_SEND")
            queue=json.loads((root/"output"/"gmail_draft_review_queue.json").read_text())
            draft=queue["prospects"][0]
            self.assertFalse(draft["external_send_approved"])
            self.assertIsNone(draft["gmail_draft_id"])
            self.assertEqual(len(draft["attachment_paths"]),2)
            self.assertNotIn(draft["asset_c_internal_path"],draft["attachment_paths"])
            with ZipFile(root/"output"/"Le_s_Alterations_Owner_Review_A_B_ONLY.zip") as z:
                self.assertEqual(len(z.namelist()),2)
                self.assertFalse(any("_Asset_C_" in n for n in z.namelist()))

    def test_batch_worker_builds_once_without_sending_or_resending(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            db=root/"crm.sqlite";make_db(db)
            shortlist=root/"list.json"
            shortlist.write_text(json.dumps({"strong_leads":[candidate()]}))
            staged=stage_shortlist(shortlist,db,root/"handoff")
            pid=staged["staged"][0]["prospect_id"]
            spec=json.loads(FIXTURE.read_text())
            spec["prospect_id"]=pid
            photo=root/"authorized_photo.jpg"
            Image.new("RGB",(800,600),(132,127,117)).save(photo)
            spec["photo"]["file_path"]=str(photo)
            specs=root/"specs"
            specs.mkdir()
            (specs/(pid+".json")).write_text(json.dumps(spec))
            output=root/"finished"
            result=run_ready_batch(root/"handoff"/"requests",specs,output)
            self.assertEqual(result["built"],1)
            self.assertTrue(result["no_email_sent"])
            review=json.loads((output/"online_outreach_review_queue.json").read_text())
            self.assertEqual(review["status"],"LOCAL_JSON_REVIEW_QUEUE_NOT_GMAIL_DRAFTS")
            self.assertEqual(review["prospects"][0]["to"],"")
            repeat=run_ready_batch(root/"handoff"/"requests",specs,output)
            self.assertEqual(repeat["built"],0)
            self.assertEqual(repeat["review_packets"],1)
            retained=json.loads((output/"online_outreach_review_queue.json").read_text())
            self.assertEqual(len(retained["prospects"]),1)
            self.assertTrue(any("EXISTING_REVIEW_PACKET" in x["reason"] for x in repeat["held"]))

    def test_source_url_mismatch_blocks_claimed_public_email(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            db=root/"crm.sqlite";make_db(db)
            p=candidate("info@example.org","https://bad-source.test/email")
            shortlist=root/"list.json"
            shortlist.write_text(json.dumps({"strong_leads":[p]}))
            r=stage_shortlist(shortlist,db,root/"handoff")
            request=json.loads(Path(r["staged"][0]["request_file"]).read_text())
            self.assertEqual(request["public_contact"]["email"],"")


if __name__=="__main__":
    unittest.main()
