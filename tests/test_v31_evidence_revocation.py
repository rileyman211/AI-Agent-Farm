import tempfile, unittest
from pathlib import Path
from unittest.mock import patch
import importlib.util
ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location("op31",ROOT/"ultron_operator.py"); op=importlib.util.module_from_spec(spec); spec.loader.exec_module(op)
import sqlite3

class EvidenceRevocationTests(unittest.TestCase):
    def test_attested_gate_can_be_explicitly_revoked_and_reblocks(self):
        with tempfile.TemporaryDirectory() as td:
            data=Path(td)/'data'; data.mkdir(); evidence=data/'proof.txt'; evidence.write_text('seller dashboard ready')
            with patch.object(op,'DATA',data), patch.object(op,'EVIDENCE_ROOT',data/'external_evidence'), patch.object(op,'EVIDENCE_DB',data/'external_evidence.sqlite3'):
                c=sqlite3.connect(data/'farm_control.sqlite3'); c.execute('CREATE TABLE farm_checkpoints(key TEXT PRIMARY KEY,reference TEXT,note TEXT,reported_at TEXT,verified INTEGER,evidence_id TEXT)'); c.execute('CREATE TABLE farm_checkpoint_audit(id INTEGER PRIMARY KEY AUTOINCREMENT,key TEXT,action TEXT,data TEXT,created_at TEXT)'); c.execute("INSERT INTO farm_checkpoints VALUES('etsy_seller_ready','https://www.etsy.com/shop/x','reported','now',0,NULL)"); c.commit(); c.close()
                rec=op.evidence_add('etsy_seller_ready',str(evidence),'non-secret readiness proof')
                op.evidence_attest('etsy_seller_ready',rec['id'],f"ATTEST {op.CHECKPOINTS['etsy_seller_ready'][0]} EVIDENCE")
                row=op._rows(data/'farm_control.sqlite3',"SELECT * FROM farm_checkpoints WHERE key='etsy_seller_ready'")[0]
                self.assertTrue(op._checkpoint_evidence_ok(row))
                out=op.evidence_revoke('etsy_seller_ready',rec['id'],f"REVOKE {op.CHECKPOINTS['etsy_seller_ready'][0]} EVIDENCE",'operator observed readiness changed')
                self.assertEqual(out['evidence']['status'],'RECORDED_UNATTESTED')
                row=op._rows(data/'farm_control.sqlite3',"SELECT * FROM farm_checkpoints WHERE key='etsy_seller_ready'")[0]
                self.assertFalse(bool(row['verified'])); self.assertFalse(op._checkpoint_evidence_ok(row))
                self.assertIn('EVIDENCE_REVOKED',[x['action'] for x in op._rows(data/'farm_control.sqlite3','SELECT * FROM farm_checkpoint_audit')])
                self.assertIn('OPERATOR_REVOKED',[x['action'] for x in op._rows(data/'external_evidence.sqlite3','SELECT * FROM external_evidence_audit')])

    def test_revocation_requires_exact_confirmation(self):
        with tempfile.TemporaryDirectory() as td:
            data=Path(td)/'data'; data.mkdir(); evidence=data/'proof.txt'; evidence.write_text('ready')
            with patch.object(op,'DATA',data), patch.object(op,'EVIDENCE_ROOT',data/'external_evidence'), patch.object(op,'EVIDENCE_DB',data/'external_evidence.sqlite3'):
                c=sqlite3.connect(data/'farm_control.sqlite3'); c.execute('CREATE TABLE farm_checkpoints(key TEXT PRIMARY KEY,reference TEXT,note TEXT,reported_at TEXT,verified INTEGER,evidence_id TEXT)'); c.execute('CREATE TABLE farm_checkpoint_audit(id INTEGER PRIMARY KEY AUTOINCREMENT,key TEXT,action TEXT,data TEXT,created_at TEXT)'); c.execute("INSERT INTO farm_checkpoints VALUES('content_channel_ready','channel','reported','now',0,NULL)"); c.commit(); c.close()
                rec=op.evidence_add('content_channel_ready',str(evidence))
                with self.assertRaises(ValueError): op.evidence_revoke('content_channel_ready',rec['id'],'yes')

if __name__=='__main__': unittest.main()
