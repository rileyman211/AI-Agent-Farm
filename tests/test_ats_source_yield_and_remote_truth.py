import json
import unittest
from pathlib import Path
from engine.hosttools import HostToolBroker
from engine.runner import WorkflowEngine

ROOT=Path(__file__).resolve().parents[1]


class AtsSourceAndRemoteTruthTests(unittest.TestCase):
    def test_registry_has_diverse_verified_employer_boards(self):
        data=json.loads((ROOT/'config/life_science_ats_sources.json').read_text(encoding='utf-8'))
        sources=data['sources']
        self.assertGreaterEqual(len(sources),14)
        self.assertEqual(len({(x['provider'],x['slug'].lower()) for x in sources}),len(sources))
        self.assertTrue(all(x['provider'] in {'lever','greenhouse'} for x in sources))

    def test_on_site_job_is_not_remote(self):
        valid=HostToolBroker._ats_remote_location_eligible
        self.assertFalse(valid('remote US coordinator','Lambertville, New Jersey'))
        self.assertFalse(valid('remote US analyst','Waltham, Massachusetts'))
        self.assertFalse(valid('remote US analyst','Remote, Canada'))
        self.assertFalse(valid('remote US analyst','New York, NY', 'Hybrid'))
        self.assertTrue(valid('remote US analyst','Remote, United States'))
        self.assertTrue(valid('remote US coordinator','United States', 'Remote'))
        self.assertTrue(valid('remote research','Remote'))  # US eligibility separately verified
        self.assertTrue(valid('onsite operations','Boston, Massachusetts'))

    def test_direct_employer_life_science_avoids_repeated_empty_feeds(self):
        mission={'workflow_id':'active_cash_buyer_scout','workflow_pack':{'params':{
            'query':'FIRST-CASH DIRECT EMPLOYER ONLY: free-to-apply remote United States life-science biotech pharma research roles on Lever, Greenhouse, Ashby',
            'buyer_types':'direct employers with current free ATS career applications',
        }}}
        actions=WorkflowEngine._fallback_web_search_actions(mission)
        kinds=[x['tool'] for x in actions]
        self.assertEqual(kinds.count('ats.search'),1)
        self.assertNotIn('jobfeed.search',kinds)
        self.assertLessEqual(kinds.count('web.search'),1)
        self.assertLessEqual(len(actions),2)


if __name__=='__main__':
    unittest.main()
