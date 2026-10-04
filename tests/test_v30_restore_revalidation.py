import importlib.util, sqlite3, tempfile, unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('op30',ROOT/'ultron_operator.py'); op=importlib.util.module_from_spec(spec); spec.loader.exec_module(op)
class RestoreRevalidationTests(unittest.TestCase):
 def test_restore_demotes_external_attestations_but_preserves_evidence_link_and_audit(self):
  with tempfile.TemporaryDirectory() as td:
   b=Path(td); data=b/'data'; data.mkdir()
   f=sqlite3.connect(data/'farm_control.sqlite3'); f.execute('create table farm_checkpoints(key text primary key,reference text,note text,verified integer,recorded_at text,evidence_id text)'); f.execute('create table farm_checkpoint_audit(id integer primary key autoincrement,key text,action text,data text,created_at text)'); f.execute("insert into farm_checkpoints values('etsy_seller_ready','ref','n',1,'t','ev_1')"); f.commit(); f.close()
   e=sqlite3.connect(data/'external_evidence.sqlite3'); e.execute('create table external_evidence(id text primary key,checkpoint_key text,original_name text,stored_relpath text,sha256 text,size_bytes integer,note text,recorded_at text,attested_at text,status text)'); e.execute('create table external_evidence_audit(id integer primary key autoincrement,evidence_id text,action text,data text,created_at text)'); e.execute("insert into external_evidence values('ev_1','etsy_seller_ready','p.txt','ev_1/p.txt','abc',1,'','t','t','OPERATOR_ATTESTED_WITH_EVIDENCE')"); e.commit(); e.close()
   (data/'external_evidence'/'ev_1').mkdir(parents=True); (data/'external_evidence'/'ev_1'/'p.txt').write_text('x')
   backup=b/'backup'; op.backup(backup,data_dir=data)
   restored=b/'restored'; result=op.restore(backup,'RESTORE LOCAL STATE',data_dir=restored,enforce_runtime_check=False,backup_root=b/'safety')
   self.assertTrue(result['external_revalidation']['reattestation_required']); self.assertEqual(result['external_revalidation']['checkpoints_demoted'],1); self.assertEqual(result['external_revalidation']['evidence_demoted'],1)
   f=sqlite3.connect(restored/'farm_control.sqlite3'); self.assertEqual(f.execute("select verified,evidence_id from farm_checkpoints where key='etsy_seller_ready'").fetchone(),(0,'ev_1')); self.assertEqual(f.execute("select action from farm_checkpoint_audit order by id desc limit 1").fetchone()[0],'RESTORE_REATTESTATION_REQUIRED'); f.close()
   e=sqlite3.connect(restored/'external_evidence.sqlite3'); self.assertEqual(e.execute("select status,attested_at from external_evidence where id='ev_1'").fetchone(),('RECORDED_UNATTESTED',None)); e.close()
 def test_runtime_operator_provenance_v030(self):
  self.assertIn("VERSION = '0.50'",(ROOT/'ultron_operator.py').read_text()); self.assertIn("store.state['version'] = '0.50'",(ROOT/'runtime.py').read_text())
if __name__=='__main__': unittest.main()
