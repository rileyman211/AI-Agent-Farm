"""Verify security-pinned runtime source survives Windows Git checkout.

No Windows task registration, model calls, runtime startup, or network.
"""
import hashlib
import unittest
from pathlib import Path

from tools import runtime_autostart


ROOT = Path(__file__).resolve().parents[1]


class RuntimeLockCheckoutContractTests(unittest.TestCase):
    def test_git_checkout_preserves_lf_for_security_hashed_file(self):
        attrs = (ROOT / ".gitattributes").read_text(encoding="utf-8")
        rules = [
            line.strip() for line in attrs.splitlines()
            if line.strip() and not line.lstrip().startswith("#")
        ]
        self.assertIn("engine/runtime_lock.py text eol=lf", rules)

    def test_guard_digest_is_the_exact_reviewed_source_bytes(self):
        lock = (ROOT / "engine" / "runtime_lock.py").read_bytes()
        self.assertNotIn(b"\r\n", lock, "CRLF checkout would break reviewed runtime guard")
        self.assertEqual(hashlib.sha256(lock).hexdigest(), runtime_autostart.LOCK_SHA)

    def test_newline_conversion_cannot_bypass_guard(self):
        lock = (ROOT / "engine" / "runtime_lock.py").read_bytes()
        changed = lock.replace(b"\n", b"\r\n")
        self.assertNotEqual(changed, lock)
        self.assertNotEqual(hashlib.sha256(changed).hexdigest(), runtime_autostart.LOCK_SHA)


if __name__ == "__main__":
    unittest.main()
