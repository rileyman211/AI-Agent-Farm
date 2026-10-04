import unittest
from urllib.parse import parse_qs, urlsplit
import test_v18_publication as test_publication
from engine.campaigns import CampaignLinks

class CampaignTests(unittest.TestCase):
    def setUp(self):
        self.f = test_publication.PublicationTests(); self.f.setUp()
        self.d = self.f.desk; self.d.prepare('live123')
        self.links = CampaignLinks(self.d.path, self.d)
    def tearDown(self): self.f.tearDown()
    def data(self, **kwargs):
        d = dict(mission_id='live123', piece='article', destination='https://example.com/audit?ref=public#contact', source='facebook', medium='social', campaign='pm-direct-orders', confirmed_destination=True)
        d.update(kwargs); return d
    def test_parameters_and_fragment_preserved(self):
        l = self.links.create(self.data()); u = urlsplit(l['url']); q = parse_qs(u.query)
        self.assertEqual(q['ref'], ['public']); self.assertEqual(q['utm_source'], ['facebook'])
        self.assertEqual(q['utm_content'], ['live123-article']); self.assertEqual(u.fragment, 'contact'); self.assertFalse(l['verified'])
    def test_duplicate_and_distinct_pieces(self):
        a = self.links.create(self.data()); self.assertEqual(a, self.links.create(self.data()))
        b = self.links.create(self.data(piece='social_post_1')); self.assertNotEqual(a['id'], b['id'])
        self.assertEqual(len(self.links.snapshot()['campaign_link_audit']), 2)
    def test_url_validation(self):
        for url in ('http://example.com', 'https://user:pw@example.com', 'https://localhost', 'https://127.0.0.1', 'https://10.0.0.1', 'https://[::1]', 'https://example.local', 'https://example.com:999', 'https://example.com/a b', 'https://example.com:bad', 'https://example.com?UTM_source=old'):
            with self.subTest(url=url), self.assertRaises(ValueError): self.links.create(self.data(destination=url))
        self.assertEqual(self.links.snapshot()['campaign_links'], [])
    def test_labels_piece_and_confirmation(self):
        for changes in ({'source':'has space'}, {'campaign':'owner@email.com'}, {'medium':'=1+1'}, {'piece':'unknown'}, {'confirmed_destination':False}, {'campaign':'x'*81}):
            with self.assertRaises(ValueError): self.links.create(self.data(**changes))
    def test_missing_simulation_and_hash_changes_blocked(self):
        with self.assertRaises(ValueError): self.links.create(self.data(mission_id='unknown'))
        self.f.mission['steps'] = [{'provider':'simulation'}]; self.f.mission['id']='sim123'; self.f.store.state['missions'].append(self.f.mission)
        self.d.prepare('sim123')
        with self.assertRaises(ValueError): self.links.create(self.data(mission_id='sim123'))
        (self.f.root/'drafts'/'live123_publication.zip').write_bytes(b'changed')
        with self.assertRaises(ValueError): self.links.create(self.data())
    def test_retirement_revision_and_no_reactivation(self):
        a=self.links.create(self.data()); d=dict(id=a['id'],expected_revision=1,reason='Changed campaign')
        b=self.links.retire(d); self.assertEqual(b['revision'],2); self.assertEqual(b['state'],'RETIRED')
        with self.assertRaises(ValueError): self.links.retire(d)
        self.assertEqual(self.links.create(self.data())['state'],'RETIRED')
        self.assertEqual(len(self.links.snapshot()['campaign_link_audit']),2)
    def test_restart_and_existing_publication_tables_preserved(self):
        a=self.links.create(self.data()); restored=CampaignLinks(self.d.path,self.d)
        self.assertEqual(restored.snapshot()['campaign_links'][0],a)
        self.assertEqual(len(self.d.snapshot()['bundles']),1)
    def test_csv_and_retire_validation(self):
        a=self.links.create(self.data()); text=self.links.export_csv(); self.assertIn(a['url'],text); self.assertIn('utm_content',text)
        for changes in ({'reason':''},{'expected_revision':True},{'id':'unknown'}):
            d=dict(id=a['id'],expected_revision=1,reason='Done'); d.update(changes)
            with self.assertRaises(ValueError):self.links.retire(d)