import os
import sqlite3
import tempfile
import time
import unittest
from pathlib import Path

import ULTRON_FIRST_CASH_BRIDGE_WINDOWS as bridge


class BridgeCircuitQuarantineTests(unittest.TestCase):
    def _db(self, root: Path, ts: str):
        db=root/"automation.sqlite3"
        con=sqlite3.connect(db)
        con.execute("create table scheduler_events (id integer primary key autoincrement, ts text, kind text, schedule_id text, job_id text, message text)")
        con.execute("insert into scheduler_events(ts,kind,schedule_id,job_id,message) values(?,?,?,?,?)",(ts,"CIRCUIT_BREAKER","s1","j1","boom"))
        con.commit(); con.close()
        return db

    def test_quarantine_holds_until_code_changes(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            code=root/"runner.py"
            code.write_text("old",encoding="utf-8")
            now=time.time()
            os.utime(code,(now-20,now-20))
            trip=time.strftime("%Y-%m-%dT%H:%M:%S+00:00",time.gmtime(now-10))
            db=self._db(root,trip)
            self.assertTrue(bridge.schedule_circuit_quarantined("s1",db_path=db,code_files=[code]))
            os.utime(code,(now,now))
            self.assertFalse(bridge.schedule_circuit_quarantined("s1",db_path=db,code_files=[code]))


if __name__=="__main__":
    unittest.main()
