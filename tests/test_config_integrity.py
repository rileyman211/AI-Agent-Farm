import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "config"
FORBIDDEN_PREFIXES = ("[Reading ", "[executed on device:")


class ConfigIntegrityTests(unittest.TestCase):
    def test_all_json_configs_parse_and_have_no_tool_wrapper_markers(self):
        files = sorted(CONFIG.rglob("*.json"))
        self.assertTrue(files, "no JSON config files found")
        failures = []
        for path in files:
            text = path.read_text(encoding="utf-8")
            markers = [
                (idx, line)
                for idx, line in enumerate(text.splitlines(), start=1)
                if line.startswith(FORBIDDEN_PREFIXES)
            ]
            if markers:
                failures.append(f"{path.relative_to(ROOT)} contains tool wrapper marker(s): {markers[:3]}")
                continue
            try:
                json.loads(text)
            except Exception as exc:
                failures.append(f"{path.relative_to(ROOT)} is invalid JSON: {exc}")
        self.assertEqual(failures, [], "\n".join(failures))


if __name__ == "__main__":
    unittest.main()
