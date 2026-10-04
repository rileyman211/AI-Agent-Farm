import tempfile
import unittest
from pathlib import Path

from engine.farm_control import FarmControlPlane

ROOT=Path(__file__).resolve().parents[1]

class Lock:
    def __enter__(self): return self
    def __exit__(self,*a): pass
class Store:
    def __init__(self): self.lock=Lock(); self.state={'missions':[]}
class Revenue:
    def snapshot(self,missions): return {'prospects':[]}
class Conversion:
    def snapshot(self): return {'cases':[],'cash_collected_recorded':0}
class Readiness:
    def snapshot(self): return {'ready_to_arm':True,'recommendation':'ARM REVENUE MODE','checks':[]}
class Packs:
    def list(self): return [{'id':'content_affiliate_pilot','enabled':True}]
class Market:
    def snapshot(self): return {'listings':[],'sales':[],'observed':{}}

class LiveCommanderDeskTests(unittest.TestCase):
    def test_live_snapshot_has_ranked_queue_and_checkpoint_catalog(self):
        with tempfile.TemporaryDirectory() as td:
            f=FarmControlPlane(ROOT,Path(td)/'farm.sqlite3',Store(),Revenue(),Conversion(),Readiness(),Packs(),Market())
            x=f.snapshot()
            self.assertEqual(x['version'],'0.50')
            self.assertEqual(len(x['lanes']),5)
            self.assertEqual(len(x['checkpoint_catalog']),4)
            self.assertEqual(x['next_operator_action'],x['priority_queue'][0])
            self.assertEqual([a['priority'] for a in x['priority_queue']],sorted(a['priority'] for a in x['priority_queue']))

    def test_github_remote_is_explicitly_nonblocking_and_low_priority(self):
        with tempfile.TemporaryDirectory() as td:
            f=FarmControlPlane(ROOT,Path(td)/'farm.sqlite3',Store(),Revenue(),Conversion(),Readiness(),Packs(),Market())
            x=f.snapshot(); g=[a for a in x['priority_queue'] if a['id']=='global:github_repository_ready'][0]
            self.assertFalse(g['blocking_local_operation'])
            self.assertEqual(g['priority'],90)
            self.assertTrue(g['operator_required'])

    def test_frontend_exposes_live_commander_desk(self):
        s=(ROOT/'frontend'/'app.js').read_text(encoding='utf-8')
        self.assertIn('COMMANDER LAUNCH DESK',s)
        self.assertIn("/api/farm-control",s)
        self.assertIn('farmCheckpointForm',s)
        self.assertIn('LIVE PRIORITY QUEUE',s)

    def test_runtime_exposes_live_operator_queue_endpoint(self):
        s=(ROOT/'runtime.py').read_text(encoding='utf-8')
        self.assertIn("'/api/operator-queue'",s)
        self.assertIn("'version':'0.50'",s)

if __name__=='__main__': unittest.main()
