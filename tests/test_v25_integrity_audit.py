import importlib.util
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('ultron_operator_v25',ROOT/'ultron_operator.py')
op=importlib.util.module_from_spec(spec);spec.loader.exec_module(op)

class IntegrityAuditTests(unittest.TestCase):
    def test_clean_local_state_passes_and_truth_boundary_is_explicit(self):
        with tempfile.TemporaryDirectory() as td:
            data=Path(td); (data/'state.json').write_text('{}',encoding='utf-8')
            c=sqlite3.connect(data/'test.sqlite3'); c.execute('create table t(x)'); c.commit(); c.close()
            with patch.object(op,'DATA',data), patch.object(op,'action_queue',return_value={'tasks':[{'id':'lane:test'}]}), patch.object(op,'ROOT',ROOT):
                x=op.integrity_audit()
            self.assertTrue(x['ok']); self.assertIn('never proves external',x['truth_boundary'])
    def test_invalid_json_fails_gate(self):
        with tempfile.TemporaryDirectory() as td:
            data=Path(td); (data/'bad.json').write_text('{',encoding='utf-8')
            with patch.object(op,'DATA',data), patch.object(op,'action_queue',return_value={'tasks':[{'id':'lane:test'}]}), patch.object(op,'ROOT',ROOT): x=op.integrity_audit()
            self.assertFalse(next(c for c in x['checks'] if c['name']=='json_parse')['ok'])
    def test_duplicate_queue_ids_fail_gate(self):
        with tempfile.TemporaryDirectory() as td:
            with patch.object(op,'DATA',Path(td)), patch.object(op,'action_queue',return_value={'tasks':[{'id':'x'},{'id':'x'}]}), patch.object(op,'ROOT',ROOT): x=op.integrity_audit()
            self.assertFalse(next(c for c in x['checks'] if c['name']=='operator_queue_ids')['ok'])
