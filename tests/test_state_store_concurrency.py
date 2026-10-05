import json
import tempfile
import threading
import unittest
from pathlib import Path

from engine.state import StateStore


class StateStoreConcurrencyTests(unittest.TestCase):
    def test_two_store_instances_do_not_collide_on_tmp_file(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "state.json"
            def default():
                return {"events": [], "value": 0}
            a = StateStore(path, default)
            b = StateStore(path, default)
            errors = []

            def writer(store, offset):
                try:
                    for i in range(100):
                        with store.lock:
                            store.state["value"] = offset + i
                            store._save_unlocked()
                except Exception as exc:
                    errors.append(exc)

            t1 = threading.Thread(target=writer, args=(a, 1000))
            t2 = threading.Thread(target=writer, args=(b, 2000))
            t1.start(); t2.start(); t1.join(); t2.join()
            self.assertEqual(errors, [])
            payload = json.loads(path.read_text(encoding="utf-8"))
            self.assertIn("value", payload)


if __name__ == "__main__":
    unittest.main()
