import hashlib
import json
import tempfile
import unittest
import zipfile
from pathlib import Path

from engine.client_delivery import ClientDeliveryPackets, ClientDeliveryError
from engine.client_projects import ClientProjects, CHECKS
from engine.fulfillment import FulfillmentService
from engine.packs import WorkflowPackRegistry
from engine.queueing import AutomationQueue
from engine.state import StateStore
from test_automation import FakeEngine, default_state


class Workspace:
    def __init__(self, base): self.base = base; self.mids = {}
    def root(self, mid): return self.mids[mid]
    def list_files(self, mid, include_preview=False):
        root = self.root(mid); result=[]
        for p in (root/'output').rglob('*'):
            if p.is_file(): result.append({'path':p.relative_to(root).as_posix(),'sha256':hashlib.sha256(p.read_bytes()).hexdigest(),'preview':''})
        return result


class ClientDeliveryTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); b=Path(self.tmp.name)
        self.store=StateStore(b/'state.json',default_state); self.engine=FakeEngine(self.store)
        self.queue=AutomationQueue(b/'queue.sqlite3',WorkflowPackRegistry(Path(__file__).resolve().parents[1]/'config/workflow_packs.json'),self.engine,self.store)
        self.fulfillment=FulfillmentService(self.queue); self.ws=Workspace(b)
        self.projects=ClientProjects(self.queue,self.fulfillment,self.store,self.ws)
        intake=dict(order_id='PM_DELIVERY',business='Demo Client',package_id='lead_generation_pro',scope='A/B/C media pack',contact='Internal',agreement_confirmed=True,payment_confirmed=True)
        self.fulfillment.start(intake); self.queue.tick(); self.m=self.store.state['missions'][0]
        root=b/'run'; (root/'output/media_pack').mkdir(parents=True); self.ws.mids[self.m['id']]=root
        (root/'output/media_pack/asset_a.pdf').write_bytes(b'%PDF-1.4\nA')
        (root/'output/media_pack/asset_b.pdf').write_bytes(b'%PDF-1.4\nB')
        (root/'output/media_pack/asset_c.pdf').write_bytes(b'%PDF-1.4\nINTERNAL C')
        (root/'output/audit.md').write_text('Client audit')
        self.m.update(status='COMPLETE',outbox_file='verified.zip')
        self.projects.review('PM_DELIVERY',{k:True for k in CHECKS},'Asset C internal only')
        self.delivery=ClientDeliveryPackets(self.projects,b/'deliveries')
    def tearDown(self): self.queue.stop(); self.tmp.cleanup()
    def test_build_requires_exact_confirmation_and_current_review(self):
        with self.assertRaises(ClientDeliveryError): self.delivery.build('PM_DELIVERY',confirm='yes')
        root=self.ws.root(self.m['id']); (root/'output/audit.md').write_text('changed')
        with self.assertRaises(ClientDeliveryError): self.delivery.build('PM_DELIVERY',confirm='BUILD CLIENT DELIVERY')
    def test_packet_excludes_internal_asset_c_and_is_idempotent(self):
        one=self.delivery.build('PM_DELIVERY',confirm='BUILD CLIENT DELIVERY',note='Ready for client')
        two=self.delivery.build('PM_DELIVERY',confirm='BUILD CLIENT DELIVERY',note='ignored on retry')
        self.assertEqual(one['sha256'],two['sha256'])
        path=Path(self.tmp.name)/'deliveries'/one['filename']
        with zipfile.ZipFile(path) as z:
            names=set(z.namelist()); self.assertIn('media_pack/asset_a.pdf',names); self.assertIn('media_pack/asset_b.pdf',names)
            self.assertNotIn('media_pack/asset_c.pdf',names); self.assertIn('delivery_manifest.json',names)
            manifest=json.loads(z.read('delivery_manifest.json')); self.assertFalse(manifest['delivery_recorded'])
    def test_delivery_record_blocks_new_packet(self):
        self.projects.delivered('PM_DELIVERY','Sent personally')
        with self.assertRaises(ClientDeliveryError): self.delivery.build('PM_DELIVERY',confirm='BUILD CLIENT DELIVERY')
    def test_packet_tamper_is_detected(self):
        one=self.delivery.build('PM_DELIVERY',confirm='BUILD CLIENT DELIVERY')
        path=Path(self.tmp.name)/'deliveries'/one['filename']; path.write_bytes(b'tamper')
        self.assertFalse(self.delivery.snapshot()['packets'][0]['integrity_ok'])
        with self.assertRaises(ClientDeliveryError): self.delivery.build('PM_DELIVERY',confirm='BUILD CLIENT DELIVERY')